"""yarpYolo: Ultralytics YOLO models on YARP image streams, one module class per task."""

from .base import YarpYoloBase, load_model
from .detect import YarpYoloDetect

# model.task -> module class
MODULES = {
    'detect': YarpYoloDetect,
}
