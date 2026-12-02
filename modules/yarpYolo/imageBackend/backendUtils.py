import time

import yarp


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
