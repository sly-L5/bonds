# -*- mode: python ; coding: utf-8 -*-
# Сборка: pyinstaller main.spec
# Облегчённая: из PySide6 оставлены только QtCore/QtGui/QtWidgets; лишние модули Qt,
# плагины картинок, переводы и программный OpenGL (не нужны таблице) в exe не попадают.

EXCLUDE_MODULES = [
    "tkinter", "unittest", "pydoc", "doctest", "test", "idlelib", "turtledemo", "lib2to3",
    "setuptools", "pkg_resources", "distutils", "pip", "wheel",
    "numpy", "pandas", "matplotlib", "PIL", "IPython",
    "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSvg", "PySide6.QtSvgWidgets",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtDBus", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtXml", "PySide6.QtPrintSupport", "PySide6.Qt3DCore", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtWebSockets", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtConcurrent", "PySide6.QtStateMachine", "PySide6.QtScxml",
]

# Файлы Qt, которые приложению не нужны (сверяем по имени, без учёта регистра)
DROP_BINARIES = (
    "opengl32sw.dll", "d3dcompiler_47.dll", "qt6network", "qt6pdf", "qt6svg", "qt6qml",
    "qt6quick", "qt6opengl", "qt6virtualkeyboard", "qt6dbus",
    "qpdf.dll", "qsvg.dll", "qwebp.dll", "qtiff.dll", "qicns.dll", "qtga.dll", "qwbmp.dll",
    "qgif.dll", "qsvgicon.dll", "qtlsbackend", "qnetworklistmanager", "qdirect2d", "qminimal",
    "qoffscreen",
)
DROP_DATA_PARTS = ("translations", "qml", "resources", "metatypes", "typesystems", "glue")

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('bondboard/certs/*.pem', 'bondboard/certs')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDE_MODULES,
    noarchive=False,
    optimize=2,
)

a.binaries = [b for b in a.binaries if not any(d in b[0].lower() for d in DROP_BINARIES)]
a.datas = [d for d in a.datas
           if not (d[0].lower().startswith("pyside6") and any(p in d[0].lower() for p in DROP_DATA_PARTS))]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='BondBoard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX ломает Qt-библиотеки и вызывает ложные срабатывания антивирусов
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
