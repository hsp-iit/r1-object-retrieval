"""Instance segmentation with the position of every object in the camera frame, from its mask and a depth
image registered to the RGB one: for the users of the segmentation that need where the objects are.

The computation of the positions, their port, drawing and command are in imageModule/positions.py.
"""

import numpy as np
import cv2

from imageModule.positions import PositionsMixin, object_position
from .segment import YarpYoloSegment


class YarpYoloSegmentPositions(PositionsMixin, YarpYoloSegment):

    def open_ports(self, rf):
        return super().open_ports(rf) and self.open_positions(rf)

    def process(self, result, frame):
        # positions first: the drawing of the masks in super().process() changes frame, not the depth
        depth = self.depth_for(frame)
        positions = self.object_positions(result, depth) if depth is not None else []
        # masks, polygons:o, boxes, labels and where_coords:o
        image = super().process(result, frame)
        # after the masks and the boxes: they would cover the labels of the positions
        if self.draw_positions and depth is not None:
            self.draw_position_labels(image, positions)
        return image

    def object_positions(self, result, depth):
        """Sends the positions of the objects on positions:o, and returns them for draw_position_labels():
        a list of (box of the mask, (X, Y, Z) or None, color), for the objects with a mask."""
        objects, positions = [], []
        polygons = result.masks.xy if result.masks is not None else []
        for (cls, conf, _), polygon in zip(self.detections(result), polygons):
            if len(polygon) == 0:
                # in positions:o without a position: the index is the same as in where_coords:o
                objects.append((self.labels[cls], conf, None))
                continue
            xyz = object_position(depth, polygon, self.intrinsics, self.depth_erode, self.min_depth_pixels)
            objects.append((self.labels[cls], conf, xyz))
            positions.append((cv2.boundingRect(np.round(polygon).astype(np.int32)), xyz, self.color(cls)))
        self.publish_positions(objects)
        return positions
