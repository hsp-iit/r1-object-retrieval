# rgbedSensorDevice

An **RGB-ED sensor** (RGB + Estimated Depth) as a `yarp::dev::IRGBDSensor`: the device is the client of a depth
estimator that serves the [RGBEDSensorRPC](../../interfaces/RGBEDSensorRPC/README.md) interface (e.g. yarpYolo with a
depth model). Attached to an `RGBDSensor_nws_yarp`, it makes the estimator look like an RGBD camera to every
`RGBDSensor_nwc_yarp` client.

```
camera ──► estimator ──► rgbedSensorDevice ──► RGBDSensor_nws_yarp ──► RGBDSensor_nwc_yarp clients
           (RGBEDSensorRPC)    (IRGBDSensor)
```

The estimator can be replaced by any other server of RGBEDSensorRPC (see
[rgbedFakeSource.py](../../modules/yarpYolo/rgbedFakeSource.py) for the smallest one) without changing the device.

## Parameters

| parameter | type | default | description |
|---|---|---|---|
| `remote` | string | required | prefix of the ports of the estimator: `<remote>/rgbImage:o`, `<remote>/depthImage:o`, `<remote>/rpc:i` |
| `local` | string | `/rgbedSensorDevice` | prefix of the local ports: `<local>/rgbImage:i`, `<local>/depthImage:i`, `<local>/rpc:o` |
| `carrier` | string | `fast_tcp` | carrier of the image streams (e.g. `shmem` on the same machine) |
| `frame_timeout` | double | `1.0` | s without a new frame before the status is `RGBD_SENSOR_TIMEOUT` (`RGBD_SENSOR_OK_STANDBY` if the estimator is paused) |
| `rpc_timeout` | double | `5.0` | s before an RPC command to the estimator fails |
| `check_period` | double | `0.5` | s between the checks of the connection |

The parameters are defined in [RGBEDSensorDevice_params.md](RGBEDSensorDevice_params.md), from which
`yarpDeviceParamParserGenerator` generates the parser: after changing them, configure with
`ALLOW_DEVICE_PARAM_PARSER_GENERATION=ON`.

## Behaviour

- **Connection.** The device can be opened before the estimator: a thread connects to it when it is available
  (checking `protocol_version`), and connects again from scratch if it is closed and restarted, so the estimator can
  be restarted (e.g. to change the model) without restarting the device.
- **Frames.** The RGB and depth images of the estimator are paired by stamp: `getImages()` returns the last pair,
  with the same stamp on both. The NWS publishes a frame only once (it skips a stamp that did not change), so it can
  run faster than the estimator.
- **Status** (`getSensorStatus()`, read by the NWS at every cycle, without RPC):

  | state | status |
  |---|---|
  | not connected, or no frame since the connection | `RGBD_SENSOR_NOT_READY` |
  | a frame in the last `frame_timeout` s | `RGBD_SENSOR_OK_IN_USE` |
  | no frame, estimator paused | `RGBD_SENSOR_OK_STANDBY` |
  | no frame, estimator not paused | `RGBD_SENSOR_TIMEOUT` |

- **Metadata.** Resolution (the one of the last frame), intrinsics, extrinsics and clip planes (`getDepthRange` of the
  estimator; not implemented if it does not know them) come from the estimator, read when the device connects and
  again when the size of the images changes. The FOV is computed from the intrinsics and the resolution.
- **Not implemented**: every `set` method (the estimator has no camera settings), `getDepthAccuracy`,
  `getRgbSupportedConfigurations`. `IFrameGrabberControls` gives the description of the estimator
  (`getCameraDescription`) and no features. Mirroring is always false.

## Usage

With `yarprobotinterface`: [rgbedSensor.xml](../../app/yarpYolo/conf/robotInterface/rgbedSensor.xml) (run with `yarprobotinterface --context yarpYolo --from rgbedSensor.ini`) opens the device and an
`RGBDSensor_nws_yarp` attached to it:

```xml
<device name="rgbed" type="rgbedSensorDevice">
    <param extern-name="rgbed_remote" name="remote">/yarpYoloDepthNws/RGBED</param>
    <param extern-name="rgbed_local" name="local">/rgbedSensor/estimator</param>
</device>
<device name="rgbedNws" type="RGBDSensor_nws_yarp">
    <param extern-name="rgbd_name" name="name">/rgbedSensor</param>
    <param name="period">0.01</param>
    <action phase="startup" level="5" type="attach">
        <paramlist name="networks"><elem name="subdevice">rgbed</elem></paramlist>
    </action>
    <action phase="shutdown" level="5" type="detach" />
</device>
```

A client then opens an `RGBDSensor_nwc_yarp` with `remoteImagePort /rgbedSensor/rgbImage:o`,
`remoteDepthPort /rgbedSensor/depthImage:o`, `remoteRpcPort /rgbedSensor/rpc:i`.

The device is found by YARP if `YARP_DATA_DIRS` contains `<build or install>/share/R1_OBJECT_RETRIEVAL` (check with
`yarpdev --list | grep rgbed`).

## Tests

An end-to-end test runs the device, an `RGBDSensor_nws_yarp` and an `RGBDSensor_nwc_yarp` client against
[rgbedFakeSource.py](../../modules/yarpYolo/rgbedFakeSource.py) and [scripted_source.py](tests/scripted_source.py), on a
private YARP name server (the YARP network in use is not touched):

```sh
cmake -DBUILD_TESTING=ON .   # in the build directory
make rgbedSensorDevice rgbedSensorDevice_e2e
PYTHON=<python with the YARP bindings, numpy, OpenCV> ctest -R rgbedSensorDevice -V
```

It checks every `IRGBDSensor` method against the values of the fake source, that each depth image is paired with its
RGB image (exactly on the device; through `RGBDSensor_nwc_yarp`, which reads the two streams independently, a few
mismatches are allowed), and the status with the device started before the estimator, the estimator closed,
restarted, paused and stalled. See [run_e2e.sh](tests/run_e2e.sh). On a failure, the logs of every process are kept
in the directory it prints.

**Note** (YARP 4.0): `RGBDSensor_nws_yarp` keeps the stamp of the last frame it published in a `static` variable, shared
by all its instances in a process: run one per process, or the NWS drop each other's frames.
