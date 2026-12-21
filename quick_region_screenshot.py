# quick_region_screenshot.py — QuickShot (Win32 RegisterHotKey + タスクトレイ常駐版)
import ctypes
from ctypes import wintypes
import datetime
from io import BytesIO
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
import winreg

from PIL import Image, ImageTk
import mss  # pip install mss
import win32api
import win32con
import win32event
import win32gui
import winerror

# クリップボード（任意）
ENABLE_CLIPBOARD_COPY = True  # 必要なければ False
_clipboard_ok = False
if ENABLE_CLIPBOARD_COPY:
    try:
        import win32clipboard
        _clipboard_ok = True
    except Exception:
        _clipboard_ok = False

# ====== 設定 ======
APP_NAME             = "QuickShot"
APP_DIR              = os.path.dirname(os.path.abspath(__file__))
TRAY_ICON_PATH       = os.path.join(APP_DIR, "1-0ac5b72c.ico")

SAVE_DIR_BASE        = os.path.join(os.path.expanduser("~"), "Pictures", "QuickShots")
USE_DATE_SUBFOLDER   = True
OPEN_FILE_AFTER_SAVE = False
FILENAME_PREFIX      = "snap"
SELECTION_ALPHA      = 0.20
SAVE_FORMAT          = "PNG"   # AIへファイルで渡す用途を優先。 "PNG", "JPEG", "WEBP"
IMAGE_QUALITY        = 80      # 1-100 (used for JPEG and WEBP)
SHARE_COPY_FORMAT    = "PNG"   # "PNG", "JPEG" - for apps that do not accept WebP files
SHARE_COPY_SUFFIX    = "share"
SHARE_COPY_QUALITY   = 95      # 1-100 (used when SHARE_COPY_FORMAT is JPEG)
TOAST_DURATION_MS    = 4500    # トースト表示時間(ms)
CLEANUP_KEEP_DAYS    = 30      # 古い日付フォルダを整理する際に残す日数（当日分は常に残す）

# 自動起動レジストリ設定（ユーザー単位・管理者権限不要）
AUTOSTART_REG_PATH   = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_REG_NAME   = APP_NAME
SINGLE_INSTANCE_NAME = "Local\\QuickShot_SingleInstance_Mutex"

# ホットキー設定（Win32修飾キー・仮想キー）
HOTKEY_MOD_CTRL     = 0x0002
HOTKEY_MOD_SHIFT    = 0x0004
HOTKEY_MOD_NOREPEAT = 0x4000  # 長押しによる連続発火を防止
HOTKEY_MODS         = HOTKEY_MOD_CTRL | HOTKEY_MOD_SHIFT | HOTKEY_MOD_NOREPEAT

VK_A = 0x41  # Ctrl+Shift+A : 範囲指定スクショ
VK_S = 0x53  # Ctrl+Shift+S : カーソル位置のモニタを即撮影
VK_Z = 0x5A  # Ctrl+Shift+Z : 範囲指定でピン留め
VK_L = 0x4C  # Ctrl+Shift+L : 直近画像の共有用PNG/JPEGを作成
VK_Q = 0x51  # Ctrl+Shift+Q : 終了

# ホットキーID
HOTKEY_ID_CAPTURE    = 1
HOTKEY_ID_QUIT       = 2
HOTKEY_ID_FULLSCREEN = 3
HOTKEY_ID_PIN        = 4
HOTKEY_ID_SHARE_COPY = 5

# トレイメニューID
MENU_ID_CAPTURE      = 1001
MENU_ID_FULLSCREEN   = 1002
MENU_ID_PIN          = 1003
MENU_ID_SHARE_COPY   = 1004
MENU_ID_OPEN_FOLDER  = 1005
MENU_ID_CLEANUP      = 1006
MENU_ID_AUTOSTART    = 1007
MENU_ID_QUIT         = 1008

# アプリ内イベント
EVENT_CAPTURE             = "capture"
EVENT_FULLSCREEN          = "fullscreen"
EVENT_FULLSCREEN_DELAYED  = "fullscreen_delayed"
EVENT_PIN                 = "pin"
EVENT_SHARE_COPY          = "share_copy"
EVENT_OPEN_FOLDER         = "open_folder"
EVENT_CLEANUP             = "cleanup"
EVENT_TOGGLE_AUTOSTART    = "toggle_autostart"
EVENT_QUIT                = "quit"

# Win32定数
WM_TRAYICON              = win32con.WM_USER + 20
MONITOR_DEFAULTTONEAREST = 2
# ================


def log(msg: str):
    """pythonw.exe（コンソール無し）実行時でも安全にログ出力する。"""
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass


# ---- 単一インスタンス制御 ----
class SingleInstanceLock:
    """QuickShot の多重起動を防ぐ名前付きミューテックス。"""

    def __init__(self, name: str = SINGLE_INSTANCE_NAME):
        self._name = name
        self._handle = None

    def acquire(self) -> bool:
        try:
            handle = win32event.CreateMutex(None, False, self._name)
            if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
                win32api.CloseHandle(handle)
                return False
            self._handle = handle
            return True
        except Exception as e:
            log(f"[WARN] 多重起動チェック失敗（継続します）: {e}")
            return True

    def release(self):
        if self._handle is not None:
            try:
                win32api.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


