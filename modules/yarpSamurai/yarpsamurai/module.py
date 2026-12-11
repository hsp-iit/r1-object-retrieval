"""Tracking of one object, given by a box or a point, with SAMURAI: its mask, outline and center in every frame.

The outputs follow the ones of the yarpYolo segmentation module (yarpyolo/segment.py) with a single object,
whose label is the one given with the prompt:
- mask:o      ImageMono, 1 on the object, 0 elsewhere (all 0 if it is not tracked or not visible);
- polygons:o  (label conf (x y) (x y) ...): the outline of the largest part of the mask;
- where_coords:o  (label conf cx cy): the center of the mask, as the yarpYolo detection module;
- image:o     the input image with the mask, its box and the state of the tracker.
When the object is not tracked or not visible, the bottles contain 'nothing'. conf is the mask quality
predicted by SAM 2 (0 to 1). The bottles have the stamp of the input image.
"""

import threading

import numpy as np
import cv2
import yarp

from imageModule.base import ImageModuleBase, as_numpy, draw_text, get
from .tracker import StreamingSamurai, torch_device

COLOR = (255, 0, 0)
LOST_COLOR = (255, 165, 0)


class Prompt:
    """Object to track, given to start() on the next frame: a box (x1, y1, x2, y2) and/or points with labels."""

    def __init__(self, label, box=None, points=None, point_labels=None):
        self.label, self.box, self.points, self.point_labels = label, box, points, point_labels
        # set by the update loop when the prompt is used: the size of the mask of the object, or the error
        self.done = threading.Event()
        self.mask_pixels = 0
        self.error = None


