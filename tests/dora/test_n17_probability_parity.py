"""CPU parity with original DORA on fabricated arrays, including the disk accumulator."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.dora


def test_fixed_sliding_inference_and_cpu_mask(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items()
           if not any(x in k.lower() for x in ("token", "secret", "api_key", "password", "credential"))}
    env.update(PYTHONPATH=str(repo / "third_party" / "DORA"), DORA_DATA=str(tmp_path),
               PYTHONDONTWRITEBYTECODE="1", NO_ALBUMENTATIONS_UPDATE="1", CUDA_VISIBLE_DEVICES="-1")
    script = """
import json
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from dora.tools import perception
from ddagent.product import dora_compat as product
from ddagent.product.confidence import require_matching_mask

assert perception.DEVICE.type == "cpu"
root = Path.cwd()
torch.set_num_threads(1)
gen = np.random.default_rng(2718)
pre, post = root / "pre.png", root / "post.png"
for path in (pre, post):
    Image.fromarray(gen.integers(0, 256, (553, 561, 3), dtype=np.uint8)).save(path)

class Spatial(torch.nn.Module):
    def forward(self, x):
        # Each patch sees its own first pixel. This makes seam blending observable.
        return (x[:, :4] - x[:, :4, :1, :1]).softmax(dim=1)

model = Spatial().eval()
perception._MODEL_CACHE["building_damage"] = model
entry = perception.seg_building_damage
native = json.loads(getattr(entry, "fn", entry)(str(pre), str(post)))
assert "error" not in native
with Image.open(native["mask_path"]) as mask:
    original = np.asarray(mask).copy()
actual = product.building_probabilities(model, pre, post, "cpu", root)
require_matching_mask(actual, original)
assert np.allclose(actual.sum(axis=0), 1, rtol=0, atol=2e-6)
product.LARGE_IMAGE_PIXELS = 1
disk = product.building_probabilities(model, pre, post, "cpu", root)
assert np.array_equal(actual, disk)
"""
    subprocess.run([sys.executable, "-B", "-c", script, "--temp_dir", str(tmp_path / "native")],
                   cwd=tmp_path, env=env, check=True, timeout=180)
