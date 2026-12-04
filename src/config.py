import numpy as np
from scipy.signal import get_window

SR = 48000
DEC = 6
N = 1024
HOP = N // 2
K = HOP / 1024
WIN = np.sqrt(get_window("hann", N)).astype(np.float32)[:, None]
NORM_SKIP = int(12 / K)
NORM_USE = int(24 / K)
NORM_MIN = int(8 / K)
INV16 = np.float32(1.0 / 32768.0)
EXTS = {".wav", ".flac", ".ogg", ".mp3"}
