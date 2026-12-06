import threading

import numpy as np
from scipy.signal import fftconvolve


def ncc_search(ref, x):
    n = len(x)
    corr = fftconvolve(ref, x[::-1], mode="valid")
    cs = np.concatenate([[0.0], np.cumsum(ref.astype(np.float64) ** 2)])
    er = cs[n:] - cs[: len(ref) - n + 1]
    er = er + 1e-3 * er.mean() + 1e-12
    ex = float(np.sum(x.astype(np.float64) ** 2)) + 1e-12
    return corr / np.sqrt(er * ex)


def refine(trk, x, approx, search):
    n = len(x)
    lo = approx - search
    idx = (lo + np.arange(n + 2 * search)) % trk.L
    c = ncc_search(trk.mono_at(idx), x)
    k = int(c.argmax())
    return (lo + k) % trk.L, float(c[k])


def approach(a, b, step):
    return a + max(-step, min(step, b - a))


class Ring:
    def __init__(self, size):
        self.buf = np.zeros(size, np.float32)
        self.size = size
        self.n = 0
        self.lock = threading.Lock()

    def write(self, x):
        with self.lock:
            idx = (self.n + np.arange(len(x))) % self.size
            self.buf[idx] = x
            self.n += len(x)

    def last(self, n):
        with self.lock:
            if self.n < n:
                return None
            idx = (self.n - n + np.arange(n)) % self.size
            return self.buf[idx].copy(), self.n
