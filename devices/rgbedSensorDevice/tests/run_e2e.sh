#!/bin/bash
# End-to-end test of rgbedSensorDevice, on a private YARP name server (it does not touch the YARP network in use):
#
#   estimator (rgbedFakeSource.py / scripted_source.py) ──► rgbedSensorDevice + RGBDSensor_nws_yarp
#   (yarprobotinterface, rgbedSensor.ini of the build tree) ──► RGBDSensor_nwc_yarp (rgbedSensorDevice_e2e)
#
# Scenarios: the device started before the estimator; every IRGBDSensor method against the fake source; the estimator
# closed; another estimator started on the same ports, then paused, stalled and streaming again.
#
# Usage: run_e2e.sh <rgbedSensorDevice_e2e executable> <build directory of r1-object-retrieval>
# Environment: PYTHON, a Python with the YARP bindings, numpy and OpenCV (default: python3).

set -u

if [ $# -lt 2 ]; then
    echo "usage: $0 <rgbedSensorDevice_e2e executable> <build directory>"
    exit 2
fi
E2E=$1
BUILD_DIR=$2
PYTHON=${PYTHON:-python3}
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
YOLO_DIR=$REPO/modules/yarpYolo
TESTS_DIR=$REPO/devices/rgbedSensorDevice/tests

# private configuration and name server
TMP=$(mktemp -d)
export YARP_CONF=$TMP/conf
mkdir -p "$YARP_CONF"
export YARP_NAMESPACE=/rgbedE2eNameServer
# the plugin and the context of this build first
export YARP_DATA_DIRS=$BUILD_DIR/share/R1_OBJECT_RETRIEVAL${YARP_DATA_DIRS:+:$YARP_DATA_DIRS}
NAMESERVER_PORT=$("$PYTHON" -c 'import socket; s = socket.socket(); s.bind(("", 0)); print(s.getsockname()[1])')

ESTIMATOR=/rgbedE2eEstimator
SENSOR=/rgbedE2eSensor
FAILURES=0
PIDS=()

cleanup() {
    for pid in "${PIDS[@]}"; do
        kill -INT "$pid" 2>/dev/null
    done
    sleep 2
    for pid in "${PIDS[@]}"; do
        kill -KILL "$pid" 2>/dev/null
    done
    if [ "$FAILURES" -ne 0 ]; then
        echo "Logs in $TMP"
    else
        rm -rf "$TMP"
    fi
}
trap cleanup EXIT

# start <name> <command...>: runs the command in the background, its output in $TMP/<name>.log; sets LAST_PID
start() {
    local name=$1
    shift
    "$@" > "$TMP/$name.log" 2>&1 &
    LAST_PID=$!
    PIDS+=("$LAST_PID")
}

stop() {
    kill -INT "$1" 2>/dev/null
    wait "$1" 2>/dev/null
}

wait_port() {
    for _ in $(seq 1 100); do
        yarp exists "$1" > /dev/null 2>&1 && return 0
        sleep 0.2
    done
    echo "[FAIL] port $1 not opened"
    FAILURES=$((FAILURES + 1))
    return 1
}

# step <description> <rgbedSensorDevice_e2e arguments...>
step() {
    local description=$1
    shift
    echo "--- $description"
    # the YARP log goes to stderr: the results only
    "$E2E" "$SENSOR" "$@" > "$TMP/step.out" 2>> "$TMP/e2e.log"
    local result=$?
    grep -E '^\[( OK |FAIL)\]|failures' "$TMP/step.out"
    if [ "$result" -ne 0 ]; then
        FAILURES=$((FAILURES + 1))
    fi
}

start yarpserver yarpserver --write --socket "$NAMESERVER_PORT"
wait_port "$YARP_NAMESPACE" || exit 1

# the device before the estimator
start robotinterface bash -c "cd '$TMP' && exec yarprobotinterface --context yarpYolo --from rgbedSensor.ini \
    --rgbed_remote $ESTIMATOR --rgbed_local /rgbedE2eDevice --rgbd_name $SENSOR"
wait_port "$SENSOR/rpc:i" || exit 1
step "device without estimator: NOT_READY" wait-status 0 2

start fake bash -c "cd '$YOLO_DIR' && exec '$PYTHON' -u rgbedFakeSource.py --name $ESTIMATOR"
FAKE_PID=$LAST_PID
step "estimator started: OK_IN_USE" wait-status 2 20
step "IRGBDSensor against rgbedFakeSource" check "$ESTIMATOR"

stop "$FAKE_PID"
step "estimator closed: NOT_READY" wait-status 0 5

# another estimator on the same ports: the device reconnects; then pause and stall (phases of 4 s)
start scripted "$PYTHON" -u "$TESTS_DIR/scripted_source.py" "$YOLO_DIR" "$ESTIMATOR" 4
step "estimator restarted: OK_IN_USE" wait-status 2 10
step "estimator paused: OK_STANDBY" wait-status 1 7
step "estimator stalled: TIMEOUT" wait-status 6 6
step "estimator streaming again: OK_IN_USE" wait-status 2 6

echo
if [ "$FAILURES" -eq 0 ]; then
    echo "rgbedSensorDevice end-to-end test: all passed"
else
    echo "rgbedSensorDevice end-to-end test: $FAILURES failed"
fi
[ "$FAILURES" -eq 0 ]
