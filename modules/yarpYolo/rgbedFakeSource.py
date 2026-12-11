"""A fake RGB-ED sensor: serves the RGBEDSensorRPC interface (interfaces/RGBEDSensorRPC) with synthetic frames,
without a camera or a model. For the tests of the clients (rgbedSensorDevice), and as the smallest example of an
estimator that uses imageModule/rgbed_server.py.

Every frame: an RGB image with a moving pattern, and the depth of a plane tilted around the vertical axis: from
<near> m at the left edge to <far> m at the right one (constant along the columns). The top-left 10x10 pixels are
invalid (0), to check that the clients keep them. The frames can be told apart: the red channel of the RGB image is
(column + 4 * count) % 256, and the top-right depth pixel is near + (count % 100) / 100 * (far - near), with count the
one of the stamp, to check that a client pairs each depth image with its RGB image.

Usage: python rgbedFakeSource.py [--name /rgbedFake] [--width 640] [--height 480] [--period 0.033]
                                 [--near 0.5] [--far 3.0] [--fx 554] [--fy 554] [--cx w/2] [--cy h/2]
"""

import sys

import numpy as np
import yarp

from imageModule.base import get
from imageModule.rgbed_server import RGBEDIntrinsics, RGBEDSensorServer


class RGBEDFakeSource(yarp.RFModule):

    def configure(self, rf):
        self.period = get(rf, 'period', 0.033)
        w, h = get(rf, 'width', 640), get(rf, 'height', 480)
        near, far = get(rf, 'near', 0.5), get(rf, 'far', 3.0)
        intrinsics = RGBEDIntrinsics(get(rf, 'fx', 554.0), get(rf, 'fy', 554.0),
                                     get(rf, 'cx', w / 2.0), get(rf, 'cy', h / 2.0))
        self.server = RGBEDSensorServer(get(rf, 'name', '/rgbedFake'), 'rgbedFakeSource: tilted plane',
                                        intrinsics, depth_range=(near, far))
        try:
            self.server.open()
        except RuntimeError as e:
            print(e)
            return False
        self.depth = np.tile(np.linspace(near, far, w, dtype=np.float32), (h, 1))
        self.depth[:10, :10] = 0
        self.near, self.far = near, far
        self.columns = np.arange(w, dtype=np.int32)
        self.rgb = np.zeros((h, w, 3), np.uint8)
        self.stamp = yarp.Stamp()
        print('{:s}: {:d}x{:d}, {}'.format(self.server.prefix, w, h, intrinsics))
        return True

    def getPeriod(self):
        return self.period

    def updateModule(self):
        self.stamp.update()
        shift = self.stamp.getCount() * 4
        self.rgb[:, :, 0] = ((self.columns + shift) % 256).astype(np.uint8)
        self.rgb[:, :, 1] = 128
        self.rgb[:, :, 2] = 255 - self.rgb[:, :, 0]
        # the frame in the depth image too
        self.depth[0, -1] = self.near + (self.stamp.getCount() % 100) / 100.0 * (self.far - self.near)
        self.server.publish(self.rgb, self.depth, self.stamp)
        return True

    def interruptModule(self):
        self.server.interrupt()
        return True

    def close(self):
        self.server.close()
        return True


if __name__ == '__main__':
    yarp.Network.init()
    if not yarp.Network.checkNetwork():
        print('No YARP server')
        sys.exit(1)
    rf = yarp.ResourceFinder()
    rf.configure(sys.argv)
    module = RGBEDFakeSource()
    sys.exit(0 if module.runModule(rf) == 0 else 1)