# ---- Windows 自動起動（HKCU Run） ----
def resolve_pythonw_executable() -> str:
    venv_pythonw = os.path.join(APP_DIR, ".venv", "Scripts", "pythonw.exe")
    if os.path.exists(venv_pythonw):
        return venv_pythonw
    exe = os.path.abspath(sys.executable)
    if os.path.basename(exe).lower() == "pythonw.exe":
        return exe
    candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(candidate):
        return candidate
    return exe


def build_autostart_command() -> str:
    pythonw = resolve_pythonw_executable()
    script = os.path.abspath(__file__)
    return f'"{pythonw}" "{script}"'


def is_autostart_enabled() -> bool:
    script = os.path.abspath(__file__).lower()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_REG_NAME)
            return isinstance(val, str) and script in val.lower()
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_autostart(enabled: bool):
    """Windows スタートアップへの登録／解除を行い (成功bool, エラー文字列) を返す。"""
    try:
        if enabled:
            cmd = build_autostart_command()
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH) as key:
                winreg.SetValueEx(key, AUTOSTART_REG_NAME, 0, winreg.REG_SZ, cmd)
            log(f"[QuickShot] 自動起動を有効化しました: {cmd}")
            return True, ""
        else:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    AUTOSTART_REG_PATH,
                    0,
                    winreg.KEY_SET_VALUE,
                ) as key:
                    winreg.DeleteValue(key, AUTOSTART_REG_NAME)
            except FileNotFoundError:
                pass
            log("[QuickShot] 自動起動を無効化しました。")
            return True, ""
    except Exception as e:
        log(f"[ERROR] 自動起動設定の変更に失敗: {e}")
        return False, str(e)


# ---- Win32構造体・DPI/モニタ関連 ----
class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize",    wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork",    wintypes.RECT),
        ("dwFlags",   wintypes.DWORD),
    ]


def _setup_win32_signatures():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL

    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR

    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL

    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL

    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL

    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD

    return user32, kernel32


def enable_dpi_awareness():
    """高DPI・拡大率混在マルチモニタでの座標ズレを防ぐためプロセスをDPI認識化する。"""
    user32 = ctypes.windll.user32
    try:
        # Windows 10 1703+: Per-Monitor DPI Aware V2 (-4)
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        # Windows 8.1+: PROCESS_PER_MONITOR_DPI_AWARE (2)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def get_virtual_screen_geometry():
    user32 = ctypes.windll.user32
    x = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    y = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    w = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
    h = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    return x, y, w, h


def get_monitor_info_at_point(x: int, y: int):
    """指定座標を含む（または最も近い）モニタの領域と作業領域(タスクバー除外)を返す。"""
    user32 = ctypes.windll.user32
    pt = wintypes.POINT(int(x), int(y))
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    rm = mi.rcMonitor
    rw = mi.rcWork
    return {
        "monitor": {
            "left": rm.left,
            "top": rm.top,
            "width": rm.right - rm.left,
            "height": rm.bottom - rm.top,
        },
        "work": {
            "left": rw.left,
            "top": rw.top,
            "right": rw.right,
            "bottom": rw.bottom,
        },
    }


def get_cursor_monitor_info():
    """現在のマウスカーソルがあるモニタ情報を返す。"""
    user32 = ctypes.windll.user32
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        info = get_monitor_info_at_point(pt.x, pt.y)
        if info:
            return info
    return get_monitor_info_at_point(0, 0)


# ---- 保存・共有コピー・フォルダ整理・クリップボード ----
def ensure_save_dir() -> str:
    base = SAVE_DIR_BASE
    if USE_DATE_SUBFOLDER:
        base = os.path.join(base, datetime.datetime.now().strftime("%Y-%m-%d"))
    os.makedirs(base, exist_ok=True)
    return base


def open_path(path: str):
    try:
        os.startfile(path)
    except Exception as e:
        log(f"[WARN] パスを開けませんでした: {e}")


def open_save_folder():
    """日付別フォルダの親を開く。まだ保存していない場合も作成する。"""
    try:
        os.makedirs(SAVE_DIR_BASE, exist_ok=True)
        open_path(SAVE_DIR_BASE)
    except Exception as e:
        log(f"[WARN] 保存フォルダを開けませんでした: {e}")


def get_expired_capture_folders():
    """保持期限を過ぎた QuickShots の日付フォルダだけを返す（当日分は常に除外）。"""
    if not os.path.isdir(SAVE_DIR_BASE):
        return []

    today = datetime.date.today()
    cutoff = today - datetime.timedelta(days=CLEANUP_KEEP_DAYS)
    expired = []
    for entry in os.scandir(SAVE_DIR_BASE):
        if not entry.is_dir():
            continue
        try:
            folder_date = datetime.datetime.strptime(entry.name, "%Y-%m-%d").date()
        except ValueError:
            continue  # 日付形式以外のフォルダには触れない
        if folder_date < cutoff and folder_date < today:
            expired.append(entry.path)
    return expired


