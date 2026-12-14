/*
 * Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)
 * All Rights Reserved.
 */

// End-to-end test of rgbedSensorDevice: an RGBDSensor_nwc_yarp client of the RGBDSensor_nws_yarp attached to the device
// (see run_e2e.sh, which starts everything).
//
//   rgbedSensorDevice_e2e <prefix> check <estimator>
//       every IRGBDSensor method against the values of rgbedFakeSource.py (default parameters), through the client;
//       and the pairing of the frames on an rgbedSensorDevice opened here, client of <estimator>: exit 0 if all pass
//   rgbedSensorDevice_e2e <prefix> wait-status <status> <timeout>
//       waits until the status of the sensor is <status> (an IRGBDSensor::RGBDSensor_status): exit 0 if it is
//       reached within <timeout> seconds

#include <yarp/dev/IFrameGrabberControls.h>
#include <yarp/dev/IRGBDSensor.h>
#include <yarp/dev/PolyDriver.h>
#include <yarp/os/Network.h>
#include <yarp/os/Property.h>
#include <yarp/os/Time.h>
#include <yarp/sig/Matrix.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>

using namespace yarp::dev;
using namespace yarp::os;
using namespace yarp::sig;

namespace {

int failures = 0;

void check(bool ok, const std::string& what)
{
    std::printf("%s %s\n", ok ? "[ OK ]" : "[FAIL]", what.c_str());
    if (!ok) {
        failures++;
    }
}

std::string str(double x)
{
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%g", x);
    return buf;
}

// the parameters of rgbedFakeSource.py (defaults)
constexpr int W = 640;
constexpr int H = 480;
constexpr double F = 554.0;
constexpr double NEAR = 0.5;
constexpr double FAR = 3.0;

/**
 * Reads 20 frames: RGB and depth of the same frame, stamps advancing, the values of the fake source.
 * exact: every RGB image with its depth image. RGBDSensor_nwc_yarp reads the two streams independently, so its
 * getImages() can return the RGB image of a frame with the depth of the previous one: not exact.
 */
void checkFrames(IRGBDSensor* sensor, const std::string& name, bool exact)
{
    FlexImage rgb;
    ImageOf<PixelFloat> depth;
    Stamp rgbStamp;
    Stamp depthStamp;
    double last = 0;
    int frames = 0;
    int paired = 0;
    int advancing = 0;
    int values = 0;
    const int N = 20;
    for (int i = 0; i < N; i++) {
        Time::delay(0.05);   // the source is at 30 Hz: a new frame at almost every read
        if (!sensor->getImages(rgb, depth, &rgbStamp, &depthStamp)) {
            continue;
        }
        frames++;
        advancing += (rgbStamp.getTime() > last);
        last = rgbStamp.getTime();
        if (rgb.getPixelCode() != VOCAB_PIXEL_RGB || rgb.width() != W || rgb.height() != H || depth.width() != W ||
            depth.height() != H) {
            continue;
        }
        // RGB: red = (column + 4 * count) % 256, with count the one of the stamp of the RGB image
        const auto* px = reinterpret_cast<const PixelRgb*>(rgb.getPixelAddress(5, 5));
        const bool rgbOk = px->r == (5 + 4 * rgbStamp.getCount()) % 256;
        // depth: a plane from NEAR (left) to FAR (right), 0 in the top-left 10x10, the count in the top-right pixel
        const double plane = NEAR + 20.0 / (W - 1) * (FAR - NEAR);
        const bool depthOk = depth.pixel(0, 0) == 0 && std::abs(depth.pixel(20, 5) - plane) < 1e-5 &&
                             std::abs(depth.pixel(W - 1, H - 1) - FAR) < 1e-5;
        const double marker = NEAR + (rgbStamp.getCount() % 100) / 100.0 * (FAR - NEAR);
        // the depth image of the frame of the RGB image, with the same stamp
        paired += (std::abs(depth.pixel(W - 1, 0) - marker) < 1e-5 && rgbStamp.getCount() == depthStamp.getCount() &&
                   rgbStamp.getTime() == depthStamp.getTime());
        values += (rgbOk && depthOk);
    }
    const std::string of = "/" + std::to_string(frames);
    check(frames == N, name + ": frames read " + std::to_string(frames) + "/" + std::to_string(N));
    check(exact ? paired == frames : paired >= frames - 4,
          name + ": RGB and depth of the same frame " + std::to_string(paired) + of +
                  (exact ? "" : " (the client reads the streams independently: a few mismatches allowed)"));
    check(advancing >= frames - 2, name + ": stamps advancing " + std::to_string(advancing) + of);
    check(values == frames, name + ": pixel values of the source " + std::to_string(values) + of);
}

/** The pairing of the frames on an rgbedSensorDevice opened here, without the NWS. */
void checkDevice(const std::string& estimator)
{
    Property config;
    config.put("device", "rgbedSensorDevice");
    config.put("remote", estimator);
    config.put("local", "/rgbedSensorDevice_e2e/device");
    PolyDriver driver;
    if (!driver.open(config)) {
        check(false, "open an rgbedSensorDevice, client of " + estimator);
        return;
    }
    IRGBDSensor* sensor = nullptr;
    driver.view(sensor);
    IRGBDSensor::RGBDSensor_status status = IRGBDSensor::RGBD_SENSOR_NOT_READY;
    for (int i = 0; i < 50 && status != IRGBDSensor::RGBD_SENSOR_OK_IN_USE; i++) {
        sensor->getSensorStatus(status);
        Time::delay(0.1);
    }
    check(status == IRGBDSensor::RGBD_SENSOR_OK_IN_USE, "rgbedSensorDevice: status OK_IN_USE");
    checkFrames(sensor, "rgbedSensorDevice", true);
    driver.close();
}

int runChecks(IRGBDSensor* sensor, IFrameGrabberControls* controls, const std::string& estimator)
{
    IRGBDSensor::RGBDSensor_status status = IRGBDSensor::RGBD_SENSOR_NOT_READY;
    for (int i = 0; i < 50 && status != IRGBDSensor::RGBD_SENSOR_OK_IN_USE; i++) {
        sensor->getSensorStatus(status);
        Time::delay(0.1);
    }
    check(status == IRGBDSensor::RGBD_SENSOR_OK_IN_USE, "status OK_IN_USE (" + std::to_string(status) + ")");

    int w = 0;
    int h = 0;
    // every condition is evaluated before its message: the order of evaluation of the arguments is unspecified
    bool ok = sensor->getRgbResolution(w, h) && w == W && h == H;
    check(ok, "RGB resolution " + std::to_string(w) + "x" + std::to_string(h));
    ok = sensor->getDepthResolution(w, h) && w == W && h == H;
    check(ok, "depth resolution " + std::to_string(w) + "x" + std::to_string(h));
    check(sensor->getRgbWidth() == W && sensor->getDepthHeight() == H, "getRgbWidth, getDepthHeight");

    Property rgbIntrinsics;
    Property depthIntrinsics;
    ok = sensor->getRgbIntrinsicParam(rgbIntrinsics) && rgbIntrinsics.find("focalLengthX").asFloat64() == F &&
         rgbIntrinsics.find("principalPointX").asFloat64() == W / 2.0 &&
         rgbIntrinsics.find("principalPointY").asFloat64() == H / 2.0 &&
         rgbIntrinsics.find("distortionModel").asString() == "none";
    check(ok, "RGB intrinsics " + rgbIntrinsics.toString());
    ok = sensor->getDepthIntrinsicParam(depthIntrinsics) && depthIntrinsics.find("focalLengthY").asFloat64() == F;
    check(ok, "depth intrinsics " + depthIntrinsics.toString());

    double hfov = 0;
    double vfov = 0;
    const double expectedH = 2 * std::atan2(W, 2 * F) * 180 / M_PI;
    const double expectedV = 2 * std::atan2(H, 2 * F) * 180 / M_PI;
    ok = sensor->getRgbFOV(hfov, vfov) && std::abs(hfov - expectedH) < 1e-9 && std::abs(vfov - expectedV) < 1e-9;
    check(ok, "RGB FOV " + str(hfov) + " " + str(vfov) + " (expected " + str(expectedH) + " " + str(expectedV) + ")");

    Matrix extrinsics;
    bool identity = sensor->getExtrinsicParam(extrinsics) && extrinsics.rows() == 4 && extrinsics.cols() == 4;
    for (size_t r = 0; identity && r < 4; r++) {
        for (size_t c = 0; c < 4; c++) {
            identity = identity && extrinsics(r, c) == (r == c ? 1.0 : 0.0);
        }
    }
    check(identity, "extrinsics: identity");

    double nearPlane = 0;
    double farPlane = 0;
    ok = sensor->getDepthClipPlanes(nearPlane, farPlane) && nearPlane == NEAR && farPlane == FAR;
    check(ok, "clip planes " + str(nearPlane) + " " + str(farPlane));
    bool mirror = true;
    check(sensor->getRgbMirroring(mirror) && !mirror, "no mirroring");
    check(!sensor->setRgbResolution(320, 240), "setRgbResolution refused");
    double accuracy = 0;
    check(!sensor->getDepthAccuracy(accuracy), "getDepthAccuracy not implemented");

    CameraDescriptor camera;
    ok = controls != nullptr && controls->getCameraDescription(camera) &&
         camera.deviceDescription.find("rgbedFakeSource") != std::string::npos;
    check(ok, "camera description '" + camera.deviceDescription + "'");

    checkFrames(sensor, "RGBDSensor_nwc_yarp", false);
    checkDevice(estimator);

    std::printf("%d failures\n", failures);
    return failures == 0 ? 0 : 1;
}

int waitStatus(IRGBDSensor* sensor, int expected, double timeout)
{
    IRGBDSensor::RGBDSensor_status status = IRGBDSensor::RGBD_SENSOR_NOT_READY;
    const double start = Time::now();
    do {
        sensor->getSensorStatus(status);
        if (status == expected) {
            std::printf("[ OK ] status %d after %.1f s\n", expected, Time::now() - start);
            return 0;
        }
        Time::delay(0.1);
    } while (Time::now() - start < timeout);
    std::printf("[FAIL] status %d, expected %d within %g s\n", static_cast<int>(status), expected, timeout);
    return 1;
}

} // namespace

