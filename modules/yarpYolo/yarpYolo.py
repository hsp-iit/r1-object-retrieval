import sys
import yarp

from yarpyolo import MODULES, load_model
from yarpyolo.base import get

# Initialise YARP
yarp.Network.init()


def main():
    rf = yarp.ResourceFinder()
    rf.setVerbose(True)
    rf.setDefaultContext("yarpYolo")
    conffile = rf.find("from").asString()
    if not conffile:
        print('Using default conf file')
        rf.setDefaultConfigFile('yarpYolo_R1.ini')
    else:
        rf.setDefaultConfigFile(rf.find("from").asString())

    rf.configure(sys.argv)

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
    print('Task: {:s}'.format(task))

    # Run module
    ap = MODULES[task](model, model_path)
    try:
        ap.runModule(rf)
    finally:
        print('Closing yarpYolo...')
        ap.interruptModule()
    return 0


if __name__ == '__main__':
    sys.exit(main())
