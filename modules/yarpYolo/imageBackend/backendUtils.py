import time

import yarp

from .abstractBackend import Intrinsics


def open_port(port, rf, key, default_name):
    """Opens port with the name given by key in rf (default: default_name).
    Returns the port, or None if it cannot be opened."""
    port_name = rf.check(key, yarp.Value(default_name)).asString()
    if not port.open(port_name):
        print(f"Failed to open port {port_name}")
        return None
    return port


class DepthSync:
    """Whether a depth image goes with an RGB image: their stamps differ by at most max_diff seconds.

    The check passes if it is disabled (max_diff <= 0) or one of the stamps is invalid.
    Rejected depth images are counted, with a warning at most every warn_period seconds.
    """

    def __init__(self, max_diff, warn_period=5.0):
        self.max_diff = max_diff
        self.warn_period = warn_period
        self._unsync_count = 0
        self._unsync_warn_time = 0.0

    @classmethod
    def from_rf(cls, rf):
        """max_diff from max_rgbd_time_diff (default: about half a frame at 30 fps; 0 disables the check)."""
        return cls(rf.check('max_rgbd_time_diff', yarp.Value(0.02)).asFloat64())

    def in_sync(self, rgb_stamp, depth_stamp) -> bool:
        if self.max_diff <= 0 or not (rgb_stamp.isValid() and depth_stamp.isValid()):
            return True
        dt = abs(rgb_stamp.getTime() - depth_stamp.getTime())
        if dt <= self.max_diff:
            return True
        self._unsync_count += 1
        now = time.time()
        if now - self._unsync_warn_time > self.warn_period:
            print(f"Depth image not forwarded: {dt * 1000:.1f} ms from the RGB image "
                  f"(max_rgbd_time_diff {self.max_diff * 1000:.1f} ms); "
                  f"{self._unsync_count} depth images skipped so far")
            self._unsync_warn_time = now
        return False


INTRINSICS_GROUP = 'RGB_INTRINSICS'


def intrinsics_from_property(prop) -> Intrinsics | None:
    """Intrinsics from a yarp.Property with the keys of yarp::sig::IntrinsicParams
    (focalLengthX, focalLengthY, principalPointX, principalPointY), or None if one is missing."""
    keys = ('focalLengthX', 'focalLengthY', 'principalPointX', 'principalPointY')
    if not all(prop.check(k) for k in keys):
        return None
    return Intrinsics(*(prop.find(k).asFloat64() for k in keys))


def intrinsics_from_rf(rf, group=INTRINSICS_GROUP) -> Intrinsics | None:
    """Intrinsics of the group of the configuration (default: [RGB_INTRINSICS]), or None if the group is missing."""
    if not rf.check(group):
        return None
    intrinsics = intrinsics_from_property(yarp.Property(rf.findGroup(group).tail().toString()))
    if intrinsics is None:
        print(f"[{group}] needs focalLengthX, focalLengthY, principalPointX and principalPointY")
    return intrinsics


def query_rgb_intrinsics(remote_rpc_port, local_port_name) -> Intrinsics | None:
    """Intrinsics of the RGB camera, asked to the RPC port of an RGBDSensor_nws_yarp server.

    The Python bindings of IRGBDSensor do not have getRgbIntrinsicParam(): this sends the command
    of the server protocol (RGBDSensorMsgs.thrift), whose reply is ([ok]) ((focalLengthX <fx>) ...).
    """
    port = yarp.RpcClient()
    if not port.open(local_port_name):
        print(f"Failed to open port {local_port_name}")
        return None
    try:
        if not yarp.Network.connect(local_port_name, remote_rpc_port):
            print(f"Cannot connect to {remote_rpc_port} to read the camera intrinsics")
            return None
        cmd, reply = yarp.Bottle(), yarp.Bottle()
        cmd.addString('getRgbIntrinsicParamRPC')
        written = port.write(cmd, reply)
        # the return value is a list with a vocab: ([ok])
        ret = reply.get(0).asList() if reply.size() >= 2 and reply.get(0).isList() else None
        if not written or ret is None or ret.get(0).toString() != 'ok':
            print(f"No camera intrinsics from {remote_rpc_port}: {reply.toString()}")
            return None
        return intrinsics_from_property(yarp.Property(reply.get(1).toString()))
    finally:
        port.close()
