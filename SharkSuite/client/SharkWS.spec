# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import copy_metadata

datas = [('icon3.ico', '.'), ('icon3.png', '.')]
hiddenimports = ['api_client', 'src.collectors.orchestrator', 'src.core.report_exporter', 'keyring.backends.Windows', 'wmi', 'pythoncom', 'pywintypes', 'win32com.client', 'win32timezone', 'psutil']
datas += copy_metadata('keyring')
hiddenimports += collect_submodules('win32ctypes')


a = Analysis(
    ['shark.py'],
    pathex=['IT Diagnostic Tool'],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SharkWS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,
    icon=['icon3.ico'],
)
