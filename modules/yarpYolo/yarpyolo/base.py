"""Common part of the yarpYolo modules: model loading, update loop and RPC commands.

The input images and the output image go through an image backend (see imageBackend), chosen by the
configuration: input port, input ports with depth passthrough, or RGBD sensor client.

A task-specific module derives from YarpYoloBase and:
- opens its extra ports in open_ports(), with open_port() so that they are closed on exit;
- publishes the inference result and draws it on the image in process();
- adds its RPC commands to COMMANDS: {name: (method name, help line)}. The commands of every class
  in the hierarchy are merged, base class first, and a subclass can redefine a command of its base.
"""

import ctypes
import time
import numpy as np
import cv2
import yarp
import torch
from ultralytics import YOLO
from ultralytics.cfg import DEFAULT_CFG_DICT

from imageBackend.backendFactory import make_backend
from imageBackend.typedFrames import YarpFrame
from imageBackend.imgBackendExceptions import FrameNotAvailableError, InputNotInitializedError


def as_numpy(img, channels=3, dtype=np.uint8):
    """Writable numpy view on the memory of a yarp image: (height, width, channels),
    or (height, width) if channels is 1. Default: yarp.ImageRgb; e.g. yarp.ImageMono is
    (1, np.uint8), yarp.ImageInt (1, np.int32), yarp.ImageFloat (1, np.float32).

    yarp.Image.setExternal() cannot be used to share memory with numpy: it crashes
    with the YARP 4.0 Python bindings (they release the GIL before it calls the
    Python buffer API).
    """
    h, w, row = img.height(), img.width(), img.getRowSize()
    buf = (ctypes.c_uint8 * (row * h)).from_address(int(img.getRawImage()))
    rows = np.ctypeslib.as_array(buf).reshape(h, row)[:, :w * channels * np.dtype(dtype).itemsize].view(dtype)
    return rows.reshape(h, w, channels) if channels > 1 else rows


TEXT_FONT, TEXT_SCALE, TEXT_THICKNESS = cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1


def text_size(lines):
    """(width, height) in pixels of lines drawn by draw_text(), backgrounds included."""
    width = height = 0
    for line in lines:
        (tw, th), baseline = cv2.getTextSize(line, TEXT_FONT, TEXT_SCALE, TEXT_THICKNESS)
        width = max(width, tw + 4)
        height += th + baseline + 4
    return width, height


def draw_text(img, lines, origin=(5, 5), color=(255, 255, 255), background=(0, 0, 0)):
    """Draws lines of text on img, one below the other, starting from origin (top-left corner)."""
    font, scale, thickness = TEXT_FONT, TEXT_SCALE, TEXT_THICKNESS
    x, y = origin
    for line in lines:
        (tw, th), baseline = cv2.getTextSize(line, font, scale, thickness)
        cv2.rectangle(img, (x, y), (x + tw + 4, y + th + baseline + 4), background, -1)
        cv2.putText(img, line, (x + 2, y + th + 2), font, scale, color, thickness, cv2.LINE_AA)
        y += th + baseline + 4


def get(rf, key, default):
    """Value of key in rf, of the type of default, or default if key is missing."""
    if not rf.check(key):
        return default
    value = rf.find(key)
    if isinstance(default, bool):
        # a bare flag (e.g. '--half') has no value: true
        return value.isNull() or value.asBool()
    if isinstance(default, int):
        return value.asInt32()
    if isinstance(default, float):
        return value.asFloat32()
    # e.g. 'device 0' is an int, but is used as a string
    return value.asString() if value.isString() else value.toString()


def load_model(rf):
    """Loads the model file <model>, found by the ResourceFinder in context <model_context>,
    e.g. $YARP_DATA_HOME/contexts/yolo/yolo26l.pt (YARP_DATA_HOME default: ~/.local/share/yarp).

    Returns (model, path), or (None, None) if the file is not found.
    """
    model_name = get(rf, 'model', 'yolo26l.pt')
    model_context = get(rf, 'model_context', 'yolo')
    model_rf = yarp.ResourceFinder()
    model_rf.setDefaultContext(model_context)
    model_rf.configure(['yarpYolo'])
    model_path = model_rf.findFileByName(model_name)
    if not model_path:
        print('Model {:s} not found in context {:s}. Download it with:'.format(model_name, model_context))
        print('  python3 -c "from ultralytics.utils.downloads import attempt_download_asset as d; '
              'd(\'$HOME/.local/share/yarp/contexts/{:s}/{:s}\')"'.format(model_context, model_name))
        return None, None
    print('Loading model {:s}'.format(model_path))
    return YOLO(model_path), model_path


