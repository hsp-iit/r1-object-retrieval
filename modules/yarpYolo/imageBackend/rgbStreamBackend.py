import yarp

from .abstractBackend import AbstractBackend, Frame, Intrinsics
from .backendUtils import intrinsics_from_rf, open_port
from .typedFrames import YarpFrame
from .imgBackendExceptions import WrongFrameTypeError, FrameNotAvailableError, InputNotInitializedError, OutputNotInitializedError

class RGBStreamBackend(AbstractBackend):

    def __init__(self, ownerName: str):
        self._input_image_port = None
        self._output_image_port = None
        # passthrough of the input image, if output_orig_image_port is set
        self._output_orig_port = None
        self._ownerName = ownerName
        self._intrinsics = None

    def initialize_inputs(self, rf) -> bool:
        port_name = rf.check('input_image_port', yarp.Value(self._ownerName + '/image:i')).asString()
        self._input_image_port = yarp.BufferedPortImageRgb()
        if not self._input_image_port.open(port_name):
            print(f"Failed to open input image port {port_name}")
            self._input_image_port = None
        # the input ports do not carry the intrinsics: from the configuration, if any
        self._intrinsics = intrinsics_from_rf(rf)
        return self._input_image_port is not None

    def get_intrinsics(self) -> Intrinsics | None:
        return self._intrinsics

    def initialize_outputs(self, rf) -> bool:
        port_name = rf.check('output_image_port', yarp.Value(self._ownerName + '/image:o')).asString()
        self._output_image_port = yarp.Port()
        if not self._output_image_port.open(port_name):
            print(f"Failed to open output image port {port_name}")
            self._output_image_port = None
            return False
        if rf.check('output_orig_image_port'):
            self._output_orig_port = open_port(yarp.Port(), rf, 'output_orig_image_port',
                                               self._ownerName + '/orig_image:o')
            return self._output_orig_port is not None
        return True

    def get_images(self) -> Frame | None:
        if self._input_image_port is None:
            raise InputNotInitializedError("Input image port is not initialized")
        img = self._input_image_port.read(False)
        if img is None:
            raise FrameNotAvailableError("No new frame is available")
        stamp = yarp.Stamp()
        self._input_image_port.getEnvelope(stamp)
        return YarpFrame(rgb=img, stamp=stamp)


    def send_results(self, results: Frame) -> bool:
        if self._output_image_port is None:
            raise OutputNotInitializedError("Output image port is not initialized")
        img = results.rgb
        if img is None:
            raise FrameNotAvailableError("No image to send")
        if not isinstance(img, yarp.ImageRgb):
            raise WrongFrameTypeError("Expected a yarp.ImageRgb for sending results")
        stamp = results.stamp
        # the input image first: a reader of image:o finds the one with its stamp already sent
        if self._output_orig_port is not None and results.orig_rgb is not None:
            if not isinstance(results.orig_rgb, yarp.ImageRgb):
                raise WrongFrameTypeError("Expected a yarp.ImageRgb as input image")
            # always set: a Port keeps the last envelope, an invalid stamp must not reuse an old one
            self._output_orig_port.setEnvelope(stamp if stamp is not None else yarp.Stamp())
            self._output_orig_port.write(results.orig_rgb)
        if stamp is not None and stamp.isValid():
            self._output_image_port.setEnvelope(stamp)
        self._output_image_port.write(img)
        return True

    def close(self) -> bool:
        if self._input_image_port is not None:
            self._input_image_port.close()
            self._input_image_port = None
        if self._output_image_port is not None:
            self._output_image_port.close()
            self._output_image_port = None
        if self._output_orig_port is not None:
            self._output_orig_port.close()
            self._output_orig_port = None
        return True
