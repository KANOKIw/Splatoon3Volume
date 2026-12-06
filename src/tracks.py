import hashlib
import math
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from config import DEC, EXTS, INV16, SR


def load_audio(path: Path) -> np.ndarray:
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]
    if sr != SR:
        g = math.gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g, axis=0).astype(np.float32)
    return np.ascontiguousarray(x)


def list_audio(d: Path):
    if not d.is_dir():
        raise SystemExit(f"フォルダが見つかりません: {d}")
    files = sorted(p for p in d.iterdir() if p.suffix.lower() in EXTS)
    if not files:
        raise SystemExit(f"音声ファイルがありません: {d}")
    return files


def build_cache(path: Path, cache_dir: Path, need_dec: bool):
    st = path.stat()
    key = hashlib.md5(
        f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{SR}|{DEC}".encode()
    ).hexdigest()[:20]
    pcm_p = cache_dir / f"{key}.pcm.npy"
    dec_p = cache_dir / f"{key}.dec.npy"
    rms_p = cache_dir / f"{key}.rms.npy"
    if not (pcm_p.exists() and rms_p.exists() and (not need_dec or dec_p.exists())):
        x = load_audio(path)
        rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) + 1e-9
        if need_dec:
            dec = resample_poly(x.mean(axis=1), 1, DEC).astype(np.float32)
            np.save(dec_p, dec)
        pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype(np.int16)
        del x
        np.save(pcm_p, pcm)
        del pcm
        np.save(rms_p, np.array([rms]))
    mm = np.load(pcm_p, mmap_mode="r")
    dec = np.load(dec_p) if need_dec else None
    rms = float(np.load(rms_p)[0])
    return mm, dec, rms


class _Cached:
    def __init__(self, name, mm, rms):
        self.name = name
        self.mm = mm
        self.L = len(mm)
        self.rms = rms
        self.ram = None

    @property
    def full(self):
        r = self.ram
        return r if r is not None else self.mm

    def activate(self):
        if self.ram is None:
            self.ram = np.array(self.mm)

    def release(self):
        self.ram = None

    def window(self, idx):
        return self.full[idx].astype(np.float32) * INV16


class Track(_Cached):
    def __init__(self, name, mm, rms, dec):
        super().__init__(name, mm, rms)
        self.dec = dec

    def mono_at(self, idx):
        return self.window(idx).mean(axis=1)


class RepTrack(_Cached):
    pass


class RepPlayer:
    def __init__(self, track):
        self.track = track
        self.pos = None
