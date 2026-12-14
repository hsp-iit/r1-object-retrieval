/*
 * Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)
 * All Rights Reserved.
 */

#include "RGBEDSensorDevice.h"

#include <cmath>

#include <yarp/os/Log.h>
#include <yarp/os/LogComponent.h>
#include <yarp/os/LogStream.h>
#include <yarp/os/Network.h>
#include <yarp/os/Time.h>
#include <yarp/sig/IntrinsicParams.h>

using namespace yarp::dev;
using namespace yarp::os;
using namespace yarp::sig;

namespace {
YARP_LOG_COMPONENT(RGBEDSENSOR, "r1.devices.rgbedSensorDevice")

/** The two stamps are the envelope of the same frame. */
bool sameFrame(const Stamp& a, const Stamp& b)
{
    return a.getCount() == b.getCount() && std::abs(a.getTime() - b.getTime()) < 1e-6;
}

ReturnValue notImplemented()
{
    return ReturnValue_error_not_implemented_by_device;
}
} // namespace

RGBEDSensorDevice::RGBEDSensorDevice() :
        PeriodicThread(0.5),
        m_rgbPort(*this),
        m_depthPort(*this)
{
    m_metadata.extrinsics.eye();
}

RGBEDSensorDevice::~RGBEDSensorDevice()
{
    close();
}

// ---------------------------------------------------------------- DeviceDriver

bool RGBEDSensorDevice::open(Searchable& config)
{
    if (!parseParams(config)) {
        yCError(RGBEDSENSOR) << "Error in the parameters";
        return false;
    }
    if (m_frame_timeout <= 0 || m_rpc_timeout <= 0 || m_check_period <= 0) {
        yCError(RGBEDSENSOR) << "frame_timeout, rpc_timeout and check_period must be > 0";
        return false;
    }

    m_rgbPortName = m_local + "/rgbImage:i";
    m_depthPortName = m_local + "/depthImage:i";
    m_rpcPortName = m_local + "/rpc:o";
    m_rgbPort.useCallback();
    m_depthPort.useCallback();
    if (!m_rgbPort.open(m_rgbPortName) || !m_depthPort.open(m_depthPortName) || !m_rpcPort.open(m_rpcPortName)) {
        yCError(RGBEDSENSOR) << "Cannot open the ports" << m_local + "/...";
        close();
        return false;
    }
    // an RPC command to an estimator that does not answer must not block the thread of the checks forever
    m_rpcPort.setTimeout(static_cast<float>(m_rpc_timeout));
    m_rpc.yarp().attachAsClient(m_rpcPort);

    // the estimator can start after the device: the thread of the checks connects when it is available
    if (!connectToEstimator()) {
        yCInfo(RGBEDSENSOR) << "The device connects to the estimator" << m_remote << "when it is available";
    }
    setPeriod(m_check_period);
    if (!start()) {
        yCError(RGBEDSENSOR) << "Cannot start the thread of the checks of the connection";
        close();
        return false;
    }
    return true;
}

bool RGBEDSensorDevice::close()
{
    if (isRunning()) {
        stop();
    }
    disconnectFromEstimator();
    m_rgbPort.interrupt();
    m_depthPort.interrupt();
    m_rpcPort.interrupt();
    m_rgbPort.close();
    m_depthPort.close();
    m_rpcPort.close();
    return true;
}

// ---------------------------------------------------------------- connection

bool RGBEDSensorDevice::connectToEstimator()
{
    const std::string remoteRpc = m_remote + "/rpc:i";
    if (!Network::exists(remoteRpc, true)) {
        setError("estimator " + m_remote + " not available");
        return false;
    }

    if (!Network::connect(m_rpcPortName, remoteRpc, "tcp", true)) {
        setError("cannot connect to " + remoteRpc);
        return false;
    }
    if (!m_rpc.checkProtocolVersion()) {
        setError("the estimator " + m_remote + " has another version of RGBEDSensorRPC (see the log): not connected");
        Network::disconnect(m_rpcPortName, remoteRpc, true);
        return false;
    }
    Metadata metadata;
    if (!readMetadata(metadata)) {
        Network::disconnect(m_rpcPortName, remoteRpc, true);
        return false;
    }
    if (!Network::connect(m_remote + "/rgbImage:o", m_rgbPortName, m_carrier, true) ||
        !Network::connect(m_remote + "/depthImage:o", m_depthPortName, m_carrier, true)) {
        setError("cannot connect the streams of " + m_remote + " with carrier " + m_carrier);
        disconnectFromEstimator();
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(m_metadataMutex);
        m_metadata = metadata;
    }
    m_estimatorStatus = static_cast<int>(metadata.info.status);
    m_connected = true;
    {
        // the errors of the next disconnection are printed again
        std::lock_guard<std::mutex> lock(m_errorMutex);
        m_lastPrintedError.clear();
    }
    yCInfo(RGBEDSENSOR) << "Connected to the estimator" << m_remote << ":" << metadata.info.description
                        << "-" << metadata.info.width << "x" << metadata.info.height;
    return true;
}