int main(int argc, char** argv)
{
    if (argc < 3) {
        std::printf("usage: %s <prefix> check <estimator> | wait-status <status> <timeout>\n", argv[0]);
        return 2;
    }
    Network yarp;
    const std::string prefix = argv[1];
    const std::string mode = argv[2];

    Property config;
    config.put("device", "RGBDSensor_nwc_yarp");
    config.put("localImagePort", "/rgbedSensorDevice_e2e/rgbImage:i");
    config.put("localDepthPort", "/rgbedSensorDevice_e2e/depthImage:i");
    config.put("localRpcPort", "/rgbedSensorDevice_e2e/rpc:o");
    config.put("remoteImagePort", prefix + "/rgbImage:o");
    config.put("remoteDepthPort", prefix + "/depthImage:o");
    config.put("remoteRpcPort", prefix + "/rpc:i");
    config.put("ImageCarrier", "fast_tcp");
    config.put("DepthCarrier", "fast_tcp");
    PolyDriver driver;
    if (!driver.open(config)) {
        std::printf("[FAIL] cannot open the RGBDSensor_nwc_yarp client of %s\n", prefix.c_str());
        return 2;
    }
    IRGBDSensor* sensor = nullptr;
    IFrameGrabberControls* controls = nullptr;
    driver.view(sensor);
    driver.view(controls);

    int result = 2;
    if (mode == "check" && argc > 3) {
        result = runChecks(sensor, controls, argv[3]);
    } else if (mode == "wait-status" && argc > 4) {
        result = waitStatus(sensor, std::atoi(argv[3]), std::atof(argv[4]));
    } else {
        std::printf("unknown mode %s\n", mode.c_str());
    }
    driver.close();
    return result;
}
