"""Object detection: boxes and labels of the objects in the image."""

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
        # Labels detected in the last processed frame: used to answer the 'where' command
        self._detected = set()
        self.label_num = self.ALL
        return True

    def process(self, result, frame):
        boxes = result.boxes

        annotator = Annotator(frame)
        bout = self.output_coords_port.prepare()
        bout.clear()
        for (x1, y1, x2, y2), conf, cls in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.int().tolist()):
            label = self.labels[cls]
            annotator.box_label((x1, y1, x2, y2), '{:s} {:.1f}%'.format(label, 100 * conf), self.box_color(cls))

            b = bout.addList()
            b.addString(label)
            b.addFloat32(conf)
            b.addFloat32((x1 + x2) / 2)
            b.addFloat32((y1 + y2) / 2)
        if len(boxes) == 0:
            bout.addString('nothing')
        self._detected = {bout.get(i).asList().get(0).asString() for i in range(bout.size()) if bout.get(i).isList()}
        self.output_coords_port.write()
        return annotator.result()

    def box_color(self, cls):
        """Color of the box of class cls: grey if another label is highlighted."""
        if self.label_num != self.ALL and cls != self.label_num:
            return (211, 211, 211)  # light grey
        return colors(cls)          # RGB, like the frame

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
