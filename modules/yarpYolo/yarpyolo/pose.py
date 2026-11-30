"""Pose estimation: the detections of YarpYoloDetect, plus the keypoints of every object (person)."""

import cv2
import yarp

from .base import get
from .detect import YarpYoloDetect

# Limbs of the COCO keypoints (pairs of keypoint indices): nose, eyes, ears, shoulders, elbows,
# wrists, hips, knees, ankles
COCO_SKELETON = [(15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11), (6, 12), (5, 6), (5, 7), (6, 8),
                 (7, 9), (8, 10), (1, 2), (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6)]


class YarpYoloPose(YarpYoloDetect):

    def open_ports(self, rf):
        if not super().open_ports(rf):
            return False
        # keypoints with a lower confidence are not drawn
        self.keypoint_conf = get(rf, 'keypoint_confidence', 0.5)
        self.output_keypoints_port = self.open_port(yarp.BufferedPortBottle(), rf, 'keypoints_port', '/keypoints:o')
        return True

    def process(self, result, frame):
        # boxes, labels and where_coords:o
        frame = super().process(result, frame)

        bout = self.output_keypoints_port.prepare()
        bout.clear()
        kpts = result.keypoints
        if kpts is not None and len(kpts) > 0:
            xy = kpts.xy.tolist()
            # conf is None if the model does not predict the visibility of the keypoints
            conf = kpts.conf.tolist() if kpts.conf is not None else [[1.0] * len(p) for p in xy]
            for (cls, obj_conf, _), points, points_conf in zip(self.detections(result), xy, conf):
                b = bout.addList()
                b.addString(self.labels[cls])
                b.addFloat32(obj_conf)
                for (x, y), c in zip(points, points_conf):
                    k = b.addList()
                    k.addFloat32(x)
                    k.addFloat32(y)
                    k.addFloat32(c)
                self.draw_keypoints(frame, points, points_conf, self.color(cls))
        if bout.size() == 0:
            bout.addString('nothing')
        self.output_keypoints_port.write()
        return frame

    def draw_keypoints(self, frame, points, points_conf, color):
        # (0, 0): keypoint outside the image
        visible = [c >= self.keypoint_conf and (x, y) != (0, 0) for (x, y), c in zip(points, points_conf)]
        if len(points) == 17:
            for a, b in COCO_SKELETON:
                if visible[a] and visible[b]:
                    cv2.line(frame, tuple(map(int, points[a])), tuple(map(int, points[b])), color, 2, cv2.LINE_AA)
        for (x, y), v in zip(points, visible):
            if v:
                cv2.circle(frame, (int(x), int(y)), 4, color, -1, cv2.LINE_AA)
