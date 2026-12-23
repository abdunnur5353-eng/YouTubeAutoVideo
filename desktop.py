"""Kompyuter uchun ilova: ichki server + o'z oynasi (pywebview). Oyna yopilsa, hamma narsa to'xtaydi.

Ishga tushirish:   python desktop.py        (yoki build_exe.bat bilan YouTubeAutoVideo.exe yig'ing)
Oyna ochilmasa (WebView2 yo'q va h.k.), ilova brauzerda ochiladi.
"""
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

APP_TITLE = "YouTube Auto Video"
LOCK_PORT = 47653  # bitta nusxa ishlashi uchun


def _setup_logs():
    """Oynasiz (.exe) rejimda stdout yo'q: hamma narsa data/app.log ga yoziladi."""
    from config import DATA_DIR, FROZEN

    if FROZEN or sys.stdout is None or sys.stderr is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        f = open(DATA_DIR / "app.log", "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = f
        print(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} ishga tushdi ---")


def _message(text, title=APP_TITLE):
    try:
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
            return
    except Exception:  # noqa: BLE001
        pass
    print(text)


def _single_instance():
    """Ikkinchi nusxa ochilmasligi uchun. Soket ochiq turadi (jarayon tugaguncha)."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        return None
    s.listen(1)
    return s


def free_port(preferred=8000):
    for p in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("Bo'sh port topilmadi")


def load_app():
    from app import app

    return app


def start_server(port):
    import uvicorn

    cfg = uvicorn.Config(load_app(), host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(cfg)
    th = threading.Thread(target=server.run, daemon=True, name="server")
    th.start()
    return server, th


def wait_ready(port, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/options", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    return False


class Api:
    """Oyna ichidagi sahifa chaqira oladigan funksiyalar (window.pywebview.api.*)."""

    def pick_directory(self):
        import webview

        res = webview.windows[0].create_file_dialog(
            webview.FileDialog.FOLDER)
        return res[0] if res else ""

    def pick_audio(self):
        import webview

        res = webview.windows[0].create_file_dialog(
            webview.OPEN_DIALOG,
            file_types=("Audio (*.mp3;*.wav;*.m4a;*.ogg;*.flac)", "All files (*.*)"))
        return res[0] if res else ""

    def install_update(self, setup_path):
        path = str(setup_path or "")
        if not path or not os.path.isfile(path):
            return {"ok": False, "message": "Yuklangan o'rnatish fayli topilmadi"}
        try:
            subprocess.Popen([
                path,
                "/VERYSILENT",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                "/RESTARTAPPLICATIONS",
                "/SUPPRESSMSGBOXES",
            ])
            threading.Timer(1.0, lambda: os._exit(0)).start()
            return {"ok": True, "message": "O'rnatish boshlandi"}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def pick_music(self):
        import webview

        res = webview.windows[0].create_file_dialog(
            webview.OPEN_DIALOG, file_types=("Audio (*.mp3;*.wav;*.m4a;*.ogg;*.flac)", "All files (*.*)"))
        return res[0] if res else ""

    def open_projects(self):
        from config import PROJECTS_DIR

        _open_path(PROJECTS_DIR)
        return True

    def reveal(self, job_id):
        from config import PROJECTS_DIR

        f = PROJECTS_DIR / str(job_id) / "final.mp4"
        if f.exists() and os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(f)])
        else:
            _open_path(PROJECTS_DIR / str(job_id))
        return True


def _open_path(path):
    try:
        if os.name == "nt":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:  # noqa: BLE001
        pass


def main():
    _setup_logs()
    lock = _single_instance()
    if lock is None:
        _message("Dastur allaqachon ochiq. Uning oynasini taskbar'dan toping.")
        return 0
    try:
        port = free_port(8000)
        server, th = start_server(port)
        if not wait_ready(port):
            _message("Ichki server ishga tushmadi. Tafsilot: data/app.log")
            return 1
        url = f"http://127.0.0.1:{port}/"
        try:
            import webview

            try:
                webview.settings["ALLOW_DOWNLOADS"] = True
            except Exception:  # noqa: BLE001
                pass
            webview.create_window(APP_TITLE, url, width=1420, height=920, min_size=(1100, 720),
                                  js_api=Api(), confirm_close=True, text_select=True)
            webview.start()
        except Exception:  # noqa: BLE001
            print("Oyna ochilmadi, brauzer ishlatiladi:\n" + traceback.format_exc())
            webbrowser.open(url)
            _message("Dastur brauzerda ochildi. Uni yopish uchun Task Manager'dan YouTubeAutoVideo jarayonini tugating.")
            th.join()
        server.should_exit = True
        th.join(timeout=5)
        return 0
    finally:
        lock.close()


if __name__ == "__main__":
    code = main()
    sys.stdout and sys.stdout.flush()
    os._exit(code or 0)  # fon oqimlari (render va h.k.) ilova bilan birga to'xtasin
