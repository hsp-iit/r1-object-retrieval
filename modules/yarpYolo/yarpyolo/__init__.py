"""yarpYolo: Ultralytics YOLO models on YARP image streams, one module class per task."""

from .base import YarpYoloBase, load_model
from .detect import YarpYoloDetect
from .segment import YarpYoloSegment
from .segment_positions import YarpYoloSegmentPositions
from .pose import YarpYoloPose
from .obb import YarpYoloObb
from .classify import YarpYoloClassify
from .semantic import YarpYoloSemantic
from .depth import YarpYoloDepth
from .depth_nws import YarpYoloDepthNws

# model.task -> module class
MODULES = {
    'detect': YarpYoloDetect,
    'segment': YarpYoloSegment,
    'pose': YarpYoloPose,
    'obb': YarpYoloObb,
    'classify': YarpYoloClassify,
    'semantic': YarpYoloSemantic,
    'depth': YarpYoloDepth,
}

# model.task -> module class with the positions of the objects (parameter 'positions')
POSITION_MODULES = {
    'segment': YarpYoloSegmentPositions,
}

# model.task -> module class that also serves the result as an RGB-ED sensor, RGBEDSensorRPC ([RGBED_SENSOR] group)
RGBED_SENSOR_MODULES = {
    'depth': YarpYoloDepthNws,
}
