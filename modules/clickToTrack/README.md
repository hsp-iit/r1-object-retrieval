# clickToTrack

Starts the tracking of [yarpSamurai](../yarpSamurai) on the object clicked in a `yarpview` of [yarpYolo](../yarpYolo):

- **left click** on an object: the smallest box of the last detections of yarpYolo that contains the point is sent
  to yarpSamurai (`track <x1> <y1> <x2> <y2> <label>`): with nested boxes (a cup on a table) the innermost object
  is chosen. A click outside every box does nothing, or, with `no_box_action point`, sends the point
  (`track_point <x> <y>`): SAMURAI then segments whatever is there;
- **left drag** (press and hold the button, move, release): the drawn box is sent as it is (label `object`), also
  where yarpYolo found nothing;
- **right click**: stops the tracking.

The application [yarpSamurai_clickToTrack_webcam.xml](../../app/yarpSamurai/scripts/yarpSamurai_clickToTrack_webcam.xml)
runs everything with a USB webcam.

## Requirements
Only the Python bindings of YARP 4.0: it runs in the environment of yarpYolo or of yarpSamurai.

yarpYolo must stream the boxes (`stream_boxes`: port `boxes:o`), and the viewer must show images of the size of
the ones of yarpYolo and yarpSamurai (e.g. the `image:o` of yarpYolo, as both modules read the same camera):
`yarpview` sends the coordinates in pixels of the image it shows.

## Ports
Default prefix `/clickToTrack` (parameter `name`):

| Port                         | Connect to | Content |
|------------------------------|------------|---------|
| `/clickToTrack/click:i`      | the `--out` port of `yarpview` | `(x y)` click, or `(x1 y1 x2 y2)` drag |
| `/clickToTrack/rightClick:i` | the `--rightout` port of `yarpview` | any message: stop |
| `/clickToTrack/boxes:i`      | `/yarpYolo/boxes:o` | the boxes of the objects |
| `/clickToTrack/tracker:rpc`  | `/yarpSamurai/command/rpc` | the commands to the tracker |
| `/clickToTrack/command/rpc`  | | commands |

```bash
yarpview --name /view/yoloDetect:i --out /view/yoloDetect/click:o --rightout /view/yoloDetect/rightClick:o
```

## Parameters
| Parameter        | Default         | Description |
|------------------|-----------------|-------------|
| `max_boxes_age`  | `1.0`           | boxes received longer ago than this [s] are not used (`0`: no limit) |
| `min_confidence` | `0.0`           | boxes with a lower confidence are not selected |
| `no_box_action`  | `ignore`        | click outside every box: `ignore`, or `point` (`track_point x y`) |
| `min_drag`       | `5`             | a drag smaller than this [pixels] is a click |
| `period`         | `0.02`          | module period [s] |
| `name`           | `/clickToTrack` | prefix of the default port names |
| `click_port`, `right_click_port`, `boxes_port`, `tracker_port`, `command_port` | see above | port names |

The default configuration file is [clickToTrack.ini](../../app/clickToTrack/conf/clickToTrack.ini) in the context
`clickToTrack`.

## Commands
- `click <x> <y>`: as a left click in the viewer
- `box <x1> <y1> <x2> <y2> [label]`: tracks the object in the box
- `stop`: stops the tracking
- `status`: the last selection, the answer of the tracker and the last boxes received
- `help`

`click` and `box` answer with the answer of yarpSamurai (e.g. `tracking cup`), or `no box at the point`, or
`no recent boxes` (nothing received from yarpYolo in the last `max_boxes_age` seconds).
