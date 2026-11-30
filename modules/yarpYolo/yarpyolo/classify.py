"""Image classification: the most likely classes of the whole image."""

import numpy as np
import yarp

from .base import YarpYoloBase, draw_text, get


class YarpYoloClassify(YarpYoloBase):

    COMMANDS = {
        'top': ('cmd_top', 'top <k> : stream and draw the k most likely classes'),
        'is':  ('cmd_is',  'is <something> : returns whether "something" is among the k most likely classes '
                           'of the next image, with probability >= min_confidence'),
    }

    def open_ports(self, rf):
        self.top_k = get(rf, 'top_k', 5)
        self.is_timeout = get(rf, 'where_timeout', 5.0)
        self.output_classes_port = self.open_port(yarp.BufferedPortBottle(), rf, 'classes_port', '/classes:o')
        # (label, probability) of the k most likely classes of the last processed frame
        self._top = []
        return True

    def process(self, result, frame):
        probs = result.probs.data.cpu().numpy()
        top = [(self.labels[int(i)], float(probs[i])) for i in np.argsort(-probs)[:self.top_k]]

        bout = self.output_classes_port.prepare()
        bout.clear()
        for label, p in top:
            b = bout.addList()
            b.addString(label)
            b.addFloat32(p)
        self.output_classes_port.write()
        self._top = top

        draw_text(frame, ['{:s} {:.1f}%'.format(label, 100 * p) for label, p in top])
        return frame

    def cmd_top(self, command, reply):
        value = command.get(1)
        if command.size() < 2 or not value.isInt32() or value.asInt32() < 1:
            reply.addString('usage: top <k>, with k >= 1')
            return
        self.top_k = value.asInt32()
        reply.addString('top_k: ' + str(self.top_k))

    def cmd_is(self, command, reply):
        label = command.get(1).asString()
        if label not in self.label_inv:
            reply.addString('not found')
            reply.addString('cannot find (not in the available list): ' + str(label))
            return
        # Answer with the first frame processed after the request
        if self.wait_next_frame(self.is_timeout) and \
                any(l == label and p >= self.min_conf for l, p in self._top):
            reply.addString(label + ' found')
        else:
            reply.addString('not found')
