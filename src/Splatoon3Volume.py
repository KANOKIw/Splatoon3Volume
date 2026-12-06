import argparse
import threading
import traceback
from collections import deque
from contextlib import ExitStack
from pathlib import Path

import sounddevice as sd

from config import HOP, SR, default_bgm_dir, CACHE_DIR, create_start_menu_shortcut
from devices import AudioIO, check_device, prepare_devices, set_exclusive
from engine import Replacer
from gui import run_gui
from tracks import RepTrack, Track, build_cache, list_audio
from devices import load_settings, find_wasapi_device


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bgm-dir", type=Path, default=default_bgm_dir())
    ap.add_argument("--detect-subdir", default="splatoon3")
    ap.add_argument("--replace-subdir", default="splatoon2")
    ap.add_argument("--fallback", choices=["random", "none"], default="random",
                    help="ファイル名で対応しない検出曲の扱い")
    ap.add_argument("--master", type=float, default=100.0,
                    help="主音量の初期値(%%)。100=入力と同じ大きさ")
    ap.add_argument("--in-device", help="省略すると --in-name の名前で自動選択")
    ap.add_argument("--in-name", default="USB3.0 Audio",
                    help="入力デバイスの自動選択に使う名前(部分一致)")
    ap.add_argument("--out-device")
    ap.add_argument("--monitor-device",
                    help="同じ音をもう1つの出力にも流す(例: OBS用の仮想デバイスにメイン出力、こちらに自分用スピーカー)")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--threshold", type=float, default=0.15)
    ap.add_argument("--lose-threshold", type=float, default=0.05,
                    help="BGMを見失ったと判定する相関の下限。小さいほど粘る(鈍感)")
    ap.add_argument("--lose-count", type=int, default=3,
                    help="この回数連続で検出に失敗したときだけ置き換え曲を切り替える")
    ap.add_argument("--exclusive", action="store_true",
                    help="WASAPI排他モード(さらに低遅延。48kHz/2chで直接開けるデバイスのみ)")
    ap.add_argument("--detect-sec", type=float, default=3.0)
    settings = load_settings()
    args = ap.parse_args()

    if args.list_devices:
        print(sd.query_devices())
        return

    set_exclusive(args.exclusive)
    in_arg = args.in_device
    out_arg = args.out_device

    if in_arg is None:
        saved_in = find_wasapi_device(
            settings["input_device_name"], "input"
        )
        if saved_in is not None:
            in_arg = saved_in

    if out_arg is None:
        saved_out = find_wasapi_device(
            settings["output_device_name"], "output"
        )
        if saved_out is not None:
            out_arg = saved_out

    in_dev, out_dev, extra = prepare_devices(
        in_arg, out_arg, args.in_name
    )
    mon_dev = mon_extra = None
    if args.monitor_device:
        mon_dev, mon_extra = check_device(args.monitor_device, "output")

    det_files = list_audio(args.bgm_dir / args.detect_subdir)
    rep_files = list_audio(args.bgm_dir / args.replace_subdir)

    eng = Replacer([], [], args.threshold,
                   args.detect_sec, args.lose_threshold, args.fallback)
    eng.lose_count = args.lose_count
    eng.replace_enabled = bool(settings["replace_enabled"])
    eng.volume = float(settings["volume"])
    eng.se_volume = float(settings["se_volume"])
    eng.master = float(settings["master"])
    eng.master_gain = eng.master
    io = AudioIO(eng)

    stack = ExitStack()
    stack.callback(io.stop)

    create_start_menu_shortcut()

    def load_all():
        try:
            total = len(det_files) + len(rep_files)
            done = 0
            print("音源を読み込み中...(初回のみ変換のため時間がかかります)")
            tracks = []
            for k, p in enumerate(det_files, 1):
                done += 1
                eng.loading = (p.name, done, total)
                print(f"  検出用 {k}/{len(det_files)}: {p.name}")
                mm, dec, rms = build_cache(p, CACHE_DIR, True)
                tracks.append(Track(p.stem, mm, rms, dec))
            rep_tracks = []
            for k, p in enumerate(rep_files, 1):
                done += 1
                eng.loading = (p.name, done, total)
                print(f"  置き換え用 {k}/{len(rep_files)}: {p.name}")
                mm, _, rms = build_cache(p, CACHE_DIR, False)
                rep_tracks.append(RepTrack(p.stem, mm, rms))
            if not eng.running:
                return
            eng.set_tracks(tracks, rep_tracks)
            threading.Thread(target=eng.worker, daemon=True).start()

            if in_dev is not None and out_dev is not None:
                io.start_safe(in_dev, out_dev)
            else:
                print("入力/出力デバイスが未選択のため、音声処理は開始していません"
                      "(画面からデバイスを選択してください)")

            if mon_dev is not None:
                q = deque(maxlen=6)
                eng.monitor_q = q
                started = [False]

                def mon_cb(outdata, frames, t, status):
                    if not started[0]:
                        if len(q) < 0:
                            outdata[:] = 0
                            return
                        started[0] = True
                    try:
                        outdata[:] = q.popleft()
                    except IndexError:
                        outdata[:] = 0

                stack.enter_context(sd.OutputStream(
                    samplerate=SR, blocksize=HOP, channels=2, dtype="float32",
                    latency="low", device=mon_dev, extra_settings=mon_extra,
                    callback=mon_cb))

            eng.loading = None
            eng.ready = True
        except Exception as e:
            traceback.print_exc()
            eng.loading = None
            eng.load_error = str(e) or type(e).__name__

    threading.Thread(target=load_all, daemon=True).start()

    try:
        run_gui(eng, io, (in_dev, out_dev))
    finally:
        eng.running = False
        stack.close()


if __name__ == "__main__":
    main()