class YarpSamurai(ImageModuleBase):

    COMMANDS = {
        'info':        ('cmd_info',        'info : model, device and memory window'),
        'track':       ('cmd_track',       'track <x1> <y1> <x2> <y2> [label] : track the object in the box (pixels)'),
        'track_point': ('cmd_track_point', 'track_point <x> <y> [label] : track the object at the point (pixels)'),
        'stop':        ('cmd_stop',        'stop : stop tracking'),
        'status':      ('cmd_status',      'status : idle|tracking|lost, label, quality and object score'),
        'where':       ('cmd_where',       'where <label> : returns whether the tracked object <label> is visible'),
    }

    DEFAULT_NAME = '/yarpSamurai'
    DEFAULT_LABEL = 'object'

    def __init__(self, checkpoint, config=None):
        ImageModuleBase.__init__(self)
        self.checkpoint = checkpoint
        self.config = config
        self.tracker = None

    # ---------------------------------------------------------------- configuration

    def configure(self, rf):
        # inference device: "cpu", or the CUDA device index (default: the first GPU)
        self.device = get(rf, 'device', '0')
        self.memory_window = get(rf, 'memory_window', 150)
        print('Inference device: {:s}'.format(str(torch_device(self.device))))
        try:
            self.tracker = StreamingSamurai(self.checkpoint, self.config, self.device, self.memory_window)
        except (ValueError, RuntimeError) as e:
            print(e)
            return False
        print('Model config: {:s}'.format(self.tracker.config))
        return super().configure(rf)

    def open_ports(self, rf):
        self.where_timeout = get(rf, 'where_timeout', 5.0)
        # object score (logit) above which the object is visible: SAM 2 empties the mask below 0
        self.min_object_score = get(rf, 'min_object_score', 0.0)
        self.mask_alpha = get(rf, 'mask_alpha', 0.5)
        self.output_mask_port = self.open_port(yarp.BufferedPortImageMono(), rf, 'mask_port', '/mask:o')
        self.output_polygons_port = self.open_port(yarp.BufferedPortBottle(), rf, 'polygons_port', '/polygons:o')
        self.output_coords_port = self.open_port(yarp.BufferedPortBottle(), rf, 'where_coord_port', '/where_coords:o')

        # prompt from an RPC command, used on the next frame (see infer)
        self._lock = threading.Lock()
        self._prompt = None
        self._stop = False
        # label and result of the last frame, for the RPC commands
        self.label = None
        self.iou, self.object_score = 0.0, 0.0
        self.visible = False
        return True

    # ---------------------------------------------------------------- update loop

    def infer(self, frame):
        with self._lock:
            prompt, self._prompt = self._prompt, None
            stop, self._stop = self._stop, False
        if self.tracker.tracking and frame.shape[:2] != self.tracker.image_size:
            print('The image size changed: tracking stopped')
            stop = True
        if stop:
            self.tracker.stop()
            self.label, self.visible = None, False
        mask = None
        if prompt is not None:
            mask = self.start(prompt, frame)
        elif self.tracker.tracking:
            mask, self.iou, self.object_score = self.tracker.track(frame)
            self.visible = self.object_score > self.min_object_score and mask.any()
        if mask is None or not self.visible:
            mask = np.zeros(frame.shape[:2], bool)
        return self.publish(mask, frame)

    def start(self, prompt, frame):
        """Starts tracking the object of prompt in frame. Returns its mask, or None on error."""
        try:
            mask = self.tracker.start(frame, box=prompt.box, points=prompt.points, labels=prompt.point_labels)
            if not mask.any():
                raise ValueError('no object found in the prompt')
        except Exception as e:  # e.g. a box out of the image: the module goes on
            print('Cannot start tracking: {}'.format(e))
            self.tracker.stop()
            self.label, self.visible = None, False
            prompt.error = str(e)
            prompt.done.set()
            return None
        self.label = prompt.label
        self.iou, self.object_score = 1.0, 1.0
        self.visible = True
        prompt.mask_pixels = int(mask.sum())
        prompt.done.set()
        print('Tracking \'{:s}\': {:d} pixels'.format(self.label, prompt.mask_pixels))
        return mask

    def publish(self, mask, frame):
        """Sends the mask, outline and center of the object, and returns frame with them drawn."""
        img = self.output_mask_port.prepare()
        img.resize(frame.shape[1], frame.shape[0])
        as_numpy(img, 1)[:] = mask

        pout = self.output_polygons_port.prepare()
        pout.clear()
        cout = self.output_coords_port.prepare()
        cout.clear()
        if self.visible:
            mask8 = mask.astype(np.uint8)
            contours, _ = cv2.findContours(mask8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            polygon = max(contours, key=cv2.contourArea).reshape(-1, 2)
            p = pout.addList()
            p.addString(self.label)
            p.addFloat32(self.iou)
            for x, y in polygon.tolist():
                v = p.addList()
                v.addFloat32(x)
                v.addFloat32(y)

            ys, xs = np.nonzero(mask)
            c = cout.addList()
            c.addString(self.label)
            c.addFloat32(self.iou)
            c.addFloat32(float(xs.mean()))
            c.addFloat32(float(ys.mean()))

            overlay = frame.copy()
            overlay[mask] = COLOR
            frame[:] = cv2.addWeighted(overlay, self.mask_alpha, frame, 1 - self.mask_alpha, 0)
            cv2.rectangle(frame, (int(xs.min()), int(ys.min())), (int(xs.max()), int(ys.max())), COLOR, 2)
            draw_text(frame, ['{:s} {:.1f}%'.format(self.label, 100 * self.iou)],
                      origin=(int(xs.min()), max(0, int(ys.min()) - 24)), background=COLOR)
        elif self.tracker.tracking:
            draw_text(frame, ['{:s}: lost'.format(self.label)], background=LOST_COLOR)
        if pout.size() == 0:
            pout.addString('nothing')
        if cout.size() == 0:
            cout.addString('nothing')

        # the stamp of the input image lets a reader pair the outputs with other streams (e.g. the depth)
        for port in (self.output_mask_port, self.output_polygons_port, self.output_coords_port):
            if self.rgb_stamp.isValid():
                port.setEnvelope(self.rgb_stamp)
            port.write()
        return frame

    # ---------------------------------------------------------------- RPC

    def set_prompt(self, prompt, reply):
        """Gives prompt to the update loop and answers with the result of the first frame."""
        with self._lock:
            self._prompt = prompt
            self._stop = False
        if not prompt.done.wait(self.where_timeout):
            with self._lock:
                if self._prompt is prompt:
                    self._prompt = None
            reply.addString('not tracking: no image processed in {:.1f} s'.format(self.where_timeout))
        elif prompt.error is not None:
            reply.addString('not tracking: ' + prompt.error)
        else:
            reply.addString('tracking ' + prompt.label)

    @staticmethod
    def numbers(command, first, n):
        """The n numbers of command from index first, or None if they are not numbers."""
        values = [command.get(i) for i in range(first, first + n)]
        if command.size() < first + n or not all(v.isFloat64() or v.isInt32() for v in values):
            return None
        return [v.asFloat64() for v in values]

    def label_arg(self, command, index):
        return command.get(index).asString() if command.size() > index else self.DEFAULT_LABEL

    def cmd_track(self, command, reply):
        box = self.numbers(command, 1, 4)
        if box is None or box[2] <= box[0] or box[3] <= box[1]:
            reply.addString('usage: track <x1> <y1> <x2> <y2> [label], with x1 < x2 and y1 < y2')
            return
        self.set_prompt(Prompt(self.label_arg(command, 5), box=box), reply)

    def cmd_track_point(self, command, reply):
        point = self.numbers(command, 1, 2)
        if point is None:
            reply.addString('usage: track_point <x> <y> [label]')
            return
        self.set_prompt(Prompt(self.label_arg(command, 3), points=[point], point_labels=[1]), reply)

    def cmd_stop(self, command, reply):
        with self._lock:
            self._prompt = None
            self._stop = True

    def cmd_status(self, command, reply):
        if not self.tracker.tracking:
            reply.addString('idle')
            return
        reply.addString('tracking' if self.visible else 'lost')
        reply.addString(self.label)
        reply.addFloat32(self.iou)
        reply.addFloat32(self.object_score)

    def cmd_where(self, command, reply):
        label = command.get(1).asString()
        # answer with the first frame processed after the request
        if self.tracker.tracking and label == self.label and self.wait_next_frame(self.where_timeout) \
                and self.visible:
            reply.addString(label + ' found')
        else:
            reply.addString('not found')

    def cmd_info(self, command, reply):
        reply.addString('model: ' + self.checkpoint)
        reply.addString('config: ' + self.tracker.config)
        reply.addString('device: ' + str(self.tracker.device))
        reply.addString('memory_window: ' + str(self.tracker.window))
