"""yarpSamurai: tracking of one object on a YARP image stream with SAMURAI (SAM 2 with motion-aware memory)."""

from .tracker import StreamingSamurai, model_config
from .module import YarpSamurai
from .positions import YarpSamuraiPositions
