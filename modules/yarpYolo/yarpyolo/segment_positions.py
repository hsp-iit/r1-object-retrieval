"""Instance segmentation with the position of every object in the camera frame, from its mask and a depth
image registered to the RGB one: for the users of the segmentation that need where the objects are."""

import numpy as np
import cv2
import yarp

from .base import as_numpy, get
from .segment import YarpYoloSegment


def object_position(depth, polygon, intrinsics, erode, min_pixels):
    """Position (X, Y, Z) of the object inside polygon (its contour, in pixels), in the optical frame of
    the camera (ROS convention: X right, Y down, Z forward), in the unit of depth; None if the mask has
    less than min_pixels pixels of valid depth.

    The pixels of the mask, shrunk by erode pixels to drop the ones on the background at its border,
    are back-projected with their depth, and each coordinate is the median of theirs: the position is
    on the visible surface of the object, robust to holes and outliers of the depth.
    """
    h, w = depth.shape
    points = np.round(polygon).astype(np.int32)
    x, y, bw, bh = cv2.boundingRect(points)
    # the box of the contour can go one pixel past the image
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + bw, w), min(y + bh, h)
    if x1 <= x0 or y1 <= y0:
        return None
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.fillPoly(mask, [points - (x0, y0)], 1)
    if erode > 0:
        eroded = cv2.erode(mask, np.ones((erode, erode), np.uint8))
        # small objects: keep the whole mask rather than none of it
        if eroded.any():
            mask = eroded
    z = depth[y0:y1, x0:x1]
    valid = mask.astype(bool) & np.isfinite(z) & (z > 0)
    if np.count_nonzero(valid) < min_pixels:
        return None
    v, u = np.nonzero(valid)
    z = z[valid]
    X = (u + x0 - intrinsics.cx) * z / intrinsics.fx
    Y = (v + y0 - intrinsics.cy) * z / intrinsics.fy
    return float(np.median(X)), float(np.median(Y)), float(np.median(z))


class YarpYoloSegmentPositions(YarpYoloSegment):

    def open_ports(self, rf):
        if not super().open_ports(rf):
            return False
        # the depth images come with the frames, the intrinsics from the backend (camera or configuration)
        if self.intrinsics is None:
            print('positions needs the camera intrinsics: see "Camera intrinsics" in the README')
            return False
        self.depth_erode = get(rf, 'depth_erode', 5)
        self.min_depth_pixels = get(rf, 'min_depth_pixels', 20)
        self._depth_size_warned = False
        self.output_positions_port = self.open_port(yarp.BufferedPortBottle(), rf, 'positions_port', '/positions:o')
        return True

    def process(self, result, frame):
        # positions first: the drawing of the masks in super().process() changes frame, not the depth
        depth = self.depth_for(frame)
        if depth is not None:
            self.publish_positions(result, depth)
        # masks, polygons:o, boxes, labels and where_coords:o
        return super().process(result, frame)

    def publish_positions(self, result, depth):
        bout = self.output_positions_port.prepare()
        bout.clear()
        polygons = result.masks.xy if result.masks is not None else []
        for (cls, conf, _), polygon in zip(self.detections(result), polygons):
            # one entry per object, also without a position: the index is the same as in where_coords:o
            b = bout.addList()
            b.addString(self.labels[cls])
            b.addFloat32(conf)
            if len(polygon) == 0:
                continue
            for c in object_position(depth, polygon, self.intrinsics, self.depth_erode,
                                     self.min_depth_pixels) or ():
                b.addFloat32(c)
        if bout.size() == 0:
            bout.addString('nothing')
        if self.rgb_stamp.isValid():
            self.output_positions_port.setEnvelope(self.rgb_stamp)
        self.output_positions_port.write()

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