void RGBEDSensorDevice::disconnectFromEstimator()
{
    m_connected = false;
    Network::disconnect(m_remote + "/rgbImage:o", m_rgbPortName, true);
    Network::disconnect(m_remote + "/depthImage:o", m_depthPortName, true);
    Network::disconnect(m_rpcPortName, m_remote + "/rpc:i", true);
    std::lock_guard<std::mutex> lock(m_frameMutex);
    m_unpairedRgb.clear();
    m_unpairedDepth.clear();
    m_hasFrame = false;
}

bool RGBEDSensorDevice::streamsConnected()
{
    return m_rpcPort.getOutputCount() > 0 && m_rgbPort.getInputCount() > 0 && m_depthPort.getInputCount() > 0;
}

bool RGBEDSensorDevice::readInfo(RGBEDSensorInfo& info)
{
    auto reply = m_rpc.getInfo();
    if (!reply.ret) {
        setError("getInfo failed: " + reply.ret.toString());
        return false;
    }
    info = reply.info;
    return true;
}

bool RGBEDSensorDevice::readMetadata(Metadata& metadata)
{
    if (!readInfo(metadata.info)) {
        return false;
    }
    auto rgb = m_rpc.getRgbIntrinsics();
    auto depth = m_rpc.getDepthIntrinsics();
    auto extrinsics = m_rpc.getExtrinsics();
    auto range = m_rpc.getDepthRange();
    if (!rgb.ret || !depth.ret || !extrinsics.ret || !range.ret) {
        setError("cannot read the metadata of " + m_remote + ": intrinsics " + rgb.ret.toString() + " " +
                 depth.ret.toString() + ", extrinsics " + extrinsics.ret.toString() + ", depth range " +
                 range.ret.toString());
        return false;
    }
    if (rgb.intrinsics.focalLengthX <= 0 || rgb.intrinsics.focalLengthY <= 0 ||
        depth.intrinsics.focalLengthX <= 0 || depth.intrinsics.focalLengthY <= 0) {
        setError("the estimator " + m_remote + " gives invalid intrinsics (focal lengths must be > 0)");
        return false;
    }
    if (extrinsics.matrix.size() != 16) {
        setError("the estimator " + m_remote + " gives extrinsics with " + std::to_string(extrinsics.matrix.size()) +
                 " values instead of 16");
        return false;
    }
    metadata.rgbIntrinsics = rgb.intrinsics;
    metadata.depthIntrinsics = depth.intrinsics;
    for (size_t i = 0; i < 16; i++) {
        metadata.extrinsics(i / 4, i % 4) = extrinsics.matrix[i];
    }
    metadata.nearPlane = range.nearPlane;
    metadata.farPlane = range.farPlane;
    return true;
}

void RGBEDSensorDevice::run()
{
    if (!m_connected) {
        connectToEstimator();
        return;
    }
    if (!streamsConnected()) {
        // the estimator was closed (or a connection dropped): connect again from scratch
        setError("lost the connection to the estimator " + m_remote + ": reconnecting");
        disconnectFromEstimator();
        connectToEstimator();
        return;
    }

    bool stale = false;
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        stale = !m_hasFrame || Time::now() - m_frameArrivalTime > m_frame_timeout;
    }
    if (m_sizeChanged.exchange(false)) {
        // new size of the images: new intrinsics
        Metadata metadata;
        if (readMetadata(metadata)) {
            yCInfo(RGBEDSENSOR) << "New size of the images:" << metadata.info.width << "x" << metadata.info.height;
            m_estimatorStatus = static_cast<int>(metadata.info.status);
            std::lock_guard<std::mutex> lock(m_metadataMutex);
            m_metadata = metadata;
        } else {
            m_sizeChanged = true;   // again at the next check
        }
    } else if (stale) {
        // no frames: the status of the estimator tells whether it is paused
        RGBEDSensorInfo info;
        if (readInfo(info)) {
            m_estimatorStatus = static_cast<int>(info.status);
            std::lock_guard<std::mutex> lock(m_metadataMutex);
            m_metadata.info = info;
        }
    }
}

