# r1-Object-Retrieval

Repository to manage the work on the object retrieval with the robot R1.

## CI
[![Docker build](https://github.com/hsp-iit/r1-object-retrieval/actions/workflows/main.yml/badge.svg)](https://github.com/hsp-iit/r1-object-retrieval/actions/workflows/main.yml)

## Requirements
* [yarp](https://github.com/robotology/yarp) 4.0 or later (branch `yarp-4.0`), including the `yarpActionsPlayer` executable (built by default)
* [icub-main](https://github.com/robotology/icub-main.git)
* [icub-contrib](https://github.com/robotology/icub-contrib-common.git)
* [cer](https://github.com/robotology/cer)
* [yarp-devices-llm](https://github.com/robotology/yarp-devices-llm)
* [tour-guide-robot](https://github.com/hsp-iit/tour-guide-robot)
* [Mdetr](https://github.com/ashkamath/mdetr/tree/main) requirements
* [ultralytics](https://github.com/ultralytics/ultralytics) 8.4 for yarpYolo: see [modules/yarpYolo](modules/yarpYolo/README.MD) for its conda environment and model
* [SAMURAI](https://github.com/yangchris11/samurai) for yarpSamurai: see [modules/yarpSamurai](modules/yarpSamurai/README.md)
* [libfvad](https://github.com/dpirch/libfvad) for backupVAD (optional: the module is built only if it is found)

## Installation
### Using Docker
The Dockerfiles and a [docker-compose.yml](docker/docker_r1ObjectRetrieval/docker-compose.yml) are in
[docker/docker_r1ObjectRetrieval](docker/docker_r1ObjectRetrieval). The images are built by the CI and pushed to
Docker Hub, in a `stable` and a `devel` version:
```bash
docker pull elandini84/r1images:r1obr_cuda.12.8_jazzy_stable       # to work with the actual R1 robot
docker pull elandini84/r1images:r1obr_sim_cuda.12.8_jazzy_stable   # to work in a simulated environment
```
or build them with `docker compose build <service>` (services `r1-object-retrieval[-sim]-stable|devel`).

### From source
* On Linux:
```bash
git clone https://github.com/hsp-iit/r1-object-retrieval
cd r1-object-retrieval && mkdir build && cd build && cmake .. && make -j11   # -DBUILD_TESTING=ON for the tests
export PYTHONPATH=$PYTHONPATH:${R1_OBR_SOURCE_DIR}
export YARP_DATA_DIRS=$YARP_DATA_DIRS:${R1_OBR_BUILD_DIR}/share/R1_OBJECT_RETRIEVAL
export PATH=$PATH:${R1_OBR_BUILD_DIR}/bin
```

## Usage
### Simulation
* `cd docker/docker_r1ObjectRetrieval`
* `docker compose up r1-object-retrieval-sim-stable-container` (or `-sim-devel-container`)
* Inside the docker container: `./start_sim.sh` . This will launch a yarpserver instance, the gazebo simulation, a yarprun instance (/console), yarplogger and yarpmanager.

### Real robot
* `cd docker/docker_r1ObjectRetrieval`
* `docker compose up r1-object-retrieval-stable-container` (or `-devel-container`)
* Inside the docker container: `yarp run --server /console --log`, `yarplogger --start`, `yarpmanager`

## Modules
You can find here below a list of the main [modules](modules) in this repo and a brief description of their purpose

| Module                                                | Description                                                           |
| ----------------------------------------------------- | --------------------------------------------------------------------- |
| [nextLocPlanner](modules/nextLocPlanner/README.md) | Planner that define the next location the robot should inspect        |
| [lookForObject](modules/lookForObject/README.md) | Module that manages the motions the robot should perfom once arrived in a location to search for the requested object (tilt head and turn)        |
| [goAndFindIt](modules/goAndFindIt/README.md) | FSM that invokes the two previous modules to navigate the robot in the map and search for objects |
| [approachObject](modules/approachObject/README.md) | Plug-in module for the search positive outcome: the robot navigates nearer to the found object  |
| [yarpMdetr](modules/yarpMdetr/README.MD) / [yarpYolo](modules/yarpYolo/README.MD) | Object Detection modules: detect objects in an input image. yarpYolo also runs the other Ultralytics YOLO tasks (segmentation, depth estimation, pose, ...) |
| [yarpSamurai](modules/yarpSamurai/README.md) | Tracking of one object, given with a box or a point, on an image stream with SAMURAI (SAM 2) |
| [clickToTrack](modules/clickToTrack/README.md) | Starts the yarpSamurai tracking on the object clicked in a yarpview of yarpYolo |
| [r1Obr-orchestrator](modules/r1Obr-orchestrator/README.md) | Orchestrator (FSM) of the whole object retrieval application: manages the search, the speech interaction, the integration of the sensor network, and other possible actions that the robot could perform|
| [sensorNetworkReceiver](modules/sensorNetworkReceiver/README.md) | Interaction module between the r1Obr-orchestrator and the Sensor Network |
| [look_and_point](modules/look_and_point/README.md) | Just a simple module to use the positive output of the search and give it as an iput to the handPointing module (cer repo) |
| [micActivation](modules/micActivation/README.md)| Module that starts/stops the audioRecorder device when a joystick button is pressed/released |
| [backupVAD](modules/backupVAD/README.md) | Alternative voice activity detection, between an audio recorder and an audio player |

## Predefined actions
The predefined motions of the robot (the dances of the orchestrator, the disappointment pose and the navigation pose of goAndFindIt)
are played by `yarpActionsPlayer`, part of YARP, through the yarpmanager application `R1_actionsPlayer`.
The actions, written as editable keyframes, and the tool that generates the trajectories from them are in [app/r1Obr-actions](app/r1Obr-actions/README.md).
Only R1SN003 is configured.


## Interfaces
You can find in the [interfaces](interfaces) folder the thrift files for the creation of the following classes:
* [r1OrchestratorRPC](interfaces/r1OrchestratorRPC/): implementations of the RPC calls of the module r1Obr-orchestrator
* [yarpActionsPlayerRPC](interfaces/yarpActionsPlayerRPC/): client of yarpActionsPlayer (copy of its thrift file) and `ActionsPlayerClient`, used by the modules to play the predefined actions
* [RGBEDSensorRPC](interfaces/RGBEDSensorRPC/README.md): interface of an RGB-ED sensor (RGB + Estimated Depth), served by a depth estimator such as yarpYolo

## Devices
In the [devices](devices) folder:
* [rgbedSensorDevice](devices/rgbedSensorDevice/README.md): an RGB-ED sensor as a `yarp::dev::IRGBDSensor`. Attached to an `RGBDSensor_nws_yarp`, it presents a depth estimator as an RGBD camera to every `RGBDSensor_nwc_yarp` client

## Apps
In the [app](app) folder you can find, divided by context:
* a `scripts` folder containing the definition of the yarp applications, and eventually other useful scripts, for the corresponding module
* a `conf` folder containing the configuration files for the corresponding module