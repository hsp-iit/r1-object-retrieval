/*
 * RGBEDSensorRPC: the RPC interface of an RGB-ED sensor (RGB + Estimated Depth), a source of RGB images with a depth
 * map estimated from each of them (e.g. by a monocular depth network).
 *
 * The server is the estimator; the client is the rgbedSensorDevice, which presents the source as a
 * yarp::dev::IRGBDSensor. The images are streamed on two ports, the metadata is read with this service. See
 * README.md (next to this file) for the ports and the rules of the streams, which are part of the interface.
 *
 * Every reply starts with a yarp::dev::ReturnValue (ret): ok, or why the command failed. A reply that is lost or
 * malformed leaves it uninitialized in the client, so a failure is never mistaken for an answer. The other fields are
 * plain values (no yarp::os::Property, yarp::sig::Matrix, ...), so that a server can be written in any language that
 * can write YARP's wire format; only getFrame() carries YARP images and stamps.
 */

// Increase on every change of this file: the client refuses a server with another version.
const i16 protocol_version = 1

// ---------------------------------------------------------------
// YARP types
// ---------------------------------------------------------------

struct yReturnValue {
} (
  yarp.name = "yarp::dev::ReturnValue"
  yarp.includefile = "yarp/dev/ReturnValue.h"
)

struct yStamp {
} (
  yarp.name = "yarp::os::Stamp"
  yarp.includefile = "yarp/os/Stamp.h"
)

struct yImageRgb {
} (
  yarp.name = "yarp::sig::ImageOf<yarp::sig::PixelRgb>"
  yarp.includefile = "yarp/sig/Image.h"
)

struct yImageFloat {
} (
  yarp.name = "yarp::sig::ImageOf<yarp::sig::PixelFloat>"
  yarp.includefile = "yarp/sig/Image.h"
)

// ---------------------------------------------------------------
// Types of the interface
// ---------------------------------------------------------------

enum RGBEDSensorStatus {
  RGBED_NOT_READY = 0,   // no frame yet (the size of the images is not known)
  RGBED_STREAMING = 1,   // the frames are being streamed
  RGBED_PAUSED = 2       // the source is paused: no new frames, the last one is still served by getFrame()
}

enum RGBEDDistortionModel {
  RGBED_DISTORTION_NONE = 0,   // rectilinear images: no distortion
  RGBED_PLUMB_BOB = 1          // plumb bob (radial k1 k2 k3, tangential t1 t2)
}

struct RGBEDSensorInfo {
  1: string description;          // what produces the depth, for humans (e.g. "yarpYolo, yolo26l-depth.pt")
  2: i32 width;                   // size of the images (RGB and depth are the same size); 0 before the first frame
  3: i32 height;
  4: RGBEDSensorStatus status;
}

/** The intrinsic parameters of a camera, as yarp::sig::IntrinsicParams, for the size of the streamed images. */
struct RGBEDIntrinsics {
  1: double focalLengthX;         // pixels
  2: double focalLengthY;         // pixels
  3: double principalPointX;      // pixels, from the left edge
  4: double principalPointY;      // pixels, from the top edge
  5: double physFocalLength;      // m; 0 if unknown
  6: RGBEDDistortionModel distortionModel;
  7: double k1;                   // the distortion coefficients: 0 with RGBED_DISTORTION_NONE
  8: double k2;
  9: double t1;
  10: double t2;
  11: double k3;
}

// ---------------------------------------------------------------
// Replies
// ---------------------------------------------------------------

struct RGBEDReturn_getInfo {
  1: yReturnValue ret;
  2: RGBEDSensorInfo info;
}

struct RGBEDReturn_getIntrinsics {
  1: yReturnValue ret;
  2: RGBEDIntrinsics intrinsics;
}

/** The pose of the depth camera in the RGB camera frame, as a 4x4 homogeneous matrix. */
struct RGBEDReturn_getExtrinsics {
  1: yReturnValue ret;
  2: list<double> matrix;         // 16 values, row-major; the identity when the depth is estimated from the RGB image
}

/** The range of the valid depth values. */
struct RGBEDReturn_getDepthRange {
  1: yReturnValue ret;
  2: double nearPlane;            // m; 0 if unknown
  3: double farPlane;             // m; 0 if unknown
}

/** The last frame of the source: the same images and stamp that were streamed. */
struct RGBEDReturn_getFrame {
  1: yReturnValue ret;            // not_ready before the first frame (the other fields are then empty)
  2: yImageRgb rgb;
  3: yImageFloat depth;           // m, the same size as rgb, registered to it; 0 = invalid
  4: yStamp stamp;                // the envelope of the streamed images
}

// ---------------------------------------------------------------
// Service
// ---------------------------------------------------------------

service RGBEDSensorRPC
{
  /** Description, size of the images and status of the source. */
  RGBEDReturn_getInfo getInfo();

  /** Intrinsic parameters of the RGB images. */
  RGBEDReturn_getIntrinsics getRgbIntrinsics();

  /** Intrinsic parameters of the depth images (the RGB ones when the depth is registered to the RGB image). */
  RGBEDReturn_getIntrinsics getDepthIntrinsics();

  /** Pose of the depth camera in the RGB camera frame. */
  RGBEDReturn_getExtrinsics getExtrinsics();

  /** Range of the valid depth values. */
  RGBEDReturn_getDepthRange getDepthRange();

  /**
   * The last frame, by RPC: slower than the streams (two full images in the reply), for the clients that cannot
   * use them.
   */
  RGBEDReturn_getFrame getFrame();
}
