/*
 * Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)
 * All Rights Reserved.
 */

#ifndef RGBED_SENSOR_DEVICE_H
#define RGBED_SENSOR_DEVICE_H

#include <atomic>
#include <deque>
#include <mutex>
#include <string>

#include <yarp/dev/DeviceDriver.h>
#include <yarp/dev/IFrameGrabberControls.h>
#include <yarp/dev/IRGBDSensor.h>
#include <yarp/os/BufferedPort.h>
#include <yarp/os/PeriodicThread.h>
#include <yarp/os/Port.h>
#include <yarp/os/Stamp.h>
#include <yarp/sig/Image.h>
#include <yarp/sig/Matrix.h>

#include <RGBEDSensorRPC.h>

#include "RGBEDSensorDevice_ParamsParser.h"

/**
 * @brief rgbedSensorDevice: an RGB-ED sensor (RGB + Estimated Depth) as a yarp::dev::IRGBDSensor.
 *
 * The device is the client of an estimator that serves the RGBEDSensorRPC interface (interfaces/RGBEDSensorRPC): it
 * receives the RGB and depth streams of the estimator, pairs them by stamp, and reads the metadata (size, status,
 * intrinsics, extrinsics, depth range) with the RPC service. Attached to an RGBDSensor_nws_yarp, it makes the
 * estimator look like an RGBD camera.
 *
 * A thread checks the connection every check_period seconds: the device can be opened before the estimator, and
 * reconnects if the estimator is restarted. The getters never send RPC commands: they return what this thread read.
 *
 * The settings of the camera cannot be changed (the set methods return not implemented), and the depth accuracy is
 * not known. IFrameGrabberControls gives the description of the estimator and no features.
 *
 * Parameters required by this device are shown in class: RGBEDSensorDevice_ParamsParser
 */
