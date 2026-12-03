"""Offline probability path copied from DORA v1.1 (Apache-2.0).

Commit 0463254facde24302fa4fef360975f6d1f195eee. Sliding windows,
patch order, accumulation and float32 division are from
dora/tools/segmentation/inference.py:15-69. For large images the merge
at lines 70-96 is kept on disk, returning all classes before argmax.
The input transform and device context are from dora/tools/perception.py:
32-34, 83-95, 146-170, 256-260. BitemporalDPT.forward itself returns
the softmax probabilities (dora/tools/segmentation/dpt.py:185-208).
"""

import math
import os
import tempfile
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import torch
from skimage.io import imread

# Scenes above this many pixels are merged out-of-core to bound host memory.
LARGE_IMAGE_PIXELS = 4000 * 4000


def sliding_window(input_size, kernel_size, stride):
    """Boxes ``[xmin, ymin, xmax, ymax]`` covering an image, last row/col snapped to the border."""
    ih, iw = input_size
    kh, kw = (kernel_size, kernel_size) if isinstance(kernel_size, int) else kernel_size
    sh, sw = (stride, stride) if isinstance(stride, int) else stride
    assert ih > 0 and iw > 0 and kh > 0 and kw > 0 and sh > 0 and sw > 0

    kh = min(kh, ih)
    kw = min(kw, iw)
    num_rows = math.ceil((ih - kh) / sh) if math.ceil((ih - kh) / sh) * sh + kh >= ih else math.ceil((ih - kh) / sh) + 1
    num_cols = math.ceil((iw - kw) / sw) if math.ceil((iw - kw) / sw) * sw + kw >= iw else math.ceil((iw - kw) / sw) + 1

    x, y = np.meshgrid(np.arange(num_cols + 1), np.arange(num_rows + 1))
    xmin = (x * sw).ravel()
    ymin = (y * sh).ravel()
    xmin_offset = np.where(xmin + kw > iw, iw - xmin - kw, np.zeros_like(xmin))
    ymin_offset = np.where(ymin + kh > ih, ih - ymin - kh, np.zeros_like(ymin))
    return np.stack([xmin + xmin_offset, ymin + ymin_offset,
                     np.minimum(xmin + kw, iw), np.minimum(ymin + kh, ih)], axis=1)


def _patch_outputs(model, image, kernel_size, stride, batch_size, preprocess, device):
    """Yield ``(probabilities [C, h, w] on CPU, box)`` for every window, in grid order."""
    boxes = sliding_window(image.shape[:2], kernel_size, stride)
    for start in range(0, len(boxes), batch_size):
        batch_boxes = boxes[start:start + batch_size]
        patches = torch.stack([
            torch.as_tensor(np.asarray(image[y0:y1, x0:x1])) for x0, y0, x1, y1 in batch_boxes
        ])
        out = model(preprocess(patches.to(device))).cpu()
        yield from zip(out, batch_boxes, strict=False)


@torch.no_grad()
def predict_probs(model: torch.nn.Module, image, kernel_size, stride, *,
                  preprocess: Callable = lambda x: x.permute(0, 3, 1, 2).float(),
                  batch_size: int = 2, device: str = "cuda") -> torch.Tensor:
    """Average overlapping window predictions of an ``H x W x C`` image into a ``[K, H, W]`` tensor."""
    h, w = image.shape[:2]
    probs = counts = None
    for out, (x0, y0, x1, y1) in _patch_outputs(model, image, kernel_size, stride, batch_size, preprocess, device):
        if probs is None:
            probs = torch.zeros(out.size(0), h, w, dtype=torch.float32)
            counts = torch.zeros(h, w, dtype=torch.float32)
        counts[y0:y1, x0:x1] += 1
        probs[:, y0:y1, x0:x1] += out
    return probs / counts.unsqueeze_(0)


IMAGENET_MEAN = (123.675, 116.28, 103.53)
IMAGENET_STD = (58.395, 57.12, 57.375)
DPT_PATCH = 518


def _rgb(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        image = np.repeat(image[..., None], 3, axis=-1)
    elif image.ndim == 3 and image.shape[2] == 1:
        image = np.repeat(image, 3, axis=-1)
    elif image.ndim < 2:
        raise ValueError(f"Unsupported image shape: {image.shape}")
    return image[:, :, :3]


def building_probabilities(model: torch.nn.Module, pre: Path, post: Path, device: str, scratch: Path) -> np.ndarray:
    # Offline backfills use the installed transforms without their import-time update request.
    os.environ["NO_ALBUMENTATIONS_UPDATE"] = "1"
    from albumentations import Compose, Normalize

    bi_image = np.concatenate([_rgb(imread(str(pre))), _rgb(imread(str(post)))], axis=2)
    normalize = Compose([Normalize(mean=IMAGENET_MEAN * 2, std=IMAGENET_STD * 2, max_pixel_value=1)])
    image = torch.from_numpy(normalize(image=bi_image)["image"]).float()
    del bi_image
    model.to(device)
    try:
        with torch.inference_mode():
            if image.shape[0] * image.shape[1] <= LARGE_IMAGE_PIXELS:
                return predict_probs(model, image, DPT_PATCH, DPT_PATCH, device=device).numpy()
            return _disk_probabilities(model, image, device, scratch)
    finally:
        model.cpu()
        if device == "cuda":
            torch.cuda.empty_cache()


def _disk_probabilities(model: torch.nn.Module, image: torch.Tensor, device: str, scratch: Path) -> np.ndarray:
    """Use DORA's HWC memmap accumulator; return the four averaged CHW planes."""
    height, width = image.shape[:2]
    preprocess = _preprocess
    with ExitStack() as stack:
        prob_file, count_file = (stack.enter_context(tempfile.TemporaryFile(dir=scratch)) for _ in range(2))
        sums = np.memmap(prob_file, shape=(height, width, 4), dtype=np.float32, mode="w+")
        counts = np.memmap(count_file, shape=(height, width, 1), dtype=np.float32, mode="w+")
        try:
            for out, (x0, y0, x1, y1) in _patch_outputs(model, image, DPT_PATCH, DPT_PATCH, 2, preprocess, device):
                sums[y0:y1, x0:x1] += out.permute(1, 2, 0).numpy()
                counts[y0:y1, x0:x1] += 1.
            result = np.empty((4, height, width), dtype=np.float32)
            for x0, y0, x1, y1 in sliding_window((height, width), 1024, 1024):
                result[:, y0:y1, x0:x1] = (sums[y0:y1, x0:x1] / counts[y0:y1, x0:x1]).transpose(2, 0, 1)
            return result
        finally:
            del sums, counts


def _preprocess(batch: torch.Tensor) -> torch.Tensor:
    return batch.permute(0, 3, 1, 2).float()
