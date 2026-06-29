"""Device selection for Apple Silicon (no CUDA on this M5 Pro)."""

import torch


def torch_device() -> str:
    """Metal (mps) for torch/YOLO when available, else CPU."""
    return "mps" if torch.backends.mps.is_available() else "cpu"
