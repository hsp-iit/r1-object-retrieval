"""Server of the RGBEDSensorRPC interface (RGB + Estimated Depth), for any Python depth estimator.

The interface is defined in interfaces/RGBEDSensorRPC: RGBEDSensorRPC.thrift and README.md, with the rules of the
streams and the wire format of the replies. An estimator creates an RGBEDSensorServer, opens it, and calls publish()
with the RGB image and the depth estimated from it, for each frame: the server streams them on
<prefix>/rgbImage:o and <prefix>/depthImage:o, and answers the RPC commands on <prefix>/rpc:i. The client is the
rgbedSensorDevice, which presents the estimator as a yarp::dev::IRGBDSensor.

yarpidl_thrift generates C++ only, so the replies are written here with the same bytes as the generated code:
whenever RGBEDSensorRPC.thrift changes, this file must change too, PROTOCOL_VERSION included.
"""

import threading
from dataclasses import dataclass

import cv2
import numpy as np
import yarp

from .base import as_numpy

# protocol_version of RGBEDSensorRPC.thrift: the client refuses a server with another one
PROTOCOL_VERSION = 1

# RGBEDSensorStatus
STATUS_NOT_READY, STATUS_STREAMING, STATUS_PAUSED = 0, 1, 2
# RGBEDDistortionModel
DISTORTION_NONE, DISTORTION_PLUMB_BOB = 0, 1

IDENTITY = (1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0)


@dataclass(frozen=True)
class RGBEDIntrinsics:
    """RGBEDIntrinsics of the thrift file: pinhole intrinsics in pixels, for the size of the streamed images."""
    fx: float
    fy: float
    cx: float
    cy: float
    phys_focal_length: float = 0.0
    distortion_model: int = DISTORTION_NONE
    k1: float = 0.0
    k2: float = 0.0
    t1: float = 0.0
    t2: float = 0.0
    k3: float = 0.0

    @classmethod
    def pinhole(cls, intrinsics):
        """From an imageBackend Intrinsics (fx, fy, cx, cy), without distortion."""
        return cls(intrinsics.fx, intrinsics.fy, intrinsics.cx, intrinsics.cy)


# ---------------------------------------------------------------- serialization, as yarp::os::idl::WireWriter

def vocab32(s):
    """The vocab of s (at most 4 characters), as yarp::os::createVocab32()."""
    return int.from_bytes(s.encode().ljust(4, b'\0'), 'little')


# yarp::dev::ReturnValue codes
RET_OK = vocab32('ok')
RET_NOT_READY = vocab32('err6')


class Reply:
    """The reply of a command: the fields of the returned struct, flat, after a list header with their number.
    The first field is always the yarp::dev::ReturnValue of the command (code)."""

    def __init__(self, code=RET_OK):
        self._items = []   # (number of fields, function that writes them on a ConnectionWriter)
        # a ReturnValue writes itself as a list with one vocab
        self._add(1, lambda w: [w.appendInt32(x) for x in (yarp.BOTTLE_TAG_LIST, 1, yarp.BOTTLE_TAG_VOCAB32, code)])

    def _add(self, n, write):
        self._items.append((n, write))
        return self

    def i32(self, x):
        return self._add(1, lambda w: (w.appendInt32(yarp.BOTTLE_TAG_INT32), w.appendInt32(int(x))))

    def f64(self, x):
        return self._add(1, lambda w: (w.appendInt32(yarp.BOTTLE_TAG_FLOAT64), w.appendFloat64(float(x))))

    def string(self, s):
        return self._add(1, lambda w: (w.appendInt32(yarp.BOTTLE_TAG_STRING), w.appendString(s)))

    def f64_list(self, values):
        """A list<double>: a typed list header, then the values without tags."""
        def write(w):
            w.appendInt32(yarp.BOTTLE_TAG_LIST | yarp.BOTTLE_TAG_FLOAT64)
            w.appendInt32(len(values))
            for v in values:
                w.appendFloat64(float(v))
        return self._add(1, write)

    def portable(self, p):
        """A YARP type (image, stamp): it writes itself."""
        return self._add(1, p.write)

    def intrinsics(self, i):
        """The 11 fields of RGBEDIntrinsics."""
        self.f64(i.fx).f64(i.fy).f64(i.cx).f64(i.cy).f64(i.phys_focal_length).i32(i.distortion_model)
        for k in (i.k1, i.k2, i.t1, i.t2, i.k3):
            self.f64(k)
        return self

    def write(self, w):
        w.appendInt32(yarp.BOTTLE_TAG_LIST)
        w.appendInt32(sum(n for n, _ in self._items))
        for _, write in self._items:
            if write(w) is False:
                return False
        return True


