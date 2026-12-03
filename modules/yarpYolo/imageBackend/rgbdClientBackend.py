import yarp

from .abstractBackend import Frame
from .rgbStreamBackend import RGBStreamBackend
from .rgbdStreamBackend import send_depth
from .typedFrames import YarpFrame
from .backendUtils import open_port, DepthSync, intrinsics_from_rf, query_rgb_intrinsics
from .imgBackendExceptions import FrameNotAvailableError, InputNotInitializedError, OutputNotInitializedError


class RGBDClientBackend(RGBStreamBackend):
    """Input images from an RGBDSensor_nwc_yarp client, configured in the [RGBD_SENSOR_NWC] group
    (localImagePort, remoteImagePort, ImageCarrier, ...); the processed RGB image to an output port
    (as RGBStreamBackend).

    With with_depth, each RGB image is read together with the depth image (getImages()), and the depth
    image is forwarded to the output depth port. getImages() returns the last image received on each
    stream, so the depth image is put in the frame only if it was not forwarded yet and its stamp is
    close enough to the one of the RGB image (see DepthSync); otherwise the frame has depth None.

    The client returns the last frame received, so the same frame can be read more than once: a frame
    with the stamp of the previous one is not returned (FrameNotAvailableError).
    """

    def __init__(self, ownerName: str, with_depth: bool = False):
        super().__init__(ownerName)
        self._with_depth = with_depth
        self._driver = None
        self._rgbd = None
        self._output_depth_port = None
        self._sync = None
        # buffers filled by the client, and copied to the frame
        self._flex = yarp.FlexImage()
        self._rgb = yarp.ImageRgb()
        self._depth = yarp.ImageFloat()
        # (count, time) of the last returned RGB frame, and of the last forwarded depth image
        self._last_rgb_key = None
        self._last_depth_key = None

    def initialize_inputs(self, rf) -> bool:
        if not rf.check('RGBD_SENSOR_NWC'):
            print("Missing the [RGBD_SENSOR_NWC] group with the parameters of the RGBD sensor client")
            return False
        prop = yarp.Property(rf.findGroup('RGBD_SENSOR_NWC').tail().toString())
        if not prop.check('device'):
            prop.put('device', 'RGBDSensor_nwc_yarp')
        self._driver = yarp.PolyDriver()
        if not self._driver.open(prop):
            print("Cannot open the RGBD sensor client: check the [RGBD_SENSOR_NWC] group")
            self._driver = None
            return False
        self._rgbd = self._driver.viewIRGBDSensor()
        if self._rgbd is None:
            print("The device of [RGBD_SENSOR_NWC] has no IRGBDSensor interface")
            self.close()
            return False
        if self._with_depth:
            self._sync = DepthSync.from_rf(rf)
        # [RGB_INTRINSICS] of the configuration, if any, otherwise the ones of the camera
        self._intrinsics = intrinsics_from_rf(rf)
        if self._intrinsics is None and prop.check('remoteRpcPort'):
            self._intrinsics = query_rgb_intrinsics(prop.find('remoteRpcPort').asString(),
                                                    self._ownerName + '/intrinsics/rpc')
        print(f"Input images from the RGBD sensor client {prop.find('remoteImagePort').toString()}")
        return True

    def initialize_outputs(self, rf) -> bool:
        if not super().initialize_outputs(rf):
            return False
        if self._with_depth:
            self._output_depth_port = open_port(yarp.Port(), rf, 'output_depth_port',
                                                self._ownerName + '/orig_depth:o')
            return self._output_depth_port is not None
        return True

    def get_images(self) -> Frame:
        if self._rgbd is None:
            raise InputNotInitializedError("RGBD sensor client is not initialized")
        rgb_stamp = yarp.Stamp()
        if self._with_depth:
            depth_stamp = yarp.Stamp()
            ok = self._rgbd.getImages(self._flex, self._depth, rgb_stamp, depth_stamp)
        else:
            ok = self._rgbd.getRgbImage(self._flex, rgb_stamp)
        if not ok:
            raise FrameNotAvailableError("No image received yet from the RGBD sensor client")
        key = (rgb_stamp.getCount(), rgb_stamp.getTime())
        if rgb_stamp.isValid() and key == self._last_rgb_key:
            raise FrameNotAvailableError("No new frame is available")
        self._last_rgb_key = key
        # FlexImage -> ImageRgb (converts the pixel format if needed)
        self._rgb.copy(self._flex)
        frame = YarpFrame(rgb=self._rgb, stamp=rgb_stamp)
        if self._with_depth:
            depth_key = (depth_stamp.getCount(), depth_stamp.getTime())
            already_sent = depth_stamp.isValid() and depth_key == self._last_depth_key
            # not marked as forwarded if not in sync: it can be in sync with the next RGB image
            if not already_sent and self._sync.in_sync(rgb_stamp, depth_stamp):
                self._last_depth_key = depth_key
                frame.depth, frame.depth_stamp = self._depth, depth_stamp
        return frame

    def send_results(self, results: Frame) -> bool:
        super().send_results(results)
        if self._with_depth:
            if self._output_depth_port is None:
                raise OutputNotInitializedError("Output depth port is not initialized")
            send_depth(self._output_depth_port, results)
        return True

    def close(self) -> bool:
        if self._output_depth_port is not None:
            self._output_depth_port.close()
            self._output_depth_port = None
        if self._driver is not None:
            if self._driver.isValid():
                self._driver.close()
            self._driver = None
            self._rgbd = None
        return super().close()
