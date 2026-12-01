from importlib.metadata import PackageNotFoundError, files
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget

from .. import __version__
from .dialogs import CompactDialog
from .theme import THEME_COLORS as C


ABOUT_TITLE = "About Logreader"
ABOUT_WIDTH = 496
ABOUT_HEIGHT = 260
NOTICES = "THIRD-PARTY-NOTICES.txt"


def _legal_paths() -> tuple[Path, Path]:
    if getattr(sys, "frozen", False):
        release = Path(sys.executable).parent
        if (release / NOTICES).is_file():
            return release / "LICENSE", release / NOTICES
        bundle = Path(sys._MEIPASS)
        return bundle / "licenses/Logreader/LICENSE", bundle / NOTICES

    root = Path(__file__).resolve().parents[3]
    notice_path = Path("packaging/windows-x64") / NOTICES
    if not (root / notice_path).is_file():
        # A wheel's license files preserve their source paths under .dist-info/licenses.
        try:
            for entry in files("logreader-py") or ():
                if entry.parts[1:] == ("licenses", "LICENSE"):
                    root = Path(entry.locate()).parent
                    break
        except PackageNotFoundError:
            pass
    return root / "LICENSE", root / notice_path


class AboutDialog(CompactDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(ABOUT_TITLE, parent, resizable=True)
        self.buttons.hide()
        self.body_layout.setContentsMargins(1, 6, 1, 6)
        self.setMinimumSize(390, 252)

        tabs = self._tabs = QTabWidget()
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setDrawBase(False)
        tabs.setStyleSheet(f"""
            QTabWidget::pane {{ border: none; border-top: 1px solid {C['ui_border']}; }}
            QTabWidget::tab-bar {{ left: 12px; }}
            QTabBar::tab {{ color: {C['ui_muted']}; background: {C['ui_canvas']};
                padding: 7px 11px; border-bottom: 2px solid transparent; }}
            QTabBar::tab:hover {{ background: {C['ui_button_hover']}; }}
            QTabBar::tab:selected {{ color: {C['ui_text']}; font-weight: 600;
                border-bottom-color: {C['ui_accent']}; }}
            QLabel#aboutProduct {{ font-size: 24px; font-weight: 600; }}
            QLabel#documentTitle {{ color: {C['ui_accent']}; font-weight: 600; }}
        """)
        self.body_layout.addWidget(tabs)
        tabs.addTab(self._overview(), "About")
        license_path, notices_path = _legal_paths()
        tabs.addTab(self._document("GNU General Public License version 3", license_path), "License")
        tabs.addTab(self._document("Windows release notices", notices_path,
                                   licenses_folder=notices_path.parent / "licenses"), "Third-party notices")

        tabs.currentChanged.connect(self._resize_for_tab)
        tabs.tabBarClicked.connect(self._resize_for_tab)
        self._resize_for_tab(0)
        tabs.tabBar().setFocus()

    def show_and_activate(self) -> None:
        if not self.isVisible():
            self._tabs.setCurrentIndex(0)
        super().show_and_activate()
        self._resize_for_tab(self._tabs.currentIndex())

    def _resize_for_tab(self, index: int) -> None:
        if index < 0:
            return
        height = ABOUT_HEIGHT if index == 0 else 3 * ABOUT_HEIGHT
        if self.isVisible() and height > self.height():
            bounds = self.screen().availableGeometry()
            lowest_y = bounds.y() + bounds.height() - height
            if self.y() > lowest_y:
                self.move(self.x(), max(bounds.y(), lowest_y))
        self.resize(ABOUT_WIDTH, height)

    @staticmethod
    def _overview() -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 20, 22, 12)
        layout.setSpacing(10)
        identity = QHBoxLayout()
        identity.setSpacing(10)
        name = QLabel("Logreader")
        name.setObjectName("aboutProduct")
        version = QLabel(f"Version {__version__}")
        version.setProperty("secondary", True)
        version.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for label in (name, version):
            identity.addWidget(label, alignment=Qt.AlignmentFlag.AlignBaseline)
        identity.addStretch()
        layout.addLayout(identity)

        rights = QLabel("You may modify and redistribute Logreader under the "
                        "GNU General Public License version 3 only.")
        warranty = QLabel("Logreader comes without warranty to the extent permitted by law.")
        warranty.setProperty("secondary", True)
        for label in (rights, warranty):
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addStretch()
        return page

    @staticmethod
    def _document(title: str, path: Path, *, licenses_folder: Path | None = None) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 8)
        heading = QHBoxLayout()
        label = QLabel(title)
        label.setObjectName("documentTitle")
        heading.addWidget(label, 1)
        if licenses_folder is not None and licenses_folder.is_dir():
            link = QLabel(f'<a href="licenses" style="color: {C["ui_accent"]}">Open licenses folder</a>')
            link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            link.linkActivated.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(licenses_folder))))
            heading.addWidget(link)
        layout.addLayout(heading)

        reader = QPlainTextEdit()
        reader.setAccessibleName(title)
        reader.setReadOnly(True)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            text = f"Could not read {path.name} from this installation."
        reader.setPlainText(text)
        layout.addWidget(reader)
        return page