class ProtocolVersionReply:
    """The reply of getRemoteProtocolVersion: yarp::os::ApplicationNetworkProtocolVersion in a list."""

    def write(self, w):
        w.appendInt32(yarp.BOTTLE_TAG_LIST)
        w.appendInt32(1)
        for x in (PROTOCOL_VERSION, yarp.YARP_VERSION_MAJOR, yarp.YARP_VERSION_MINOR, yarp.YARP_VERSION_PATCH):
            w.appendInt16(x)
        return True


class _RpcReader(yarp.PortReader):
    """Reader of the RPC port: hands the connection to the server (called by the threads of the port)."""

    def __init__(self, handler):
        yarp.PortReader.__init__(self)
        self.handler = handler

    def read(self, connection):
        try:
            return self.handler(connection)
        except Exception as e:
            # an exception must not reach the C++ thread of the port
            print('RGBEDSensorRPC: {}'.format(e))
            return False


# ---------------------------------------------------------------- server

class RGBEDSensorServer:
    """Serves the RGBEDSensorRPC interface on the ports <prefix>/rgbImage:o, <prefix>/depthImage:o, <prefix>/rpc:i.

    description:      what produces the depth (getInfo)
    rgb_intrinsics:   RGBEDIntrinsics of the RGB images, required (the interface has no unknown intrinsics)
    depth_intrinsics: of the depth images; default: the RGB ones (depth registered to the RGB image)
    extrinsics:       16 values, row-major, pose of the depth camera in the RGB frame; default: the identity
    depth_range:      (near, far) of the valid depth [m]; default (0, 0): unknown

    publish() is called by the estimator, the RPC commands by the threads of the RPC port: the state they share is
    behind a lock.
    """

    def __init__(self, prefix, description, rgb_intrinsics, depth_intrinsics=None, extrinsics=IDENTITY,
                 depth_range=(0.0, 0.0)):
        if len(extrinsics) != 16:
            raise ValueError('extrinsics: 16 values expected, {:d} given'.format(len(extrinsics)))
        self.prefix = prefix
        self.description = description
        self.extrinsics = tuple(float(x) for x in extrinsics)
        self.depth_range = tuple(float(x) for x in depth_range)
        self._rgb_intrinsics = rgb_intrinsics
        self._depth_intrinsics = depth_intrinsics
        self._paused = False
        self._lock = threading.Lock()
        # last frame published, for getFrame and getInfo
        self._last_rgb = yarp.ImageRgb()
        self._last_depth = yarp.ImageFloat()
        self._last_stamp = None
        self._last_time = None
        self.rgb_port = self.depth_port = self.rpc_port = None

    # ---------------------------------------------------------------- ports

    def open(self, open_port=None):
        """Opens the three ports, with open_port(port, name) (default: port.open(name), raising RuntimeError if it
        fails), e.g. the one of a module that closes its ports on exit. Returns the ports."""
        if open_port is None:
            open_port = self._open_port
        self.rgb_port = open_port(yarp.BufferedPortImageRgb(), self.prefix + '/rgbImage:o')
        self.depth_port = open_port(yarp.BufferedPortImageFloat(), self.prefix + '/depthImage:o')
        # the reader before the port is opened: no command is received without it
        self._rpc_reader = _RpcReader(self._handle_rpc)
        rpc_port = yarp.Port()
        rpc_port.setReader(self._rpc_reader)
        self.rpc_port = open_port(rpc_port, self.prefix + '/rpc:i')
        return self.rgb_port, self.depth_port, self.rpc_port

    @staticmethod
    def _open_port(port, name):
        if not port.open(name):
            raise RuntimeError('Cannot open port {:s}'.format(name))
        return port

    def interrupt(self):
        for port in (self.rgb_port, self.depth_port, self.rpc_port):
            if port is not None:
                port.interrupt()

    def close(self):
        for port in (self.rgb_port, self.depth_port, self.rpc_port):
            if port is not None:
                port.close()

    # ---------------------------------------------------------------- estimator side

    def set_paused(self, paused):
        """Paused: status PAUSED (the estimator publishes no frames meanwhile)."""
        self._paused = bool(paused)

    def set_intrinsics(self, rgb_intrinsics, depth_intrinsics=None):
        """New intrinsics, e.g. after a change of the size of the images (call it before publishing them)."""
        with self._lock:
            self._rgb_intrinsics = rgb_intrinsics
            self._depth_intrinsics = depth_intrinsics

    def publish(self, rgb, depth, stamp):
        """Streams a frame: rgb (h, w, 3) uint8 RGB, the image the depth was estimated from; depth [m] (any size:
        it is resized to the one of rgb, nearest neighbour; non finite and non positive values become 0, invalid);
        stamp, the envelope of both images (yarp.Stamp, with a later time than the previous frame)."""
        h, w = rgb.shape[:2]
        depth = np.asarray(depth, dtype=np.float32)
        if depth.shape != (h, w):
            depth = cv2.resize(depth, (w, h), interpolation=cv2.INTER_NEAREST)
        # 0 marks an invalid pixel: no NaN, no infinite or negative depth
        depth = np.where(np.isfinite(depth) & (depth > 0), depth, np.float32(0))

        if self._last_time is not None and stamp.getTime() <= self._last_time:
            print('RGBEDSensorServer: frame not published, its stamp ({:.6f}) is not later than the one of the '
                  'previous frame ({:.6f})'.format(stamp.getTime(), self._last_time))
            return False
        self._last_time = stamp.getTime()

        rgb_img = self.rgb_port.prepare()
        rgb_img.resize(w, h)
        as_numpy(rgb_img)[:] = rgb
        depth_img = self.depth_port.prepare()
        depth_img.resize(w, h)
        as_numpy(depth_img, 1, np.float32)[:] = depth

        with self._lock:
            self._last_rgb.copy(rgb_img)
            self._last_depth.copy(depth_img)
            self._last_stamp = yarp.Stamp(stamp.getCount(), stamp.getTime())
        # the same stamp on both, the RGB image first
        for port in (self.rgb_port, self.depth_port):
            port.setEnvelope(stamp)
            port.write()
        return True

    # ---------------------------------------------------------------- RPC

    def _handle_rpc(self, connection):
        """Reads a command of RGBEDSensorRPC and writes its reply on the connection."""
        command = yarp.Bottle()
        if not command.read(connection):
            return False
        writer = connection.getWriter()
        if writer is None:
            return True   # no reply expected
        writer.convertTextMode()
        name = command.get(0).asString()
        handler = self._COMMANDS.get(name)
        if handler is None:
            reply = yarp.Bottle()
            reply.addString('unknown command {:s}: this port serves RGBEDSensorRPC ({:s})'.format(
                name, ', '.join(sorted(self._COMMANDS))))
        else:
            reply = handler(self)
        ok = reply.write(writer)
        # sent now: the images of getFrame are local copies, released when this returns
        connection.flushWriter()
        return ok

    def _size(self):
        with self._lock:
            if self._last_stamp is None:
                return 0, 0
            return self._last_rgb.width(), self._last_rgb.height()

    def _status(self):
        if self._last_stamp is None:
            return STATUS_NOT_READY
        return STATUS_PAUSED if self._paused else STATUS_STREAMING

    def rpc_getRemoteProtocolVersion(self):
        return ProtocolVersionReply()

    def rpc_getInfo(self):
        w, h = self._size()
        return Reply().string(self.description).i32(w).i32(h).i32(self._status())

    def rpc_getRgbIntrinsics(self):
        with self._lock:
            return Reply().intrinsics(self._rgb_intrinsics)

    def rpc_getDepthIntrinsics(self):
        with self._lock:
            return Reply().intrinsics(self._depth_intrinsics or self._rgb_intrinsics)

    def rpc_getExtrinsics(self):
        return Reply().f64_list(self.extrinsics)

    def rpc_getDepthRange(self):
        return Reply().f64(self.depth_range[0]).f64(self.depth_range[1])

    def rpc_getFrame(self):
        rgb, depth = yarp.ImageRgb(), yarp.ImageFloat()
        with self._lock:
            valid = self._last_stamp is not None
            if valid:
                rgb.copy(self._last_rgb)
                depth.copy(self._last_depth)
                stamp = yarp.Stamp(self._last_stamp.getCount(), self._last_stamp.getTime())
            else:
                stamp = yarp.Stamp()
        return Reply(RET_OK if valid else RET_NOT_READY).portable(rgb).portable(depth).portable(stamp)

    _COMMANDS = {
        'getRemoteProtocolVersion': rpc_getRemoteProtocolVersion,
        'getInfo': rpc_getInfo,
        'getRgbIntrinsics': rpc_getRgbIntrinsics,
        'getDepthIntrinsics': rpc_getDepthIntrinsics,
        'getExtrinsics': rpc_getExtrinsics,
        'getDepthRange': rpc_getDepthRange,
        'getFrame': rpc_getFrame,
    }