// ---------------------------------------------------------------- streams

void RGBEDSensorDevice::onImage(const RgbImage& image, const Stamp& stamp)
{
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        m_unpairedRgb.emplace_back(stamp, image);
        if (m_unpairedRgb.size() > MAX_UNPAIRED) {
            m_unpairedRgb.pop_front();
        }
    }
    pairFrames();
}

void RGBEDSensorDevice::onImage(const DepthImage& image, const Stamp& stamp)
{
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        m_unpairedDepth.emplace_back(stamp, image);
        if (m_unpairedDepth.size() > MAX_UNPAIRED) {
            m_unpairedDepth.pop_front();
        }
    }
    pairFrames();
}

void RGBEDSensorDevice::pairFrames()
{
    int width = 0;
    int height = 0;
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        if (!pairNewest(width, height)) {
            return;
        }
    }
    if (width > 0) {
        std::lock_guard<std::mutex> lock(m_metadataMutex);
        if (width != m_metadata.info.width || height != m_metadata.info.height) {
            m_sizeChanged = true;
        }
    }
}

bool RGBEDSensorDevice::pairNewest(int& width, int& height)
{
    // the newest RGB image with its depth image
    for (auto rgb = m_unpairedRgb.rbegin(); rgb != m_unpairedRgb.rend(); ++rgb) {
        for (auto depth = m_unpairedDepth.rbegin(); depth != m_unpairedDepth.rend(); ++depth) {
            if (!sameFrame(rgb->first, depth->first)) {
                continue;
            }
            const Stamp stamp = rgb->first;
            if (rgb->second.width() != depth->second.width() || rgb->second.height() != depth->second.height()) {
                setError("RGB and depth images of different sizes in the same frame: frame dropped");
            } else if (!m_hasFrame || stamp.getTime() > m_stamp.getTime()) {
                m_rgb.copy(rgb->second);
                m_depth.copy(depth->second);
                m_stamp = stamp;
                m_hasFrame = true;
                m_frameArrivalTime = Time::now();
                width = static_cast<int>(m_rgb.width());
                height = static_cast<int>(m_rgb.height());
            }
            // the images of this frame, and the older ones, will never be paired
            auto older = [&stamp](const auto& entry) { return entry.first.getTime() <= stamp.getTime(); };
            std::erase_if(m_unpairedRgb, older);
            std::erase_if(m_unpairedDepth, older);
            return true;
        }
    }
    return false;
}

// ---------------------------------------------------------------- helpers

void RGBEDSensorDevice::setError(const std::string& message)
{
    std::lock_guard<std::mutex> lock(m_errorMutex);
    // printed once: the checks of the connection repeat the same error until the state changes
    if (message != m_lastPrintedError) {
        yCWarning(RGBEDSENSOR) << message;
        m_lastPrintedError = message;
    }
    m_lastError = message;
    m_lastErrorStamp.update();
}

ReturnValue RGBEDSensorDevice::imageSize(int& width, int& height)
{
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        if (m_hasFrame) {
            width = static_cast<int>(m_rgb.width());
            height = static_cast<int>(m_rgb.height());
            return ReturnValue_ok;
        }
    }
    // before the first frame: the size given by the estimator, if it knows it
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    width = m_metadata.info.width;
    height = m_metadata.info.height;
    return (m_connected && width > 0 && height > 0) ? ReturnValue_ok : ReturnValue_error_not_ready;
}

ReturnValue RGBEDSensorDevice::fov(const RGBEDIntrinsics& intrinsics, double& horizontalFov, double& verticalFov)
{
    int width = 0;
    int height = 0;
    auto ret = imageSize(width, height);
    if (!ret) {
        return ret;
    }
    // degrees, from the focal lengths and the size of the images
    constexpr double rad2deg = 180.0 / M_PI;
    horizontalFov = 2.0 * std::atan2(width, 2.0 * intrinsics.focalLengthX) * rad2deg;
    verticalFov = 2.0 * std::atan2(height, 2.0 * intrinsics.focalLengthY) * rad2deg;
    return ReturnValue_ok;
}

