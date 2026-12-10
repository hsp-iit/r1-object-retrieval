"""clickToTrack: starts the tracking of yarpSamurai on the object clicked in a yarpview.

- left click (x y), from the --out port of yarpview: the smallest box of the last detections of yarpYolo
  (boxes:o, with stream_boxes) that contains the point is sent to yarpSamurai: track x1 y1 x2 y2 <label>.
  If no box contains it: nothing, or track_point x y (no_box_action point);
- left drag (x1 y1 x2 y2), pressing and holding the button in yarpview: the drawn box is sent as it is;
- right click or drag, from the --rightout port of yarpview: stop.

It needs only the YARP Python bindings.
"""

import sys
import threading
import time

# line by line also when stdout is a pipe (e.g. yarpmanager): otherwise the messages come out late and in blocks
sys.stdout.reconfigure(line_buffering=True)

import yarp

NO_BOX_ACTIONS = ('ignore', 'point')


def get(rf, key, default):
    """Value of key in rf, of the type of default, or default if key is missing."""
    if not rf.check(key):
        return default
    value = rf.find(key)
    if isinstance(default, float):
        return value.asFloat64()
    return value.asString() if value.isString() else value.toString()


def numbers(bottle, first=0):
    """The numbers of bottle from index first, or None if one of them is not a number."""
    values = [bottle.get(i) for i in range(first, bottle.size())]
    if not all(v.isInt32() or v.isFloat64() or v.isFloat32() for v in values):
        return None
    return [v.asFloat64() for v in values]


def parse_boxes(bottle):
    """[(label, conf, (x1, y1, x2, y2)), ...] of a bottle of yarpYolo boxes:o."""
    boxes = []
    for i in range(bottle.size()):
        item = bottle.get(i)
        if not item.isList() or item.asList().size() != 6:
            continue   # 'nothing'
        b = item.asList()
        coords = numbers(b, 1)
        if coords is not None:
            boxes.append((b.get(0).asString(), coords[0], tuple(coords[1:])))
    return boxes


def smallest_box_at(boxes, x, y):
    """(label, conf, box) of the smallest box that contains (x, y), or None."""
    inside = [b for b in boxes if b[2][0] <= x <= b[2][2] and b[2][1] <= y <= b[2][3]]
    if not inside:
        return None
    return min(inside, key=lambda b: (b[2][2] - b[2][0]) * (b[2][3] - b[2][1]))


