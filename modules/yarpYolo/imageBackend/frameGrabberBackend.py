import yarp

from .rgbStreamBackend import RGBStreamBackend
from .backendUtils import intrinsics_from_rf, query_rgb_intrinsics


class FrameGrabberBackend(RGBStreamBackend):
    """RGB images and camera intrinsics from a FrameGrabber_nws_yarp server, configured in the
    [FRAME_GRABBER_NWC] group with the parameters of a FrameGrabber_nwc_yarp client (remote, local,
    carrier); the processed RGB image to an output port (as RGBStreamBackend).

    TODO: this backend does what FrameGrabber_nwc_yarp does, because the YARP Python bindings cannot
    read images, stamps or intrinsics from that device. Once the bindings have them, open the device
    instead: see FRAME_GRABBER_BINDINGS.md.

    As FrameGrabber_nwc_yarp, it opens the image port <local>, connected from the stream port of the
    server <remote> with <carrier>, and asks the intrinsics (getRgbIntrinsicParamRPC, the command of
    the server protocol) to <remote>/rpc from the port <local>/rpc_client. The images are read from
    the port as in RGBStreamBackend, with the stamp of the server as envelope. An [RGB_INTRINSICS]
    group in the configuration sets the intrinsics, and the server is not asked.
    """

    GROUP = 'FRAME_GRABBER_NWC'

    def initialize_inputs(self, rf) -> bool:
        if not rf.check(self.GROUP):
            print(f"Missing the [{self.GROUP}] group with the parameters of the frame grabber client")
            return False
        prop = yarp.Property(rf.findGroup(self.GROUP).tail().toString())
        if not prop.check('remote') or not prop.check('local'):
            print(f"[{self.GROUP}] needs remote (the name of the FrameGrabber_nws_yarp server) and local")
            return False
        remote = prop.find('remote').asString()
        local = prop.find('local').asString()
        carrier = prop.check('carrier', yarp.Value('fast_tcp')).asString()

        self._input_image_port = yarp.BufferedPortImageRgb()
        if not self._input_image_port.open(local):
            print(f"Failed to open input image port {local}")
            self._input_image_port = None
            return False
        if not yarp.Network.connect(remote, local, carrier):
            print(f"Cannot connect the frame grabber {remote} to {local} with {carrier}")
            self.close()
            return False

        self._intrinsics = intrinsics_from_rf(rf)
        if self._intrinsics is None:
            self._intrinsics = query_rgb_intrinsics(remote + '/rpc', local + '/rpc_client')
        print(f"Input images from the frame grabber {remote}")
        return True
