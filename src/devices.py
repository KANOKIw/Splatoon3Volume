import json
import sounddevice as sd
import ctypes
import locale
import sys

from config import HOP, IS_WINDOWS, SR, SETTINGS_DIR


SETTINGS_FILE = SETTINGS_DIR / "settings.json"


def api_ok(api_name):
    if sys.platform.startswith("win"):
        return "WASAPI" in api_name
    return True
LANG_JA = 0x11


def default_language():
    if IS_WINDOWS:
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "日本語" if (lang_id & 0x3FF) == LANG_JA else "English"
        except Exception:
            pass
    try:
        code = locale.getlocale()[0] or ""
    except Exception:
        code = ""
    return "日本語" if code.lower().startswith(("ja", "japanese")) else "English"


def load_settings():
    defaults = {
        "replace_enabled": False,
        "volume": 1.0,
        "se_volume": 1.0,
        "master": 1.0,
        "input_device_name": "",
        "output_device_name": "",
        "language": default_language(),
    }
    
    if not SETTINGS_FILE.exists():
        return defaults

    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass

    return defaults


def save_settings(settings):
    try:
        with SETTINGS_FILE.open("w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"[設定] 保存に失敗しました: {e}")


def find_wasapi_device(name, kind):
    if not name:
        return None

    channel_key = "max_input_channels" if kind == "input" else "max_output_channels"

    for i, d in enumerate(sd.query_devices()):
        api = sd.query_hostapis(d["hostapi"])["name"]

        if (api_ok(api)
                and d[channel_key] >= 2
                and d["name"] == name):
            return i

    return None

def parse_dev(v, kind):
    if v is None:
        return sd.default.device[0 if kind == "input" else 1]
    if str(v).isdigit():
        return int(v)
    return sd.query_devices(v, kind=kind)["index"]


def describe(i):
    info = sd.query_devices(i)
    api = sd.query_hostapis(info["hostapi"])["name"]
    return info, api, f"[{i}] {info['name']} / {api} / 既定 {info['default_samplerate']:.0f}Hz"


EXCLUSIVE = False


def set_exclusive(value):
    global EXCLUSIVE
    EXCLUSIVE = value


def wasapi_extra():
    if not IS_WINDOWS:
        return None
    try:
        return (sd.WasapiSettings(exclusive=True) if EXCLUSIVE
                else sd.WasapiSettings(auto_convert=True))
    except Exception:
        return None


def validate_device(idx, kind):
    info = sd.query_devices(idx)
    api = sd.query_hostapis(info["hostapi"])["name"]
    if not api_ok(api):
        raise ValueError("WASAPIのデバイスではありません" if IS_WINDOWS
                         else "使えないオーディオAPIです")
    ex = wasapi_extra()
    check = sd.check_input_settings if kind == "input" else sd.check_output_settings
    check(device=idx, channels=2, dtype="float32",
          extra_settings=ex, samplerate=SR)
    return ex


def check_device(arg, kind):
    idx = parse_dev(arg, kind)
    info, api, text = describe(idx)
    print(f"{'入力' if kind == 'input' else '出力'}: {text}")
    try:
        ex = validate_device(idx, kind)
    except Exception as e:
        raise SystemExit(
            f"\nこのデバイスは使えません: {e}\n"
            f"  -> WASAPIのデバイスを指定してください。\n"
            f"     開けない場合は、Windowsのサウンド設定でこのデバイスの形式を\n"
            f"     「2チャンネル, 48000 Hz」に変更してください")
    return idx, ex


def list_wasapi_devices():
    ins, outs = [], []
    for i, d in enumerate(sd.query_devices()):
        api = sd.query_hostapis(d["hostapi"])["name"]
        if not api_ok(api) or not d["name"].strip():
            continue
        label = f"{d['name']} [{i}]"
        if d["max_input_channels"] >= 2:
            ins.append((label, i))
        if d["max_output_channels"] >= 2:
            outs.append((label, i))
    return ins, outs


def auto_input(keyword):
    """名前が一致するWASAPI入力デバイスを探す。見つからなければ None(起動は続行)。"""
    cands = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] >= 2 and keyword.lower() in d["name"].lower():
            api = sd.query_hostapis(d["hostapi"])["name"]
            if api_ok(api):
                cands.append(i)
    if not cands:
        print(f"入力デバイス「{keyword}」が見つかりません。"
              "起動後に画面から入力デバイスを選択してください")
        return None
    print(f"入力デバイスを自動選択: {keyword}")
    return cands[0]


def default_output_device():
    """入力デバイスがないときの既定の出力デバイス(使えるAPIの中から選ぶ)"""
    apis = sd.query_hostapis()
    try:
        first = sd.default.hostapi
    except Exception:
        first = 0
    order = [first] + [k for k in range(len(apis)) if k != first]
    for k in order:
        a = apis[k]
        if api_ok(a["name"]) and a["default_output_device"] >= 0:
            return a["default_output_device"]
    return None


def prepare_devices(in_arg, out_arg, in_name):
    """(入力, 出力, extra) を返す。見つからないデバイスは None のまま起動を続ける。"""
    if in_arg is None:
        in_arg = auto_input(in_name)
    i = ex_i = None
    if in_arg is not None:
        i, ex_i = check_device(in_arg, "input")

    if out_arg is None:
        if i is not None:
            api = sd.query_devices(i)["hostapi"]
            out_arg = sd.query_hostapis(api)["default_output_device"]
        else:
            out_arg = default_output_device()
        if out_arg is None or out_arg < 0:
            print("既定の出力デバイスが見つかりません。起動後に画面から選択してください")
            out_arg = None
        else:
            print("出力デバイスを自動選択(既定の出力)")
    o = ex_o = None
    if out_arg is not None:
        o, ex_o = check_device(out_arg, "output")

    if i is not None and o is not None:
        api_i = sd.query_devices(i)["hostapi"]
        api_o = sd.query_devices(o)["hostapi"]
        if api_i != api_o:
            raise SystemExit(
                "\n入力と出力のデバイスの種類(MME / DirectSound / WASAPI など)が違います。\n"
                f"  入力: {describe(i)[2]}\n"
                f"  出力: {describe(o)[2]}\n"
                "  -> --list-devices で、入力と出力を同じ種類(例: どちらもWASAPI)から選んでください")
    return i, o, (ex_i, ex_o)


class AudioIO:
    def __init__(self, eng):
        self.eng = eng
        self.stream = None
        self.in_idx = None
        self.out_idx = None

    def _open(self, i, o):
        ex_i = validate_device(i, "input")
        ex_o = validate_device(o, "output")
        st = sd.Stream(samplerate=SR, blocksize=HOP, channels=2, dtype="float32",
                       latency="low", device=(i, o), extra_settings=(ex_i, ex_o),
                       callback=self.eng.callback)
        try:
            st.start()
        except Exception:
            st.close()
            raise
        self.stream = st
        self.in_idx, self.out_idx = i, o

    def start_safe(self, i, o):
        try:
            self.start(i, o)
            return True
        except Exception as e:
            print(f"[警告] デバイスを開けませんでした(無視して続行します): {e}")
            return False

    def stop(self):
        st, self.stream = self.stream, None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:
                pass

    def start(self, i, o):
        old = (self.in_idx, self.out_idx)
        self.stop()
        try:
            self._open(i, o)
        except Exception:
            self.in_idx, self.out_idx = None, None
            if old[0] is not None:
                try:
                    self._open(*old)
                except Exception:
                    pass
            raise
        self.eng.reset_tracking()