def copy_image_to_clipboard(pil_img: Image.Image) -> bool:
    if not _clipboard_ok:
        return False
    try:
        with BytesIO() as output:
            pil_img.convert("RGB").save(output, "BMP")
            data = output.getvalue()[14:]  # BMPヘッダ(14byte)除去してDIB
    except Exception as e:
        log(f"[WARN] クリップボード用画像変換失敗: {e}")
        return False

    last_err = None
    for _ in range(5):
        opened = False
        try:
            win32clipboard.OpenClipboard()
            opened = True
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_DIB, data)
            log("[INFO] クリップボードへコピー完了（Ctrl+Vで貼付可）")
            return True
        except Exception as e:
            last_err = e
            time.sleep(0.03)
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass
    log(f"[WARN] クリップボードコピー失敗: {last_err}")
    return False


def grab_region_mss(x1: int, y1: int, x2: int, y2: int) -> Image.Image:
    left, top = int(x1), int(y1)
    width, height = int(x2 - x1), int(y2 - y1)
    if width <= 0 or height <= 0:
        raise ValueError("Invalid capture size")
    with mss.mss() as sct:
        raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
        return Image.frombytes("RGB", raw.size, raw.rgb)


def normalized_save_format() -> str:
    ext = SAVE_FORMAT.lower()
    if ext not in ("png", "jpeg", "jpg", "webp"):
        ext = "png"
    if ext == "jpg":
        ext = "jpeg"
    return ext


def normalized_share_copy_format() -> str:
    ext = SHARE_COPY_FORMAT.lower()
    if ext not in ("png", "jpeg", "jpg"):
        ext = "png"
    if ext == "jpg":
        ext = "jpeg"
    return ext


def unique_path(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    index = 2
    while True:
        candidate = f"{base}_{index}{ext}"
        if not os.path.exists(candidate):
            return candidate
        index += 1


def save_captured_image(img: Image.Image, suffix: str = ""):
    """画像を保存し (path or None, save_dir or None) を返す。"""
    try:
        save_dir = ensure_save_dir()
    except Exception as e:
        log(f"[ERROR] 保存先を作成できませんでした: {e}")
        return None, None

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    ext = normalized_save_format()
    suffix_part = f"_{suffix}" if suffix else ""
    path = os.path.join(save_dir, f"{FILENAME_PREFIX}_{ts}{suffix_part}.{ext}")
    try:
        if ext in ("jpeg", "webp"):
            img.save(path, format=ext.upper(), quality=IMAGE_QUALITY)
        else:
            img.save(path, format=ext.upper())
        log(f"[INFO] Saved: {path}")
        return path, save_dir
    except Exception as e:
        log(f"[ERROR] 保存に失敗: {e}")
        return None, save_dir


def create_share_copy_file(source_path: str):
    """LINE等 WebP 非対応アプリ向けの PNG/JPEG コピーを作成する。
    戻り値: (target_path or None, copied_bool, error_message or None)
    """
    if not source_path or not os.path.exists(source_path):
        return None, False, "共有用コピーの元画像がありません"

    ext = normalized_share_copy_format()
    target_ext = "jpg" if ext == "jpeg" else ext
    base, _ = os.path.splitext(source_path)
    target_path = unique_path(f"{base}_{SHARE_COPY_SUFFIX}.{target_ext}")

    try:
        with Image.open(source_path) as img:
            out = img.convert("RGB")
            if ext == "jpeg":
                out.save(target_path, format="JPEG", quality=SHARE_COPY_QUALITY, optimize=True)
            else:
                out.save(target_path, format="PNG", optimize=True)

        log(f"[INFO] Share copy: {target_path}")

        copied = False
        if ENABLE_CLIPBOARD_COPY:
            with Image.open(target_path) as img:
                copied = copy_image_to_clipboard(img)
        return target_path, copied, None
    except Exception as e:
        log(f"[ERROR] 共有用コピー作成に失敗: {e}")
        return None, False, "共有用コピー作成に失敗"


# ---- トースト通知 ----
class ToastWindow:
    """メインTkスレッド上で表示するフォーカス非奪取トースト通知。"""

    def __init__(self, master: tk.Tk, message: str, save_dir: str = None,
                 share_source_path: str = None, on_share_copy=None,
                 work_area: dict = None, on_close=None, duration_ms: int = TOAST_DURATION_MS):
        self._on_close = on_close
        self._closed = False
        self._after_id = None
        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.94)
        except Exception:
            pass

        border = "#313244"
        bg = "#1e1e2e"
        fg = "#cdd6f4"
        accent = "#89b4fa"

        self.win.configure(bg=border)
        frame = tk.Frame(self.win, bg=bg, padx=16, pady=12)
        frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        title = tk.Label(
            frame,
            text="\U0001f4f8  " + message,
            bg=bg,
            fg=fg,
            font=("Segoe UI", 10),
            anchor="w",
        )
        title.pack(fill=tk.X)

        if save_dir:
            def _open_folder(_event=None):
                open_path(save_dir)
                self.close()
                return "break"

            frame.configure(cursor="hand2")
            title.configure(cursor="hand2")
            hint = tk.Label(
                frame,
                text="クリックでフォルダを開く",
                bg=bg,
                fg=accent,
                font=("Segoe UI", 8),
                cursor="hand2",
                anchor="w",
            )
            hint.pack(fill=tk.X, pady=(3, 0))
            hint.bind("<Button-1>", _open_folder)

            if share_source_path and on_share_copy:
                def _trigger_share(_event=None):
                    self.close()
                    on_share_copy(share_source_path)
                    return "break"

                share_fmt = normalized_share_copy_format().upper()
                share_hint = tk.Label(
                    frame,
                    text=f"共有用{share_fmt}を作成",
                    bg=bg,
                    fg=accent,
                    font=("Segoe UI", 8),
                    cursor="hand2",
                    anchor="w",
                )
                share_hint.pack(fill=tk.X, pady=(3, 0))
                share_hint.bind("<Button-1>", _trigger_share)

            self.win.bind("<Button-1>", _open_folder)

        # 位置: 対象モニタの作業領域(タスクバー除外)の右下
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        h = self.win.winfo_reqheight()
        margin = 16
        if work_area:
            tx = work_area["right"] - w - margin
            ty = work_area["bottom"] - h - margin
        else:
            sw = self.win.winfo_screenwidth()
            sh = self.win.winfo_screenheight()
            tx = sw - w - margin
            ty = sh - h - margin - 48
        self.win.geometry(f"{w}x{h}+{tx}+{ty}")

        self._after_id = self.win.after(duration_ms, self.close)

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self._after_id:
                self.win.after_cancel(self._after_id)
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        if self._on_close:
            self._on_close(self)


