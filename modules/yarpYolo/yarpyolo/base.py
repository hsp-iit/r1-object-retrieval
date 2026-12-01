"""Common part of the yarpYolo modules: model loading, image ports, update loop and RPC commands.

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


def draw_text(img, lines, origin=(5, 5), color=(255, 255, 255), background=(0, 0, 0)):
    """Draws lines of text on img, one below the other, starting from origin (top-left corner)."""
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1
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
        # RGBD sensor client (see open_input)
        self.rgbd = None
        self._rgbd_driver = None
        # set by a task (in open_ports) that uses the depth images of the RGBD sensor client:
        # then each frame is read with its depth image, in rgbd_depth (see read_input)
        self.need_depth = False
        # stamp of the last input image (invalid if its source does not set it)
        self.rgb_stamp = yarp.Stamp()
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

        try:
            if not self.open_input(rf):
                return False
            self._output_image_port = self.open_port(yarp.Port(), rf, 'output_image_port', '/image:o')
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
        port_name = get(rf, key, self.name + suffix)
        if not port.open(port_name):
            raise RuntimeError('Cannot open port {:s}'.format(port_name))
        print('{:s} opened'.format(port_name))
        self._ports.append(port)
        return port

    def open_input(self, rf):
        """Opens the source of the input images: the RGBDSensor_nwc_yarp client configured in the
        [RGBD_SENSOR_NWC] group if there is one (self.rgbd is its IRGBDSensor), otherwise the
        input image port (self.rgbd is None)."""
        if not rf.check('RGBD_SENSOR_NWC'):
            self._input_image_port = self.open_port(yarp.BufferedPortImageRgb(), rf, 'input_image_port', '/image:i')
            return True
        # the parameters of RGBDSensor_nwc_yarp: localImagePort, remoteImagePort, ImageCarrier, ...
        prop = yarp.Property(rf.findGroup('RGBD_SENSOR_NWC').tail().toString())
        if not prop.check('device'):
            prop.put('device', 'RGBDSensor_nwc_yarp')
        self._rgbd_driver = yarp.PolyDriver()
        if not self._rgbd_driver.open(prop):
            print('Cannot open the RGBD sensor client: check the [RGBD_SENSOR_NWC] group')
            return False
        self.rgbd = self._rgbd_driver.viewIRGBDSensor()
        if self.rgbd is None:
            print('The device of [RGBD_SENSOR_NWC] has no IRGBDSensor interface')
            return False
        self._rgbd_frame = yarp.FlexImage()
        self.rgbd_depth = yarp.ImageFloat()
        self.rgbd_depth_stamp = yarp.Stamp()
        # (count, time) of the stamp of the last processed RGB frame: the client returns the last
        # frame received, so the same frame can be read more than once
        self._last_rgbd_stamp = None
        print('Input images from the RGBD sensor client {:s}'.format(prop.find('remoteImagePort').toString()))
        return True

    def open_ports(self, rf):
        """Hook: opens the task-specific ports and reads the task-specific parameters."""
        return True

    def interruptModule(self):
        print('Interrupt function')
        # configure() may have failed before opening all the ports
        for port in self._ports:
            port.close()
        if self._rgbd_driver is not None and self._rgbd_driver.isValid():
            self._rgbd_driver.close()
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
            kwargs['half'] = True
        return kwargs

    def process(self, result, frame):
        """Hook: publishes result (an ultralytics Results) and returns the image to stream,
        an RGB numpy array of the size of frame (frame itself can be modified)."""
        raise NotImplementedError

    def __additional_read__(self):
        """Hook: performs additional reading operations before the main update loop."""
        return None

    def __additional_write__(self, additional):
        """Hook: performs additional writing operations after the main update loop."""
        return True

    def read_input(self):
        """Copies the next input image in self._in_buf_image, and its stamp in self.rgb_stamp.
        With the RGBD sensor client and need_depth, reads also the depth image, in self.rgbd_depth
        (stamp in self.rgbd_depth_stamp): getImages() gives the last image received on each stream,
        so the two can be from different frames (see YarpYoloDetect.depth_in_sync).
        Returns False if the input port is closed, None if no new image is available (RGBD sensor
        client), True otherwise."""
        if self.rgbd is None:
            received_image = self._input_image_port.read()
            if received_image is None:  # port closed
                return False
            self._input_image_port.getEnvelope(self.rgb_stamp)
            self._in_buf_image.copy(received_image)
            return True
        if self.need_depth:
            ok = self.rgbd.getImages(self._rgbd_frame, self.rgbd_depth, self.rgb_stamp, self.rgbd_depth_stamp)
        else:
            ok = self.rgbd.getRgbImage(self._rgbd_frame, self.rgb_stamp)
        if not ok:
            return None  # no image received yet (with need_depth: on one of the two streams)
        stamp = (self.rgb_stamp.getCount(), self.rgb_stamp.getTime())
        if self.rgb_stamp.isValid() and stamp == self._last_rgbd_stamp:
            return None  # already processed
        self._last_rgbd_stamp = stamp
        self._in_buf_image.copy(self._rgbd_frame)
        return True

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
        ok = self.read_input()
        if ok is False:
            return False
        if ok is None:
            return True
        additional = self.__additional_read__()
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
        # the stamp of the input image: lets a reader pair the output with other streams (e.g. the depth)
        if self.rgb_stamp.isValid():
            self._output_image_port.setEnvelope(self.rgb_stamp)
        self._output_image_port.write(self._out_buf_image)
        if not self.__additional_write__(additional):
            return False
        return True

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
