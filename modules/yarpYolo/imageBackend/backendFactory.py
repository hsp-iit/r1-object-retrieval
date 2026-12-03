from .abstractBackend import AbstractBackend
from .rgbStreamBackend import RGBStreamBackend
from .rgbdStreamBackend import RGBDStreamBackend
from .rgbdClientBackend import RGBDClientBackend
from .frameGrabberBackend import FrameGrabberBackend


def make_backend(rf, ownerName: str) -> AbstractBackend:
    """The image backend selected by the configuration:
    - [RGBD_SENSOR_NWC] group: RGBDSensor_nwc_yarp client, with depth passthrough if output_depth_port is set;
    - [FRAME_GRABBER_NWC] group: images and intrinsics from a FrameGrabber_nws_yarp server;
    - input_depth_port: RGB and depth input ports, with depth passthrough;
    - otherwise: RGB input port only.
    """
    if rf.check('RGBD_SENSOR_NWC'):
        return RGBDClientBackend(ownerName, with_depth=rf.check('output_depth_port'))
    if rf.check(FrameGrabberBackend.GROUP):
        return FrameGrabberBackend(ownerName)
    if rf.check('input_depth_port'):
        return RGBDStreamBackend(ownerName)
    return RGBStreamBackend(ownerName)