# ---- 範囲選択UI ----
class RegionSelector:
    def __init__(self, master: tk.Tk, on_captured, on_finished):
        self._on_captured = on_captured
        self._on_finished = on_finished
        self._finished = False
        self._dragging = False
        self.start_x = 0
        self.start_y = 0
        self.rect = None

        self.vx, self.vy, self.vw, self.vh = get_virtual_screen_geometry()
        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", SELECTION_ALPHA)
        except Exception:
            pass
        self.win.configure(bg="black")
        self.win.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")

        self.canvas = tk.Canvas(self.win, cursor="cross", bg="black", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.bind("<Button-1>", self.on_mouse_down)
        self.canvas.bind("<B1-Motion>", self.on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_mouse_up)
        self.win.bind("<Escape>", self.on_escape)

        self.win.update_idletasks()
        try:
            self.win.focus_force()
        except Exception:
            pass

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        try:
            self.win.destroy()
        except Exception:
            pass
        if self._on_finished:
            self._on_finished(self)

    def on_escape(self, _event=None):
        self._finish()

    def on_mouse_down(self, event):
        self._dragging = True
        self.start_x, self.start_y = event.x, event.y
        if self.rect is not None:
            self.canvas.delete(self.rect)
        self.rect = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="white", width=2,
        )

    def on_mouse_drag(self, event):
        if self._dragging and self.rect is not None:
            self.canvas.coords(self.rect, self.start_x, self.start_y, event.x, event.y)

    def on_mouse_up(self, event):
        if not self._dragging:
            return
        self._dragging = False

        origin_x = self.canvas.winfo_rootx()
        origin_y = self.canvas.winfo_rooty()
        x1 = origin_x + min(self.start_x, event.x)
        y1 = origin_y + min(self.start_y, event.y)
        x2 = origin_x + max(self.start_x, event.x)
        y2 = origin_y + max(self.start_y, event.y)

        if abs(x2 - x1) < 3 or abs(y2 - y1) < 3:
            self._finish()
            return

        self.win.withdraw()
        self.win.update()
        time.sleep(0.03)

        try:
            img = grab_region_mss(x1, y1, x2, y2)
        except Exception as e:
            log(f"[ERROR] キャプチャ失敗: {e}")
            self._finish()
            return

        self._finish()
        self._on_captured(img, x1, y1, x2, y2)