class ClickToTrack(yarp.RFModule):

    COMMANDS = {
        'help':   'help : get this list',
        'click':  'click <x> <y> : as a left click in the viewer',
        'box':    'box <x1> <y1> <x2> <y2> [label] : track the object in the box',
        'stop':   'stop : stop tracking',
        'status': 'status : the last selection and the answer of the tracker',
    }

    def configure(self, rf):
        self.period = get(rf, 'period', 0.02)
        name = get(rf, 'name', '/clickToTrack')
        # boxes received longer ago than this [s] are not used (0: no limit)
        self.max_boxes_age = get(rf, 'max_boxes_age', 1.0)
        self.min_confidence = get(rf, 'min_confidence', 0.0)
        self.no_box_action = get(rf, 'no_box_action', 'ignore')
        if self.no_box_action not in NO_BOX_ACTIONS:
            print('no_box_action must be one of: ' + ', '.join(NO_BOX_ACTIONS))
            return False
        # a drag smaller than this [pixels] is a click
        self.min_drag = get(rf, 'min_drag', 5.0)

        self._ports = []
        self.click_port = self.open_port(yarp.BufferedPortBottle(), get(rf, 'click_port', name + '/click:i'))
        self.right_click_port = self.open_port(yarp.BufferedPortBottle(),
                                               get(rf, 'right_click_port', name + '/rightClick:i'))
        self.boxes_port = self.open_port(yarp.BufferedPortBottle(), get(rf, 'boxes_port', name + '/boxes:i'))
        self.tracker_port = self.open_port(yarp.RpcClient(), get(rf, 'tracker_port', name + '/tracker:rpc'))
        if None in self._ports:
            return False
        self.cmd_port = self.open_port(yarp.Port(), get(rf, 'command_port', name + '/command/rpc'))
        if self.cmd_port is None:
            return False

        # last boxes received, and when
        self.boxes, self.boxes_time = [], 0.0
        # the clicks and the commands use the tracker one at a time
        self._lock = threading.Lock()
        self.last_selection, self.last_reply = 'none', 'none'
        self.attach(self.cmd_port)
        return True

    def open_port(self, port, port_name):
        if not port.open(port_name):
            print('Cannot open port ' + port_name)
            self._ports.append(None)
            return None
        print(port_name + ' opened')
        self._ports.append(port)
        return port

    def interruptModule(self):
        """Called by stopModule(), also from the signal handler, while updateModule() may be running: it only
        interrupts the ports (e.g. a command waiting for the tracker). They are closed by close()."""
        for port in getattr(self, '_ports', []):
            if port is not None:
                port.interrupt()
        return True

    def close(self):
        """Closes the ports: called by runModule() after the update loop; safe after a failed configure()."""
        for port in getattr(self, '_ports', []):
            if port is not None:
                port.close()
        self._ports = []
        return True

    def getPeriod(self):
        return self.period

    # ---------------------------------------------------------------- update loop

    def updateModule(self):
        # non-blocking reads: a blocking read keeps the GIL with the YARP 4.0 Python bindings
        boxes = self.boxes_port.read(False)
        if boxes is not None:
            self.boxes, self.boxes_time = parse_boxes(boxes), time.time()
        click = self.click_port.read(False)
        if click is not None:
            coords = numbers(click)
            if coords is not None and len(coords) == 2:
                self.on_click(*coords)
            elif coords is not None and len(coords) == 4:
                self.on_drag(*coords)
            else:
                print('Click not understood: ' + click.toString())
        right_click = self.right_click_port.read(False)
        if right_click is not None:
            self.send_tracker('stop', 'stop')
        return True

    # ---------------------------------------------------------------- selection

    def current_boxes(self):
        if self.max_boxes_age > 0 and time.time() - self.boxes_time > self.max_boxes_age:
            return []
        return [b for b in self.boxes if b[1] >= self.min_confidence]

    def on_click(self, x, y):
        """Tracks the object of the smallest box at (x, y). Returns the answer of the tracker."""
        boxes = self.current_boxes()
        if not boxes and self.no_box_action == 'ignore':
            self.last_selection = 'no recent boxes at ({:.0f}, {:.0f})'.format(x, y)
            print('No boxes received in the last {:.1f} s: is boxes:i connected to yarpYolo boxes:o '
                  '(stream_boxes)?'.format(self.max_boxes_age))
            return 'no recent boxes'
        found = smallest_box_at(boxes, x, y)
        if found is not None:
            label, conf, (x1, y1, x2, y2) = found
            return self.send_tracker('{:s} {:.0f}% at ({:.0f}, {:.0f})'.format(label, 100 * conf, x, y),
                                     'track', x1, y1, x2, y2, label)
        if self.no_box_action == 'point':
            return self.send_tracker('point ({:.0f}, {:.0f})'.format(x, y), 'track_point', x, y)
        print('No box at ({:.0f}, {:.0f})'.format(x, y))
        self.last_selection = 'no box at ({:.0f}, {:.0f})'.format(x, y)
        return 'no box at the point'

    def on_drag(self, xa, ya, xb, yb, label='object'):
        """Tracks the object in the box drawn from (xa, ya) to (xb, yb), in any direction."""
        if abs(xb - xa) < self.min_drag or abs(yb - ya) < self.min_drag:
            return self.on_click(xb, yb)
        x1, x2 = sorted((xa, xb))
        y1, y2 = sorted((ya, yb))
        return self.send_tracker('box ({:.0f}, {:.0f}, {:.0f}, {:.0f})'.format(x1, y1, x2, y2),
                                 'track', x1, y1, x2, y2, label)

    def send_tracker(self, selection, *command):
        """Sends command to the tracker and returns its answer."""
        b, reply = yarp.Bottle(), yarp.Bottle()
        for w in command:
            if isinstance(w, str):
                b.addString(w)
            else:
                b.addFloat64(w)
        with self._lock:
            print('Selected {:s}: {:s}'.format(selection, b.toString()))
            if self.tracker_port.getOutputCount() == 0:
                answer = 'tracker not connected'
            elif not self.tracker_port.write(b, reply):
                answer = 'no answer from the tracker'
            else:
                answer = reply.toString()
            print('Tracker: ' + answer)
            self.last_selection, self.last_reply = selection, answer
        return answer

    # ---------------------------------------------------------------- RPC

    def respond(self, command, reply):
        name = command.get(0).asString()
        # the numbers after the name, up to the first string (e.g. the label of box)
        args = [command.get(i).asFloat64() for i in range(1, command.size())
                if command.get(i).isInt32() or command.get(i).isFloat64()]
        if name == 'help':
            reply.addVocab32('many')
            for line in self.COMMANDS.values():
                reply.addString(line)
        elif name == 'click' and command.size() == 3 and len(args) == 2:
            reply.addString(self.on_click(*args))
        elif name == 'box' and command.size() in (5, 6) and len(args) == 4:
            label = command.get(5).asString() if command.size() == 6 else 'object'
            reply.addString(self.on_drag(*args, label=label))
        elif name == 'stop':
            reply.addString(self.send_tracker('stop', 'stop'))
        elif name == 'status':
            reply.addString('selection: ' + self.last_selection)
            reply.addString('tracker: ' + self.last_reply)
            reply.addString('boxes: {:d}, {:.1f} s ago'.format(len(self.boxes), time.time() - self.boxes_time)
                            if self.boxes_time else 'boxes: none received')
        else:
            reply.addString('Command not understood. Type \'help\'')
        return True


def main():
    yarp.Network.init()
    rf = yarp.ResourceFinder()
    rf.setDefaultContext('clickToTrack')
    rf.setDefaultConfigFile('clickToTrack.ini')
    rf.configure(sys.argv)
    module = ClickToTrack()
    try:
        module.runModule(rf)
    finally:
        # runModule() closes the module, except if configure() fails
        module.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
