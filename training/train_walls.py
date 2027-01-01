"""
Teaches a small net to see walls, doors, windows and stairs on floor plans, from the invented drawings of training/wall_drawings.py only.

    python -m training.train_walls learn walls.pt --hours 3        goes on where walls.pt stopped
    python -m training.train_walls check walls.pt                  on invented drawings it has never seen
    python -m training.train_walls onnx walls.pt walls.onnx        the file that backend/wall_model.py uses

Needs PyTorch, which the app itself does not. The net is a "U": on the way down it sees more and more of the plan at once, on the way up it says for each pixel what is there.
"""

from __future__ import annotations

import argparse
import itertools
import math
import random
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import cv2
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from training.wall_drawings import drawing

CROP, BATCH = 512, 8
HIDDEN = 9_000_000  # drawings from this number on are for checking and never learned from
WIDTHS = (32, 64, 112, 176, 256)
KINDS = 6


def _two(a: int, b: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(a, b, 3, padding=1, bias=False), nn.BatchNorm2d(b), nn.ReLU(True), nn.Conv2d(b, b, 3, padding=1, bias=False), nn.BatchNorm2d(b), nn.ReLU(True))


class Net(nn.Module):
    def __init__(self, widths: Tuple[int, ...] = WIDTHS) -> None:
        super().__init__()
        self.down = nn.ModuleList([_two(4 if not n else widths[n - 1], w) for n, w in enumerate(widths)])
        last = widths[-1]
        self.around = nn.ModuleList([nn.Sequential(nn.Conv2d(last, last // 4, 3, padding=r, dilation=r, bias=False), nn.BatchNorm2d(last // 4), nn.ReLU(True)) for r in (1, 3, 6, 10)])
        self.up = nn.ModuleList([_two(widths[n] + widths[n - 1], widths[n - 1]) for n in range(len(widths) - 1, 0, -1)])
        self.out = nn.Conv2d(widths[0], KINDS * 4, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = F.pixel_unshuffle(x, 2)  # four neighbours become one place with four numbers: a quarter of the work, and nothing is lost
        kept: List[torch.Tensor] = []
        for n, step in enumerate(self.down):
            x = step(x if not n else F.max_pool2d(x, 2))
            kept.append(x)
        x = x + torch.cat([look(x) for look in self.around], 1)
        for n, step in enumerate(self.up):
            x = step(torch.cat([F.interpolate(x, scale_factor=2.0, mode="nearest"), kept[-2 - n]], 1))
        return F.pixel_shuffle(self.out(x), 2)


class Drawings(torch.utils.data.IterableDataset):  # type: ignore[type-arg]
    """Pieces of new drawings without end: none is seen twice."""

    def __init__(self, first: int) -> None:
        self.first = first

    def __iter__(self) -> Iterator[Tuple[torch.Tensor, torch.Tensor]]:
        cv2.setNumThreads(1)
        info = torch.utils.data.get_worker_info()
        mine, all_of_them = (info.id, info.num_workers) if info else (0, 1)
        for seed in itertools.count(self.first + mine, all_of_them):
            luck = random.Random(seed)
            try:
                ink, answer = drawing(seed)
            except (ValueError, cv2.error, IndexError):
                continue
            zoom = luck.uniform(720, 1400) / max(ink.shape)
            size = max(CROP, round(ink.shape[1] * zoom)), max(CROP, round(ink.shape[0] * zoom))
            ink = cv2.resize(ink, size, interpolation=cv2.INTER_AREA if zoom < 1 else cv2.INTER_LINEAR)
            answer = smaller(answer, size)
            for _ in range(2):
                y, x = luck.randint(0, ink.shape[0] - CROP), luck.randint(0, ink.shape[1] - CROP)
                part = answer[y:y + CROP, x:x + CROP]
                if (part > 0).mean() > 0.1 or luck.random() < 0.2:
                    yield torch.from_numpy(ink[y:y + CROP, x:x + CROP].copy())[None], torch.from_numpy(part.astype(np.int64))


def smaller(answer: np.ndarray, size: Tuple[int, int]) -> np.ndarray:
    """Thin walls stay when the picture gets smaller: a place is wall when a good part of it is."""
    parts = np.stack([cv2.resize((answer == k).astype(np.float32), size, interpolation=cv2.INTER_AREA if size[0] < answer.shape[1] else cv2.INTER_LINEAR) for k in range(KINDS)])
    parts[2:5] *= 1.9
    return parts.argmax(0).astype(np.uint8)


def loss_of(said: torch.Tensor, right: torch.Tensor, weight: torch.Tensor) -> torch.Tensor:
    plain = F.cross_entropy(said, right, weight=weight)
    share = said.softmax(1)
    wanted = F.one_hot(right, KINDS).permute(0, 3, 1, 2).to(share.dtype)
    both, all_of_it = (share * wanted).sum((0, 2, 3)), (share + wanted).sum((0, 2, 3))
    return plain + (1 - (2 * both + 1) / (all_of_it + 1))[2:].mean()


def learn(file: Path, hours: float, workers: int, steps: int, rate: float) -> None:
    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    net = Net().to(device)
    kept: Dict[str, Any] = torch.load(file, map_location="cpu", weights_only=True) if file.exists() else {}
    mean = {k: v.clone().float() if v.is_floating_point() else v.clone() for k, v in (kept.get("mean") or net.state_dict()).items()}
    optimizer = torch.optim.AdamW(net.parameters(), rate, weight_decay=0.01)
    if kept:
        net.load_state_dict(kept["net"])
        optimizer.load_state_dict(kept["optimizer"])
    mean = {k: v.to(device) for k, v in mean.items()}
    done = int(kept.get("step", 0))
    weight = torch.tensor([0.6, 0.7, 1.5, 2.0, 1.8, 1.5], device=device)
    loader = iter(torch.utils.data.DataLoader(Drawings(int(kept.get("next", 0))), BATCH, num_workers=workers, prefetch_factor=4))
    begun, told, total, seen = time.time(), time.time(), 0.0, 0
    net.train()
    while done < steps and time.time() - begun < hours * 3600:
        for group in optimizer.param_groups:
            group["lr"] = rate * min(1, (done + 1) / 300) * (0.02 + 0.98 * (1 + math.cos(math.pi * done / steps)) / 2)
        ink, right = next(loader)
        loss = loss_of(net(ink.to(device).float() / 255), right.to(device), weight)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        optimizer.step()
        done += 1
        if done % 8 == 0:  # the mean of the last steps knows more than the last one
            with torch.no_grad():
                keep = min(0.985, (1 + done / 8) / (10 + done / 8))
                for k, v in net.state_dict().items():
                    mean[k] = mean[k].lerp(v, 1 - keep) if v.is_floating_point() else v.clone()
        if done % 20 == 0:
            total, seen = total + float(loss.detach()), seen + 1
        if done % 200 == 0:
            print(f"step {done}  loss {total / max(1, seen):.3f}  {200 / (time.time() - told):.2f} steps a second", flush=True)
            total, seen, told = 0.0, 0, time.time()
        if done % 1000 == 0 or done == steps:
            _keep(file, net, mean, optimizer, done, kept)
    _keep(file, net, mean, optimizer, done, kept)


def _keep(file: Path, net: Net, mean: Dict[str, torch.Tensor], optimizer: torch.optim.Optimizer, done: int, kept: Dict[str, Any]) -> None:
    first = int(kept.get("next", 0))
    beside = file.with_suffix(".new")
    torch.save({"net": net.state_dict(), "mean": mean, "optimizer": optimizer.state_dict(), "step": done, "next": first + (done - int(kept.get("step", 0))) * BATCH + 1000}, beside)
    beside.replace(file)


def loaded(file: Path) -> Net:
    net = Net()
    net.load_state_dict(torch.load(file, map_location="cpu", weights_only=True)["mean"])
    return net.eval()


def check(file: Path, count: int) -> None:
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    net = loaded(file).to(device)
    both, either = np.zeros(KINDS), np.zeros(KINDS)
    for seed in range(HIDDEN, HIDDEN + count):
        ink, answer = drawing(seed)
        zoom = 1024 / max(ink.shape)
        size = round(ink.shape[1] * zoom / 32) * 32, round(ink.shape[0] * zoom / 32) * 32
        answer = smaller(answer, size)
        with torch.no_grad():
            said = net(torch.from_numpy(cv2.resize(ink, size, interpolation=cv2.INTER_AREA))[None, None].to(device).float() / 255)[0].argmax(0).cpu().numpy()
        for k in range(KINDS):
            both[k] += ((said == k) & (answer == k)).sum()
            either[k] += ((said == k) | (answer == k)).sum()
    print("the same of both:", {name: round(float(a / max(1, b)), 3) for name, a, b in zip(("outside", "room", "wall", "door", "window", "stairs"), both, either)})


def to_onnx(file: Path, out: Path) -> None:
    from torch.onnx._internal.torchscript_exporter import onnx_proto_utils
    onnx_proto_utils._add_onnxscript_fn = lambda model, _: model  # only this step would need the package onnx, and it does nothing here
    torch.onnx.export(loaded(file), (torch.zeros(1, 1, 512, 512),), str(out), input_names=["ink"], output_names=["kinds"], dynamic_axes={"ink": {2: "high", 3: "wide"}, "kinds": {2: "high", 3: "wide"}}, opset_version=17, dynamo=False)
    print(out, round(out.stat().st_size / 1e6, 1), "MB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("learn", "check", "onnx"))
    parser.add_argument("file", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--hours", type=float, default=3)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--steps", type=int, default=40000)
    parser.add_argument("--rate", type=float, default=0.002)
    parser.add_argument("--count", type=int, default=60)
    said = parser.parse_args()
    if said.what == "learn":
        learn(said.file, said.hours, said.workers, said.steps, said.rate)
    elif said.what == "check":
        check(said.file, said.count)
    else:
        to_onnx(said.file, said.out)


if __name__ == "__main__":
    main()
