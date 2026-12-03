import yarp

from .abstractBackend import Frame
from .rgbStreamBackend import RGBStreamBackend
from .backendUtils import open_port, DepthSync
from .imgBackendExceptions import WrongFrameTypeError, InputNotInitializedError, OutputNotInitializedError


class RGBDStreamBackend(RGBStreamBackend):
    """RGB and depth images from two input ports; the processed RGB image and the depth image
    (passthrough) to two output ports.

    The depth image is read when an RGB image arrives (the last one received, if any), and is put in the
    frame only if its stamp is close enough to the one of the RGB image (see DepthSync): a depth image
    is forwarded at most once, and frames without a new, synchronized depth image have depth None.
    """

    def __init__(self, ownerName: str):
        super().__init__(ownerName)
        self._input_depth_port = None
        self._output_depth_port = None
        self._sync = None

    def initialize_inputs(self, rf) -> bool:
        if not super().initialize_inputs(rf):
            return False
        self._sync = DepthSync.from_rf(rf)
        self._input_depth_port = open_port(yarp.BufferedPortImageFloat(), rf, 'input_depth_port',
                                           self._ownerName + '/orig_depth:i')
        return self._input_depth_port is not None

    def initialize_outputs(self, rf) -> bool:
        if not super().initialize_outputs(rf):
            return False
        self._output_depth_port = open_port(yarp.Port(), rf, 'output_depth_port',
                                            self._ownerName + '/orig_depth:o')
        return self._output_depth_port is not None

    def get_images(self) -> Frame:
        if self._input_depth_port is None:
            raise InputNotInitializedError("Input depth port is not initialized")
        frame = super().get_images()  # raises FrameNotAvailableError if no new RGB image
        # the depth image is the port buffer, as the RGB one: valid until the next read
        depth = self._input_depth_port.read(False)
        if depth is not None:
            depth_stamp = yarp.Stamp()
            self._input_depth_port.getEnvelope(depth_stamp)
            if self._sync.in_sync(frame.stamp, depth_stamp):
                frame.depth, frame.depth_stamp = depth, depth_stamp
        return frame

    def send_results(self, results: Frame) -> bool:
        if self._output_depth_port is None:
            raise OutputNotInitializedError("Output depth port is not initialized")
        super().send_results(results)
        send_depth(self._output_depth_port, results)
        return True

    def close(self) -> bool:
        for attr in ('_input_depth_port', '_output_depth_port'):
            port = getattr(self, attr)
            if port is not None:
                port.close()
                setattr(self, attr, None)
        return super().close()


def send_depth(port, results: Frame):
    """Writes results.depth (if any) on port, with the stamp results.depth_stamp."""
    if results.depth is None:
        return
    if not isinstance(results.depth, yarp.ImageFloat):
        raise WrongFrameTypeError("Expected a yarp.ImageFloat as depth image")
    # always set: a Port keeps the last envelope, an invalid stamp must not reuse an old one
    port.setEnvelope(results.depth_stamp if results.depth_stamp is not None else yarp.Stamp())
    port.write(results.depth)
