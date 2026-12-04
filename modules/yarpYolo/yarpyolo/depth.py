"""Monocular depth estimation: the depth of every pixel, in meters."""

import numpy as np
import cv2
import yarp
from ultralytics.utils.plotting import colorize_depth

from .base import YarpYoloBase, as_numpy, get


class YarpYoloDepth(YarpYoloBase):

    COMMANDS = {
        'depth_at': ('cmd_depth_at', 'depth_at <u> <v> [<r>] : depth [m] of pixel (u, v) in the last processed image; '
                                     'with r, median of the valid pixels within r pixels'),
        'colormap': ('cmd_colormap', 'colormap jet|inferno|spectral : colormap of the output image'),
        'range':    ('cmd_range',    'range <near> <far> | range auto : depth range [m] of the colormap '
                                     '(auto: from each image)'),
        'depth_scale':     ('cmd_depth_scale', 'depth_scale [<s>] : get, or set (s > 0), the factor applied to the '
                                               'depth of the model'),
        'calibrate_scale': ('cmd_calibrate_scale', 'calibrate_scale <distance> [<u> <v>] [<r>] : sets depth_scale so '
                                                   'that pixel (u, v) (default: image center) of the next processed '
                                                   'image is at distance [m]; median within r pixels (default 10)'),
    }

    COLORMAPS = ('jet', 'inferno', 'spectral')
    MODES = ('disparity', 'metric')

    def open_ports(self, rf):
        self.colormap = get(rf, 'colormap', 'jet')
        # 'disparity': colors linear in 1/depth, more detail close to the camera; 'metric': linear in depth
        self.depth_mode = get(rf, 'depth_mode', 'disparity')
        if self.colormap not in self.COLORMAPS or self.depth_mode not in self.MODES:
            print('colormap must be one of: {:s}; depth_mode one of: {:s}'.format(
                ', '.join(self.COLORMAPS), ', '.join(self.MODES)))
            return False
        # depth range [m] of the colormap; None: from each image
        self.range = None
        if rf.check('depth_range'):
            r = rf.find('depth_range').asList()
            if r is None or r.size() != 2 or not 0 < r.get(0).asFloat64() < r.get(1).asFloat64():
                print('depth_range must be (<near> <far>), with 0 < near < far')
                return False
            self.range = (r.get(0).asFloat64(), r.get(1).asFloat64())
        # factor applied to the depth of the model, to correct its metric scale on this camera (see calibrate_scale)
        self.depth_scale = get(rf, 'depth_scale', 1.0)
        if self.depth_scale <= 0:
            print('depth_scale must be > 0')
            return False
        print('depth_scale: {:g}'.format(self.depth_scale))
        # seconds calibrate_scale waits for a new image
        self.where_timeout = get(rf, 'where_timeout', 5.0)
        # opacity of the colored depth on the output image (1: depth only)
        self.depth_alpha = get(rf, 'depth_alpha', 1.0)
        self.output_depth_port = self.open_port(yarp.BufferedPortImageFloat(), rf, 'depth_port', '/depth:o')
        # depth map of the last processed frame (scaled), and (depth map, scale applied to it), set together
        self._depth = None
        self._depth_frame = None
        return True

    def process(self, result, frame):
        scale = self.depth_scale
        depth = result.depth.data.cpu().numpy().astype(np.float32)
        if scale != 1.0:
            depth *= scale
        self._depth = depth
        self._depth_frame = (depth, scale)

        img = self.output_depth_port.prepare()
        img.resize(depth.shape[1], depth.shape[0])
        as_numpy(img, 1, np.float32)[:] = depth
        self.output_depth_port.write()

        vmin = vmax = None
        if self.range is not None:
            near, far = self.range
            # in disparity mode, the range is in 1/m
            vmin, vmax = (1 / far, 1 / near) if self.depth_mode == 'disparity' else (near, far)
        color = cv2.cvtColor(colorize_depth(depth, vmin, vmax, cmap=self.colormap, mode=self.depth_mode),
                             cv2.COLOR_BGR2RGB)
        if self.depth_alpha >= 1:
            frame[:] = color
        else:
            frame[:] = cv2.addWeighted(color, self.depth_alpha, frame, 1 - self.depth_alpha, 0)
        return frame

    def cmd_depth_at(self, command, reply):
        depth = self._depth
        if command.size() < 3 or not command.get(1).isInt32() or not command.get(2).isInt32():
            reply.addString('usage: depth_at <u> <v> [<r>], integers')
            return
        if depth is None:
            reply.addString('no image processed yet')
            return
        u, v = command.get(1).asInt32(), command.get(2).asInt32()
        r = command.get(3).asInt32() if command.size() > 3 and command.get(3).isInt32() else 0
        value = self.median_depth(depth, u, v, r, reply)
        if value is not None:
            reply.addFloat32(value)

    @staticmethod
    def median_depth(depth, u, v, r, reply):
        """Median of the valid depths within r pixels of pixel (u, v), or None, with the reason in reply."""
        h, w = depth.shape
        if not (0 <= u < w and 0 <= v < h) or r < 0:
            reply.addString('pixel ({:d}, {:d}) outside the image ({:d}x{:d})'.format(u, v, w, h))
            return None
        window = depth[max(v - r, 0):v + r + 1, max(u - r, 0):u + r + 1]
        valid = window[np.isfinite(window) & (window > 0)]
        if valid.size == 0:
            reply.addString('invalid')
            return None
        return float(np.median(valid))

    def cmd_depth_scale(self, command, reply):
        if command.size() > 1:
            value = command.get(1)
            if not (value.isFloat64() or value.isInt32()) or value.asFloat64() <= 0:
                reply.addString('usage: depth_scale [<s>], with s > 0')
                return
            self.depth_scale = value.asFloat64()
        reply.addString('depth_scale: {:g}'.format(self.depth_scale))

    def cmd_calibrate_scale(self, command, reply):
        args = [command.get(i) for i in range(1, command.size())]
        usage = 'usage: calibrate_scale <distance> [<u> <v>] [<r>], distance > 0 in meters, u v r integers'
        if not args or not (args[0].isFloat64() or args[0].isInt32()) or args[0].asFloat64() <= 0 or \
                len(args) > 4 or not all(a.isInt32() for a in args[1:]):
            reply.addString(usage)
            return
        # distance [r] | distance u v [r]
        distance = args[0].asFloat64()
        r = args[-1].asInt32() if len(args) in (2, 4) else 10
        if not self.wait_next_frame(self.where_timeout):
            reply.addString('no image processed in {:g} s'.format(self.where_timeout))
            return
        depth, scale = self._depth_frame
        h, w = depth.shape
        u, v = (args[1].asInt32(), args[2].asInt32()) if len(args) >= 3 else (w // 2, h // 2)
        measured = self.median_depth(depth, u, v, r, reply)
        if measured is None:
            return
        # the depth of the model at the pixel, before the scale applied to this frame
        self.depth_scale = scale * distance / measured
        print('calibrate_scale: depth {:.3f} m at ({:d}, {:d}) for {:.3f} m: depth_scale {:g} '
              '(set depth_scale in the configuration to keep it)'.format(measured, u, v, distance, self.depth_scale))
        reply.addString('depth_scale: {:g} (depth at ({:d}, {:d}) was {:.3f} m with depth_scale {:g})'.format(
            self.depth_scale, u, v, measured, scale))

    def cmd_colormap(self, command, reply):
        cmap = command.get(1).asString()
        if cmap not in self.COLORMAPS:
            reply.addString('usage: colormap ' + '|'.join(self.COLORMAPS))
            return
        self.colormap = cmap
        reply.addString('colormap: ' + cmap)

    def cmd_range(self, command, reply):
        if command.get(1).asString() == 'auto':
            self.range = None
            reply.addString('range: auto')
            return
        near, far = command.get(1), command.get(2)
        if command.size() < 3 or not all(x.isFloat64() or x.isInt32() for x in (near, far)) or \
                not 0 < near.asFloat64() < far.asFloat64():
            reply.addString('usage: range <near> <far> (0 < near < far, meters) | range auto')
            return
        self.range = (near.asFloat64(), far.asFloat64())
        reply.addString('range: {:g} {:g}'.format(*self.range))
