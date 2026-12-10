"""Positions of objects in the camera frame, from their masks and a depth image registered to the RGB one.

Used by the modules that segment objects (yarpYolo segmentation with positions, yarpSamurai with positions):
object_position() and mask_position() compute a position, PositionsMixin adds to a module the parameters,
the positions:o port, the drawing of the positions and the draw_positions command.
"""

import numpy as np
import cv2
import yarp

from .base import as_numpy, draw_text, get, text_size


def mask_position(depth, mask, intrinsics, erode, min_pixels, origin=(0, 0)):
    """Position (X, Y, Z) of the object of mask, in the optical frame of the camera (ROS convention: X right,
    Y down, Z forward), in the unit of depth; None if the mask has less than min_pixels pixels of valid depth.

    mask (uint8 or bool) covers the region of depth whose top-left corner is origin (x, y): e.g. the box of the
    object, so that the work is on that region only.

    The pixels of the mask, shrunk by erode pixels to drop the ones on the background at its border,
    are back-projected with their depth, and each coordinate is the median of theirs: the position is
    on the visible surface of the object, robust to holes and outliers of the depth.
    """
    x0, y0 = origin
    mask = mask.astype(np.uint8)
    if erode > 0:
        # outside the region is background: otherwise the border of the mask on the edges of the region (its
        # extremes, when the region is the box of the object) would not be eroded
        eroded = cv2.erode(mask, np.ones((erode, erode), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        # small objects: keep the whole mask rather than none of it
        if eroded.any():
            mask = eroded
    z = depth[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]]
    valid = mask.astype(bool) & np.isfinite(z) & (z > 0)
    if np.count_nonzero(valid) < min_pixels:
        return None
    v, u = np.nonzero(valid)
    z = z[valid]
    X = (u + x0 - intrinsics.cx) * z / intrinsics.fx
    Y = (v + y0 - intrinsics.cy) * z / intrinsics.fy
    return float(np.median(X)), float(np.median(Y)), float(np.median(z))


def object_position(depth, polygon, intrinsics, erode, min_pixels):
    """Position (X, Y, Z) of the object inside polygon (its contour, in pixels): see mask_position()."""
    h, w = depth.shape
    points = np.round(polygon).astype(np.int32)
    x, y, bw, bh = cv2.boundingRect(points)
    # the box of the contour can go one pixel past the image
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + bw, w), min(y + bh, h)
    if x1 <= x0 or y1 <= y0:
        return None
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.fillPoly(mask, [points - (x0, y0)], 1)
    return mask_position(depth, mask, intrinsics, erode, min_pixels, (x0, y0))


class PositionsMixin:
    """Positions of the objects for a module derived from ImageModuleBase: call open_positions() in open_ports(),
    depth_for() on each frame, and send the positions with publish_positions()."""

    COMMANDS = {
        'draw_positions': ('cmd_draw_positions',
                           'draw_positions on|off : the positions of the objects on the output image'),
    }

    def open_positions(self, rf):
        """Reads the parameters of the positions and opens positions:o. False if the module cannot compute them."""
        # the depth images come with the frames, the intrinsics from the backend (camera or configuration)
        if self.intrinsics is None:
            print('positions needs the camera intrinsics: see "Camera intrinsics" in the README of yarpYolo')
            return False
        self.depth_erode = get(rf, 'depth_erode', 5)
        self.min_depth_pixels = get(rf, 'min_depth_pixels', 20)
        self._depth_size_warned = False
        self.draw_positions = get(rf, 'draw_positions', True)
        self.depth_unit = get(rf, 'depth_unit', 'm')
        self.output_positions_port = self.open_port(yarp.BufferedPortBottle(), rf, 'positions_port', '/positions:o')
        return True

    def depth_for(self, frame):
        """Depth image of the frame as a (height, width) float32 array, or None if there is no depth image
        (not received, or not in sync with the RGB one) or it is not of the size of the RGB one."""
        if self.depth_image is None:
            return None
        depth = as_numpy(self.depth_image, 1, np.float32)
        if depth.shape != frame.shape[:2]:
            if not self._depth_size_warned:
                self._depth_size_warned = True
                print('Depth image {:d}x{:d}, RGB image {:d}x{:d}: no positions (they must be registered)'.format(
                    depth.shape[1], depth.shape[0], frame.shape[1], frame.shape[0]))
            return None
        return depth

    def publish_positions(self, objects):
        """Sends on positions:o the objects, a list of (label, confidence, (X, Y, Z) or None): one entry per
        object, also without a position, so that the index is the one of the other ports; 'nothing' if none."""
        bout = self.output_positions_port.prepare()
        bout.clear()
        for label, conf, xyz in objects:
            b = bout.addList()
            b.addString(label)
            b.addFloat32(conf)
            for c in xyz or ():
                b.addFloat32(c)
        if bout.size() == 0:
            bout.addString('nothing')
        if self.rgb_stamp.isValid():
            self.output_positions_port.setEnvelope(self.rgb_stamp)
        self.output_positions_port.write()

    def draw_position_labels(self, image, positions):
        """Draws the position of every object under its box, and the unit of the coordinates in the bottom right
        corner of image. positions: a list of (box (x, y, width, height), (X, Y, Z) or None, background color)."""
        h, w = image.shape[:2]
        # the legend first: the label of an object in the corner goes over it
        legend = 'XYZ: camera frame, ' + self.depth_unit
        tw, th = text_size([legend])
        draw_text(image, [legend], origin=(max(w - tw - 5, 0), max(h - th - 5, 0)))
        for (x, y, bw, bh), xyz, color in positions:
            if xyz is None:
                continue
            text = 'X {:.2f} Y {:.2f} Z {:.2f}'.format(*xyz)
            tw, th = text_size([text])
            # under the box, or inside it at its bottom if the box reaches the bottom of the image
            ox = min(max(x, 0), max(w - tw, 0))
            oy = min(y + bh, max(h - th, 0))
            draw_text(image, [text], origin=(ox, oy), color=(0, 0, 0), background=color)

    def cmd_draw_positions(self, command, reply):
        value = command.get(1).asString()
        if value not in ('on', 'off'):
            reply.addString('usage: draw_positions on|off')
            return
        self.draw_positions = value == 'on'
        reply.addString('draw_positions: ' + value)
