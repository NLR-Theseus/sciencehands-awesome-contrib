"""Small, time-bounded MNIST workload; training must run on a Slurm CUDA node."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import time


def main() -> None:
    import torch
    from torch import nn
    from torchvision.datasets import MNIST

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("metrics.json"))
    parser.add_argument("--download-only", action="store_true")
    args = parser.parse_args()

    train = MNIST(args.data_dir, train=True, download=args.download_only)
    test = MNIST(args.data_dir, train=False, download=args.download_only)
    if args.download_only:
        print(f"MNIST staged: {len(train)} training, {len(test)} test examples")
        return

    if not os.environ.get("SLURM_JOB_ID") or not torch.cuda.is_available():
        raise RuntimeError("Training requires a Slurm allocation with CUDA; no CPU fallback")
    torch.manual_seed(42)
    torch.cuda.manual_seed_all(42)
    torch.set_num_threads(4)
    device = torch.device("cuda")
    x_train = train.data.unsqueeze(1).to(device=device, dtype=torch.float32) / 255
    y_train = train.targets.to(device)
    x_test = test.data.unsqueeze(1).to(device=device, dtype=torch.float32) / 255
    y_test = test.targets.to(device)
    model = nn.Sequential(
        nn.Conv2d(1, 16, 3), nn.ReLU(), nn.MaxPool2d(2),
        nn.Conv2d(16, 32, 3), nn.ReLU(), nn.MaxPool2d(2),
        nn.Flatten(), nn.Linear(32 * 5 * 5, 128), nn.ReLU(), nn.Linear(128, 10),
    ).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
    loss_fn = nn.CrossEntropyLoss()
    epochs = 0
    torch.cuda.synchronize()
    started = time.monotonic()
    # Do real optimization for about a minute, rather than padding a short run with sleep.
    while epochs < 2 or time.monotonic() - started < 60:
        model.train()
        indices = torch.randperm(len(train), device=device)
        for batch in indices.split(256):
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(x_train[batch]), y_train[batch])
            loss.backward()
            optimizer.step()
            if time.monotonic() - started > 120:
                raise TimeoutError("MNIST training exceeded its 120-second budget")
        torch.cuda.synchronize()
        epochs += 1
        print(f"epoch={epochs} loss={loss.item():.6f}", flush=True)
    training_seconds = time.monotonic() - started

    model.eval()
    incorrect = 0
    loss_sum = 0.0
    with torch.inference_mode():
        for start in range(0, len(test), 512):
            target = y_test[start:start + 512]
            logits = model(x_test[start:start + 512])
            incorrect += int((logits.argmax(1) != target).sum().item())
            loss_sum += float(nn.functional.cross_entropy(
                logits, target, reduction="sum"
            ).item())
    metrics = {
        "job_id": os.environ["SLURM_JOB_ID"],
        "hostname": socket.gethostname(),
        "device": str(next(model.parameters()).device),
        "gpu_name": torch.cuda.get_device_name(0),
        "torch_version": torch.__version__,
        "epochs": epochs,
        "train_examples": len(train),
        "test_examples": len(test),
        "training_seconds": training_seconds,
        "test_incorrect": incorrect,
        "test_error": incorrect / len(test),
        "test_loss": loss_sum / len(test),
    }
    args.output.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    main()
