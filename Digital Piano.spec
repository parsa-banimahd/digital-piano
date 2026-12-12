# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['piano.py'],
    pathex=[],
    binaries=[],
    datas=[('.build-deps/node.exe', '.'), ('.build-deps/convert_soundfont.mjs', '.'), ('.build-deps/fluidsynth', 'fluidsynth'), ('licenses', 'licenses')],
    hiddenimports=[],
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
    name='Digital Piano',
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
    icon=['piano.ico'],
)
