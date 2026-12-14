################################################################################
#                                                                              #
# Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)          #
# All Rights Reserved.                                                         #
#                                                                              #
################################################################################

# rgbedSensorDevice: an RGB-ED sensor (RGB + Estimated Depth, interfaces/RGBEDSensorRPC) as an IRGBDSensor.
# The parameter parser is generated from RGBEDSensorDevice_params.md by yarpDeviceParamParserGenerator: configure
# with ALLOW_DEVICE_PARAM_PARSER_GENERATION=ON after changing the parameters.
yarp_prepare_plugin(rgbedSensorDevice
  CATEGORY device
  TYPE RGBEDSensorDevice
  INCLUDE RGBEDSensorDevice.h
  GENERATE_PARSER
  DEFAULT ON
  EXTRA_CONFIG
    WRAPPER=RGBDSensor_nws_yarp
)

if(NOT SKIP_rgbedSensorDevice)
  yarp_add_plugin(rgbedSensorDevice)

  target_sources(rgbedSensorDevice
    PRIVATE
      RGBEDSensorDevice.cpp
      RGBEDSensorDevice.h
      RGBEDSensorDevice_ParamsParser.cpp
      RGBEDSensorDevice_ParamsParser.h)

  target_link_libraries(rgbedSensorDevice
    PRIVATE
      YARP::YARP_os
      YARP::YARP_sig
      YARP::YARP_dev
      RGBEDSensorRPC)

  # the directories of the plugins of this project (yarp_configure_external_installation(... WITH_PLUGINS))
  yarp_install(
    TARGETS rgbedSensorDevice
    LIBRARY DESTINATION ${R1_OBJECT_RETRIEVAL_DYNAMIC_PLUGINS_INSTALL_DIR}
    ARCHIVE DESTINATION ${R1_OBJECT_RETRIEVAL_STATIC_PLUGINS_INSTALL_DIR}
    YARP_INI DESTINATION ${R1_OBJECT_RETRIEVAL_PLUGIN_MANIFESTS_INSTALL_DIR})

  if(BUILD_TESTING)
    add_subdirectory(tests)
  endif()
endif()
