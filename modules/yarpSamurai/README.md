# YARP SAMURAI

Tracking of one object on a YARP image stream with [SAMURAI](https://github.com/yangchris11/samurai) (SAM 2 with
motion-aware memory, zero-shot): give the object with a box or a point (RPC command), and the module sends its mask,
outline and center in every frame. It keeps the object through occlusions, and finds it again when it comes back
into view.

Unlike the yarpYolo modules, it has no classes: it tracks whatever is in the box. The label of the object is the
one given with the command. The outputs have the format of the yarpYolo segmentation module, with one object.
A typical use is with yarpYolo: YOLO finds "the cup", yarpSamurai tracks that cup. [clickToTrack](../clickToTrack)
does it with a click on the object in a viewer of yarpYolo: see the application
[yarpSamurai_clickToTrack_webcam.xml](../../app/yarpSamurai/scripts/yarpSamurai_clickToTrack_webcam.xml).

The image input/output, the ports and the generic commands are the ones of yarpYolo: the module derives from
`ImageModuleBase` ([../yarpYolo/imageModule](../yarpYolo/imageModule)) and uses the image backends of
[../yarpYolo/imageBackend](../yarpYolo/imageBackend). All the [input image sources](../yarpYolo/README.MD#input-images)
(input port, RGBD sensor client, frame grabber), the passthroughs and the [timestamps](../yarpYolo/README.MD#timestamps)
work as there.

## Requirements
- SAMURAI, with its version of SAM 2 installed (`cd sam2 && pip install -e .`, see the README of SAMURAI): Python
  >= 3.10, PyTorch >= 2.3.1 with CUDA. The module uses private methods of the SAM 2 video predictor of SAMURAI
  (see [tracker.py](yarpsamurai/tracker.py)): another version of SAM 2 may not work
- the Python bindings of YARP 4.0, built for the Python of the environment
- ultralytics is **not** needed

The module runs `python3 yarpSamurai.py` from this folder: `../yarpYolo` must be there (it is added to the Python path).

## Model
A SAM 2.1 checkpoint, found by the YARP ResourceFinder in the context `samurai` (e.g.
`~/.local/share/yarp/contexts/samurai/sam2.1_hiera_tiny.pt`), or an absolute path. `download_ckpts.sh` in
`sam2/checkpoints` of SAMURAI downloads them all; copy or link them in the context:
```bash
mkdir -p ~/.local/share/yarp/contexts/samurai
ln -s <samurai>/sam2/checkpoints/sam2.1_hiera_*.pt ~/.local/share/yarp/contexts/samurai/
```
The model config of SAMURAI is chosen by the size in the name of the checkpoint (`tiny`, `small`, `base_plus`,
`large`), or set with `model_config`.

Speed measured on an RTX 4060 Laptop GPU, 1280x720 images: `tiny` 13 fps, `base_plus` 9 fps. The time goes
mostly into the memory attention, which is the same for all the sizes. Frames that arrive while one is processed
are skipped, as with yarpYolo: the bigger the motion between processed frames, the harder the tracking.

## Parameters
| Parameter          | Default                 | Description |
|--------------------|-------------------------|-------------|
| `model`            | `sam2.1_hiera_tiny.pt`  | checkpoint file name, or absolute path |
| `model_context`    | `samurai`               | ResourceFinder context where the checkpoint is searched |
| `model_config`     | from the checkpoint name | SAMURAI model config, e.g. `configs/samurai/sam2.1_hiera_t.yaml` |
| `device`           | `0`                     | inference device (CUDA device index, or `cpu`: very slow) |
| `memory_window`    | `150`                   | past frames among which SAMURAI chooses its memories (see below) |
| `min_object_score` | `0.0`                   | object score (logit) above which the object is visible |
| `positions`        | `false`                 | also the position of the object in the camera frame (see [Positions](#positions)) |
| `mask_alpha`       | `0.5`                   | opacity of the mask drawn on the output image |
| `where_timeout`    | `5.0`                   | seconds `track`, `track_point` and `where` wait for a new image |
| `period`           | `0.035`                 | module period [s] |
| `name`             | `/yarpSamurai`          | prefix of the default port names |
| `command_port`, `input_image_port`, `output_image_port`, `mask_port`, `polygons_port`, `where_coord_port` | see below | port names |

The image source parameters are the ones of yarpYolo. The default configuration file is
[yarpSamurai.ini](../../app/yarpSamurai/conf/yarpSamurai.ini) in the context `yarpSamurai`.

`memory_window`: SAMURAI keeps as memories the past frames where it found the object with confidence. A longer
window finds the object again after longer occlusions; it takes about 0.8 MB of GPU memory per frame (up to two
windows are stored), not time.

## Usage
Ports (default prefix `/yarpSamurai`):
- `/yarpSamurai/image:i`: input images (unless they come from an RGBD sensor client or a frame grabber)
- `/yarpSamurai/image:o`: the input image with the mask of the object, its box and label, or `lost`
- `/yarpSamurai/mask:o` (`ImageMono`): 1 on the object, 0 elsewhere; all 0 when there is no object to show
- `/yarpSamurai/polygons:o`: `(<label> <conf> (x y) (x y) ...)`, the outline of the largest part of the mask
- `/yarpSamurai/where_coords:o`: `(<label> <conf> <cx> <cy>)`, the center of the mask in pixels, as the
  `where_coords:o` port of yarpYolo
- `/yarpSamurai/command/rpc`: commands

When no object is tracked, or it is not visible, the bottles contain `nothing`. `conf` is the quality of the mask
predicted by SAM 2 (0 to 1). The mask and the bottles have the timestamp of the input image.

Commands:
- `track <x1> <y1> <x2> <y2> [label]`: tracks the object in the box (pixels of the input image) of the next frame.
  Answers `tracking <label>` or `not tracking: <reason>` (e.g. no object in the box). Default label: `object`
- `track_point <x> <y> [label]`: the same, with a point on the object
- `stop`: stops tracking
- `status`: `idle`, or `tracking`/`lost`, the label, the mask quality and the object score
- `where <label>`: `<label> found` if the tracked object is `<label>` and is visible in the next frame, else `not found`
- `info`: checkpoint, model config, device and memory window
- `help`, `pause`, `resume`: as in yarpYolo

A new `track` or `track_point` replaces the object tracked. A change of the size of the input images stops the
tracking.

## Positions
With the `positions` parameter (e.g. `--positions`), the module (`YarpSamuraiPositions`) also gives, in every frame,
the position of the tracked object in the camera frame, from its mask and a depth image registered to the RGB one:
a continuous position of the object while it, or the camera, moves. It is computed as in the yarpYolo
[segmentation with positions](../yarpYolo/README.MD#instance-segmentation-with-positions-segment-and-positions):
the pixels of the mask, shrunk by `depth_erode` pixels, are back-projected with their depth, and each coordinate is
the median of theirs (the position is on the visible surface of the object). The mask is the one of SAMURAI, pixel
by pixel.

It needs the depth images and the camera intrinsics, from the same sources as yarpYolo (see
[Input images](../yarpYolo/README.MD#input-images) and [Camera intrinsics](../yarpYolo/README.MD#camera-intrinsics)):
an RGBD camera through `[RGBD_SENSOR_NWC]` (it gives both), or the input image and depth ports (`input_depth_port`)
with `[RGB_INTRINSICS]`. [yarpSamurai_positions_rgbd.ini](../../app/yarpSamurai/conf/yarpSamurai_positions_rgbd.ini)
is a configuration with an RGBD camera, used by the application
[yarpSamurai_clickToTrack_webcam_rgbd.xml](../../app/yarpSamurai/scripts/yarpSamurai_clickToTrack_webcam_rgbd.xml)
(a webcam as an RGBD camera, with the depth estimation of yarpYolo served as an RGB-ED sensor and presented as an RGBD
camera by [rgbedSensorDevice](../../devices/rgbedSensorDevice/README.md), and the selection of the object with a click).

- port `/yarpSamurai/positions:o` (parameter `positions_port`): `(<label> <conf> <X> <Y> <Z>)`, the position of the
  object in the optical frame of the camera (X right, Y down, Z forward), in the unit of the depth images; only
  `(<label> <conf>)` if the mask has less than `min_depth_pixels` pixels of valid depth; `nothing` when no object is
  tracked or it is not visible. With the timestamp of the input image. Not sent for the frames without a depth image
- the position is drawn under the box of the object on the output image
- parameters: `depth_erode` (`5`), `min_depth_pixels` (`20`), `draw_positions` (`true`), `depth_unit` (`m`, shown on
  the output image)
- commands:
  - `position`: the label and `X Y Z` of the tracked object in the last frame, or `unknown`
  - `draw_positions on|off`

## Code structure
- [yarpSamurai.py](yarpSamurai.py): finds the checkpoint and runs the module
- [yarpsamurai/module.py](yarpsamurai/module.py): `YarpSamurai`, the module: ports, commands, drawing
- [yarpsamurai/positions.py](yarpsamurai/positions.py): `YarpSamuraiPositions`, derived from `YarpSamurai`, run
  instead of it with `positions`. The computation of the positions, their port, drawing and command are shared with
  yarpYolo ([../yarpYolo/imageModule/positions.py](../yarpYolo/imageModule/positions.py))
- [yarpsamurai/tracker.py](yarpsamurai/tracker.py): `StreamingSamurai`, SAMURAI one frame at a time. The video
  predictor of SAM 2 expects the whole video up front; `StreamingSamurai` builds its inference state with no video,
  runs the per-frame step on each new image, and drops the old memories by renumbering the frames, so that time and
  memory per frame stay constant on an endless stream. One object at a time: the Kalman filter of SAMURAI is stored
  in the model
