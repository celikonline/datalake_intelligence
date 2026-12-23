"""Günlük işlem hacmi için küçük PyTorch modeli."""

import numpy as np
import torch

LAGS = 5


class VolumeNet(torch.nn.Module):
    """Son 5 iş günü (ölçekli log hacim) + haftanın günü → sonraki gün.

    Çıktı, son günlerin ortalamasına eklenen düzeltmedir; ölçek modelle saklanır.
    """

    def __init__(self, mean: float = 0.0, std: float = 1.0):
        super().__init__()
        self.register_buffer("mean", torch.tensor(float(mean)))
        self.register_buffer("std", torch.tensor(float(std)))
        self.body = torch.nn.Sequential(
            torch.nn.Linear(LAGS + 5, 8), torch.nn.Tanh(), torch.nn.Linear(8, 1),
        )

    def forward(self, x):
        return x[:, :LAGS].mean(1, keepdim=True) + self.body(x)


def row(history: list[float], weekday: int, mean: float, std: float) -> np.ndarray:
    lags = (np.log1p(np.array(history[-LAGS:], dtype="float64")) - mean) / std
    day = np.zeros(5)
    day[weekday] = 1
    return np.concatenate([lags, day]).astype("float32")


def predict_next(model: VolumeNet, history: list[float], weekday: int) -> float:
    mean, std = model.mean.item(), model.std.item()
    model.eval()
    with torch.no_grad():
        z = model(torch.from_numpy(row(history, weekday, mean, std))[None]).item()
    return float(np.expm1(z * std + mean))
