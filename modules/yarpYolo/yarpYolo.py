import sys
import yarp

# line by line also when stdout is a pipe (e.g. yarpmanager): otherwise the messages come out late and in blocks
sys.stdout.reconfigure(line_buffering=True)

from yarpyolo import MODULES, POSITION_MODULES, RGBD_NWS_MODULES, load_model
from yarpyolo.base import get

# Initialise YARP
yarp.Network.init()


def main():
    rf = yarp.ResourceFinder()
    rf.setDefaultContext("yarpYolo")
    # --from on the command line takes the place of the default
    rf.setDefaultConfigFile('yarpYolo_R1.ini')
    rf.configure(sys.argv)
    print('Configuration file: {:s}'.format(rf.find('from').asString() or 'none found'))

    model, model_path = load_model(rf)
    if model is None:
        return 1

    # The module class is chosen by the task of the model; 'task' only checks it
    task = get(rf, 'task', model.task)
    if task != model.task:
        print('The model {:s} is for task \'{:s}\', not \'{:s}\''.format(model_path, model.task, task))
        return 1
    if task not in MODULES:
        print('Task \'{:s}\' not supported. Supported tasks: {:s}'.format(task, ', '.join(MODULES)))
        return 1
    module_class = MODULES[task]
    # 'positions': the module of the task that computes the positions of the objects in the camera frame
    if get(rf, 'positions', False):
        if task not in POSITION_MODULES:
            print('positions is supported only for the tasks: {:s}'.format(', '.join(POSITION_MODULES)))
            return 1
        module_class = POSITION_MODULES[task]
    # [RGBD_NWS]: the module of the task that serves its result as an RGBD camera (an RGBDSensor_nws_yarp)
    if rf.check('RGBD_NWS'):
        if task not in RGBD_NWS_MODULES:
            print('[RGBD_NWS] is supported only for the tasks: {:s}'.format(', '.join(RGBD_NWS_MODULES)))
            return 1
        module_class = RGBD_NWS_MODULES[task]
    print('Task: {:s} ({:s})'.format(task, module_class.__name__))

    # Run module
    ap = module_class(model, model_path)
    try:
        ap.runModule(rf)
    finally:
        print('Closing yarpYolo...')
        # runModule() closes the module, except if configure() fails
        ap.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