# ---- ピン留めUI ----
class PinnedImageWindow:
    BORDER = 2

    def __init__(self, master: tk.Tk, pil_img: Image.Image, x: int, y: int, on_close=None):
        self._on_close = on_close
        self._closed = False
        self._drag_offset_x = 0
        self._drag_offset_y = 0

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)

        self.photo = ImageTk.PhotoImage(pil_img)

        win_w = pil_img.width + self.BORDER * 2
        win_h = pil_img.height + self.BORDER * 2

        # 仮想スクリーン全体(マルチモニタ含む)の範囲内に収める
        vx, vy, vw, vh = get_virtual_screen_geometry()
        max_x = vx + max(0, vw - win_w)
        max_y = vy + max(0, vh - win_h)
        pos_x = min(max(vx, int(x)), max_x)
        pos_y = min(max(vy, int(y)), max_y)

        self.win.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

        self.label = tk.Label(
            self.win,
            image=self.photo,
            bd=self.BORDER,
            relief="solid",
            bg="gray",
            highlightthickness=0,
        )
        self.label.pack(fill=tk.BOTH, expand=True)

        # ドラッグ移動
        self.label.bind("<Button-1>", self.on_drag_start)
        self.label.bind("<B1-Motion>", self.on_drag_motion)

        # 閉じる操作（右クリック / ダブルクリック / Esc）
        self.label.bind("<Button-3>", self.close)
        self.label.bind("<Double-Button-1>", self.close)
        self.win.bind("<Escape>", self.close)

        try:
            self.win.focus_force()
        except Exception:
            pass

    def on_drag_start(self, event):
        try:
            self.win.focus_force()
        except Exception:
            pass
        self._drag_offset_x = event.x_root - self.win.winfo_x()
        self._drag_offset_y = event.y_root - self.win.winfo_y()

    def on_drag_motion(self, event):
        x = event.x_root - self._drag_offset_x
        y = event.y_root - self._drag_offset_y
        self.win.geometry(f"+{x}+{y}")

    def close(self, _event=None):
        if self._closed:
            return
        self._closed = True
        self.photo = None
        try:
            self.win.destroy()
        except Exception:
            pass
        if self._on_close:
            self._on_close(self)


