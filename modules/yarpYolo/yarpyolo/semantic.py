"""Semantic segmentation: the class of every pixel (e.g. the Cityscapes or ADE20K models)."""

import numpy as np
import yarp
from ultralytics.utils.plotting import colors

from .base import YarpYoloBase, as_numpy, draw_text, get

# value of the pixels without a class
IGNORE = 255


class YarpYoloSemantic(YarpYoloBase):

    COMMANDS = {
        'where':           ('cmd_where',           'where <something> : returns whether "something" is in the next '
                                                   'processed image, with its share of the pixels and their centroid'),
        'classes_present': ('cmd_classes_present', 'classes_present : the classes in the last processed image, '
                                                   'with their share of the pixels'),
    }

    def open_ports(self, rf):
        self.where_timeout = get(rf, 'where_timeout', 5.0)
        self.mask_alpha = get(rf, 'mask_alpha', 0.5)
        # classes with a smaller share of the pixels are ignored by where, classes_present and the legend
        self.min_share = get(rf, 'min_pixel_share', 0.001)
        # class ids fit in an ImageMono, with 255 for the pixels without a class, if there are less than 255 classes
        self.mono = len(self.labels) < IGNORE
        port = yarp.BufferedPortImageMono() if self.mono else yarp.BufferedPortImageInt()
        self.output_semantic_port = self.open_port(port, rf, 'semantic_port', '/semantic:o')
        # colors of the classes, RGB; the last one for the pixels without a class (not drawn)
        n = max(self.labels, default=0) + 1
        self._palette = np.array([colors(i) for i in range(n)], np.uint8)
        # class map of the last processed frame, and the share of the pixels of each class
        self._class_map = None
        self._shares = {}
        return True

    def process(self, result, frame):
        class_map = result.semantic_mask.data.cpu().numpy().astype(np.int32)

        img = self.output_semantic_port.prepare()
        img.resize(class_map.shape[1], class_map.shape[0])
        as_numpy(img, 1, np.uint8 if self.mono else np.int32)[:] = class_map
        self.output_semantic_port.write()

        counts = np.bincount(class_map.ravel(), minlength=len(self._palette))
        shares = {int(c): n / class_map.size for c, n in enumerate(counts)
                  if c < len(self._palette) and c in self.labels and n / class_map.size >= self.min_share}
        self._class_map = class_map
        self._shares = shares

        # masks
        valid = (class_map >= 0) & (class_map < len(self._palette))
        overlay = frame.copy()
        overlay[valid] = self._palette[class_map[valid]]
        frame[:] = (self.mask_alpha * overlay + (1 - self.mask_alpha) * frame).astype(np.uint8)
        # legend: the classes in the image, most frequent first
        y = 5
        for c in sorted(shares, key=shares.get, reverse=True):
            draw_text(frame, ['{:s} {:.1f}%'.format(self.labels[c], 100 * shares[c])], origin=(5, y),
                      color=(255, 255, 255), background=tuple(int(v) for v in self._palette[c]))
            y += 24
        return frame

    def cmd_where(self, command, reply):
        label = command.get(1).asString()
        if label not in self.label_inv:
            reply.addString('not found')
            reply.addString('cannot find (not in the available list): ' + str(label))
            return
        cls = self.label_inv[label]
        # Answer with the first frame processed after the request
        if not self.wait_next_frame(self.where_timeout) or cls not in self._shares:
            reply.addString('not found')
            return
        ys, xs = np.nonzero(self._class_map == cls)
        reply.addString(label + ' found')
        reply.addFloat32(self._shares[cls])
        reply.addFloat32(float(xs.mean()))
        reply.addFloat32(float(ys.mean()))

    def cmd_classes_present(self, command, reply):
        shares = self._shares
        for c in sorted(shares, key=shares.get, reverse=True):
            b = reply.addList()
            b.addString(self.labels[c])
            b.addFloat32(shares[c])
        if reply.size() == 0:
            reply.addString('nothing')