class RGBEDSensorDevice :
        public yarp::dev::DeviceDriver,
        public yarp::dev::IRGBDSensor,
        public yarp::dev::IFrameGrabberControls,
        public yarp::os::PeriodicThread,
        public RGBEDSensorDevice_ParamsParser
{
public:
    RGBEDSensorDevice();
    ~RGBEDSensorDevice() override;

    // DeviceDriver
    bool open(yarp::os::Searchable& config) override;
    bool close() override;

    // IRgbVisualParams
    int getRgbHeight() override;
    int getRgbWidth() override;
    yarp::dev::ReturnValue getRgbSupportedConfigurations(std::vector<yarp::dev::CameraConfig>& configurations) override;
    yarp::dev::ReturnValue getRgbResolution(int& width, int& height) override;
    yarp::dev::ReturnValue setRgbResolution(int width, int height) override;
    yarp::dev::ReturnValue getRgbFOV(double& horizontalFov, double& verticalFov) override;
    yarp::dev::ReturnValue setRgbFOV(double horizontalFov, double verticalFov) override;
    yarp::dev::ReturnValue getRgbIntrinsicParam(yarp::os::Property& intrinsic) override;
    yarp::dev::ReturnValue getRgbMirroring(bool& mirror) override;
    yarp::dev::ReturnValue setRgbMirroring(bool mirror) override;

    // IDepthVisualParams
    int getDepthHeight() override;
    int getDepthWidth() override;
    yarp::dev::ReturnValue getDepthResolution(int& width, int& height) override;
    yarp::dev::ReturnValue setDepthResolution(int width, int height) override;
    yarp::dev::ReturnValue getDepthFOV(double& horizontalFov, double& verticalFov) override;
    yarp::dev::ReturnValue setDepthFOV(double horizontalFov, double verticalFov) override;
    yarp::dev::ReturnValue getDepthIntrinsicParam(yarp::os::Property& intrinsic) override;
    yarp::dev::ReturnValue getDepthAccuracy(double& accuracy) override;
    yarp::dev::ReturnValue setDepthAccuracy(double accuracy) override;
    yarp::dev::ReturnValue getDepthClipPlanes(double& nearPlane, double& farPlane) override;
    yarp::dev::ReturnValue setDepthClipPlanes(double nearPlane, double farPlane) override;
    yarp::dev::ReturnValue getDepthMirroring(bool& mirror) override;
    yarp::dev::ReturnValue setDepthMirroring(bool mirror) override;

    // IRGBDSensor
    yarp::dev::ReturnValue getExtrinsicParam(yarp::sig::Matrix& extrinsic) override;
    yarp::dev::ReturnValue getRgbImage(yarp::sig::FlexImage& rgbImage, yarp::os::Stamp* timeStamp = nullptr) override;
    yarp::dev::ReturnValue getDepthImage(yarp::sig::ImageOf<yarp::sig::PixelFloat>& depthImage,
                                         yarp::os::Stamp* timeStamp = nullptr) override;
    yarp::dev::ReturnValue getImages(yarp::sig::FlexImage& colorFrame,
                                     yarp::sig::ImageOf<yarp::sig::PixelFloat>& depthFrame,
                                     yarp::os::Stamp* colorStamp = nullptr,
                                     yarp::os::Stamp* depthStamp = nullptr) override;
    yarp::dev::ReturnValue getSensorStatus(RGBDSensor_status& status) override;
    yarp::dev::ReturnValue getLastErrorMsg(std::string& message, yarp::os::Stamp* timeStamp = nullptr) override;

    // IFrameGrabberControls
    yarp::dev::ReturnValue getCameraDescription(yarp::dev::CameraDescriptor& camera) override;
    yarp::dev::ReturnValue hasFeature(yarp::dev::cameraFeature_id_t feature, bool& hasFeature) override;
    yarp::dev::ReturnValue setFeature(yarp::dev::cameraFeature_id_t feature, double value) override;
    yarp::dev::ReturnValue getFeature(yarp::dev::cameraFeature_id_t feature, double& value) override;
    yarp::dev::ReturnValue setFeature(yarp::dev::cameraFeature_id_t feature, double value1, double value2) override;
    yarp::dev::ReturnValue getFeature(yarp::dev::cameraFeature_id_t feature, double& value1, double& value2) override;
    yarp::dev::ReturnValue hasOnOff(yarp::dev::cameraFeature_id_t feature, bool& HasOnOff) override;
    yarp::dev::ReturnValue setActive(yarp::dev::cameraFeature_id_t feature, bool onoff) override;
    yarp::dev::ReturnValue getActive(yarp::dev::cameraFeature_id_t feature, bool& isActive) override;
    yarp::dev::ReturnValue hasAuto(yarp::dev::cameraFeature_id_t feature, bool& hasAuto) override;
    yarp::dev::ReturnValue hasManual(yarp::dev::cameraFeature_id_t feature, bool& hasManual) override;
    yarp::dev::ReturnValue hasOnePush(yarp::dev::cameraFeature_id_t feature, bool& hasOnePush) override;
    yarp::dev::ReturnValue setMode(yarp::dev::cameraFeature_id_t feature, yarp::dev::FeatureMode mode) override;
    yarp::dev::ReturnValue getMode(yarp::dev::cameraFeature_id_t feature, yarp::dev::FeatureMode& mode) override;
    yarp::dev::ReturnValue setOnePush(yarp::dev::cameraFeature_id_t feature) override;

    // PeriodicThread: the checks of the connection
    void run() override;

private:
    using RgbImage = yarp::sig::ImageOf<yarp::sig::PixelRgb>;
    using DepthImage = yarp::sig::ImageOf<yarp::sig::PixelFloat>;

    /** A stream port that hands each image to the device (with its envelope). */
    template <typename ImageT>
    class StreamPort : public yarp::os::BufferedPort<ImageT>
    {
    public:
        explicit StreamPort(RGBEDSensorDevice& owner) : m_owner(owner) {}
        using yarp::os::BufferedPort<ImageT>::onRead;
        void onRead(ImageT& image) override
        {
            yarp::os::Stamp stamp;
            this->getEnvelope(stamp);
            m_owner.onImage(image, stamp);
        }

    private:
        RGBEDSensorDevice& m_owner;
    };

    /** The metadata of the estimator, read with the RPC service. */
    struct Metadata
    {
        RGBEDSensorInfo info;
        RGBEDIntrinsics rgbIntrinsics;
        RGBEDIntrinsics depthIntrinsics;
        yarp::sig::Matrix extrinsics {4, 4};
        double nearPlane {0.0};
        double farPlane {0.0};
    };

    // connection (thread of the checks only)
    bool connectToEstimator();
    void disconnectFromEstimator();
    bool streamsConnected();
    bool readInfo(RGBEDSensorInfo& info);
    bool readMetadata(Metadata& metadata);

    // streams (threads of the stream ports)
    void onImage(const RgbImage& image, const yarp::os::Stamp& stamp);
    void onImage(const DepthImage& image, const yarp::os::Stamp& stamp);
    void pairFrames();
    bool pairNewest(int& width, int& height);   // with m_frameMutex locked; true if a pair was found

    void setError(const std::string& message);
    yarp::dev::ReturnValue imageSize(int& width, int& height);
    yarp::dev::ReturnValue fov(const RGBEDIntrinsics& intrinsics, double& horizontalFov, double& verticalFov);
    static void toProperty(const RGBEDIntrinsics& intrinsics, yarp::os::Property& property);

    std::string m_rgbPortName;
    std::string m_depthPortName;
    std::string m_rpcPortName;

    StreamPort<RgbImage> m_rgbPort;
    StreamPort<DepthImage> m_depthPort;
    yarp::os::Port m_rpcPort;
    RGBEDSensorRPC m_rpc;

    // the estimator is connected and its metadata is read (written by the thread of the checks)
    std::atomic<bool> m_connected {false};
    // status of the estimator, from its last getInfo (RGBEDSensorStatus)
    std::atomic<int> m_estimatorStatus {RGBED_NOT_READY};
    // the size of the last frame is not the one of the metadata: the thread of the checks reads them again
    std::atomic<bool> m_sizeChanged {false};

    std::mutex m_metadataMutex;
    Metadata m_metadata;

    // frames: the images received and not paired yet (at most MAX_UNPAIRED each), and the last pair
    static constexpr size_t MAX_UNPAIRED = 4;
    std::mutex m_frameMutex;
    std::deque<std::pair<yarp::os::Stamp, RgbImage>> m_unpairedRgb;
    std::deque<std::pair<yarp::os::Stamp, DepthImage>> m_unpairedDepth;
    bool m_hasFrame {false};
    yarp::sig::FlexImage m_rgb;
    DepthImage m_depth;
    yarp::os::Stamp m_stamp;
    double m_frameArrivalTime {0.0};   // yarp::os::Time::now() when the last pair was complete

    std::mutex m_errorMutex;
    std::string m_lastError;
    std::string m_lastPrintedError;   // an error is printed once, until the next connection
    yarp::os::Stamp m_lastErrorStamp;
};

#endif // RGBED_SENSOR_DEVICE_H
