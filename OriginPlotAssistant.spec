from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
resources = ['VERSION', 'infrared_atmospheric_window.otp',
             'infrared_atmospheric_transmittance.csv',
             'ultraviolet_reflectance_am15.otpu', 'ultraviolet_am15_reference.csv']
datas = [(str(root / name), '.') for name in resources]
datas.append((str(root / 'assets' / 'app-icon.ico'), 'assets'))
binaries, hiddenimports = [], []
for package in ('originpro', 'OriginExt'):
    data, binary, hidden = collect_all(package)
    datas += data
    binaries += binary
    hiddenimports += hidden
a = Analysis([str(root / 'launcher.py')], pathex=[str(root)],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=['numpy', 'pandas', 'matplotlib', 'scipy', 'PyOrigin'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name='OriginPlotAssistant', console=False,
          icon=str(root / 'assets' / 'app-icon.ico'),
          manifest=str(root / 'app.manifest'))
coll = COLLECT(exe, a.binaries, a.datas, name='OriginPlotAssistant')