void RGBEDSensorDevice::toProperty(const RGBEDIntrinsics& intrinsics, Property& property)
{
    IntrinsicParams params;
    params.physFocalLength = intrinsics.physFocalLength;
    params.focalLengthX = intrinsics.focalLengthX;
    params.focalLengthY = intrinsics.focalLengthY;
    params.principalPointX = intrinsics.principalPointX;
    params.principalPointY = intrinsics.principalPointY;
    if (intrinsics.distortionModel == RGBED_PLUMB_BOB) {
        params.distortionModel.type = YarpDistortion::YARP_PLUMB_BOB;
        params.distortionModel.k1 = intrinsics.k1;
        params.distortionModel.k2 = intrinsics.k2;
        params.distortionModel.t1 = intrinsics.t1;
        params.distortionModel.t2 = intrinsics.t2;
        params.distortionModel.k3 = intrinsics.k3;
    } else {
        params.distortionModel.type = YarpDistortion::YARP_DISTORTION_NONE;
    }
    property.clear();
    params.toProperty(property);
}

// ---------------------------------------------------------------- IRgbVisualParams

int RGBEDSensorDevice::getRgbHeight()
{
    int width = 0;
    int height = 0;
    imageSize(width, height);
    return height;
}

int RGBEDSensorDevice::getRgbWidth()
{
    int width = 0;
    int height = 0;
    imageSize(width, height);
    return width;
}

ReturnValue RGBEDSensorDevice::getRgbSupportedConfigurations(std::vector<CameraConfig>& configurations)
{
    configurations.clear();
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getRgbResolution(int& width, int& height)
{
    return imageSize(width, height);
}

ReturnValue RGBEDSensorDevice::setRgbResolution(int, int)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getRgbFOV(double& horizontalFov, double& verticalFov)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    RGBEDIntrinsics intrinsics;
    {
        std::lock_guard<std::mutex> lock(m_metadataMutex);
        intrinsics = m_metadata.rgbIntrinsics;
    }
    return fov(intrinsics, horizontalFov, verticalFov);
}

