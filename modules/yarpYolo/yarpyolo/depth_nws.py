"""Monocular depth estimation served as an RGB-ED sensor (RGB + Estimated Depth): the module serves the
RGBEDSensorRPC interface (interfaces/RGBEDSensorRPC), so that an rgbedSensorDevice, attached to an
RGBDSensor_nws_yarp, presents the RGB images of an RGB camera with the depth estimated from them as an RGBD camera.
"""

import yarp

from imageBackend.backendUtils import intrinsics_from_rf
from imageModule.rgbed_server import RGBEDIntrinsics, RGBEDSensorServer
from .depth import YarpYoloDepth


class YarpYoloDepthNws(YarpYoloDepth):
    """YarpYoloDepth that also serves its input images and the estimated depth as an RGB-ED sensor with the ports
    prefix <name> ([RGBED_SENSOR] group): <name>/rgbImage:o, <name>/depthImage:o and <name>/rpc:i.

    The depth image is registered to the RGB one by construction (it is estimated from it, at its size), so the
    depth intrinsics are the RGB ones, and the extrinsics the identity. The intrinsics are the ones of the image
    backend (the camera, or [RGB_INTRINSICS]), or, if it has none, the defaults of [DEFAULT_RGB_INTRINSICS].
    """

    GROUP = 'RGBED_SENSOR'
    DEFAULT_INTRINSICS_GROUP = 'DEFAULT_RGB_INTRINSICS'

    def open_ports(self, rf):
        if not super().open_ports(rf):
            return False
        if not self.select_intrinsics(rf):
            return False
        group = yarp.Property(rf.findGroup(self.GROUP).tail().toString())
        prefix = group.check('name', yarp.Value(self.name + '/RGBED')).asString()
        self.rgbed_server = RGBEDSensorServer(prefix, 'yarpYolo depth estimation, model ' + self.model_path,
                                              RGBEDIntrinsics.pinhole(self.intrinsics))
        # the ports are closed by the module on exit
        self.rgbed_server.open(self.open_named_port)
        return True

    def select_intrinsics(self, rf):
        """The intrinsics of the image backend if it has valid ones, else the defaults of the configuration."""
        source = 'image source'
        if self.intrinsics is not None and (self.intrinsics.fx <= 0 or self.intrinsics.fy <= 0):
            print('The image source gives invalid intrinsics: {}'.format(self.intrinsics))
            self.intrinsics = None
        if self.intrinsics is None:
            self.intrinsics = intrinsics_from_rf(rf, self.DEFAULT_INTRINSICS_GROUP)
            source = '[{:s}]'.format(self.DEFAULT_INTRINSICS_GROUP)
        if self.intrinsics is None:
            print('The RGB-ED sensor needs the camera intrinsics: the image source has none, '
                  'set them in [{:s}] (see the README)'.format(self.DEFAULT_INTRINSICS_GROUP))
            return False
        print('RGB-ED sensor intrinsics, from the {:s}: {}'.format(source, self.intrinsics))
        return True

    def process(self, result, frame):
        # the input image: super().process() draws the colored depth on frame
        rgb = frame.copy()
        image = super().process(result, frame)
        # the depth of this RGB image, with its stamp (resized to its size by the server)
        self.rgbed_server.publish(rgb, self._depth, self.rgb_stamp)
        return image

    def cmd_pause(self, command, reply):
        super().cmd_pause(command, reply)
        self.rgbed_server.set_paused(True)

    def cmd_resume(self, command, reply):
        super().cmd_resume(command, reply)
        self.rgbed_server.set_paused(False)
