# -*- mode: python ; coding: utf-8 -*-
# Yig'ish:  pyinstaller --noconfirm --clean YouTubeAutoVideo.spec   (yoki build_exe.bat)
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("static", "static"), ("assets", "assets")]
binaries = []
hiddenimports = []

# lazy import qilinadigan va ma'lumot fayllari bor paketlar
for pkg in ("playwright", "imageio_ffmpeg", "edge_tts", "certifi", "webview", "clr_loader", "pythonnet"):
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("uvicorn") + collect_submodules("core") + [
    "edge_tts", "PIL.ImageFont", "PIL.ImageFilter", "PIL.ImageChops",
    "multipart", "multipart.multipart",
]

a = Analysis(
    ["desktop.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="YouTubeAutoVideo",
    debug=False,
    strip=False,
    upx=False,
    console=False,              # qora oyna chiqmaydi (log: %LOCALAPPDATA%\YouTubeAutoVideo\data\app.log)
    icon="assets/icon.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="YouTubeAutoVideo")
