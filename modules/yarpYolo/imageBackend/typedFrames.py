from dataclasses import dataclass

from .abstractBackend import Frame

import yarp

@dataclass
class YarpFrame(Frame):
    rgb: yarp.ImageRgb             # owned by the backend: valid until the next read()
    stamp: yarp.Stamp
    depth: yarp.ImageFloat | None = None
    depth_stamp: yarp.Stamp | None = None
    orig_rgb: yarp.ImageRgb | None = None
