"""yarpYolo: Ultralytics YOLO models on YARP image streams, one module class per task."""

from .base import YarpYoloBase, load_model
from .detect import YarpYoloDetect
from .segment import YarpYoloSegment
from .pose import YarpYoloPose
from .obb import YarpYoloObb
from .classify import YarpYoloClassify

# model.task -> module class
MODULES = {
    'detect': YarpYoloDetect,
    'segment': YarpYoloSegment,
    'pose': YarpYoloPose,
    'obb': YarpYoloObb,
    'classify': YarpYoloClassify,
}
