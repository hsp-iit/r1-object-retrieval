# micActivation

Push-to-talk with a joystick: the microphone records only while a button is held.

The module opens an `audioRecorder_nwc_yarp` client (local `/micActivation`, remote `/audioRecorder_nws`) and reads
the raw axes of a joystick on `/micActivation/joystick:i` (parameter `joystick_port`). When the first or the second
value is not 0 it starts the recording (`startRecording()`); when both are back to 0 it stops it. At startup the
recording is stopped and its buffer cleared.

## Usage
Connect the `raw_axis:o` port of `joystickCtrl` (icub-main) to the input port, as the applications of
[r1Obr-orchestrator](../../app/r1Obr-orchestrator/scripts) do:
```bash
joystickCtrl --context micActivation --from joystick_trigger_8bitdo.ini
micActivation
yarp connect /joystickCtrl/raw_axis:o /micActivation/joystick:i
```
[joystick_trigger_8bitdo.ini](../../app/micActivation/conf/joystick_trigger_8bitdo.ini) is the configuration of
`joystickCtrl` for an 8BitDo controller, installed in the context `micActivation`. The `audioRecorder_nws` server must be running.
