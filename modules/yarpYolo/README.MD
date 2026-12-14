# YARP YOLO

[Ultralytics YOLO](https://docs.ultralytics.com) models on a YARP image stream: object detection, instance
segmentation, semantic segmentation, monocular depth estimation, pose estimation, oriented bounding boxes and
image classification. The task is the one of the
model: each task has its own output ports and RPC commands (see [Tasks](#tasks)).

## Requirements
- [ultralytics](https://github.com/ultralytics/ultralytics) 8.4, at least 8.4.104 (the first version with the depth
  task; semantic segmentation came in 8.4.52). It brings PyTorch, OpenCV and numpy
- the Python bindings of YARP 4.0

[environment.yml](environment.yml) creates a conda environment with them, except the YARP bindings
(conda-forge has no YARP 4.0 build), which come from your YARP build:
```bash
conda env create -f modules/yarpYolo/environment.yml
conda env config vars set -n yarpyolo PYTHONPATH=<yarp build or install>/lib/python3
conda activate yarpyolo
```
[environment_cpu.yml](environment_cpu.yml) is the same environment (named `yarpyolo-cpu`) with the CPU-only
builds of PyTorch: no CUDA libraries, much smaller, but inference runs on the CPU. A CUDA toolkit installed
on the system is not used by PyTorch either way: its GPU builds ship their own CUDA runtime and only need
the NVIDIA driver.

The Python version of the environment (3.12) must be the one the YARP bindings were built for:
edit `environment.yml` if it differs. The variable replaces `PYTHONPATH` while the environment is active.
The yarpmanager applications run `python3 yarpYolo.py`: start the `yarprun` of the node from the
activated environment to use it.

## Model
The model is a file found by the YARP ResourceFinder in the context `yolo`, for example
`~/.local/share/yarp/contexts/yolo/yolo26l.pt` (`~/.local/share/yarp` is the default `YARP_DATA_HOME`).
To download the default model there:
```bash
mkdir -p ~/.local/share/yarp/contexts/yolo
python3 -c "from ultralytics.utils.downloads import attempt_download_asset as d; d('$HOME/.local/share/yarp/contexts/yolo/yolo26l.pt')"
```
Any other Ultralytics model (e.g. `yolo26s.pt`, `yolo26l-seg.pt`, `yolo26l-pose.pt`, `yolo26l-obb.pt`,
`yolo26l-cls.pt`, `yolo26l-sem-ade20k.pt`, `yolo26l-depth.pt`, or a custom trained one) can be used with the `model` parameter, downloaded in the same way:
the labels accepted by the commands below are the class names of the model.
[app/yarpYolo/conf](../../app/yarpYolo/conf) has a configuration file for each task (`yarpYolo_<task>.ini`),
with port names that do not clash with the ones of the detection module.

## Parameters
| Parameter          | Default                     | Description |
|--------------------|-----------------------------|-------------|
| `model`            | `yolo26l.pt`                | model file name |
| `model_context`    | `yolo`                      | ResourceFinder context where the model is searched |
| `device`           | `0` if a GPU is available, else `cpu` | inference device (`cpu` or CUDA device index) |
| `min_confidence`   | `0.95`                      | detections below this confidence are discarded |
| `imgsz`            | `0`                         | inference image size; `0`: the one stored in the model (or 640) |
| `half`             | `false`                     | half precision (FP16) inference: less GPU memory and faster on recent GPUs; ignored on the CPU |
| `where_timeout`    | `5.0`                       | seconds the `where` (and `is`) command waits for a new image |
| `period`           | `0.035`                     | module period [s] |
| `task`             | the task of the model       | if set, the module refuses to start if the model is for another task |
| `stream_boxes`     | `false`                     | also the boxes of the objects on `boxes:o` (the tasks with boxes, see [Detection](#detection-detect-eg-yolo26lpt)) |
| `positions`        | `false`                     | also the positions of the objects in the camera frame (segmentation only, see [Tasks](#tasks)) |
| `[RGBED_SENSOR]` group | none                    | serve the input images and the estimated depth as an RGB-ED sensor, for an RGBD camera (depth only, see [Tasks](#tasks)) |
| `name`             | `/yarpYolo`                 | prefix of the default port names |
| `command_port`, `input_image_port`, `output_image_port` | see below | port names; each task has also its own ports |

Task-specific parameters are listed in [Tasks](#tasks).

## Input images
The images come from one of three sources:
- the input image port (default `/yarpYolo/image:i`, parameter `input_image_port`), to connect to any
  image stream (e.g. a webcam or the `rgbImage:o` port of a camera);
- an `RGBDSensor_nwc_yarp` client connected to an RGBD camera, if the configuration file has an
  `[RGBD_SENSOR_NWC]` group with its parameters (`remoteImagePort`, `localImagePort`, `ImageCarrier`, ...;
  `device` defaults to `RGBDSensor_nwc_yarp`): the module connects to the camera itself, and there is no input image port.
  See the commented example in [yarpYolo_R1.ini](../../app/yarpYolo/conf/yarpYolo_R1.ini).
- a `FrameGrabber_nws_yarp` server, if the configuration file has a `[FRAME_GRABBER_NWC]` group with the parameters
  of a `FrameGrabber_nwc_yarp` client: `remote` (the name of the server), `local` (the name of the input image port)
  and `carrier` (default `fast_tcp`). The module connects to the server itself, and gets the camera intrinsics from it
  (see [Camera intrinsics](#camera-intrinsics)); there is no depth image. The Python bindings of YARP cannot use a
  `FrameGrabber_nwc_yarp` device, so the backend speaks its protocol: see
  [FRAME_GRABBER_BINDINGS.md](imageBackend/FRAME_GRABBER_BINDINGS.md).

In all cases the size of the images is the one of the camera: the output images take the size of the input ones.

### Timestamps
All the outputs of a processed frame (the output image, the passthrough images, and the bottles of the tasks that
send one with a timestamp) are sent with the same timestamp (port envelope): the one of the input image, or, if its
source does not set it, one of the module (a counter and the time when the image is read). A reader pairs the
outputs of the same frame by equal timestamps.

### Input image passthrough
With any task and image source, the input image of each processed frame, unprocessed, can be forwarded on
`/yarpYolo/orig_image:o` (parameter `output_orig_image_port`, `ImageRgb`; the passthrough is enabled if it is set),
to compare the output image with it. It is sent before the output image, with its timestamp (see
[Timestamps](#timestamps)): a reader of `image:o` finds the input image of the same frame already sent. Only the
processed frames are forwarded, so a reader gets the input images at the rate of the module, not of the camera.

### Depth passthrough
With any task, the depth image of the camera can be forwarded on `/yarpYolo/orig_depth:o` (parameter
`output_depth_port`, `ImageFloat`) with each processed frame (if a new one arrived):
- with the input image port, it is read from `/yarpYolo/orig_depth:i` (parameter `input_depth_port`), and the
  passthrough is enabled if `input_depth_port` is set;
- with the RGBD sensor client, it is read from the client together with the RGB image (`getImages()`), and the
  passthrough is enabled if `output_depth_port` is set.

A depth image is forwarded only if its timestamp differs from the one of the RGB image by at most `max_rgbd_time_diff`
seconds (default `0.02`; `0` disables the check, which is also skipped if a stream has no timestamps): the two streams
arrive separately, so the last depth image received can be from another frame.
The depth images are sent with their own timestamps, the output images with the ones of the input images
(see [Timestamps](#timestamps)).

### Camera intrinsics
The positions of the objects (`positions`, see [Tasks](#tasks)) need the intrinsics of the RGB camera, with the depth image registered to
the RGB one (same size, pixel by pixel; e.g. a RealSense with the depth aligned to the color stream):
- with the RGBD sensor client, they are asked to the camera (`getRgbIntrinsicParamRPC` on `remoteRpcPort`);
- with the frame grabber, they are asked to the server (`getRgbIntrinsicParamRPC` on `<remote>/rpc`), but there is
  no depth image: the positions are not available;
- with the input image port, there is no way to get them: set them in the configuration file.

An `[RGB_INTRINSICS]` group, with any source, sets them (and the camera is not asked):
```ini
[RGB_INTRINSICS]
focalLengthX    600.0
focalLengthY    600.0
principalPointX 320.0
principalPointY 240.0
```
They must be the ones of the resolution of the images. Lens distortion is not taken into account.

The depth estimation served as an RGB-ED sensor ([RGBED_SENSOR]) also takes defaults: a `[DEFAULT_RGB_INTRINSICS]` group, with
the same keys, is used only if the image source gives no intrinsics (see
[Depth estimation served as an RGBD camera](#depth-estimation-served-as-an-rgbd-camera-depth-and-rgbed_sensor)).

The input and output of the images are implemented by the image backends in [imageBackend](imageBackend/), one
per source, chosen by the configuration (`make_backend()` in [backendFactory.py](imageBackend/backendFactory.py)).

## Usage
Every task module has these ports:
- the input image port (default `/yarpYolo/image:i`), unless the images come from an RGBD sensor client (see [Input images](#input-images))
- the input command RPC port (default `/yarpYolo/command/rpc`)
- the output image port, where the result of the inference is plotted (default `/yarpYolo/image:o`)

and these RPC commands (`help` lists all the commands of the running module):
- `help`: the list of the commands
- `info`: task, model file, device and number of classes
- `labels`: the class names of the model
- `set_conf <x>`: sets the minimum confidence (0 to 1)
- `pause`: stops the inference; the input images are forwarded unchanged to the output image port
- `resume`: restarts the inference

## Tasks
Port names below use the default prefix `/yarpYolo` (parameter `name`).

### Detection (`detect`, e.g. `yolo26l.pt`)
- port `/yarpYolo/where_coords:o` (parameter `where_coord_port`): the objects detected,
  as a list of `(<label> <confidence> <center x> <center y>)`, or `nothing`
- port `/yarpYolo/boxes:o` (parameter `boxes_port`), only with `stream_boxes`: the boxes of the objects, in the order
  of `where_coords:o`, as a list of `(<label> <confidence> <x1> <y1> <x2> <y2>)` (pixels, top-left and bottom-right
  corners), or `nothing`, with the timestamp of the input image. Also in the tasks derived from the detection
  (segmentation, pose, oriented boxes: the axis-aligned box that contains the rotated one). Used by
  [clickToTrack](../clickToTrack) to select the object clicked in a viewer
- commands:
  - `detect`: restore the default situation, detecting all the objects in the input image
  - `label <something>`: highlights all the occurrencies of "something" in the input image
  - `where <something>`: returns if "something" is found in the next processed image

### Instance segmentation (`segment`, e.g. `yolo26l-seg.pt`)
Everything of the detection, plus:
- port `/yarpYolo/mask:o` (parameter `mask_port`): `ImageMono` of the size of the input image, 0 on the background.
  With `mask_mode instance` (default), the pixels of an object are its index + 1 in `where_coords:o`; with
  `mask_mode class`, its class index + 1. Values over 255 are saturated. Where objects overlap, the later one wins.
- port `/yarpYolo/polygons:o` (parameter `polygons_port`): the contour of the mask of every object, in the order of
  `where_coords:o`, `(<label> <confidence> (<x> <y>) ...)`, in pixels of the input image (an object whose mask is
  too small for a contour has no points); or `nothing`. Sent with the timestamp of the input image (port envelope),
  to pair it with other streams (e.g. the depth images).
- parameters: `mask_mode` (`instance`), `mask_alpha` (`0.5`, opacity of the masks on the output image)
- commands: `mask_mode instance|class`

### Instance segmentation with positions (`segment` and `positions`)
With the `positions` parameter (e.g. `--positions`), a segmentation model runs `YarpYoloSegmentPositions`: everything
of the segmentation, plus the position of every object, from its mask and the depth image. It needs the camera
intrinsics (see [Camera intrinsics](#camera-intrinsics)): the module does not start without them.
- port `/yarpYolo/positions:o` (parameter `positions_port`): the position of every object in the optical frame of the camera
  (ROS convention: X right, Y down, Z forward, in the unit of the depth image, metres for RealSense cameras), in the
  order of `where_coords:o`, `(<label> <confidence> <X> <Y> <Z>)`, or `(<label> <confidence>)` if the object has too
  few pixels of valid depth; or `nothing`. Each coordinate is the median of the ones of the pixels of the mask, with
  their depth: the position is on the visible surface of the object, not its center. Sent only for the frames with a
  depth image (see [Depth passthrough](#depth-passthrough): with the RGBD sensor client, `output_depth_port` must be
  set), with the timestamp of the input image (port envelope).
- output image: under the box of every object with a position, its `X Y Z` (2 decimals) in the color of its class,
  and in the bottom right corner the unit of the coordinates (`XYZ: camera frame, m`); only for the frames with a
  depth image
- parameters: `depth_erode` (`5`, pixels: the masks are shrunk by it, to drop the background at their border;
  `0` disables it), `min_depth_pixels` (`20`: an object with less pixels of valid depth has no position),
  `draw_positions` (`true`: the positions on the output image), `depth_unit` (`m`: the unit of the depth image,
  shown in the corner of the output image; it does not scale the coordinates)
- commands: `draw_positions on|off`

### Pose estimation (`pose`, e.g. `yolo26l-pose.pt`)
Everything of the detection, plus:
- port `/yarpYolo/keypoints:o` (parameter `keypoints_port`): for each object (person), in the order of
  `where_coords:o`, `(<label> <confidence> (<x> <y> <c>) ...)`, with a `(x y c)` for each keypoint (the 17 COCO ones
  for the pretrained models): `c` is its confidence (1 if the model does not predict it), `(0 0)` a keypoint
  outside the image; or `nothing`
- parameters: `keypoint_confidence` (`0.5`): keypoints with a lower confidence are not drawn (they are streamed anyway)

### Oriented bounding boxes (`obb`, e.g. `yolo26l-obb.pt`)
Everything of the detection (`where_coords:o` has the center of the rotated boxes), plus:
- port `/yarpYolo/obb:o` (parameter `obb_port`): the objects as a list of
  `(<label> <confidence> <center x> <center y> <width> <height> <angle>)`, angle in radians, or `nothing`

### Semantic segmentation (`semantic`, e.g. `yolo26l-sem-ade20k.pt`, `yolo26l-sem.pt`)
The ADE20K models (150 classes) are for generic scenes, also indoors; the Cityscapes ones (19 classes) for streets,
and are trained at `imgsz 1024`.
- port `/yarpYolo/semantic:o` (parameter `semantic_port`): image of the size of the input image with the class index
  of each pixel, 255 for the pixels without a class: `ImageMono` if the model has less than 255 classes, else `ImageInt`
- parameters: `mask_alpha` (`0.5`, opacity of the class colors on the output image), `min_pixel_share` (`0.001`):
  the classes covering less than this share of the image are ignored by the commands and the legend
- commands:
  - `where <something>`: returns if "something" is found in the next processed image: `<something> found <share>
    <x> <y>`, with the share of the pixels of the class and their centroid, or `not found`
  - `classes_present`: the classes in the last processed image, as a list of `(<label> <share>)`, or `nothing`

### Depth estimation (`depth`, e.g. `yolo26l-depth.pt`)
The released models are trained at `imgsz 768`, and predict the metric depth.
- port `/yarpYolo/depth:o` (parameter `depth_port`): `ImageFloat` of the size of the input image, with the depth of each
  pixel in meters
- the output image port streams the colored depth (or the input image blended with it, see `depth_alpha`)
- parameters: `colormap` (`jet`, `inferno` or `spectral`), `depth_mode` (`disparity`: colors linear in 1/depth,
  or `metric`), `depth_range` (`(<near> <far>)` in meters, default: from each image), `depth_alpha` (`1.0`),
  `depth_scale` (`1.0`: factor applied to the depth of the model, see below), `where_timeout` (`5.0`: seconds
  `calibrate_scale` waits for a new image)
- commands:
  - `depth_at <u> <v> [<r>]`: depth of pixel (u, v) of the last processed image in meters; with `r`, median of the
    valid pixels within `r` pixels; `invalid` if there are none
  - `colormap jet|inferno|spectral`
  - `range <near> <far>`, `range auto`: depth range of the colormap
  - `depth_scale [<s>]`: the current `depth_scale`, or sets it to `s` (> 0)
  - `calibrate_scale <distance> [<u> <v>] [<r>]`: sets `depth_scale` so that the depth of pixel `(u, v)` (default: the
    center of the image) in the next processed image is `distance` meters: median of the valid pixels within `r` pixels
    (default `10`). `calibrate_scale <distance> <r>` uses the center. The value is printed: put it in the configuration
    (`depth_scale`) to keep it

The metric scale of a monocular model is approximate, and it depends on the camera (its field of view, its image
processing): on a new camera the depth can be off by a roughly constant factor. `depth_scale` multiplies the depth of
the model before it is used anywhere: `depth:o`, the colored depth, `depth_at`, and the RGB-ED sensor
([RGBED_SENSOR]), so also the positions computed from it by a client. To calibrate it, put a flat object (a box, a
wall) at a measured distance from the camera, in the center of the image, and send `calibrate_scale <distance>`; check
at other distances with `depth_at`. It corrects the scale only: the errors that change with the scene remain.

### Depth estimation served as an RGBD camera (`depth` and `[RGBED_SENSOR]`)
With an `[RGBED_SENSOR]` group in the configuration file, a depth model runs `YarpYoloDepthNws`: everything of the
depth estimation, plus the server of the [RGBEDSensorRPC](../../interfaces/RGBEDSensorRPC/README.md) interface of an
RGB-ED sensor (RGB + Estimated Depth). An [rgbedSensorDevice](../../devices/rgbedSensorDevice/README.md), attached to
an `RGBDSensor_nws_yarp`, presents it as an RGBD camera: an `RGBDSensor_nwc_yarp` client (and so any application
written for an RGBD camera) gets the input images of an RGB camera with the depth estimated from them.
```
camera ──► yarpYolo depth ([RGBED_SENSOR]) ──► rgbedSensorDevice + RGBDSensor_nws_yarp ──► RGBDSensor_nwc_yarp clients
                                                (yarprobotinterface, rgbedSensor.ini)
```
```ini
[RGBED_SENSOR]
name            /yarpYoloDepth/RGBED

[DEFAULT_RGB_INTRINSICS]
focalLengthX    600.0
focalLengthY    600.0
principalPointX 320.0
principalPointY 240.0
```
- ports, with `name` the `name` of the group (default `<name of the module>/RGBED`), to give to the device as `remote`:
  - `<name>/rgbImage:o`: the input image of each processed frame, unchanged (`ImageRgb`)
  - `<name>/depthImage:o`: its depth, in meters (`ImageFloat`, the same as `depth:o`; `0` where invalid)
  - `<name>/rpc:i`: the RPC commands of RGBEDSensorRPC

  The RGB and depth images of a frame are sent with the same timestamp, the one of the input image (see
  [Timestamps](#timestamps)), at the rate of the module, and only while the inference runs (not after `pause`: the
  status is then `PAUSED`, and the RGBD camera is `RGBD_SENSOR_OK_STANDBY`).
- intrinsics: the ones of the image source if it gives valid ones (focal lengths > 0: the camera, or `[RGB_INTRINSICS]`,
  see [Camera intrinsics](#camera-intrinsics)), otherwise the ones of `[DEFAULT_RGB_INTRINSICS]`. The module does not
  start without either. The depth is registered to the RGB image by construction (it is estimated from it, at its
  size), so both have the same intrinsics, without distortion, and the extrinsics are the identity.
- the module commands stay on its command port (`/yarpYoloDepth/command/rpc`).

The RGBD camera: `yarprobotinterface --context yarpYolo --from rgbedSensor.ini --rgbed_remote <name>` opens the device
and the NWS, with the ports `/rgbedSensor/rgbImage:o`, `/rgbedSensor/depthImage:o`, `/rgbedSensor/rpc:i` (see
[rgbedSensor.ini](../../app/yarpYolo/conf/rgbedSensor.ini)). Start it after the module, so that the camera has the
intrinsics as soon as its ports exist. To check the module without the device, `yarp rpc <name>/rpc:i` accepts the
commands of the interface (`getInfo`, `getRgbIntrinsics`, ...), and
[rgbedFakeSource.py](rgbedFakeSource.py) serves synthetic frames with the same interface, without a camera or a model.

### Classification (`classify`, e.g. `yolo26l-cls.pt`)
- port `/yarpYolo/classes:o` (parameter `classes_port`): the `top_k` most likely classes of the image, as a list of
  `(<label> <probability>)`, most likely first
- parameters: `top_k` (`5`)
- commands:
  - `top <k>`: number of classes streamed and drawn
  - `is <something>`: returns if "something" is among the `top_k` most likely classes of the next processed image,
    with probability >= `min_confidence`

## Applications
The yarpmanager applications in [app/yarpYolo/scripts](../../app/yarpYolo/scripts), with a USB webcam:
- [yarpYolo_webcam.xml](../../app/yarpYolo/scripts/yarpYolo_webcam.xml): the tasks on the images of the webcam;
- [yarpYolo_webcam_rgbed.xml](../../app/yarpYolo/scripts/yarpYolo_webcam_rgbed.xml): the depth estimation served as
  an RGB-ED sensor and presented as an RGBD camera by rgbedSensorDevice (see
  [Depth estimation served as an RGBD camera](#depth-estimation-served-as-an-rgbd-camera-depth-and-rgbed_sensor)),
  with viewers on the streams of the estimator and of the camera, and the checks to do in its comments;
- [yarpYolo_webcam_rgbd.xml](../../app/yarpYolo/scripts/yarpYolo_webcam_rgbd.xml): the same RGBD camera, used by a
  segmentation with positions through an `RGBDSensor_nwc_yarp` client.

## Code structure
`yarpYolo.py` loads the model and runs the module class of its task (`model.task`), from the
[yarpyolo](yarpyolo) package:
- [base.py](yarpyolo/base.py): `YarpYoloBase`, common to all the tasks: model loading, inference parameters, class
  names and the commands about them (`info`, `labels`, `set_conf`). It derives from `ImageModuleBase`
  ([imageModule/base.py](imageModule/base.py)), which has the parts that do not depend on ultralytics: image
  backend, ports, update loop, timestamps and the `help`, `pause` and `resume` commands. `ImageModuleBase` calls
  `infer(frame)` on each frame; `YarpYoloBase.infer()` runs the model and passes its result to `process()`.
  Other modules use `ImageModuleBase` in their own environment, without ultralytics (e.g.
  [yarpSamurai](../yarpSamurai));
- [detect.py](yarpyolo/detect.py): `YarpYoloDetect`, object detection;
- [segment.py](yarpyolo/segment.py), [pose.py](yarpyolo/pose.py), [obb.py](yarpyolo/obb.py): derived from
  `YarpYoloDetect`, so that their modules keep the detection port and commands;
- [segment_positions.py](yarpyolo/segment_positions.py): `YarpYoloSegmentPositions`, derived from `YarpYoloSegment`,
  run instead of it with `positions`. The computation of the positions, the `positions:o` port, their drawing and the
  `draw_positions` command are in [imageModule/positions.py](imageModule/positions.py) (`object_position()`,
  `mask_position()`, `PositionsMixin`), shared with yarpSamurai;
- [classify.py](yarpyolo/classify.py), [semantic.py](yarpyolo/semantic.py), [depth.py](yarpyolo/depth.py):
  `YarpYoloClassify`, `YarpYoloSemantic`, `YarpYoloDepth`;
- [depth_nws.py](yarpyolo/depth_nws.py): `YarpYoloDepthNws`, derived from `YarpYoloDepth`, run instead of it with
  `[RGBED_SENSOR]`. The server of the RGBEDSensorRPC interface is in
  [imageModule/rgbed_server.py](imageModule/rgbed_server.py) (`RGBEDSensorServer`), usable by any Python estimator.

A task module derives from `YarpYoloBase` (or from another task module), opens its ports in `open_ports()`,
publishes the inference result and draws it in `process()`, and adds its RPC commands to `COMMANDS`;
it is then registered in `MODULES` in [yarpyolo/\_\_init\_\_.py](yarpyolo/__init__.py) (or in `POSITION_MODULES`,
for the module of a task run with `positions`, or in `RGBED_SENSOR_MODULES`, with `[RGBED_SENSOR]`).
