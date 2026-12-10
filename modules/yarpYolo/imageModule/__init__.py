"""Base of the modules that run a model on a YARP image stream (yarpYolo, yarpSamurai).

It does not depend on the model library: see base.py.
"""

from .base import ImageModuleBase, as_numpy, draw_text, text_size, get, find_file
