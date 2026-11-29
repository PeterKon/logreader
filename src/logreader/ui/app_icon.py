"""Application artwork and Windows taskbar identity."""

from pathlib import Path
import sys

# The Windows logreader launcher needs Qt6Svg loaded before QIcon opens an SVG.
from PySide6 import QtSvg  # noqa: F401
from PySide6.QtGui import QBitmap, QIcon, QPixmap, QRegion


APP_USER_MODEL_ID = "PeterKon.Logreader"
ICON_PATH = Path(__file__).resolve().parents[1] / "assets" / "logreader.ico"
LOGO_PATH = ICON_PATH.with_suffix(".png")


def application_icon() -> QIcon:
    return QIcon(str(ICON_PATH))


def about_menu_icon() -> QIcon:
    return QIcon(str(ICON_PATH.with_name("logreader-help.svg")))


def application_logo() -> QPixmap:
    pixmap = QPixmap(str(LOGO_PATH))
    if pixmap.isNull():
        return pixmap
    mask = QBitmap.fromImage(pixmap.toImage().createAlphaMask())
    return pixmap.copy(QRegion(mask).boundingRect())


def set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    set_id = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
    set_id.argtypes = [ctypes.c_wchar_p]
    set_id.restype = ctypes.c_long
    result = set_id(APP_USER_MODEL_ID)
    if result < 0:
        raise OSError(f"Could not set Windows application identity: 0x{result & 0xffffffff:08x}")
