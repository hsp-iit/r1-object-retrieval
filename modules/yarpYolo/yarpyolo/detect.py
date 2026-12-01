"""Object detection: boxes and labels of the objects in the image.

The modules of the other tasks whose models detect objects (segmentation, pose, oriented boxes) derive
from YarpYoloDetect: they keep its port and commands, and redefine detections(), center() and draw()
if their objects are not axis-aligned boxes.
"""

import time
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
        # Depth passthrough: the depth image of the camera, forwarded with each processed frame.
        # With the RGBD sensor client the depth comes from it, and is forwarded if output_depth_port is set;
        # with the input image port, it comes from input_depth_port, and is forwarded if that is set
        if self.rgbd is not None:
            if get(rf, 'output_depth_port', None) is not None:
                self.need_depth = True
                self._last_depth_stamp = None
                self._pass_depth_out_port = self.open_port(yarp.Port(), rf, 'output_depth_port', '/orig_depth:o')
        elif get(rf, 'input_depth_port', None) is not None:
            self._pass_depth_stamp = yarp.Stamp()
            self._pass_depth_in_port = self.open_port(yarp.BufferedPortImageFloat(), rf, 'input_depth_port', '/orig_depth:i')
            self._pass_depth_out_port = self.open_port(yarp.Port(), rf, 'output_depth_port', '/orig_depth:o')
        # A depth image is forwarded only if its stamp differs from the one of the RGB image by at most
        # max_rgbd_time_diff seconds (default: about half a frame at 30 fps); 0 disables the check
        self.max_rgbd_time_diff = get(rf, 'max_rgbd_time_diff', 0.02)
        self._unsync_count = 0
        self._unsync_warn_time = 0.0
        self.where_timeout = get(rf, 'where_timeout', 5.0)
        self.output_coords_port = self.open_port(yarp.BufferedPortBottle(), rf, 'where_coord_port', '/where_coords:o')
        # Labels detected in the last processed frame: used to answer the 'where' command
        self._detected = set()
        self.label_num = self.ALL
        return True

    def __additional_read__(self):
        """Hook: performs additional reading operations before the main update loop.
        Returns (depth image, stamp) to forward, or None: no passthrough, no new depth image, or
        a depth image not in sync with the RGB one."""
        if not hasattr(self, '_pass_depth_out_port'):
            return None
        if self.rgbd is None:
            depth = self._pass_depth_in_port.read(False)
            if depth is None:
                return None  # no new depth image
            stamp = self._pass_depth_stamp
            self._pass_depth_in_port.getEnvelope(stamp)
            return (depth, stamp) if self.depth_in_sync(stamp) else None
        # read with the RGB image by read_input()
        depth, stamp = self.rgbd_depth, self.rgbd_depth_stamp
        key = (stamp.getCount(), stamp.getTime())
        if stamp.isValid() and key == self._last_depth_stamp:
            return None  # already forwarded
        if not self.depth_in_sync(stamp):
            return None  # not marked as forwarded: it can be in sync with the next RGB image
        self._last_depth_stamp = key
        return depth, stamp

    def depth_in_sync(self, depth_stamp):
        """Whether the depth image of depth_stamp goes with the RGB image being processed: their stamps
        differ by at most max_rgbd_time_diff. True if the check is disabled or a stamp is invalid."""
        if self.max_rgbd_time_diff <= 0 or not (self.rgb_stamp.isValid() and depth_stamp.isValid()):
            return True
        dt = abs(self.rgb_stamp.getTime() - depth_stamp.getTime())
        if dt <= self.max_rgbd_time_diff:
            return True
        # warn at most every 5 s
        self._unsync_count += 1
        now = time.time()
        if now - self._unsync_warn_time > 5.0:
            print('Depth image not forwarded: {:.1f} ms from the RGB image (max_rgbd_time_diff {:.1f} ms); '
                  '{:d} depth images skipped so far'.format(dt * 1000, self.max_rgbd_time_diff * 1000, self._unsync_count))
            self._unsync_warn_time = now
        return False

    def __additional_write__(self, additional):
        """Hook: performs additional writing operations after the main update loop."""
        # additional: (depth image, stamp) of the last frame, or None (see __additional_read__).
        # Port.write() sends it before the next read reuses the buffer: no copy needed
        if additional is not None:
            depth, stamp = additional
            if stamp.isValid():
                self._pass_depth_out_port.setEnvelope(stamp)
            self._pass_depth_out_port.write(depth)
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

    def draw(self, annotator, shape, text, color):
        annotator.box_label(shape, text, color)

    def process(self, result, frame):
        annotator = Annotator(frame)
        bout = self.output_coords_port.prepare()
        bout.clear()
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
        if bout.size() == 0:
            bout.addString('nothing')
        self._detected = detected
        self.output_coords_port.write()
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
