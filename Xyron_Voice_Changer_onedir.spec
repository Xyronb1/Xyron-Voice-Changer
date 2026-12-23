# -*- mode: python ; coding: utf-8 -*-
# Klasör sürümü (onedir): Temp'e açılmaz, hızlı başlar, antivirüslere daha az takılır.
# Kurulum sihirbazı (installer/) bu klasörü paketler.
# Derleme: .venv\Scripts\python.exe -m PyInstaller --noconfirm --clean Xyron_Voice_Changer_onedir.spec
from PyInstaller.utils.hooks import collect_all

datas = [("assets/icon.ico", "assets"), ("assets/signature.npz", "assets"),
         ("xyrox_voice/web", "xyrox_voice/web"),
         ("xyrox_voice/models", "xyrox_voice/models"), ("NOTICE", ".")]
binaries = []
hiddenimports = ["clr"]
for pkg in ("webview", "clr_loader", "pythonnet", "onnxruntime", "pedalboard", "_sounddevice_data"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "matplotlib", "scipy", "pandas", "IPython", "unittest", "pydoc",
              "lib2to3", "xmlrpc", "PIL", "tkinter", "_tkinter", "swift_f0", "torch", "onnx", "sympy",
              "onnxruntime.quantization", "onnxruntime.transformers", "onnxruntime.tools",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "gi"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Xyron Voice Changer",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/icon.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name="Xyron Voice Changer")
