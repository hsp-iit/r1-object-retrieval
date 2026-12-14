################################################################################
#                                                                              #
# Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)          #
# All Rights Reserved.                                                         #
#                                                                              #
################################################################################

# RPC interface of an RGB-ED sensor (RGB + Estimated Depth): see README.md
add_library(RGBEDSensorRPC STATIC)
yarp_add_idl(IDL_GEN_FILES RGBEDSensorRPC.thrift)
target_sources(RGBEDSensorRPC
  PRIVATE
    ${IDL_GEN_FILES})
target_include_directories(RGBEDSensorRPC
  PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_BINARY_DIR}>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
# position independent: linked into the rgbedSensorDevice plugin
set_target_properties(RGBEDSensorRPC PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_link_libraries(RGBEDSensorRPC
  PUBLIC
    YARP::YARP_os
    YARP::YARP_sig
    YARP::YARP_dev)
