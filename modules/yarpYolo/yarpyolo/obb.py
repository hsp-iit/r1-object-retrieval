"""Oriented bounding boxes: detection with rotated boxes (e.g. the DOTA models, for aerial images)."""

import math
import numpy as np
import cv2
import yarp

from .base import draw_text
from .detect import YarpYoloDetect


class YarpYoloObb(YarpYoloDetect):

    def open_ports(self, rf):
        if not super().open_ports(rf):
            return False
        self.output_obb_port = self.open_port(yarp.BufferedPortBottle(), rf, 'obb_port', '/obb:o')
        return True

    def detections(self, result):
        """Here shape is the rotated box (cx, cy, w, h, angle), angle in radians."""
        obb = result.obb
        if obb is None:
            return []
        return list(zip(obb.cls.int().tolist(), obb.conf.tolist(), obb.xywhr.tolist()))

    def center(self, shape):
        return shape[0], shape[1]

    def draw(self, annotator, shape, text, color):
        cx, cy, w, h, angle = shape
        corners = cv2.boxPoints(((cx, cy), (w, h), math.degrees(angle)))
        cv2.polylines(annotator.im, [np.round(corners).astype(np.int32)], True, color, 2, cv2.LINE_AA)
        top = corners[np.argmin(corners[:, 1])]
        draw_text(annotator.im, [text], origin=(int(top[0]), max(int(top[1]) - 22, 0)),
                  color=(255, 255, 255), background=color)

    def process(self, result, frame):
        # labels and where_coords:o
        frame = super().process(result, frame)

        bout = self.output_obb_port.prepare()
        bout.clear()
        for cls, conf, shape in self.detections(result):
            b = bout.addList()
            b.addString(self.labels[cls])
            b.addFloat32(conf)
            for v in shape:
                b.addFloat32(v)
        if bout.size() == 0:
            bout.addString('nothing')
        self.output_obb_port.write()
        return frame
