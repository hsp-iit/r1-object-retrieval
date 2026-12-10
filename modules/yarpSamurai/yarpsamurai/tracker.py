"""SAMURAI (SAM 2 with motion-aware memory) driven one live frame at a time.

The video predictor of SAM 2 / SAMURAI expects the whole video up front: init_state() loads every frame and
propagate_in_video() walks through them. Here the inference state is built by hand with a store of one frame;
each new frame is preprocessed, tracked with the per-frame step of the predictor (_run_single_frame_inference)
and the memories of the old frames are dropped by renumbering the frame indices (see _rebase), so that the
cost per frame and the memory stay bounded on an endless stream.

It uses private methods of SAM2VideoPredictor: it is written for the SAMURAI fork of SAM 2
(https://github.com/yangchris11/samurai, sam2/ installed with pip install -e).

One object at a time: the Kalman filter of SAMURAI is stored in the model, not in the inference state.
"""

import os
from collections import OrderedDict
from contextlib import nullcontext

import cv2
import torch

from sam2.build_sam import build_sam2_video_predictor

# checkpoint name -> model config of the SAMURAI fork (the same rule as scripts/demo.py of SAMURAI)
CONFIGS = (
    ('large', 'configs/samurai/sam2.1_hiera_l.yaml'),
    ('base_plus', 'configs/samurai/sam2.1_hiera_b+.yaml'),
    ('small', 'configs/samurai/sam2.1_hiera_s.yaml'),
    ('tiny', 'configs/samurai/sam2.1_hiera_t.yaml'),
)

IMG_MEAN = (0.485, 0.456, 0.406)
IMG_STD = (0.229, 0.224, 0.225)

OBJ_ID = 0


def model_config(checkpoint):
    """SAMURAI config of a SAM 2.1 checkpoint, from its name (e.g. sam2.1_hiera_tiny.pt), or None."""
    name = os.path.basename(checkpoint)
    for key, config in CONFIGS:
        if key in name:
            return config
    return None


def torch_device(device):
    """torch.device of a yarpYolo-style device parameter: 'cpu', a CUDA index ('0') or a torch name ('cuda:1')."""
    return torch.device('cuda:' + device if device.isdigit() else device)


