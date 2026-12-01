import sys
import os
import re
import shutil
import winreg
import ctypes
from ctypes import wintypes
import threading
import subprocess
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(1)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32
comctl32 = ctypes.windll.comctl32

APP_KEY_NAME = "QuickConvert"

VIDEO_EXTS = ["mp4", "mkv", "mov", "avi", "webm", "flv", "wmv", "m4v", "ts"]
ANIM_EXTS  = ["gif"]
AUDIO_EXTS = ["mp3", "wav", "flac", "ogg", "m4a", "aac", "wma", "opus"]
IMAGE_EXTS = ["png", "jpg", "jpeg", "webp", "bmp", "tiff", "ico", "heic", "avif"]
ALL_SUPPORTED_EXTS = VIDEO_EXTS + ANIM_EXTS + AUDIO_EXTS + IMAGE_EXTS

EVEN_SCALE = "scale=trunc(iw/2)*2:trunc(ih/2)*2"

ACTIONS = {
    "to_mp4":       ("mp4", "", ["-vf", EVEN_SCALE, "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]),
    "to_mkv":       ("mkv", "", ["-vf", EVEN_SCALE, "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]),
    "to_mov":       ("mov", "", ["-vf", EVEN_SCALE, "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
    "to_webm":      ("webm", "", ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-c:a", "libopus"]),
    "remux_mp4":    ("mp4", "", ["-c", "copy", "-movflags", "+faststart"]),
    "compress_mp4": ("mp4", "_compressed", ["-c:v", "libx264", "-preset", "slow", "-crf", "28", "-vf", "scale='min(1920,iw)':-2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]),
    "to_gif":       ("gif", "", ["-vf", "fps=15,scale=540:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse", "-loop", "0"]),
    "gif_to_webp":  ("webp", "", ["-loop", "0", "-q:v", "80"]),
    "gif_to_png":   ("png", "", ["-frames:v", "1"]),
    "to_mp3":       ("mp3", "", ["-vn", "-c:a", "libmp3lame", "-b:a", "320k"]),
    "to_wav":       ("wav", "", ["-vn", "-c:a", "pcm_s16le"]),
    "to_flac":      ("flac", "", ["-vn", "-c:a", "flac"]),
    "to_m4a":       ("m4a", "", ["-vn", "-c:a", "aac", "-b:a", "256k"]),
    "to_ogg":       ("ogg", "", ["-vn", "-c:a", "libvorbis", "-q:a", "6"]),
    "to_webp":      ("webp", "", ["-c:v", "libwebp", "-quality", "88"]),
    "to_jpg":       ("jpg", "", ["-q:v", "2"]),
    "to_png":       ("png", "", []),
    "to_ico":       ("ico", "", ["-vf", "scale=256:256:force_original_aspect_ratio=decrease,pad=256:256:(ow-iw)/2:(oh-ih)/2:color=0x00000000"]),
}


def msgbox(title: str, text: str, flags: int = 0x40) -> int:
    return user32.MessageBoxW(0, text, title, flags)


def find_ffmpeg() -> str | None:
    base_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    local_bin = base_dir / "ffmpeg.exe"
    return str(local_bin) if local_bin.exists() else shutil.which("ffmpeg")


def get_exe_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{runner}" "{os.path.abspath(__file__)}"'


def get_safe_output(src: Path, ext: str, suffix: str) -> Path:
    if src.suffix.lower().lstrip(".") == ext.lower() and not suffix:
        suffix = "_converted"
    candidate = src.with_name(f"{src.stem}{suffix}.{ext}")
    i = 1
    while candidate.exists():
        candidate = src.with_name(f"{src.stem}{suffix}_({i}).{ext}")
        i += 1
    return candidate


def get_menu_for_extension(ext: str) -> list[tuple[str, str, bool]]:
    ext = ext.lower().lstrip(".")
    menu = []
    if ext in VIDEO_EXTS:
        if ext != "mp4":
            menu.append(("to_mp4", "MP4", False))
            if ext in ("mkv", "mov", "ts", "flv", "m4v"):
                menu.append(("remux_mp4", "MP4 (швидко)", False))
        if ext != "mkv": menu.append(("to_mkv", "MKV", False))
        if ext != "mov": menu.append(("to_mov", "MOV", False))
        if ext != "webm": menu.append(("to_webm", "WebM", False))
        menu.extend([("to_gif", "GIF", True), ("compress_mp4", "MP4 (стиснути)", False), ("to_mp3", "MP3", True), ("to_wav", "WAV", False)])
    elif ext == "gif":
        menu.extend([("to_mp4", "MP4", False), ("to_webm", "WebM", False), ("to_mov", "MOV", False), ("to_mkv", "MKV", False), ("gif_to_webp", "WebP", True), ("gif_to_png", "PNG (кадр)", False)])
    elif ext in AUDIO_EXTS:
        for t, a, lbl in [("mp3", "to_mp3", "MP3"), ("wav", "to_wav", "WAV"), ("flac", "to_flac", "FLAC"), ("m4a", "to_m4a", "M4A"), ("ogg", "to_ogg", "OGG")]:
            if ext != t: menu.append((a, lbl, False))
    elif ext in IMAGE_EXTS:
        norm = "jpg" if ext == "jpeg" else ext
        for t, a, lbl in [("webp", "to_webp", "WebP"), ("jpg", "to_jpg", "JPG"), ("png", "to_png", "PNG"), ("ico", "to_ico", "ICO")]:
            if norm != t: menu.append((a, lbl, False))
    return menu


def is_menu_installed() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\SystemFileAssociations\.gif\shell\{APP_KEY_NAME}"):
            return True
    except FileNotFoundError:
        return False


def delete_reg_tree(root, subkey: str):
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    delete_reg_tree(root, f"{subkey}\\{winreg.EnumKey(key, 0)}")
                except OSError:
                    break
        winreg.DeleteKey(root, subkey)
    except FileNotFoundError:
        pass


def uninstall_context_menu():
    delete_reg_tree(winreg.HKEY_CURRENT_USER, rf"Software\Classes\*\shell\{APP_KEY_NAME}")
    for ext in ALL_SUPPORTED_EXTS:
        delete_reg_tree(winreg.HKEY_CURRENT_USER, rf"Software\Classes\SystemFileAssociations\.{ext}\shell\{APP_KEY_NAME}")


def install_context_menu():
    uninstall_context_menu()
    exe_cmd = get_exe_command()
    icon_path = sys.executable if getattr(sys, "frozen", False) else "shell32.dll,168"
    for ext in ALL_SUPPORTED_EXTS:
        base = rf"Software\Classes\SystemFileAssociations\.{ext}\shell\{APP_KEY_NAME}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as key:
            winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, "QuickConvert")
            winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon_path)
            winreg.SetValueEx(key, "SubCommands", 0, winreg.REG_SZ, "")
        for idx, (act_id, label, sep) in enumerate(get_menu_for_extension(ext), start=1):
            sub = rf"{base}\shell\{idx:02d}_{act_id}"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub) as sk:
                winreg.SetValueEx(sk, "MUIVerb", 0, winreg.REG_SZ, label)
                if sep:
                    winreg.SetValueEx(sk, "CommandFlags", 0, winreg.REG_DWORD, 0x20)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{sub}\command") as ck:
                winreg.SetValueEx(ck, "", 0, winreg.REG_SZ, f'{exe_cmd} --action {act_id} "%1"')


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t

class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


class NativeConverterApp:
    WM_DESTROY = 0x0002
    WM_COMMAND = 0x0111
    WM_SETFONT = 0x0030
    PBM_SETRANGE32 = 0x0406
    PBM_SETPOS = 0x0402
    BTN_CANCEL_ID = 101

    def __init__(self, action_id: str, file_path: str):
        self.src_file = Path(file_path)
        self.ffmpeg_bin = find_ffmpeg()
        if not self.ffmpeg_bin:
            msgbox("Помилка", "Не знайдено ffmpeg.exe!", 0x10)
            return

        ext, suffix, self.ff_args = ACTIONS[action_id]
        self.out_file = get_safe_output(self.src_file, ext, suffix)
        self.process = None
        self.cancelled = False
        self.run_window()

    def run_window(self):
        comctl32.InitCommonControls()
        hinst = kernel32.GetModuleHandleW(None)
        self._wndproc_ref = WNDPROC(self._wnd_proc)

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(0, 32512)
        wc.hbrBackground = 6  # COLOR_WINDOW + 1 (чистий білий фон)
        wc.lpszClassName = "QuickConvertNativeWnd"
        user32.RegisterClassW(ctypes.byref(wc))

        w, h = 440, 165
        sx = (user32.GetSystemMetrics(0) - w) // 2
        sy = (user32.GetSystemMetrics(1) - h) // 2

        style = 0x10C80000
        self.hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "QuickConvert", style, sx, sy, w, h, 0, 0, hinst, 0)

        hfont = gdi32.CreateFontW(-15, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")

        self.lbl = user32.CreateWindowExW(0, "STATIC", f"Конвертація: {self.src_file.name}", 0x50000000, 20, 18, 385, 24, self.hwnd, 0, hinst, 0)
        self.pbar = user32.CreateWindowExW(0, "msctls_progress32", None, 0x50000001, 20, 50, 385, 20, self.hwnd, 0, hinst, 0)
        self.btn = user32.CreateWindowExW(0, "BUTTON", "Скасувати", 0x50000000, 305, 84, 100, 30, self.hwnd, self.BTN_CANCEL_ID, hinst, 0)

        for ctrl in (self.lbl, self.btn):
            user32.SendMessageW(ctrl, self.WM_SETFONT, hfont, 1)
        user32.SendMessageW(self.pbar, self.PBM_SETRANGE32, 0, 100)
        user32.SendMessageW(self.pbar, self.PBM_SETPOS, 5, 0)

        threading.Thread(target=self._worker, daemon=True).start()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == self.WM_COMMAND and (wparam & 0xFFFF) == self.BTN_CANCEL_ID:
            self.cancel()
            return 0
        if msg == self.WM_DESTROY:
            self.cancel()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def cancel(self):
        self.cancelled = True
        if self.process and self.process.poll() is None:
            self.process.terminate()
        user32.DestroyWindow(self.hwnd)

    def _worker(self):
        cmd = [self.ffmpeg_bin, "-hide_banner", "-y", "-i", str(self.src_file)] + self.ff_args + [str(self.out_file)]
        self.process = subprocess.Popen(
            cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
            universal_newlines=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        dur = None
        dur_re = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)")
        time_re = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")
        tail = []

        for line in self.process.stderr:
            tail.append(line.strip())
            if len(tail) > 8: tail.pop(0)
            if dur is None and (m := dur_re.search(line)):
                h, mn, s = map(float, m.groups())
                dur = h * 3600 + mn * 60 + s
            if dur and (mt := time_re.search(line)):
                h, mn, s = map(float, mt.groups())
                pct = min(int(((h * 3600 + mn * 60 + s) / dur) * 100), 99)
                user32.SendMessageW(self.pbar, self.PBM_SETPOS, pct, 0)
                user32.SetWindowTextW(self.lbl, f"{pct}%  ->  {self.out_file.name}")

        self.process.wait()
        if self.cancelled:
            if self.out_file.exists():
                try: self.out_file.unlink()
                except OSError: pass
            return

        if self.process.returncode == 0:
            user32.SendMessageW(self.pbar, self.PBM_SETPOS, 100, 0)
            user32.PostMessageW(self.hwnd, self.WM_DESTROY, 0, 0)
        else:
            msgbox("Помилка FFmpeg", "\n".join(tail[-5:]), 0x10)
            user32.PostMessageW(self.hwnd, self.WM_DESTROY, 0, 0)


def open_settings_dialog():
    ff_ok = "Знайдено" if find_ffmpeg() else "НЕ ЗНАЙДЕНО (покладіть ffmpeg.exe поруч!)"
    installed = is_menu_installed()
    status = "Встановлено" if installed else "Не встановлено"

    text = (
        f"Статус FFmpeg: {ff_ok}\n"
        f"Контекстне меню: {status} ({len(ALL_SUPPORTED_EXTS)} форматів)\n\n"
        f"• Натисніть «Так» (Yes) — встановити або оновити меню\n"
        f"• Натисніть «Ні» (No) — повністю видалити з меню\n"
        f"• «Скасувати» — вихід"
    )
    # 0x23 = MB_YESNOCANCEL | MB_ICONQUESTION
    res = msgbox("QuickConvert Lite — Налаштування", text, 0x23)
    if res == 6:  # IDYES
        install_context_menu()
        msgbox("QuickConvert", "Контекстне меню успішно встановлено!")
    elif res == 7:  # IDNO
        uninstall_context_menu()
        msgbox("QuickConvert", "Контекстне меню видалено.")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--action":
        NativeConverterApp(sys.argv[2], sys.argv[3])
    else:
        open_settings_dialog()