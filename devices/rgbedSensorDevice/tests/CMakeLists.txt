################################################################################
#                                                                              #
# Copyright (C) 2026 Fondazione Istituto Italiano di Tecnologia (IIT)          #
# All Rights Reserved.                                                         #
#                                                                              #
################################################################################

# End-to-end test of rgbedSensorDevice: ctest -R rgbedSensorDevice (see run_e2e.sh; PYTHON in the environment selects
# the Python with the YARP bindings)
add_executable(rgbedSensorDevice_e2e rgbedSensorDevice_e2e.cpp)
target_link_libraries(rgbedSensorDevice_e2e
  PRIVATE
    YARP::YARP_os
    YARP::YARP_sig
    YARP::YARP_dev
    YARP::YARP_init)

add_test(NAME rgbedSensorDevice_e2e
         COMMAND ${CMAKE_CURRENT_SOURCE_DIR}/run_e2e.sh $<TARGET_FILE:rgbedSensorDevice_e2e> ${CMAKE_BINARY_DIR})
# the device and its context must be built: it runs them from the build tree
set_tests_properties(rgbedSensorDevice_e2e PROPERTIES TIMEOUT 120)
