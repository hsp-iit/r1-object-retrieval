"""Instance segmentation: the detections of YarpYoloDetect, plus the mask of every object."""

import numpy as np
import cv2
import yarp

from .base import as_numpy, get
from .detect import YarpYoloDetect


class YarpYoloSegment(YarpYoloDetect):

    COMMANDS = {
        'mask_mode': ('cmd_mask_mode', 'mask_mode instance|class : pixel values of the mask image'),
    }

    MASK_MODES = ('instance', 'class')

    def open_ports(self, rf):
        if not super().open_ports(rf):
            return False
        self.mask_mode = get(rf, 'mask_mode', 'instance')
        if self.mask_mode not in self.MASK_MODES:
            print('mask_mode must be one of: ' + ', '.join(self.MASK_MODES))
            return False
        self.mask_alpha = get(rf, 'mask_alpha', 0.5)
        self.output_mask_port = self.open_port(yarp.BufferedPortImageMono(), rf, 'mask_port', '/mask:o')
        self.output_polygons_port = self.open_port(yarp.BufferedPortBottle(), rf, 'polygons_port', '/polygons:o')
        return True

    def process(self, result, frame):
        # contiguous arrays for OpenCV: the rows of a yarp image can be padded
        mask = np.zeros(frame.shape[:2], np.uint8)
        overlay = frame.copy()
        # Polygons of the masks, in the coordinates of frame, in the order of the detections
        polygons = result.masks.xy if result.masks is not None else []
        pout = self.output_polygons_port.prepare()
        pout.clear()
        for i, ((cls, conf, _), polygon) in enumerate(zip(self.detections(result), polygons)):
            # one entry per object, also without points: the index is the same as in where_coords:o
            p = pout.addList()
            p.addString(self.labels[cls])
            p.addFloat32(conf)
            for x, y in polygon.tolist():
                v = p.addList()
                v.addFloat32(x)
                v.addFloat32(y)
            if len(polygon) == 0:
                continue
            points = [np.round(polygon).astype(np.int32)]
            value = i + 1 if self.mask_mode == 'instance' else cls + 1
            cv2.fillPoly(mask, points, min(value, 255))
            cv2.fillPoly(overlay, points, self.color(cls))
        frame[:] = cv2.addWeighted(overlay, self.mask_alpha, frame, 1 - self.mask_alpha, 0)

        img = self.output_mask_port.prepare()
        img.resize(frame.shape[1], frame.shape[0])
        as_numpy(img, 1)[:] = mask
        self.output_mask_port.write()

        if pout.size() == 0:
            pout.addString('nothing')
        # the stamp of the input image lets a reader pair the polygons with other streams (e.g. the depth)
        if self.rgb_stamp.isValid():
            self.output_polygons_port.setEnvelope(self.rgb_stamp)
        self.output_polygons_port.write()
        # boxes, labels and where_coords:o
        return super().process(result, frame)

    def cmd_mask_mode(self, command, reply):
        mode = command.get(1).asString()
        if mode not in self.MASK_MODES:
            reply.addString('usage: mask_mode ' + '|'.join(self.MASK_MODES))
            return
        self.mask_mode = mode
        reply.addString('mask_mode: ' + mode)
