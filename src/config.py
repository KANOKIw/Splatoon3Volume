import sys
import os
import numpy as np

from pathlib import Path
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

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

APP_NAME = "Splatoon3Volume"


def _env_path(name, fallback: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else fallback


def config_dir() -> Path:
    home = Path.home()
    if IS_WINDOWS:
        base = _env_path("APPDATA", home / "AppData" / "Roaming")
    elif IS_MAC:
        base = home / "Library" / "Application Support"
    else:
        base = _env_path("XDG_CONFIG_HOME", home / ".config")
    return base / APP_NAME


def cache_dir() -> Path:
    home = Path.home()
    if IS_WINDOWS:
        return _env_path("LOCALAPPDATA", home / "AppData" / "Local") / APP_NAME / ".cache"
    if IS_MAC:
        return home / "Library" / "Caches" / APP_NAME
    return _env_path("XDG_CACHE_HOME", home / ".cache") / APP_NAME


SETTINGS_DIR = config_dir()
SETTINGS_DIR.mkdir(parents=True, exist_ok=True)

CACHE_DIR = cache_dir()
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_bgm_dir() -> Path:
    here = app_dir() / "bgm"
    return here if here.is_dir() else app_dir().parent / "bgm"


def _launch_command():
    if getattr(sys, "frozen", False):
        target = Path(sys.executable).resolve()
        return target, [], target.parent
    script = Path(__file__).resolve().parent / "Splatoon3Volume.py"
    return Path(sys.executable).resolve(), [str(script)], script.parent


def _create_windows_shortcut():
    import win32com.client

    target, args, working_dir = _launch_command()
    arguments = " ".join(f'"{a}"' for a in args)

    programs_dir = (
        Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
    )
    programs_dir.mkdir(parents=True, exist_ok=True)

    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortCut(str(programs_dir / f"{APP_NAME}.lnk"))
    shortcut.TargetPath = str(target)
    shortcut.Arguments = arguments
    shortcut.WorkingDirectory = str(working_dir)
    shortcut.Description = APP_NAME
    shortcut.save()


def _create_linux_desktop_entry():
    target, args, working_dir = _launch_command()
    apps_dir = _env_path(
        "XDG_DATA_HOME", Path.home() / ".local" / "share") / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)

    exec_line = " ".join(f'"{p}"' for p in [target, *args])
    (apps_dir / f"{APP_NAME}.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        f"Comment={APP_NAME}\n"
        f"Exec={exec_line}\n"
        f"Path={working_dir}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;\n",
        encoding="utf-8",
    )


def create_start_menu_shortcut():
    try:
        if IS_WINDOWS:
            _create_windows_shortcut()
        elif not IS_MAC:
            _create_linux_desktop_entry()
    except Exception as e:
        print(f"ショートカットの作成に失敗しました: {e}")
