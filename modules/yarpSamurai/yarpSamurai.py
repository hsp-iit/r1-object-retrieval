"""yarpSamurai: tracks one object, given by a box or a point, on a YARP image stream with SAMURAI.

The image input/output, ports and generic commands are the ones of yarpYolo: imageModule and imageBackend
are imported from ../yarpYolo.
"""

import os
import sys

# line by line also when stdout is a pipe (e.g. yarpmanager): otherwise the messages come out late and in blocks
sys.stdout.reconfigure(line_buffering=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'yarpYolo'))

import yarp

from imageModule.base import find_file, get

yarp.Network.init()


def main():
    rf = yarp.ResourceFinder()
    rf.setDefaultContext('yarpSamurai')
    # --from on the command line takes the place of the default
    rf.setDefaultConfigFile('yarpSamurai.ini')
    rf.configure(sys.argv)
    print('Configuration file: {:s}'.format(rf.find('from').asString() or 'none found'))

    checkpoint, name, context = find_file(rf, 'model', 'sam2.1_hiera_tiny.pt', 'model_context', 'samurai',
                                          'yarpSamurai')
    if not checkpoint:
        print('Model {:s} not found in context {:s}: copy or link there a SAM 2.1 checkpoint, e.g. from the '
              'sam2/checkpoints folder of SAMURAI (download_ckpts.sh)'.format(name, context))
        return 1
    print('Model: {:s}'.format(checkpoint))

    # after the configuration: loading torch and SAM 2 takes a few seconds
    from yarpsamurai import YarpSamurai, YarpSamuraiPositions
    # 'positions': also the position of the object in the camera frame, from a registered depth image
    module_class = YarpSamuraiPositions if get(rf, 'positions', False) else YarpSamurai
    print('Module: {:s}'.format(module_class.__name__))
    module = module_class(checkpoint, get(rf, 'model_config', '') or None)
    try:
        module.runModule(rf)
    finally:
        print('Closing yarpSamurai...')
        # runModule() closes the module, except if configure() fails
        module.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
