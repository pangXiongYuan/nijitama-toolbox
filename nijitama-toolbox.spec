# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('assets', 'assets'), ('docs', 'docs')]
binaries = []
hiddenimports = ['worker', 'farmcore', 'gamebot', 'config', 'paths', 'version', 'docwatch', 'uiwidgets', 'weekdaylog', 'updater', 'account', 'PySide6.QtSvg']
tmp_ret = collect_all('playwright')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# Fluent 界面组件：QSS 主题、图标、翻译等资源都在包里，必须整包收集
# 只剪掉本项目用不到的影音播放器和别的系统窗口后端，免得把 QtMultimedia / WebEngine 也拖进来
_FLUENT_SKIP = (
    'qfluentwidgets.multimedia',
    'qframelesswindow.mac',
    'qframelesswindow.linux',
    'qframelesswindow.webengine',
)
for _pkg in ('qfluentwidgets', 'qframelesswindow'):
    try:
        _datas, _binaries, _hidden = collect_all(_pkg)
        datas += [d for d in _datas if not any(s.replace('.', '\\') in d[1] for s in ('multimedia', 'webengine'))]
        binaries += _binaries
        hiddenimports += [m for m in _hidden if not m.startswith(_FLUENT_SKIP)]
        hiddenimports.append(_pkg)
    except Exception as _e:
        print('collect_all failed for', _pkg, _e)


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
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
    [],
    exclude_binaries=True,
    name='nijitama-toolbox',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/app.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='nijitama-toolbox',
)
