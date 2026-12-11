"""Common part of the yarpYolo modules: the Ultralytics model on the update loop of imageModule.

The update loop, the image backends, the ports and the generic RPC commands (help, pause, resume) are in
ImageModuleBase (imageModule/base.py), which does not depend on ultralytics. YarpYoloBase adds the model:
loading, inference parameters, class names and the commands about them.

A task-specific module derives from YarpYoloBase and:
- opens its extra ports in open_ports(), with open_port() so that they are closed on exit;
- publishes the inference result and draws it on the image in process();
- adds its RPC commands to COMMANDS: {name: (method name, help line)}. The commands of every class
  in the hierarchy are merged, base class first, and a subclass can redefine a command of its base.
"""

import cv2
import torch
from ultralytics import YOLO
from ultralytics.cfg import DEFAULT_CFG_DICT

# re-exported: the task modules import them from here
from imageModule.base import ImageModuleBase, as_numpy, draw_text, text_size, get, find_file  # noqa: F401


def load_model(rf):
    """Loads the model file <model>, found by the ResourceFinder in context <model_context>,
    e.g. $YARP_DATA_HOME/contexts/yolo/yolo26l.pt (YARP_DATA_HOME default: ~/.local/share/yarp).

    Returns (model, path), or (None, None) if the file is not found.
    """
    model_path, model_name, model_context = find_file(rf, 'model', 'yolo26l.pt', 'model_context', 'yolo', 'yarpYolo')
    if not model_path:
        print('Model {:s} not found in context {:s}. Download it with:'.format(model_name, model_context))
        print('  python3 -c "from ultralytics.utils.downloads import attempt_download_asset as d; '
              'd(\'$HOME/.local/share/yarp/contexts/{:s}/{:s}\')"'.format(model_context, model_name))
        return None, None
    print('Loading model {:s}'.format(model_path))
    return YOLO(model_path), model_path


class YarpYoloBase(ImageModuleBase):

    COMMANDS = {
        'info':     ('cmd_info',     'info : task, model, device and number of classes'),
        'labels':   ('cmd_labels',   'labels : the class names of the model'),
        'set_conf': ('cmd_set_conf', 'set_conf <x> : set the minimum confidence (0 to 1)'),
    }

    DEFAULT_NAME = '/yarpYolo'

    def __init__(self, model, model_path):
        ImageModuleBase.__init__(self)
        self.model = model
        self.model_path = model_path

    # ---------------------------------------------------------------- configuration

    def configure(self, rf):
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

        # Class names of the model, e.g. COCO for the pretrained detection models
        self.labels = dict(self.model.names or {})                # class index -> name
        self.label_inv = {v: k for k, v in self.labels.items()}   # name -> class index

        # images, backend, ports (open_ports() of the task) and command port
        return super().configure(rf)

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

    def infer(self, frame):
        # numpy images are expected in BGR order by ultralytics, while YARP images are RGB
        img = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        result = self.model.predict(img, **self.predict_kwargs())[0]
        return self.process(result, frame)

    def process(self, result, frame):
        """Hook: publishes result (an ultralytics Results) and returns the image to stream,
        an RGB numpy array of the size of frame (frame itself can be modified)."""
        raise NotImplementedError

    # ---------------------------------------------------------------- RPC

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