class YarpYoloBase(yarp.RFModule):

    COMMANDS = {
        'help':     ('cmd_help',     'help : get this list'),
        'info':     ('cmd_info',     'info : task, model, device and number of classes'),
        'labels':   ('cmd_labels',   'labels : the class names of the model'),
        'set_conf': ('cmd_set_conf', 'set_conf <x> : set the minimum confidence (0 to 1)'),
        'pause':    ('cmd_pause',    'pause : stop the inference, input images are forwarded unchanged'),
        'resume':   ('cmd_resume',   'resume : restart the inference'),
    }

    def __init__(self, model, model_path):
        yarp.RFModule.__init__(self)
        self.model = model
        self.model_path = model_path
        self._ports = []
        # source of the input images and destination of the output image (see configure)
        self.backend = None
        # stamp of the last input image: the one of its source, or one of the module if the source has none
        self.rgb_stamp = yarp.Stamp()
        self._own_stamp = yarp.Stamp()
        # depth image (yarp.ImageFloat, registered to the RGB one) of the frame in process(), or None
        self.depth_image = None
        # intrinsics of the RGB camera (imageBackend Intrinsics), or None if unknown
        self.intrinsics = None
        # name -> (method name, help line), from the base class to the most derived one
        self._commands = {}
        for klass in reversed(type(self).__mro__):
            self._commands.update(klass.__dict__.get('COMMANDS', {}))

    # ---------------------------------------------------------------- configuration

    def configure(self, rf):
        self.period = get(rf, 'period', 0.035)
        self.min_conf = get(rf, 'min_confidence', 0.95)
        # inference image size; 0: the one stored in the model (or 640)
        self.imgsz = get(rf, 'imgsz', 0)
        # inference device: "cpu", or the CUDA device index (default: first GPU, if any)
        self.device = get(rf, 'device', '0' if torch.cuda.is_available() else 'cpu')
        print('Inference device: {:s}'.format(self.device))
        # half precision (FP16) inference: less GPU memory, faster on recent GPUs; not used on the CPU
        self.half = get(rf, 'half', False)
        if self.half and self.device == 'cpu':
            print('half ignored: inference on the CPU')
            self.half = False
        # prefix of the default port names
        self.name = get(rf, 'name', '/yarpYolo')
        self.paused = False

        # Class names of the model, e.g. COCO for the pretrained detection models
        self.labels = dict(self.model.names or {})                # class index -> name
        self.label_inv = {v: k for k, v in self.labels.items()}   # name -> class index

        # Number of processed frames: lets a command wait for the next result (see wait_next_frame)
        self._frame_count = 0

        # Images: sized on the first frame received from the camera (see resize_buffers)
        self.image_w, self.image_h = 0, 0
        self._in_buf_image = yarp.ImageRgb()
        self._out_buf_image = yarp.ImageRgb()
        self._out_buf_array = None

        self.backend = make_backend(rf, self.name)
        print('Image backend: {:s}'.format(type(self.backend).__name__))
        if not self.backend.initialize_inputs(rf) or not self.backend.initialize_outputs(rf):
            return False
        self.intrinsics = self.backend.get_intrinsics()
        print('Camera intrinsics: {}'.format(self.intrinsics if self.intrinsics is not None else 'unknown'))
        try:
            if not self.open_ports(rf):
                return False
            # last: no command is received before the module is configured
            self.cmd_port = self.open_port(yarp.Port(), rf, 'command_port', '/command/rpc')
        except RuntimeError as e:
            print(e)
            return False
        self.attach(self.cmd_port)
        return True

    def open_port(self, port, rf, key, suffix):
        """Opens port with the name given by key, default <name><suffix>, and closes it on exit."""
        return self.open_named_port(port, get(rf, key, self.name + suffix))

    def open_named_port(self, port, port_name):
        """Opens port with the name port_name, and closes it on exit."""
        if not port.open(port_name):
            raise RuntimeError('Cannot open port {:s}'.format(port_name))
        print('{:s} opened'.format(port_name))
        self._ports.append(port)
        return port

    def open_ports(self, rf):
        """Hook: opens the task-specific ports and reads the task-specific parameters."""
        return True

    def interruptModule(self):
        print('Interrupt function')
        # configure() may have failed before opening all the ports
        for port in self._ports:
            port.close()
        if self.backend is not None:
            self.backend.close()
        return True

    def getPeriod(self):
        return self.period

    # ---------------------------------------------------------------- update loop

    def predict_kwargs(self):
        """Hook: arguments of model.predict()."""
        kwargs = dict(conf=self.min_conf, device=self.device, verbose=False)
        if self.imgsz > 0:
            kwargs['imgsz'] = self.imgsz
        if self.half:
            # 'half' is deprecated since 'quantize' (16: FP16), which older versions do not have
            if 'quantize' in DEFAULT_CFG_DICT:
                kwargs['quantize'] = 16
            else:
                kwargs['half'] = True
        return kwargs

    def process(self, result, frame):
        """Hook: publishes result (an ultralytics Results) and returns the image to stream,
        an RGB numpy array of the size of frame (frame itself can be modified)."""
        raise NotImplementedError

    def resize_buffers(self, width, height):
        """Sizes the output image as the input one: on the first frame, or if the camera changes resolution."""
        if (width, height) == (self.image_w, self.image_h):
            return
        print('Image size: {:d}x{:d}'.format(width, height))
        self.image_w, self.image_h = width, height
        self._out_buf_image.resize(width, height)
        # resize() reallocates the memory: the old view is not valid anymore
        self._out_buf_array = as_numpy(self._out_buf_image)

    def updateModule(self):
        try:
            in_frame = self.backend.get_images()
        except FrameNotAvailableError:
            return True   # no new image yet
        except InputNotInitializedError:
            return False  # input closed (interruptModule)
        self.rgb_stamp = self.frame_stamp(in_frame.stamp)
        # owned by the backend as in_frame.rgb: valid until its next read, i.e. during process()
        self.depth_image = in_frame.depth
        # the backend owns in_frame.rgb until its next read: the inference works on a copy
        self._in_buf_image.copy(in_frame.rgb)
        self.resize_buffers(self._in_buf_image.width(), self._in_buf_image.height())
        frame = as_numpy(self._in_buf_image)
        if self.paused:
            self._out_buf_array[:, :] = frame
        else:
            # numpy images are expected in BGR order by ultralytics, while YARP images are RGB
            img = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
            result = self.model.predict(img, **self.predict_kwargs())[0]
            self._out_buf_array[:, :] = self.process(result, frame)
            self._frame_count += 1
        # the stamp of the input image lets a reader pair the output with other streams (e.g. the depth);
        # the input image (unchanged: process() draws on the copy) and the depth image of the input frame,
        # if any, are forwarded by the backend (passthrough)
        self.backend.send_results(YarpFrame(rgb=self._out_buf_image, stamp=self.rgb_stamp, orig_rgb=in_frame.rgb,
                                            depth=in_frame.depth, depth_stamp=in_frame.depth_stamp))
        return True

    def frame_stamp(self, stamp):
        """Stamp of the outputs of a frame: the one of the input image, or, if its source does not set it,
        a new one of the module, so that the outputs of the same frame can always be paired."""
        if stamp is not None and stamp.isValid():
            return stamp
        self._own_stamp.update()
        return yarp.Stamp(self._own_stamp.getCount(), self._own_stamp.getTime())

    # ---------------------------------------------------------------- RPC

    def wait_next_frame(self, timeout):
        """Waits until a frame received after the call is processed. Returns False on timeout.

        Polling with sleep lets the main thread run: a blocking read here would keep the GIL
        (YARP 4.0 Python bindings) and prevent the main thread from processing the frame.
        """
        frame_count = self._frame_count
        start = time.time()
        while self._frame_count == frame_count and time.time() - start < timeout:
            time.sleep(0.01)
        if self._frame_count == frame_count:
            print('No image processed in {:.1f} s'.format(timeout))
            return False
        return True

    def respond(self, command, reply):
        name = command.get(0).asString()
        if name in self._commands:
            print('Command \'{:s}\' received'.format(name))
            getattr(self, self._commands[name][0])(command, reply)
        else:
            print('Command {:s} not recognized'.format(name) + '. Type \'help\'')
            reply.addString('Command {:s} not recognized'.format(name) + '. Type \'help\'')
        if reply.size() == 0:
            reply.addVocab32('ack')
        return True

    def cmd_help(self, command, reply):
        reply.addVocab32('many')
        for _, help_line in self._commands.values():
            reply.addString(help_line)

    def cmd_info(self, command, reply):
        reply.addString('task: ' + str(self.model.task))
        reply.addString('model: ' + self.model_path)
        reply.addString('device: ' + self.device + (' (half precision)' if self.half else ''))
        reply.addString('classes: ' + str(len(self.labels)))

    def cmd_labels(self, command, reply):
        for i in sorted(self.labels):
            reply.addString(self.labels[i])

    def cmd_set_conf(self, command, reply):
        value = command.get(1)
        if command.size() < 2 or not (value.isFloat64() or value.isInt32()) or not 0 <= value.asFloat64() <= 1:
            reply.addString('usage: set_conf <x>, with 0 <= x <= 1')
            return
        self.min_conf = value.asFloat64()
        reply.addString('min_confidence: ' + str(self.min_conf))

    def cmd_pause(self, command, reply):
        self.paused = True

    def cmd_resume(self, command, reply):
        self.paused = False
