"""Tracking with the position of the tracked object in the camera frame, from its mask and a depth image
registered to the RGB one: where the object is, in every frame, also while it moves.

The position is computed as in the yarpYolo segmentation with positions (imageModule/positions.py), from the
mask of SAMURAI itself (pixel by pixel, not from its outline).
"""

import cv2

from imageModule.positions import PositionsMixin, mask_position
from .module import YarpSamurai, COLOR


class YarpSamuraiPositions(PositionsMixin, YarpSamurai):

    COMMANDS = {
        'position': ('cmd_position', 'position : label and X Y Z of the tracked object, or unknown'),
    }

    def open_ports(self, rf):
        # position of the tracked object in the last frame, or None
        self.position = None
        return super().open_ports(rf) and self.open_positions(rf)

    def publish(self, mask, frame):
        # before super().publish(), which draws on frame: the depth is not changed, but the order is the one of
        # the other ports (positions:o is written first, with the same stamp)
        depth = self.depth_for(frame)
        self.position, box = None, None
        if depth is not None:
            objects = []
            if self.visible:
                box = cv2.boundingRect(mask.view('uint8'))
                x, y, w, h = box
                self.position = mask_position(depth, mask[y:y + h, x:x + w], self.intrinsics, self.depth_erode,
                                              self.min_depth_pixels, (x, y))
                objects.append((self.label, self.iou, self.position))
            self.publish_positions(objects)
        image = super().publish(mask, frame)
        # after the mask and the box: they would cover the label of the position
        if self.draw_positions and depth is not None:
            self.draw_position_labels(image, [(box, self.position, COLOR)] if box is not None else [])
        return image

    def cmd_position(self, command, reply):
        position = self.position
        if not self.tracker.tracking or not self.visible or position is None:
            reply.addString('unknown')
            return
        reply.addString(self.label)
        for c in position:
            reply.addFloat32(c)
