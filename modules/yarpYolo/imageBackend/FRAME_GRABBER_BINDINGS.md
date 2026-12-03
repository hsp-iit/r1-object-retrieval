# FrameGrabberBackend and the YARP Python bindings

`FrameGrabberBackend` ([frameGrabberBackend.py](frameGrabberBackend.py)) gets the RGB images and the camera
intrinsics from a `FrameGrabber_nws_yarp` server by speaking its protocol: an image port connected to the
server stream port, and the `getRgbIntrinsicParamRPC` command sent to its RPC port. The natural way would be
to open a `FrameGrabber_nwc_yarp` client, as `RGBDClientBackend` opens an `RGBDSensor_nwc_yarp`, but the
YARP Python bindings cannot use it. This file lists what the bindings lack, the changes that would fix them,
and how to change the backend after the fix.

Checked with YARP 4.0 (`yarp-4.0` branch, bindings built with SWIG 4.4).

## What the bindings lack

The device opens and connects from Python, but:

1. **No images.** `PolyDriver.viewIFrameGrabberImage()` returns an opaque `SwigPyObject` (type
   `yarp::dev::IFrameGrabberOf<yarp::sig::ImageOf<yarp::sig::PixelRgb>> *`) with no methods.
   `IFrameGrabberImage` is a C++ alias (`using IFrameGrabberImage = IFrameGrabberOf<ImageOf<PixelRgb>>` in
   `yarp/dev/IFrameGrabberImage.h`) of a class template, and `bindings/yarp.i` has no `%template` that
   instantiates it, so SWIG generates no proxy class for it.
2. **No intrinsics.** `yarp/dev/IRgbVisualParams.h` is not `%include`d, so `IRgbVisualParams` is not
   wrapped: no `viewIRgbVisualParams()`, and the classes that derive from it (e.g. `IRGBDSensor`) lack its
   methods (`getRgbIntrinsicParam()`, `getRgbWidth()`, ...). `yarp.IntrinsicParams` is missing too: its
   headers are in `yarp_sig.i`, not in `yarp.i`, from which the Python module is built.
3. **No stamps.** `yarp/dev/IPreciselyTimed.h` is not `%include`d: no `viewIPreciselyTimed()`, so the stamp
   of the last image (`getLastInputStamp()`) cannot be read. Without it, a new image cannot be told apart
   from the last one (the client returns the last image received), and the output cannot carry the stamp
   of the input.

## Changes to `bindings/yarp.i`

Not tested: SWIG may need more (e.g. `%ignore` of methods with arguments it cannot convert, such as
`getImageCrop()` with its `std::vector<std::pair<int, int>>`, or `getRgbSupportedConfigurations()`).

1. With the other `yarp/sig` headers, the intrinsics (before `IRgbVisualParams.h`):
   ```swig
   %include <yarp/sig/IntrinsicParamsData.h>
   %include <yarp/sig/IntrinsicParams.h>
   ```
2. With the other `yarp/dev` headers, the two interfaces, before `IRGBDSensor.h` so that it inherits the
   methods of `IRgbVisualParams`:
   ```swig
   %include <yarp/dev/IPreciselyTimed.h>
   %include <yarp/dev/IRgbVisualParams.h>
   ```
3. After `%include <yarp/dev/IFrameGrabberImage.h>`, the template instances:
   ```swig
   %template(IFrameGrabberImage) yarp::dev::IFrameGrabberOf<yarp::sig::ImageOf<yarp::sig::PixelRgb>>;
   %template(IFrameGrabberImageRaw) yarp::dev::IFrameGrabberOf<yarp::sig::ImageOf<yarp::sig::PixelMono>>;
   ```
   `viewIFrameGrabberImage()` then returns an `IFrameGrabberImage` with `getImage(yarp.ImageRgb)`.
4. In `%extend yarp::dev::PolyDriver`, the views:
   ```swig
   CAST_POLYDRIVER_TO_INTERFACE(IRgbVisualParams)
   CAST_POLYDRIVER_TO_INTERFACE(IPreciselyTimed)
   ```

The other `IFrameGrabberOf` instances (`ImageOf<PixelFloat>`, `FlexImage`) and `IDepthVisualParams` can be
added in the same way, if needed.

Check, with a fake frame grabber (`yarpdev --device deviceBundler --wrapper_device frameGrabber_nws_yarp
--attached_device fakeFrameGrabber --name /grabber`):
```python
import yarp
yarp.Network.init()
prop = yarp.Property()
prop.put('device', 'frameGrabber_nwc_yarp'); prop.put('remote', '/grabber'); prop.put('local', '/test/grabber')
driver = yarp.PolyDriver(); assert driver.open(prop)
img, intrinsics = yarp.ImageRgb(), yarp.IntrinsicParams()
print(driver.viewIFrameGrabberImage().getImage(img), img.width(), img.height())
print(driver.viewIPreciselyTimed().getLastInputStamp().getTime())
print(driver.viewIRgbVisualParams().getRgbIntrinsicParam(intrinsics), intrinsics.focalLengthX)
```
The methods return a `yarp.ReturnValue`, which is true on success in Python.

## Changing the backend after the fix

The configuration does not change: the keys of `[FRAME_GRABBER_NWC]` (`remote`, `local`, `carrier`) are
already the ones of `FrameGrabber_nwc_yarp`, and the device opens the same ports (`<local>` for the images,
`<local>/rpc_client` for the RPC). In [frameGrabberBackend.py](frameGrabberBackend.py), as in
[rgbdClientBackend.py](rgbdClientBackend.py):

1. `initialize_inputs()`: open a `yarp.PolyDriver` with the group as `yarp.Property` (`device` defaults to
   `frameGrabber_nwc_yarp`), instead of the image port and its connection; keep the views
   `viewIFrameGrabberImage()`, `viewIPreciselyTimed()` and `viewIRgbVisualParams()`, and fail if one is
   `None`. Intrinsics: `[RGB_INTRINSICS]` if any, otherwise `getRgbIntrinsicParam(yarp.IntrinsicParams())`
   and `Intrinsics(p.focalLengthX, p.focalLengthY, p.principalPointX, p.principalPointY)`.
2. `get_images()` (now inherited from `RGBStreamBackend`, which reads the port): `getImage()` into a buffer
   of the backend and `getLastInputStamp()`; raise `FrameNotAvailableError` if it fails (nothing received
   yet) or if the stamp is the one of the previous frame (the client returns the last image received, as
   in `RGBDClientBackend.get_images()`); return `YarpFrame(rgb=buffer, stamp=stamp)`.
3. `close()`: close the driver, then `super().close()` for the output port.
4. Remove the TODO of the class docstring and this file. `query_rgb_intrinsics()` in
   [backendUtils.py](backendUtils.py) can go as well: `RGBDClientBackend` can then call
   `getRgbIntrinsicParam()` on its `IRGBDSensor`, which inherits it from `IRgbVisualParams`.
