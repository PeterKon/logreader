from fnmatch import fnmatchcase
from pathlib import Path
import os
import sys


root = Path(SPECPATH)
icon = root / "src" / "logreader" / "assets" / "logreader.ico"
notices = root / "packaging" / "windows-x64"
datas = [
    (str(icon), "logreader/assets"),
    (str(icon.with_suffix(".png")), "logreader/assets"),
    (str(icon.with_name("logreader-help.svg")), "logreader/assets"),
    (str(root / "LICENSE"), "licenses/Logreader"),
    (str(notices / "THIRD-PARTY-*.txt"), "."),
    (str(notices / "licenses"), "licenses"),
]

if sys.platform == "win32":
    datas.append((str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/Python"))
    # Unrelated tools on PATH can supply incompatible ICU or Windows shim DLLs.
    # Keep fallback DLL discovery within this Python installation and Windows.
    windows = Path(os.environ["SystemRoot"])
    os.environ["PATH"] = os.pathsep.join(str(path) for path in (
        Path(sys.executable).parent,
        Path(sys.base_prefix),
        Path(sys.base_prefix) / "DLLs",
        windows / "System32",
        windows,
    ))

analysis = Analysis(
    [str(root / "src" / "logreader" / "__main__.py")],
    pathex=[str(root / "src")],
    datas=datas,
)
# The frozen About dialog reads the bundled notices. Editable-install metadata
# contains the build machine's checkout path and another copy of the notices.
analysis.datas = [
    entry for entry in analysis.datas
    if not fnmatchcase(Path(entry[0]).parts[0], "logreader_py-*.dist-info")
]
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Logreader",
    console=False,
    icon=str(icon),
    upx=False,
)
bundle = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    name="Logreader",
    upx=False,
)