# ---- Win32ホットキー＆タスクトレイ常駐スレッド ----
class Win32TrayHotkeyHost:
    """単一の非表示Win32ウィンドウでホットキーとタスクトレイアイコンを一括管理する。"""

    def __init__(self, on_event):
        self._on_event = on_event
        self._thread = None
        self._hwnd = None
        self._hicon = None
        self._icon_owned = False
        self._tray_added = False
        self._registered_hotkeys = []
        self._taskbar_created_msg = 0
        self._ready = threading.Event()
        self._class_name = f"QuickShotTrayWindow_{os.getpid()}_{id(self)}"

    def start(self):
        self._thread = threading.Thread(target=self._run, name="QuickShotWin32Host", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _load_tray_icon(self):
        if os.path.exists(TRAY_ICON_PATH):
            try:
                hicon = win32gui.LoadImage(
                    0,
                    TRAY_ICON_PATH,
                    win32con.IMAGE_ICON,
                    0,
                    0,
                    win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE,
                )
                if hicon:
                    self._icon_owned = True
                    return hicon
            except Exception as e:
                log(f"[WARN] アイコン読み込み失敗（標準アイコンにフォールバック）: {e}")
        self._icon_owned = False
        return win32gui.LoadIcon(0, win32con.IDI_APPLICATION)

    def _add_tray_icon(self):
        if not self._hwnd:
            return
        flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
        nid = (self._hwnd, 0, flags, WM_TRAYICON, self._hicon, f"{APP_NAME} — スクショ待機中")
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
            self._tray_added = True
        except Exception as e:
            log(f"[WARN] タスクトレイ登録失敗: {e}")

    def _remove_tray_icon(self):
        if self._tray_added and self._hwnd:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self._hwnd, 0))
            except Exception:
                pass
            self._tray_added = False

    def _show_context_menu(self):
        if not self._hwnd:
            return
        share_fmt = normalized_share_copy_format().upper()
        menu = win32gui.CreatePopupMenu()
        try:
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_CAPTURE, "範囲をキャプチャ\tCtrl+Shift+A")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_FULLSCREEN, "画面全体をキャプチャ（カーソル画面）\tCtrl+Shift+S")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_PIN, "範囲をピン留め\tCtrl+Shift+Z")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_SHARE_COPY, f"共有用{share_fmt}を作成\tCtrl+Shift+L")
            win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_OPEN_FOLDER, "保存フォルダを開く")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_CLEANUP, f"古い画像を整理（{CLEANUP_KEEP_DAYS}日より前）")

            auto_flags = win32con.MF_STRING | (
                win32con.MF_CHECKED if is_autostart_enabled() else win32con.MF_UNCHECKED
            )
            win32gui.AppendMenu(menu, auto_flags, MENU_ID_AUTOSTART, "Windows起動時に自動起動")

            win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            win32gui.AppendMenu(menu, win32con.MF_STRING, MENU_ID_QUIT, "終了\tCtrl+Shift+Q")

            try:
                win32gui.SetForegroundWindow(self._hwnd)
            except Exception:
                pass

            x, y = win32gui.GetCursorPos()
            cmd = win32gui.TrackPopupMenu(
                menu,
                win32con.TPM_LEFTALIGN
                | win32con.TPM_BOTTOMALIGN
                | win32con.TPM_RIGHTBUTTON
                | win32con.TPM_RETURNCMD,
                x,
                y,
                0,
                self._hwnd,
                None,
            )
            win32gui.PostMessage(self._hwnd, win32con.WM_NULL, 0, 0)
        finally:
            win32gui.DestroyMenu(menu)

        if cmd == MENU_ID_CAPTURE:
            self._on_event(EVENT_CAPTURE)
        elif cmd == MENU_ID_FULLSCREEN:
            self._on_event(EVENT_FULLSCREEN_DELAYED)
        elif cmd == MENU_ID_PIN:
            self._on_event(EVENT_PIN)
        elif cmd == MENU_ID_SHARE_COPY:
            self._on_event(EVENT_SHARE_COPY)
        elif cmd == MENU_ID_OPEN_FOLDER:
            self._on_event(EVENT_OPEN_FOLDER)
        elif cmd == MENU_ID_CLEANUP:
            self._on_event(EVENT_CLEANUP)
        elif cmd == MENU_ID_AUTOSTART:
            self._on_event(EVENT_TOGGLE_AUTOSTART)
        elif cmd == MENU_ID_QUIT:
            self._on_event(EVENT_QUIT)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == win32con.WM_HOTKEY:
            if wparam == HOTKEY_ID_CAPTURE:
                self._on_event(EVENT_CAPTURE)
            elif wparam == HOTKEY_ID_FULLSCREEN:
                self._on_event(EVENT_FULLSCREEN)
            elif wparam == HOTKEY_ID_PIN:
                self._on_event(EVENT_PIN)
            elif wparam == HOTKEY_ID_SHARE_COPY:
                self._on_event(EVENT_SHARE_COPY)
            elif wparam == HOTKEY_ID_QUIT:
                self._on_event(EVENT_QUIT)
            return 0

        if msg == WM_TRAYICON:
            if lparam in (win32con.WM_RBUTTONUP, win32con.WM_CONTEXTMENU):
                self._show_context_menu()
            elif lparam == win32con.WM_LBUTTONDBLCLK:
                self._on_event(EVENT_OPEN_FOLDER)
            return 0

        if self._taskbar_created_msg and msg == self._taskbar_created_msg:
            # explorer.exe 再起動時にトレイアイコンを自動復元
            self._add_tray_icon()
            return 0

        if msg == win32con.WM_CLOSE:
            win32gui.DestroyWindow(hwnd)
            return 0

        if msg == win32con.WM_DESTROY:
            self._cleanup_resources()
            win32gui.PostQuitMessage(0)
            return 0

        if msg == win32con.WM_ENDSESSION:
            if wparam:
                self._on_event(EVENT_QUIT)
            return 0

        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _register_hotkeys(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hotkeys = [
            (HOTKEY_ID_CAPTURE,    VK_A, "Capture (Ctrl+Shift+A)"),
            (HOTKEY_ID_FULLSCREEN, VK_S, "Fullscreen (Ctrl+Shift+S)"),
            (HOTKEY_ID_PIN,        VK_Z, "Pin (Ctrl+Shift+Z)"),
            (HOTKEY_ID_SHARE_COPY, VK_L, "Share copy (Ctrl+Shift+L)"),
            (HOTKEY_ID_QUIT,       VK_Q, "Quit (Ctrl+Shift+Q)"),
        ]
        for hk_id, vk, label in hotkeys:
            if user32.RegisterHotKey(self._hwnd, hk_id, HOTKEY_MODS, vk):
                self._registered_hotkeys.append(hk_id)
            else:
                err = kernel32.GetLastError()
                log(f"[WARN] RegisterHotKey 失敗（{label}, err={err}）")

    def _cleanup_resources(self):
        user32 = ctypes.windll.user32
        if self._hwnd:
            for hk_id in self._registered_hotkeys:
                try:
                    user32.UnregisterHotKey(self._hwnd, hk_id)
                except Exception:
                    pass
        self._registered_hotkeys.clear()
        self._remove_tray_icon()
        if self._icon_owned and self._hicon:
            try:
                win32gui.DestroyIcon(self._hicon)
            except Exception:
                pass
            self._hicon = None
            self._icon_owned = False

    def _run(self):
        hinst = win32api.GetModuleHandle(None)
        self._taskbar_created_msg = win32gui.RegisterWindowMessage("TaskbarCreated")

        wc = win32gui.WNDCLASS()
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        wc.lpfnWndProc = self._wnd_proc

        class_atom = None
        try:
            class_atom = win32gui.RegisterClass(wc)
            self._hwnd = win32gui.CreateWindow(
                class_atom,
                APP_NAME,
                win32con.WS_OVERLAPPED | win32con.WS_SYSMENU,
                0,
                0,
                0,
                0,
                0,
                0,
                hinst,
                None,
            )
            self._hicon = self._load_tray_icon()
            self._add_tray_icon()
            self._register_hotkeys()

            log("[QuickShot] 起動しました（タスクトレイ常駐）。")
            log("[QuickShot] Ctrl+Shift+A : 範囲指定スクショ")
            log("[QuickShot] Ctrl+Shift+S : カーソルがあるモニタを即撮影（ホバー維持対応）")
            log("[QuickShot] Ctrl+Shift+Z : 範囲指定でピン留め（最前面表示）")
            log(f"[QuickShot] Ctrl+Shift+L : 直近画像の共有用{normalized_share_copy_format().upper()}を作成")
            log("[QuickShot] Ctrl+Shift+Q : 終了")
            log(f"[QuickShot] 保存先ベース: {SAVE_DIR_BASE}")
            log(f"[QuickShot] 保存フォーマット: {SAVE_FORMAT} (Quality: {IMAGE_QUALITY})")
            log(f"[QuickShot] Windows自動起動: {'ON' if is_autostart_enabled() else 'OFF'}")
            if USE_DATE_SUBFOLDER:
                log("[QuickShot] 日付サブフォルダ: 有効")
            if OPEN_FILE_AFTER_SAVE:
                log("[QuickShot] 保存後: ファイルを開く")
            if ENABLE_CLIPBOARD_COPY:
                log(f"[QuickShot] クリップボード: {'有効' if _clipboard_ok else 'pywin32未検出→無効'}")

            self._ready.set()
            win32gui.PumpMessages()
        except Exception as e:
            log(f"[ERROR] Win32常駐ホストエラー: {e}")
            self._ready.set()
        finally:
            self._cleanup_resources()
            self._hwnd = None
            if class_atom is not None:
                try:
                    win32gui.UnregisterClass(class_atom, hinst)
                except Exception:
                    pass


# ---- メインアプリ（単一Tkスレッド管理） ----
class QuickShotApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self._events = queue.Queue()
        self._active_selector = None
        self._active_toast = None
        self._pinned_windows = set()
        self._last_capture_path = None
        self._cleanup_dialog_open = False
        self._running = True
        self._host = Win32TrayHotkeyHost(on_event=self._events.put)

    def run(self):
        self._host.start()
        self.root.after(25, self._poll_events)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            log("[QuickShot] KeyboardInterrupt")
            self.quit()
        finally:
            self._host.stop()

    def quit(self):
        if not self._running:
            return
        self._running = False
        if self._active_selector is not None:
            self._active_selector._finish()
        if self._active_toast is not None:
            self._active_toast.close()
        for pin in list(self._pinned_windows):
            pin.close()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def _poll_events(self):
        if not self._running:
            return
        while True:
            try:
                ev = self._events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(ev)
            if not self._running:
                return
        self.root.after(25, self._poll_events)

    def _handle_event(self, ev: str):
        if ev == EVENT_QUIT:
            log("[QuickShot] 終了します。")
            self.quit()
        elif ev == EVENT_CAPTURE:
            self._start_region_capture(pin=False)
        elif ev == EVENT_PIN:
            self._start_region_capture(pin=True)
        elif ev == EVENT_FULLSCREEN:
            self._capture_cursor_monitor()
        elif ev == EVENT_FULLSCREEN_DELAYED:
            # トレイメニュー経由の撮影はメニューが完全に消えてから実行
            self.root.after(180, self._capture_cursor_monitor)
        elif ev == EVENT_SHARE_COPY:
            self._create_share_copy(self._last_capture_path)
        elif ev == EVENT_OPEN_FOLDER:
            open_save_folder()
        elif ev == EVENT_CLEANUP:
            self._cleanup_old_captures()
        elif ev == EVENT_TOGGLE_AUTOSTART:
            self._toggle_autostart()

    def _cursor_work_area(self):
        mon = get_cursor_monitor_info()
        return mon["work"] if mon else None

    def _show_toast(self, message: str, save_dir: str = None, share_source_path: str = None,
                    work_area: dict = None, duration_ms: int = TOAST_DURATION_MS):
        if self._active_toast is not None:
            self._active_toast.close()

        def _on_toast_close(toast):
            if self._active_toast is toast:
                self._active_toast = None

        self._active_toast = ToastWindow(
            self.root,
            message=message,
            save_dir=save_dir,
            share_source_path=share_source_path,
            on_share_copy=self._create_share_copy,
            work_area=work_area,
            on_close=_on_toast_close,
            duration_ms=duration_ms,
        )

    def _show_capture_result(self, path, save_dir, copied: bool, work_area: dict = None):
        if path:
            self._last_capture_path = path
            self._show_toast("保存完了", save_dir=save_dir, share_source_path=path, work_area=work_area)
            if OPEN_FILE_AFTER_SAVE:
                open_path(path)
            return

        if copied:
            self._show_toast("保存失敗 / コピー完了", work_area=work_area)
        else:
            self._show_toast("保存に失敗しました", work_area=work_area)

    def _create_share_copy(self, source_path: str):
        work_area = self._cursor_work_area()
        target_path, copied, err = create_share_copy_file(source_path)
        if err:
            self._show_toast(err, work_area=work_area)
            return
        ext = normalized_share_copy_format().upper()
        msg = f"共有用{ext}を作成"
        if not copied and ENABLE_CLIPBOARD_COPY:
            msg += " / コピー失敗"
        self._show_toast(msg, save_dir=os.path.dirname(target_path), work_area=work_area)

    def _cleanup_old_captures(self):
        if self._cleanup_dialog_open:
            return
        work_area = self._cursor_work_area()
        folders = get_expired_capture_folders()
        if not folders:
            self._show_toast(f"整理対象なし（直近{CLEANUP_KEEP_DAYS}日を保持）", work_area=work_area)
            return

        self._cleanup_dialog_open = True
        try:
            self.root.attributes("-topmost", True)
            confirmed = messagebox.askyesno(
                "QuickShot の保存フォルダを整理",
                f"{len(folders)} 個の日付フォルダを削除します。\n"
                f"直近 {CLEANUP_KEEP_DAYS} 日分と当日分は残ります。\n\n"
                "この操作は元に戻せません。続けますか？",
                parent=self.root,
            )
        except Exception as e:
            log(f"[WARN] 整理の確認画面を表示できませんでした: {e}")
            return
        finally:
            self._cleanup_dialog_open = False
            try:
                self.root.attributes("-topmost", False)
            except Exception:
                pass

        if not confirmed:
            return

        deleted = 0
        for folder in folders:
            try:
                shutil.rmtree(folder)
                deleted += 1
            except Exception as e:
                log(f"[WARN] 整理中に削除できませんでした: {folder}: {e}")

        self._show_toast(f"保存フォルダを整理：{deleted} 個を削除", work_area=work_area)

    def _toggle_autostart(self):
        target = not is_autostart_enabled()
        ok, err = set_autostart(target)
        work_area = self._cursor_work_area()
        if ok:
            label = "Windows 自動起動を ON にしました" if target else "Windows 自動起動を OFF にしました"
            self._show_toast(label, work_area=work_area, duration_ms=2800)
        else:
            self._show_toast(f"自動起動の変更に失敗: {err}", work_area=work_area, duration_ms=3500)

    def _start_region_capture(self, pin: bool):
        if self._active_selector is not None:
            return

        def _on_finished(selector):
            if self._active_selector is selector:
                self._active_selector = None

        def _on_captured(img, x1, y1, x2, y2):
            if pin:
                if ENABLE_CLIPBOARD_COPY:
                    copy_image_to_clipboard(img)
                log("[INFO] Pinned region.")
                pin_win = PinnedImageWindow(
                    self.root,
                    img,
                    x1,
                    y1,
                    on_close=self._pinned_windows.discard,
                )
                self._pinned_windows.add(pin_win)
                return

            path, save_dir = save_captured_image(img)
            copied = copy_image_to_clipboard(img) if ENABLE_CLIPBOARD_COPY else False

            mon_info = get_monitor_info_at_point((x1 + x2) // 2, (y1 + y2) // 2)
            work_area = mon_info["work"] if mon_info else None
            self._show_capture_result(path, save_dir, copied, work_area=work_area)

        self._active_selector = RegionSelector(
            self.root,
            on_captured=_on_captured,
            on_finished=_on_finished,
        )

    def _capture_cursor_monitor(self):
        info = get_cursor_monitor_info()
        if not info:
            log("[ERROR] モニターが検出されませんでした")
            return

        m = info["monitor"]
        try:
            img = grab_region_mss(m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"])
        except Exception as e:
            log(f"[ERROR] キャプチャ失敗: {e}")
            return

        path, save_dir = save_captured_image(img, suffix="full")
        copied = copy_image_to_clipboard(img) if ENABLE_CLIPBOARD_COPY else False
        self._show_capture_result(path, save_dir, copied, work_area=info["work"])


def _handle_cli_args() -> bool:
    """CLIオプションを処理した場合 True を返す。"""
    args = set(sys.argv[1:])
    if "--autostart-on" in args:
        ok, err = set_autostart(True)
        if not ok:
            sys.exit(f"Failed to enable autostart: {err}")
        return True
    if "--autostart-off" in args:
        ok, err = set_autostart(False)
        if not ok:
            sys.exit(f"Failed to disable autostart: {err}")
        return True
    if "--status" in args:
        enabled = is_autostart_enabled()
        log(f"[QuickShot] Windows自動起動: {'ON' if enabled else 'OFF'}")
        log(f"[QuickShot] 登録コマンド: {build_autostart_command()}")
        return True
    return False


if __name__ == "__main__":
    if _handle_cli_args():
        sys.exit(0)

    log("[QuickShot] booting...")
    enable_dpi_awareness()
    _setup_win32_signatures()

    lock = SingleInstanceLock()
    if not lock.acquire():
        log("[QuickShot] すでに起動しています（タスクバー右端のトレイアイコンを確認してください）。")
        sys.exit(0)

    try:
        QuickShotApp().run()
    finally:
        lock.release()
        log("[QuickShot] exit.")
