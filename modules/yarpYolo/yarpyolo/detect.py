"""Object detection: boxes and labels of the objects in the image.

The modules of the other tasks whose models detect objects (segmentation, pose, oriented boxes) derive
from YarpYoloDetect: they keep its ports and commands, and redefine detections(), center(), box() and draw()
if their objects are not axis-aligned boxes.

With stream_boxes, the boxes of the objects are also sent on boxes:o, in the order of where_coords:o.
"""

import yarp
from ultralytics.utils.plotting import Annotator, colors

from .base import YarpYoloBase, get


class YarpYoloDetect(YarpYoloBase):

    COMMANDS = {
        'detect': ('cmd_detect', 'detect : starts detecting everything in the input image'),
        'label':  ('cmd_label',  'label <something> : identify "something" in input image'),
        'where':  ('cmd_where',  'where <something> : returns whether "something" is found in the input image'),
    }

    # label_num: highlight every detection
    ALL = -1
    # label_num: the requested label is unknown, highlight nothing
    NONE = 999

    def open_ports(self, rf):
        self.where_timeout = get(rf, 'where_timeout', 5.0)
        self.output_coords_port = self.open_port(yarp.BufferedPortBottle(), rf, 'where_coord_port', '/where_coords:o')
        # boxes:o, (label conf x1 y1 x2 y2) for every object: only with stream_boxes
        self.output_boxes_port = None
        if get(rf, 'stream_boxes', False):
            self.output_boxes_port = self.open_port(yarp.BufferedPortBottle(), rf, 'boxes_port', '/boxes:o')
        # Labels detected in the last processed frame: used to answer the 'where' command
        self._detected = set()
        self.label_num = self.ALL
        return True

    # ---------------------------------------------------------------- detections

    def detections(self, result):
        """List of (class index, confidence, shape) of the objects detected: here shape is the box (x1, y1, x2, y2)."""
        boxes = result.boxes
        if boxes is None:
            return []
        return list(zip(boxes.cls.int().tolist(), boxes.conf.tolist(), boxes.xyxy.tolist()))

    def center(self, shape):
        """Center (x, y) of shape, in pixels."""
        x1, y1, x2, y2 = shape
        return (x1 + x2) / 2, (y1 + y2) / 2

    def box(self, shape):
        """Axis-aligned box (x1, y1, x2, y2) of shape, in pixels."""
        return shape

    def draw(self, annotator, shape, text, color):
        annotator.box_label(shape, text, color)

    def process(self, result, frame):
        annotator = Annotator(frame)
        bout = self.output_coords_port.prepare()
        bout.clear()
        boxes = self.output_boxes_port.prepare() if self.output_boxes_port is not None else None
        if boxes is not None:
            boxes.clear()
        detected = set()
        for cls, conf, shape in self.detections(result):
            label = self.labels[cls]
            self.draw(annotator, shape, '{:s} {:.1f}%'.format(label, 100 * conf), self.color(cls))

            cx, cy = self.center(shape)
            b = bout.addList()
            b.addString(label)
            b.addFloat32(conf)
            b.addFloat32(cx)
            b.addFloat32(cy)
            detected.add(label)
            if boxes is not None:
                b = boxes.addList()
                b.addString(label)
                b.addFloat32(conf)
                for v in self.box(shape):
                    b.addFloat32(v)
        if bout.size() == 0:
            bout.addString('nothing')
        self._detected = detected
        self.output_coords_port.write()
        if boxes is not None:
            if boxes.size() == 0:
                boxes.addString('nothing')
            # the stamp of the input image: a reader can pair the boxes with the image they were found in
            if self.rgb_stamp.isValid():
                self.output_boxes_port.setEnvelope(self.rgb_stamp)
            self.output_boxes_port.write()
        return annotator.result()

    def color(self, cls):
        """Drawing color of class cls: grey if another label is highlighted."""
        if self.label_num != self.ALL and cls != self.label_num:
            return (211, 211, 211)  # light grey
        return colors(cls)          # RGB, like the frame

    # ---------------------------------------------------------------- RPC

    def cmd_detect(self, command, reply):
        self.label_num = self.ALL

    def cmd_label(self, command, reply):
        label = command.get(1).asString()
        if label in self.label_inv:
            self.label_num = self.label_inv[label]
            reply.addString('labeling: ' + str(label))
        else:
            reply.addString('cannot label (not in the available list): ' + str(label))
            self.label_num = self.NONE

    def cmd_where(self, command, reply):
        label = command.get(1).asString()
        if label in self.label_inv:
            self.label_num = self.label_inv[label]
        else:
            self.label_num = self.NONE
            reply.addString('not found')
            reply.addString('cannot find (not in the available list): ' + str(label))
            return
        # Answer with the first frame processed after the request
        if self.wait_next_frame(self.where_timeout) and label in self._detected:
            reply.addString(label + ' found')
        else:
            reply.addString('not found')