class StreamingSamurai:

    def __init__(self, checkpoint, config=None, device='cuda:0', memory_window=150):
        """checkpoint: SAM 2.1 checkpoint file; config: SAMURAI model config (default: from the checkpoint name).

        memory_window: number of past frames among which SAMURAI chooses its memories. SAMURAI keeps the frames
        where the object was found with confidence: a longer window recovers the object after longer occlusions,
        and takes about 0.8 MB of GPU memory per frame (up to 2 windows are stored).
        """
        self.device = torch_device(device)
        self.config = config or model_config(checkpoint)
        if self.config is None:
            raise ValueError('Unknown model size in the checkpoint name {:s}: set the model config'.format(checkpoint))
        self.predictor = build_sam2_video_predictor(self.config, checkpoint, device=self.device)
        # the frames where the object pointers are taken from (max_obj_ptrs_in_encoder) must be in the window
        self.window = max(memory_window, self.predictor.max_obj_ptrs_in_encoder + 1)
        self._mean = torch.tensor(IMG_MEAN, device=self.device).view(3, 1, 1)
        self._std = torch.tensor(IMG_STD, device=self.device).view(3, 1, 1)
        # mixed precision as in the demo of SAMURAI, on the GPU only
        self._autocast = (lambda: torch.autocast('cuda', dtype=torch.bfloat16)) if self.device.type == 'cuda' \
            else nullcontext
        self.state = None
        self.idx = 0

    @property
    def tracking(self):
        return self.state is not None

    @property
    def image_size(self):
        """(height, width) of the images of the object tracked."""
        return self.state['video_height'], self.state['video_width']

    def stop(self):
        self.state = None

    # ---------------------------------------------------------------- frames

    def _preprocess(self, rgb):
        """Image tensor of the model from an RGB uint8 numpy image, as load_video_frames() does for a video."""
        size = self.predictor.image_size
        img = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_LINEAR)
        img = torch.from_numpy(img).to(self.device).permute(2, 0, 1).float() / 255.0
        return (img - self._mean) / self._std

    def _new_state(self, height, width):
        """The inference state of init_state(), without the frames of the video."""
        state = {
            'images': {},
            'num_frames': 1,
            'offload_video_to_cpu': False,
            'offload_state_to_cpu': False,
            'video_height': height,
            'video_width': width,
            'device': self.device,
            'storage_device': self.device,
            'point_inputs_per_obj': {},
            'mask_inputs_per_obj': {},
            'cached_features': {},
            'constants': {},
            'obj_id_to_idx': OrderedDict(),
            'obj_idx_to_id': OrderedDict(),
            'obj_ids': [],
            'output_dict': {'cond_frame_outputs': {}, 'non_cond_frame_outputs': {}},
            'output_dict_per_obj': {},
            'temp_output_dict_per_obj': {},
            'consolidated_frame_inds': {'cond_frame_outputs': set(), 'non_cond_frame_outputs': set()},
            'tracking_has_started': False,
            'frames_already_tracked': {},
        }
        # the Kalman filter of SAMURAI lives in the model: it restarts with the new object
        p = self.predictor
        p.kf_mean, p.kf_covariance, p.stable_frames = None, None, 0
        return state

    def _video_res_mask(self, pred_masks):
        """Boolean mask (height, width) of the object, at the resolution of the input images, on the CPU."""
        _, masks = self.predictor._get_orig_video_res_output(self.state, pred_masks)
        return (masks[0, 0] > 0.0).cpu().numpy()

    # ---------------------------------------------------------------- tracking

    @torch.inference_mode()
    def start(self, rgb, box=None, points=None, labels=None):
        """Starts tracking the object given in the RGB image rgb by a box (x1, y1, x2, y2), or by points
        [(x, y), ...] with labels [1 (on the object) or 0 (background), ...], or both. In pixels.

        Returns the mask of the object in rgb.
        """
        height, width = rgb.shape[:2]
        self.state = self._new_state(height, width)
        self.idx = 0
        self.state['images'][0] = self._preprocess(rgb)
        with self._autocast():
            _, _, masks = self.predictor.add_new_points_or_box(
                self.state, frame_idx=0, obj_id=OBJ_ID, box=box, points=points, labels=labels)
            # the prompt becomes the conditioning frame of the memory
            self.predictor.propagate_in_video_preflight(self.state)
        return (masks[0, 0] > 0.0).cpu().numpy()

    @torch.inference_mode()
    def track(self, rgb):
        """Tracks the object in the next RGB image rgb (of the size of the first one).

        Returns (mask, iou, object_score): the boolean mask of the object (empty if it is not visible), the mask
        quality predicted by SAM 2 (0 to 1) and the object score (logit: > 0 if the object is visible).
        """
        state = self.state
        self.idx += 1
        state['images'] = {self.idx: self._preprocess(rgb)}
        state['num_frames'] = self.idx + 1
        with self._autocast():
            out, pred_masks = self.predictor._run_single_frame_inference(
                inference_state=state, output_dict=state['output_dict'], frame_idx=self.idx, batch_size=1,
                is_init_cond_frame=False, point_inputs=None, mask_inputs=None, reverse=False,
                run_mem_encoder=True)
        # the scores of the past frames are read one by one by SAMURAI to choose its memories (.item()):
        # on the CPU, reading them does not wait for the GPU
        for key in ('best_iou_score', 'object_score_logits', 'kf_score'):
            if out[key] is not None:
                out[key] = out[key].float().cpu()
        state['output_dict']['non_cond_frame_outputs'][self.idx] = out
        self.predictor._add_output_per_object(state, self.idx, out, 'non_cond_frame_outputs')
        mask = self._video_res_mask(pred_masks)
        if self.idx >= 2 * self.window:
            self._rebase()
        return mask, out['best_iou_score'].item(), out['object_score_logits'].item()

    def _rebase(self):
        """Keeps the last window frames, renumbered so that the current one is window.

        The conditioning frame (the prompt) stays at 0. SAMURAI scans the previous frames by index
        (frame_idx - 1 down to 2) and reads each of them: they must all be there, so the old ones are
        dropped by renumbering, not by deleting them.
        """
        shift = self.idx - self.window
        state = self.state
        outputs = [state['output_dict']['non_cond_frame_outputs']] + \
                  [d['non_cond_frame_outputs'] for d in state['output_dict_per_obj'].values()]
        for frames in outputs:
            kept = {t - shift: out for t, out in frames.items() if t - shift > 0}
            frames.clear()
            frames.update(kept)
        state['frames_already_tracked'] = {}
        state['cached_features'] = {}
        self.idx -= shift
