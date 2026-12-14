"""An RGB-ED source for the tests of rgbedSensorDevice (run_e2e.sh): it serves RGBEDSensorRPC on <prefix> and goes
through four phases of <phase> seconds each: streaming, paused, stalled (no frames, not paused), streaming. Its depth
images are half the size of the RGB ones, so the server resizes them.

Usage: python scripted_source.py <path of modules/yarpYolo> [<prefix> [<phase>]]
"""

import sys
import time

import numpy as np
import yarp

sys.path.insert(0, sys.argv[1])
from imageModule.rgbed_server import RGBEDIntrinsics, RGBEDSensorServer  # noqa: E402

prefix = sys.argv[2] if len(sys.argv) > 2 else '/rgbedScripted'
phase = float(sys.argv[3]) if len(sys.argv) > 3 else 4.0

yarp.Network.init()
server = RGBEDSensorServer(prefix, 'scripted_source', RGBEDIntrinsics(300.0, 300.0, 160.0, 120.0))
server.open()
rgb = np.zeros((240, 320, 3), np.uint8)
depth = np.ones((120, 160), np.float32)
stamp = yarp.Stamp()
start = time.time()
last_name = None
while time.time() - start < 4 * phase:
    name = ('streaming', 'paused', 'stalled', 'streaming')[int((time.time() - start) // phase)]
    if name != last_name:
        print('scripted_source: {:s}'.format(name), flush=True)
        last_name = name
    server.set_paused(name == 'paused')
    if name == 'streaming':
        stamp.update()
        server.publish(rgb, depth, stamp)
    time.sleep(0.033)
server.close()