ReturnValue RGBEDSensorDevice::setRgbFOV(double, double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getRgbIntrinsicParam(Property& intrinsic)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    toProperty(m_metadata.rgbIntrinsics, intrinsic);
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getRgbMirroring(bool& mirror)
{
    mirror = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::setRgbMirroring(bool)
{
    return notImplemented();
}

// ---------------------------------------------------------------- IDepthVisualParams

int RGBEDSensorDevice::getDepthHeight()
{
    return getRgbHeight();
}

int RGBEDSensorDevice::getDepthWidth()
{
    return getRgbWidth();
}

ReturnValue RGBEDSensorDevice::getDepthResolution(int& width, int& height)
{
    // the depth images have the size of the RGB ones (rules of RGBEDSensorRPC)
    return imageSize(width, height);
}

ReturnValue RGBEDSensorDevice::setDepthResolution(int, int)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getDepthFOV(double& horizontalFov, double& verticalFov)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    RGBEDIntrinsics intrinsics;
    {
        std::lock_guard<std::mutex> lock(m_metadataMutex);
        intrinsics = m_metadata.depthIntrinsics;
    }
    return fov(intrinsics, horizontalFov, verticalFov);
}

ReturnValue RGBEDSensorDevice::setDepthFOV(double, double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getDepthIntrinsicParam(Property& intrinsic)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    toProperty(m_metadata.depthIntrinsics, intrinsic);
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getDepthAccuracy(double& accuracy)
{
    accuracy = 0.0;
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::setDepthAccuracy(double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getDepthClipPlanes(double& nearPlane, double& farPlane)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    nearPlane = m_metadata.nearPlane;
    farPlane = m_metadata.farPlane;
    // 0 0: the estimator does not know them
    return (nearPlane > 0 || farPlane > 0) ? ReturnValue_ok : notImplemented();
}

ReturnValue RGBEDSensorDevice::setDepthClipPlanes(double, double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getDepthMirroring(bool& mirror)
{
    mirror = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::setDepthMirroring(bool)
{
    return notImplemented();
}

// ---------------------------------------------------------------- IRGBDSensor

ReturnValue RGBEDSensorDevice::getExtrinsicParam(Matrix& extrinsic)
{
    if (!m_connected) {
        return ReturnValue_error_not_ready;
    }
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    extrinsic = m_metadata.extrinsics;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getRgbImage(FlexImage& rgbImage, Stamp* timeStamp)
{
    std::lock_guard<std::mutex> lock(m_frameMutex);
    if (!m_hasFrame) {
        return ReturnValue_error_not_ready;
    }
    rgbImage.copy(m_rgb);
    if (timeStamp != nullptr) {
        *timeStamp = m_stamp;
    }
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getDepthImage(ImageOf<PixelFloat>& depthImage, Stamp* timeStamp)
{
    std::lock_guard<std::mutex> lock(m_frameMutex);
    if (!m_hasFrame) {
        return ReturnValue_error_not_ready;
    }
    depthImage.copy(m_depth);
    if (timeStamp != nullptr) {
        *timeStamp = m_stamp;
    }
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getImages(FlexImage& colorFrame, ImageOf<PixelFloat>& depthFrame, Stamp* colorStamp,
                                         Stamp* depthStamp)
{
    // the two images of the same frame: under the same lock
    std::lock_guard<std::mutex> lock(m_frameMutex);
    if (!m_hasFrame) {
        return ReturnValue_error_not_ready;
    }
    colorFrame.copy(m_rgb);
    depthFrame.copy(m_depth);
    if (colorStamp != nullptr) {
        *colorStamp = m_stamp;
    }
    if (depthStamp != nullptr) {
        *depthStamp = m_stamp;
    }
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getSensorStatus(RGBDSensor_status& status)
{
    // no RPC here: called at every cycle of the NWS
    bool hasFrame = false;
    double age = 0.0;
    {
        std::lock_guard<std::mutex> lock(m_frameMutex);
        hasFrame = m_hasFrame;
        age = Time::now() - m_frameArrivalTime;
    }
    if (!m_connected || !hasFrame) {
        status = RGBD_SENSOR_NOT_READY;
    } else if (age <= m_frame_timeout) {
        status = RGBD_SENSOR_OK_IN_USE;
    } else if (m_estimatorStatus == RGBED_PAUSED) {
        status = RGBD_SENSOR_OK_STANDBY;
    } else {
        status = RGBD_SENSOR_TIMEOUT;
    }
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::getLastErrorMsg(std::string& message, Stamp* timeStamp)
{
    std::lock_guard<std::mutex> lock(m_errorMutex);
    message = m_lastError;
    if (timeStamp != nullptr) {
        *timeStamp = m_lastErrorStamp;
    }
    return ReturnValue_ok;
}

// ---------------------------------------------------------------- IFrameGrabberControls: no features

ReturnValue RGBEDSensorDevice::getCameraDescription(CameraDescriptor& camera)
{
    camera.busType = BusType::BUS_UNKNOWN;
    std::lock_guard<std::mutex> lock(m_metadataMutex);
    camera.deviceDescription = "rgbedSensorDevice: " +
            (m_connected ? m_metadata.info.description : "estimator " + m_remote + " not connected");
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::hasFeature(cameraFeature_id_t, bool& hasFeature)
{
    hasFeature = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::setFeature(cameraFeature_id_t, double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getFeature(cameraFeature_id_t, double&)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::setFeature(cameraFeature_id_t, double, double)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getFeature(cameraFeature_id_t, double&, double&)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::hasOnOff(cameraFeature_id_t, bool& HasOnOff)
{
    HasOnOff = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::setActive(cameraFeature_id_t, bool)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getActive(cameraFeature_id_t, bool&)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::hasAuto(cameraFeature_id_t, bool& hasAuto)
{
    hasAuto = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::hasManual(cameraFeature_id_t, bool& hasManual)
{
    hasManual = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::hasOnePush(cameraFeature_id_t, bool& hasOnePush)
{
    hasOnePush = false;
    return ReturnValue_ok;
}

ReturnValue RGBEDSensorDevice::setMode(cameraFeature_id_t, FeatureMode)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::getMode(cameraFeature_id_t, FeatureMode&)
{
    return notImplemented();
}

ReturnValue RGBEDSensorDevice::setOnePush(cameraFeature_id_t)
{
    return notImplemented();
}
