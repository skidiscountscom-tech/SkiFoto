# -*- mode: python ; coding: utf-8 -*-
# Construire:  pyinstaller SkiFoto.spec --noconfirm   ->  dist\SkiFoto\SkiFoto.exe
# Inainte: modelul AI in models\isnet-general-use.onnx (il descarca automat fluxul GitHub / CONSTRUIESTE_LOCAL.bat)
import os
from PyInstaller.utils.hooks import collect_all

datas = [("models/isnet-general-use.onnx", "models"), ("skifoto.ico", ".")]
binaries = []
hiddenimports = ["build_info", "skifoto_motor", "openpyxl", "PIL.ImageTk"]
for pachet in ("tkinterdnd2", "onnxruntime", "winotify"):
    try:
        d, b, h = collect_all(pachet)
        datas += d; binaries += b; hiddenimports += h
    except Exception as e:
        print("Atentie: nu am putut include", pachet, e)

if not os.path.exists("build_info.py"):
    with open("build_info.py", "w", encoding="utf-8") as f:
        f.write('VERSIUNE = None\nREPO = ""\n')

a = Analysis(
    ["skifoto_app.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["matplotlib", "scipy", "pandas", "IPython", "pytest", "rembg", "numba", "skimage", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SkiFoto", console=False,
          icon="skifoto.ico", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="SkiFoto", upx=False)
