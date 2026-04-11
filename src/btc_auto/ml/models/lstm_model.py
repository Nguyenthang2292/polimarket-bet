from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import numpy as np


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -35.0, 35.0)))


class _FallbackSequenceModel:
    def __init__(self, feature_dim: int) -> None:
        self.weights = np.zeros(feature_dim, dtype=np.float32)
        self.bias = 0.0

    def predict(self, sequence: np.ndarray) -> float:
        vec = np.asarray(sequence, dtype=np.float32).mean(axis=0)
        logit = float(vec @ self.weights + self.bias)
        return float(_sigmoid(np.array([logit], dtype=np.float32))[0])

    def update(self, sequences: np.ndarray, labels: np.ndarray, *, steps: int = 3, lr: float = 1e-3) -> None:
        X = np.asarray(sequences, dtype=np.float32).mean(axis=1)
        y = np.asarray(labels, dtype=np.float32).reshape(-1, 1)
        w = self.weights.reshape(-1, 1)
        b = float(self.bias)

        for _ in range(max(1, int(steps))):
            logits = (X @ w) + b
            preds = _sigmoid(logits)
            err = preds - y
            grad_w = (X.T @ err) / float(max(1, X.shape[0]))
            grad_b = float(np.mean(err))
            w -= lr * grad_w
            b -= lr * grad_b

        self.weights = w.reshape(-1).astype(np.float32)
        self.bias = float(b)


class LSTMMLModel:
    def __init__(
        self,
        seq_len: int = 20,
        feature_dim: int = 32,
        hidden_size: int = 64,
        num_layers: int = 2,
        dropout: float = 0.2,
    ) -> None:
        self._seq_len = int(seq_len)
        self._feature_dim = int(feature_dim)
        self._torch_backend = False
        self._model: Any | None = None
        self._optimizer: Any | None = None
        self._criterion: Any | None = None
        self._fallback = _FallbackSequenceModel(feature_dim=self._feature_dim)
        self._torch = None

        try:
            import torch
            import torch.nn as nn

            class _TorchLSTM(nn.Module):
                def __init__(self) -> None:
                    super().__init__()
                    self.lstm = nn.LSTM(
                        input_size=feature_dim,
                        hidden_size=hidden_size,
                        num_layers=num_layers,
                        dropout=dropout,
                        batch_first=True,
                    )
                    self.fc1 = nn.Linear(hidden_size, 32)
                    self.fc2 = nn.Linear(32, 1)
                    self.relu = nn.ReLU()

                def forward(self, x):
                    out, _ = self.lstm(x)
                    out = out[:, -1, :]
                    out = self.relu(self.fc1(out))
                    out = self.fc2(out)
                    return out

            self._torch = torch
            self._model = _TorchLSTM()
            self._optimizer = torch.optim.Adam(self._model.parameters(), lr=1e-4)
            self._criterion = torch.nn.BCEWithLogitsLoss()
            self._torch_backend = True
        except Exception:
            self._torch_backend = False

    @property
    def backend(self) -> str:
        return "torch" if self._torch_backend else "fallback"

    def predict_proba(self, sequence: np.ndarray) -> float:
        seq = np.asarray(sequence, dtype=np.float32)
        if seq.ndim != 2:
            raise ValueError("LSTM sequence must have shape (seq_len, feature_dim)")

        if self._torch_backend and self._torch is not None and self._model is not None:
            with self._torch.no_grad():
                x = self._torch.tensor(seq.reshape(1, seq.shape[0], seq.shape[1]), dtype=self._torch.float32)
                logits = self._model(x)
                prob = self._torch.sigmoid(logits).detach().cpu().numpy().reshape(-1)[0]
            if not np.isfinite(prob):
                return 0.5
            return float(max(0.0, min(1.0, float(prob))))

        return self._fallback.predict(seq)

    def predict_proba_batch(self, sequences: np.ndarray) -> np.ndarray:
        seq = np.asarray(sequences, dtype=np.float32)
        if seq.size == 0:
            return np.array([], dtype=np.float32)

        if self._torch_backend and self._torch is not None and self._model is not None:
            with self._torch.no_grad():
                x = self._torch.tensor(seq, dtype=self._torch.float32)
                logits = self._model(x)
                probs = self._torch.sigmoid(logits).detach().cpu().numpy().reshape(-1)
            probs = np.nan_to_num(probs, nan=0.5, posinf=1.0, neginf=0.0)
            return np.clip(probs.astype(np.float32), 0.0, 1.0)

        return np.asarray([self._fallback.predict(item) for item in seq], dtype=np.float32)

    def update(self, sequences: np.ndarray, labels: np.ndarray) -> None:
        seq = np.asarray(sequences, dtype=np.float32)
        y = np.asarray(labels, dtype=np.float32).reshape(-1)
        if seq.size == 0 or y.size == 0:
            return

        if self._torch_backend and self._torch is not None and self._model is not None and self._optimizer is not None and self._criterion is not None:
            x_t = self._torch.tensor(seq, dtype=self._torch.float32)
            y_t = self._torch.tensor(y.reshape(-1, 1), dtype=self._torch.float32)
            state_before = {name: tensor.detach().clone() for name, tensor in self._model.state_dict().items()}
            self._model.train()
            try:
                for _ in range(3):
                    self._optimizer.zero_grad(set_to_none=True)
                    logits = self._model(x_t)
                    loss = self._criterion(logits, y_t)
                    if not bool(self._torch.isfinite(loss).all()):
                        raise RuntimeError("LSTM loss became non-finite")
                    loss.backward()

                    grad_ok = True
                    for param in self._model.parameters():
                        grad = param.grad
                        if grad is None:
                            continue
                        if not bool(self._torch.isfinite(grad).all()):
                            grad_ok = False
                            break
                    if not grad_ok:
                        raise RuntimeError("LSTM gradients became non-finite")

                    self._optimizer.step()

                param_ok = True
                for param in self._model.parameters():
                    if not bool(self._torch.isfinite(param).all()):
                        param_ok = False
                        break
                if not param_ok:
                    raise RuntimeError("LSTM parameters became non-finite")
            except Exception:
                self._model.load_state_dict(state_before)
            finally:
                self._model.eval()
            return

        self._fallback.update(seq, y, steps=3, lr=1e-3)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._torch_backend and self._torch is not None and self._model is not None:
            payload = {
                "backend": "torch",
                "state_dict": self._model.state_dict(),
            }
            self._torch.save(payload, path)
            return

        payload = {
            "backend": "fallback",
            "weights": self._fallback.weights,
            "bias": self._fallback.bias,
        }
        with path.open("wb") as fp:
            pickle.dump(payload, fp)

    def load(self, path: Path) -> None:
        if self._torch_backend and self._torch is not None and self._model is not None:
            payload = self._torch.load(path, map_location="cpu")
            if isinstance(payload, dict) and payload.get("backend") == "torch":
                self._model.load_state_dict(payload.get("state_dict") or {})
                self._model.eval()
                return

        with path.open("rb") as fp:
            payload = pickle.load(fp)
        self._fallback.weights = np.asarray(payload.get("weights"), dtype=np.float32)
        self._fallback.bias = float(payload.get("bias") or 0.0)
