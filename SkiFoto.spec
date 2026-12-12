# -*- mode: python ; coding: utf-8 -*-
# Construire:  pyinstaller SkiFoto.spec --noconfirm
#   Windows -> dist\SkiFoto\SkiFoto.exe        macOS -> dist/SkiFoto.app
# Inainte: modelul AI in models/isnet-general-use.onnx (il descarca automat fluxul GitHub / CONSTRUIESTE_LOCAL)
import os, sys
from PyInstaller.utils.hooks import collect_all

MAC = sys.platform == "darwin"
datas = [("models/isnet-general-use.onnx", "models"), ("ai/realesr-general-x4v3.onnx", "models"), ("skifoto.ico", ".")]
binaries = []
hiddenimports = ["build_info", "skifoto_motor", "openpyxl", "PIL.ImageTk", "zxingcpp", "certifi"]
for pachet in ("tkinterdnd2", "onnxruntime", "pillow_heif") + (() if MAC else ("winotify",)):
    try:
        d, b, h = collect_all(pachet)
        datas += d; binaries += b; hiddenimports += h
    except Exception as e:
        print("Atentie: nu am putut include", pachet, e)

if not os.path.exists("build_info.py"):
    with open("build_info.py", "w", encoding="utf-8") as f:
        f.write('VERSIUNE = None\nREPO = ""\n')
ver = "0.0.0"
try:
    ns = {}; exec(open("build_info.py", encoding="utf-8-sig").read(), ns); ver = ns.get("VERSIUNE") or ver
except Exception:
    pass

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
icon = "skifoto.icns" if MAC and os.path.exists("skifoto.icns") else "skifoto.ico"
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SkiFoto", console=False,
          icon=icon, upx=False, argv_emulation=False)
coll = COLLECT(exe, a.binaries, a.datas, name="SkiFoto", upx=False)
if MAC:
    app = BUNDLE(coll, name="SkiFoto.app", icon=icon, bundle_identifier="com.skidiscounts.skifoto",
                 version=ver,
                 info_plist={"CFBundleName": "SkiFoto", "CFBundleDisplayName": "SkiFoto",
                             "CFBundleShortVersionString": ver, "CFBundleVersion": ver,
                             "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
                             "NSRequiresAquaSystemAppearance": True,
                             # macOS nu franeaza programul cand e ascuns sau cu ecranul stins (App Nap)
                             "NSAppSleepDisabled": True, "LSAppNapIsDisabled": True})
