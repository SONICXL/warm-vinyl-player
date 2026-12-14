from typing import List, Tuple

import numpy as np
import librosa

from config import LyricLine


class AudioLandscapeData:
    def __init__(self, mp3_path: str, num_bands: int = 42):
        y, sr = librosa.load(mp3_path, sr=22050, mono=True)
        self.duration = float(len(y) / sr)
        hop = 512
        self.fps_rate = sr / hop

        S = np.abs(librosa.stft(y, n_fft=1024, hop_length=hop))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)

        edges = np.geomspace(45, 11000, num_bands + 1)
        bands = np.zeros((num_bands, S.shape[1]), dtype=np.float32)
        for i in range(num_bands):
            mask = (freqs >= edges[i]) & (freqs < edges[i + 1])
            if np.any(mask):
                bands[i] = np.mean(S[mask], axis=0)

        bands = np.log1p(bands * 2.4)
        max_val = np.percentile(bands, 99.0) if bands.size else 1.0
        if max_val > 1e-6:
            bands = np.clip(bands / max_val, 0.0, 1.0)

        self.bands = bands.T
        self.bass = np.mean(self.bands[:, :6], axis=1) if num_bands >= 6 else np.zeros(len(self.bands))
        self.mids = np.mean(self.bands[:, 10:26], axis=1) if num_bands >= 26 else np.zeros(len(self.bands))

    def sample(self, time_sec: float) -> Tuple[np.ndarray, float, float]:
        if len(self.bands) == 0:
            return np.zeros(42, dtype=np.float32), 0.0, 0.0
        idx = int(np.clip(time_sec * self.fps_rate, 0, len(self.bands) - 1))
        return self.bands[idx], float(self.bass[idx]), float(self.mids[idx])

    def sync_plain_lines(self, plain_lines: List[str]) -> List[LyricLine]:
        """Раскладывает обычный текст по активным вокальным зонам трека."""
        if not plain_lines:
            return []
        if len(self.mids) < 10:
            step = max(1.5, (self.duration * 0.85) / len(plain_lines))
            return [LyricLine(2.0 + i * step, ln) for i, ln in enumerate(plain_lines)]

        kernel = np.ones(int(max(5, self.fps_rate * 0.6)))
        kernel /= len(kernel)
        smooth_mids = np.convolve(self.mids, kernel, mode="same")

        thresh = max(0.08, float(np.percentile(smooth_mids, 35)) * 0.9)
        active = np.where(smooth_mids > thresh)[0]
        if len(active) > 10:
            start_idx = int(active[0])
            end_idx = int(active[-1])
        else:
            start_idx = int(len(smooth_mids) * 0.08)
            end_idx = int(len(smooth_mids) * 0.92)

        if end_idx <= start_idx + 5:
            start_idx = 0
            end_idx = len(smooth_mids) - 1

        weights = np.clip(smooth_mids[start_idx : end_idx + 1] - thresh * 0.4, 0.05, 1.0)
        cum = np.cumsum(weights)
        cum = (cum - cum[0]) / max(1e-6, cum[-1] - cum[0])

        result: List[LyricLine] = []
        n = len(plain_lines)
        for i, line in enumerate(plain_lines):
            target = (i / max(1, n)) * 0.94
            rel_idx = int(np.searchsorted(cum, target))
            t_sec = (start_idx + rel_idx) / self.fps_rate
            if result and t_sec <= result[-1].time + 0.4:
                t_sec = result[-1].time + 0.4
            result.append(LyricLine(min(self.duration - 0.5, t_sec), line))
        return result