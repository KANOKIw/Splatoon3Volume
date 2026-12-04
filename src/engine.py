import math
import random
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.signal import resample_poly

from config import DEC, HOP, K, N, NORM_MIN, NORM_SKIP, NORM_USE, SR, WIN
from dsp import Ring, approach, ncc_search, refine
from tracks import RepPlayer


class Replacer:
    def __init__(self, tracks, rep_tracks, threshold, detect_sec, lose_thr,
                 fallback="random"):
        self.tracks = tracks
        self.rep_tracks = rep_tracks
        self.fallback_mode = fallback
        self.pairs = {}
        self.fallback = []
        if tracks:
            self._build_pairs()
        self.loading = None
        self.load_error = None
        self.ready = False
        self.threshold = threshold
        self.detect_n = int(detect_sec * SR)
        self.lose_thr = lose_thr
        self.lose_count = 3
        self.sync_interval = 0.2
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.ring = Ring(SR * 20)

        self.replace_enabled = False
        self.volume = 1.0
        self.se_volume = 1.0
        self.master = 1.0
        self.master_gain = 1.0
        self.in_rms = 0.0
        self.out_rms = 0.0
        self.norm_on = True
        self.rep_norm = 1.0
        self.norm_valid = 0
        self.norm_cnt = 0
        self.norm_sum = 0.0
        self.monitor_q = None
        self.strength = 1.0

        self.trk = None
        self.rep = None
        self.se_gain = 1.0
        self.orig_gain = 1.0
        self.rep_gain = 0.0
        self.detected_name = "-"
        self.rep_name = "-"

        self.prev_in = np.zeros((HOP, 2), np.float32)
        self.tail = np.zeros((HOP, 2), np.float32)
        self.alpha = 1 - 0.05 * K
        self._reset_filter()
        self.running = True

    def set_tracks(self, tracks, rep_tracks):
        self.rep_tracks = rep_tracks
        self.tracks = tracks
        self._build_pairs()

    @staticmethod
    def _key(name):
        return name.split("@")[0].strip().casefold()

    def _build_pairs(self):
        det_keys = {self._key(t.name) for t in self.tracks}
        self.pairs = {}
        for t in self.tracks:
            k = self._key(t.name)
            self.pairs[t.name] = [r for r in self.rep_tracks
                                  if self._key(r.name) == k]
        unpaired = [r for r in self.rep_tracks
                    if self._key(r.name) not in det_keys]
        self.fallback = unpaired if unpaired else list(self.rep_tracks)
        n_ok = sum(1 for v in self.pairs.values() if v)
        print(f"対応付け: {n_ok}/{len(self.tracks)} 曲がファイル名で対応")
        for t in self.tracks:
            v = self.pairs[t.name]
            if v:
                print(f"  {t.name}  ->  {', '.join(r.name for r in v)}")
            else:
                print(f"  {t.name}  ->  (対応なし: fallback={self.fallback_mode})")
        orphan = [r.name for r in unpaired] if unpaired else []
        if orphan and n_ok:
            print(f"  ※ 検出曲に対応しない置き換え曲: {len(orphan)} 曲 (fallback用)")

    def reset_tracking(self):
        t = self.trk
        self.trk = None
        if t is not None:
            t[0].release()
        self.detected_name = "-"

    def _reset_filter(self):
        self.pxr = np.zeros((N // 2 + 1, 2), np.complex64)
        self.prr = np.zeros((N // 2 + 1, 2), np.float32)

    def callback(self, indata, outdata, frames, t, status):
        self.ring.write(indata.mean(axis=1))
        end = self.ring.n
        state = self.trk
        replace_on = self.replace_enabled
        ready = (not self.norm_on) or self.norm_cnt >= NORM_MIN

        if state is None:
            out = self.prev_in.copy()
            self.tail[:] = 0
            self.se_gain = 1.0
            self.orig_gain = 1.0
        else:
            trk, b_abs, b_pos = state
            start = (b_pos + (end - 2 * HOP) - b_abs) % trk.L
            R = trk.window((start + np.arange(N)) % trk.L)
            X = np.concatenate([self.prev_in, indata], axis=0)

            Xf = np.fft.rfft(X * WIN, axis=0)
            Rf = np.fft.rfft(R * WIN, axis=0)
            a = self.alpha
            self.pxr = a * self.pxr + (1 - a) * Xf * np.conj(Rf)
            self.prr = a * self.prr + (1 - a) * (np.abs(Rf) ** 2)
            H = self.pxr / (self.prr + 1e-8)
            mag = np.abs(H)
            H = np.where(mag > 2.0, H * (2.0 / np.maximum(mag, 1e-9)), H)

            rp = self.rep
            if (self.norm_on and rp is not None and self.norm_cnt < NORM_USE
                    and float(np.sqrt(np.mean(R ** 2))) > 0.3 * trk.rms):
                self.norm_valid += 1
                if self.norm_valid > NORM_SKIP:
                    den = float(np.sum(np.abs(Rf) ** 2)) + 1e-12
                    g = math.sqrt(float(np.sum(np.abs(H) ** 2 * np.abs(Rf) ** 2)) / den)
                    self.norm_sum += g
                    self.norm_cnt += 1
                    n = (self.norm_sum / self.norm_cnt) * trk.rms / rp.track.rms
                    self.rep_norm = min(max(n, 0.02), 30.0)

            Ef = Xf - self.strength * H * Rf
            e = np.fft.irfft(Ef, n=N, axis=0).astype(np.float32) * WIN
            canc = self.tail + e[:HOP]
            self.tail = e[HOP:]

            bgm_o = self.prev_in - canc
            muted = replace_on and ready and self.rep is not None
            sg0 = self.se_gain
            sg1 = approach(sg0, self.se_volume, 0.07 * K * max(self.se_volume, 0.05))
            og0 = self.orig_gain
            og1 = approach(og0, 0.0 if muted else self.volume,
                           0.07 * K * max(self.volume, 0.05))
            sr_ = np.linspace(sg0, sg1, HOP, endpoint=False, dtype=np.float32)[:, None]
            or_ = np.linspace(og0, og1, HOP, endpoint=False, dtype=np.float32)[:, None]
            out = canc * self.se_volume + bgm_o * (0.0 if muted else self.volume)
            self.se_gain = sg1
            self.orig_gain = og1

        rep = self.rep
        if rep is not None:
            if rep.pos is None:
                if state is not None:
                    trk_, b_abs_, b_pos_ = state
                    rep.pos = ((b_pos_ + (end - 2 * HOP) - b_abs_) % trk_.L) % rep.track.L
                else:
                    rep.pos = 0
            scale = self.volume * (self.rep_norm if self.norm_on else 1.0)
            tgt = scale if (state is not None and replace_on and ready) else 0.0
            g0 = self.rep_gain
            if state is None:
                g1 = approach(g0, 0.0, 0.07 * K * max(scale, 0.05))
            else:
                g1 = tgt
            gr = np.full((HOP, 1), g1, dtype=np.float32)
            idx = (rep.pos + np.arange(HOP)) % rep.track.L
            out = out + rep.track.window(idx) * gr
            rep.pos = (rep.pos + HOP) % rep.track.L
            self.rep_gain = g1
            if state is None and g1 < 1e-3:
                rep.track.release()
                self.rep = None
                self.rep_name = "-"

        g0 = self.master_gain
        g1 = approach(g0, self.master, 0.05 * K * max(self.master, 1.0))
        mr = np.linspace(g0, g1, HOP, endpoint=False, dtype=np.float32)[:, None]
        self.master_gain = g1
        outdata[:] = np.clip(out * self.master, -1.0, 1.0)
        self.in_rms = float(np.sqrt(np.mean(indata ** 2)))
        self.out_rms = float(np.sqrt(np.mean(outdata ** 2)))
        if self.monitor_q is not None:
            self.monitor_q.append(outdata.copy())
        self.prev_in = indata.copy()

    def detect(self, x, end_abs):
        xd = resample_poly(x, 1, DEC).astype(np.float32)
        def one(t):
            if len(t.dec) <= len(xd):
                return None
            c = ncc_search(t.dec, xd)
            k = int(c.argmax())
            return float(c[k]), k, t

        scores = [r for r in self.pool.map(one, self.tracks) if r]
        if not scores:
            return None
        scores.sort(key=lambda s: -s[0])
        best = scores[0]
        if best[0] < self.threshold:
            return None
        if len(scores) > 1 and scores[1][0] * 1.5 > best[0]:
            return None
        r = refine(best[2], x, best[1] * DEC, DEC * 8)
        if r is None:
            return None
        m, v = r
        return best[2], end_abs - len(x), m, v

    def relocate(self, trk, x):
        xd = resample_poly(x, 1, DEC).astype(np.float32)
        if len(trk.dec) <= len(xd):
            return None
        c = ncc_search(trk.dec, xd)
        k = int(c.argmax())
        return refine(trk, x, k * DEC, DEC * 8)

    def _resync(self, x, end_abs):
        trk, b_abs, b_pos = self.trk
        s0 = end_abs - len(x)
        expected = (b_pos + s0 - b_abs) % trk.L
        r = refine(trk, x, expected, int(0.2 * SR))
        if r is None or r[1] < self.threshold:
            xs = x[-int(0.8 * SR):]
            g = self.relocate(trk, xs)
            if g and g[1] >= self.threshold and (r is None or g[1] > 1.5 * r[1]):
                r = g
                s0 = end_abs - len(xs)
                expected = (b_pos + s0 - b_abs) % trk.L
        if r is None or r[1] < self.lose_thr:
            return False
        m = r[0]
        shift = (m - expected + trk.L // 2) % trk.L - trk.L // 2

        if abs(shift) > 2 * SR:
            return False

        if m != expected:
            self.trk = (trk, s0, m)
            if abs(shift) > 64:
                self.pxr = self.pxr * 0.2
                self.prr = self.prr * 0.2
                print(f"[位置補正] {trk.name}: {shift / SR:+.2f}秒")
        return True


    def start_replacement(self, trk):
        cands = self.pairs.get(trk.name) or []
        if not cands and self.fallback_mode == "random":
            cands = self.fallback
        if not cands:
            print(f"[置き換え] {trk.name}: 対応する曲がありません")
            self.rep = None
            self.rep_name = "(対応なし)"
            return
        t = random.choice(cands)
        self.rep_gain = 0.0
        self.rep_norm = 1.0
        self.norm_valid = 0
        self.norm_cnt = 0
        self.norm_sum = 0.0
        t.activate()
        old = self.rep
        self.rep = RepPlayer(t)
        if old is not None and old.track is not t:
            old.track.release()
        self.rep_name = t.name
        print(f"[置き換え] {trk.name} -> {t.name}")

    def worker(self):
        misses = 0
        last_sync = time.time()
        min_abs = 0
        while self.running:
            time.sleep(0.1 if self.trk is None else 0.1)
            if self.trk is None:
                avail = self.ring.n - min_abs
                n = min(self.detect_n, avail)
                if n < int(1.5 * SR):
                    continue
                snap = self.ring.last(n)
                if snap is None:
                    continue
                x, end_abs = snap
                if np.sqrt(np.mean(x ** 2)) < 1e-3:
                    continue
                res = self.detect(x, end_abs)
                if res:
                    trk, s0, m, v = res
                    trk.activate()
                    self._reset_filter()
                    self.trk = (trk, s0, m)
                    self.detected_name = trk.name
                    self.start_replacement(trk)
                    misses = 0
                    last_sync = time.time()
                    print(f"[検出] {trk.name}  ncc={v:.2f}")
            elif time.time() - last_sync > self.sync_interval:
                last_sync = time.time()
                n = int(1.5 * SR)
                snap = self.ring.last(n)
                if snap is None:
                    continue
                x, end_abs = snap
                trk = self.trk[0]
                if self._resync(x, end_abs):
                    misses = 0
                else:
                    misses += 1
                    if misses >= self.lose_count:
                        print("[終了] BGMを見失いました。置き換えを停止します")
                        min_abs = end_abs - int(2.0 * SR)
                        self.trk = None
                        trk.release()
                        self.detected_name = "-"
                        misses = 0
