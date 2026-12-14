# RGBEDSensorRPC: the interface of an RGB-ED sensor

An **RGB-ED sensor** (RGB + Estimated Depth) is a source of RGB images with a depth map estimated from each of them, for
example by a monocular depth network. The interface separates the **estimator**, which produces the images, from the
**rgbedSensorDevice**, a YARP device that presents any estimator as a `yarp::dev::IRGBDSensor`. Attached to an
`RGBDSensor_nws_yarp`, it makes the estimator look like an RGBD camera to every `RGBDSensor_nwc_yarp` client.

```
camera ──► estimator (e.g. yarpYolo depth) ──► rgbedSensorDevice ──► RGBDSensor_nws_yarp ──► RGBD clients
              serves this interface             client of this interface
```

A new estimator only has to serve this interface: the device and the applications do not change.

The interface has two parts: the **streams**, which carry the images, and the **RPC service**
[RGBEDSensorRPC.thrift](RGBEDSensorRPC.thrift), which carries the metadata (and the last frame, on request).

## Ports

An estimator opens three ports, all with the same prefix (`<prefix>`, chosen by its configuration):

| port | direction | type | contents |
|---|---|---|---|
| `<prefix>/rgbImage:o` | out | `yarp::sig::ImageOf<PixelRgb>` | the RGB image of each frame |
| `<prefix>/depthImage:o` | out | `yarp::sig::ImageOf<PixelFloat>` | the depth estimated from it |
| `<prefix>/rpc:i` | in | `RGBEDSensorRPC` | the RPC service |

## Rules of the streams

These rules are part of the interface: a client relies on them.

1. **One frame, one stamp.** The RGB and the depth image of a frame are written with the same envelope
   (`yarp::os::Stamp`), the depth image after the RGB one. A client pairs them by stamp.
2. **The RGB image is the one the depth was estimated from**, unchanged: the estimator forwards it, so that the client
   never pairs a depth map with another camera frame.
3. **Registered depth.** The depth image has the size of the RGB image and is registered to it pixel by pixel:
   the depth of RGB pixel `(u, v)` is depth pixel `(u, v)`. So `getDepthIntrinsics()` returns the RGB intrinsics and
   `getExtrinsics()` the identity, unless an estimator states otherwise.
4. **Units.** Depth in meters, as `float`; `0` marks an invalid pixel (no `NaN`, no negative values).
5. **Stamps increase.** Each frame has a stamp with a later time than the previous one: a frame whose stamp did not
   change is not a new frame.
6. **Size.** The size of the images can change while running (e.g. a new camera resolution): `getInfo()` then returns
   the new size, and the intrinsics are the ones of the new size.

## RPC service

See [RGBEDSensorRPC.thrift](RGBEDSensorRPC.thrift) for the types and the meaning of every field.

Every reply starts with a `yarp::dev::ReturnValue` (`ret`): `ok`, or the reason of the failure. A lost or malformed
reply leaves it uninitialized in the client: check it before using the other fields.

| command | reply (after `ret`) |
|---|---|
| `getInfo` | description, `width`, `height` (0 before the first frame), `status` (`NOT_READY`, `STREAMING`, `PAUSED`) |
| `getRgbIntrinsics` | intrinsics of the RGB images, for their current size |
| `getDepthIntrinsics` | intrinsics of the depth images |
| `getExtrinsics` | pose of the depth camera in the RGB camera frame, 4x4 row-major |
| `getDepthRange` | `nearPlane`, `farPlane` of the valid depth [m], 0 if unknown |
| `getFrame` | the last frame (RGB, depth, stamp; `ret` is `not_ready` before the first one): slower than the streams |
| `getRemoteProtocolVersion` | added by `yarpidl_thrift`: the client refuses a server with another `protocol_version` |

The intrinsics are always available, also before the first frame: an estimator that does not know them must not start.

**Every change of the thrift file increases `protocol_version`.**

## Writing a server

C++ servers derive from the generated `RGBEDSensorRPC` class. A server in another language writes the replies itself,
in the binary format of `yarp::os::idl::WireWriter` (all values little endian `int32`/`float64`; `<TAG>` is a
`BOTTLE_TAG_*` constant of `yarp/os/Bottle.h`):

- the reply of a command: `<LIST> <n>` followed by the `n` fields of the returned struct, **flat** (a field of a
  struct type of the thrift file is inlined, without a list header: e.g. `getInfo` is `<LIST> 5`, `ret` and the 4
  fields of `RGBEDSensorInfo`);
- `ret` (`yarp::dev::ReturnValue`): `<LIST> 1 <VOCAB32> <code>`, with the vocab `ok`, or e.g. `err6` (not ready);
- `string`: `<STRING> <length> <bytes>`, without a terminator (as `ConnectionWriter::appendString`);
- `i32` and enums: `<INT32> <value>`; `double`: `<FLOAT64> <value>`;
- `list<double>`: `<LIST|FLOAT64> <n>` followed by the `n` doubles, without tags;
- images and stamps: as their own `write()` (`yarp::sig::Image`, `yarp::os::Stamp`);
- `getRemoteProtocolVersion`: `<LIST> 1` followed by 4 `int16`: `protocol_version` and the YARP major, minor and patch
  versions (`yarp::os::ApplicationNetworkProtocolVersion`).

A malformed reply makes the C++ client wait forever instead of failing: test a new server with the generated client.

In Python, [rgbed_server.py](../../modules/yarpYolo/imageModule/rgbed_server.py) implements all of this: an estimator
creates an `RGBEDSensorServer` and calls `publish(rgb, depth, stamp)` for each frame.
[rgbedFakeSource.py](../../modules/yarpYolo/rgbedFakeSource.py) is the smallest example: synthetic frames, without a
camera or a model, also useful to test the clients.
