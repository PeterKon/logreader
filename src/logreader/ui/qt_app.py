"""Minimal PySide6 desktop frontend for Logreader."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path
from time import time_ns
from typing import Sequence

from PySide6.QtCore import (
    QEvent,
    QObject,
    Qt,
    QSize,
    QSignalBlocker,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QPalette,
    QPainter,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QAbstractButton,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from ..appearance import AppearanceSettings, default_appearance_path, load_default_appearance, save_default_appearance
from ..config import APP_VERSION, LogreaderConfig
from ..filter_snapshot import FilterSnapshot
from ..profiles import default_profile_path, load_default_profile, save_default_profile
from ..recent_files import record_recent_file
from ..session_snapshot import SavedSession, SessionTab
from .about import ABOUT_TITLE, AboutDialog
from .app_icon import about_menu_icon, application_icon, application_logo, set_windows_app_id
from .document_page import DocumentPage
from .file_labels import file_label
from .menu_icons import KEYBOARD_PATH, PROFILE_PATH, SAVE_PATH, menu_icon
from .profile_menu import ProfileMenuController
from .session_menu import SessionMenuController
from .shortcut_reference import SHORTCUTS_TITLE, ShortcutReference
from .dialogs import confirm_action, show_warning
from .widgets.menu_style import MenuTheme
from ..document_session import AnalysisPhase, LoadPhase
from .theme import THEME_COLORS, analyze_icon, configure_action_button
from .window_frame import TitleBarShadow, apply_title_bar_colors
from .title_bar import TitleBarWindow, TitleMenu
from .view_menu import view_menu_icons
from ..workers.work_queue import WorkScheduler


COLORS = {role: QColor(value) for role, value in THEME_COLORS.items()}

INTERFACE_STYLE_SHEET = f"""
QMainWindow {{
    background-color: {THEME_COLORS['ui_canvas']};
    color: {THEME_COLORS['ui_text']};
}}
QWidget#centralWidget {{
    background-color: {THEME_COLORS['ui_canvas']};
    color: {THEME_COLORS['ui_text']};
}}
QStackedWidget#documentWorkspace,
QStackedWidget#documentPages,
QTabBar#documentTabs {{
    background-color: {THEME_COLORS['ui_canvas']};
}}
QTabBar#documentTabs::tab {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_muted']};
    border: 1px solid {THEME_COLORS['ui_border']};
    padding: 6px 12px;
}}
QTabBar#documentTabs::tab:selected {{
    background-color: {THEME_COLORS['ui_island']};
    color: {THEME_COLORS['ui_text']};
    border-bottom: 2px solid {THEME_COLORS['ui_accent']};
}}
QTabBar#documentTabs::tab:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QLineEdit#customPattern, QLineEdit#regexPattern {{
    placeholder-text-color: rgba({COLORS['ui_muted'].red()}, {COLORS['ui_muted'].green()}, {COLORS['ui_muted'].blue()}, 90);
}}
QWidget#filterHeader {{
    border-bottom: 1px solid {THEME_COLORS['ui_border']};
}}
QFrame#analyzeCell {{
    background-color: {THEME_COLORS['ui_button']};
    border: none;
}}
QTabBar#filterTabs::tab {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_muted']};
    border-right: 1px solid {THEME_COLORS['ui_border']};
    border-bottom: 2px solid transparent;
    padding: 8px 12px;
}}
QTabBar#filterTabs::tab:first {{
    padding-left: 24px;
}}
QTabBar#filterTabs::tab:selected {{
    background-color: {THEME_COLORS['ui_island']};
    color: {THEME_COLORS['ui_text']};
    border-bottom-color: {THEME_COLORS['ui_accent']};
}}
QTabBar#filterTabs::tab:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QTabBar#filterTabs[optionsActive="true"]::tab:selected {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_muted']};
    border-bottom-color: transparent;
}}
QTabBar#filterTabs[optionsActive="true"]::tab:selected:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QPushButton[patternTabToggle="true"] {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_text']};
    border: 1px solid {THEME_COLORS['ui_button']};
    border-radius: 0;
    min-height: 18px;
    padding: 3px 0;
}}
QPushButton[patternTabToggle="true"]:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
    border-color: {THEME_COLORS['ui_border_strong']};
    color: {THEME_COLORS['ui_menu_text']};
}}
QPushButton[patternTabToggle="true"]:focus {{
    border-color: {THEME_COLORS['ui_accent']};
}}
QPushButton[patternTabToggle="true"]:pressed {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QPushButton#optionsTab {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_muted']};
    border: none;
    border-right: 1px solid {THEME_COLORS['ui_border']};
    border-bottom: 2px solid transparent;
    border-radius: 0;
    min-height: 0;
    padding: 8px 12px;
}}
QPushButton#optionsTab:checked {{
    background-color: {THEME_COLORS['ui_island']};
    color: {THEME_COLORS['ui_text']};
    border-bottom-color: {THEME_COLORS['ui_accent']};
}}
QPushButton#optionsTab:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QPushButton#optionsTab:focus {{
    color: {THEME_COLORS['ui_accent']};
}}
QLabel#filterTabCount {{
    color: {THEME_COLORS['ui_disabled_text']};
}}
QLabel#filterSectionTitle {{
    color: {THEME_COLORS['ui_accent']};
}}
QLabel#filterExclusions {{
    color: {THEME_COLORS['ui_muted']};
}}
QWidget#resultsHeader {{
    background-color: {THEME_COLORS['ui_canvas']};
    border: none;
    border-bottom: 1px solid {THEME_COLORS['ui_border']};
    border-top: 1px solid {THEME_COLORS['ui_border']};
}}
QWidget#resultsHeader QPushButton#maximizeResultsButton,
QWidget#resultsHeader QPushButton#sourceToggleButton {{
    background-color: {THEME_COLORS['background']};
}}
QLineEdit#sourceGoToLine {{
    background-color: {THEME_COLORS['background']};
    border-right: none;
    border-top-left-radius: 5px;
    border-bottom-left-radius: 5px;
    border-top-right-radius: 0;
    border-bottom-right-radius: 0;
}}
QPushButton#sourceGoToLineButton {{
    background-color: {THEME_COLORS['background']};
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
}}
QPushButton#sourceGoToLineButton:hover {{
    color: {THEME_COLORS['ui_accent']};
}}
QWidget#resultsHeader QLineEdit#resultsSearch,
QWidget#resultsHeader QSpinBox#resultsSearchNavigation,
QWidget#resultsHeader QSpinBox#resultsSearchNavigation::up-button,
QWidget#resultsHeader QSpinBox#resultsSearchNavigation::down-button,
QWidget#resultsHeader QCheckBox#lineWrapCheck::indicator {{
    background-color: {THEME_COLORS['background']};
}}
QWidget#resultsHeader QPushButton#maximizeResultsButton:hover,
QWidget#resultsHeader QPushButton#sourceToggleButton:hover,
QWidget#resultsHeader QSpinBox#resultsSearchNavigation::up-button:hover,
QWidget#resultsHeader QSpinBox#resultsSearchNavigation::down-button:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QWidget#resultsHeader QPushButton#maximizeResultsButton:pressed,
QWidget#resultsHeader QPushButton#sourceToggleButton:pressed {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QLabel {{
    background-color: transparent;
    border: none;
    color: {THEME_COLORS['ui_text']};
}}
QLabel#emptyTabLabel, QLabel#emptySubtitle, QLabel#emptyVersionLabel {{
    color: {THEME_COLORS['ui_muted']};
}}
QLabel#regexPresetLabel, QLabel#renamedPatternLabel {{
    color: rgba({COLORS['ui_muted'].red()}, {COLORS['ui_muted'].green()}, {COLORS['ui_muted'].blue()}, 170);
}}
QGroupBox#filterGroup,
QGroupBox#pairedPatternGroup,
QGroupBox#textPatternGroup,
QGroupBox#networkPatternGroup,
QGroupBox#applicationPatternGroup,
QGroupBox#databasePatternGroup,
QGroupBox#systemRuntimePatternGroup,
QGroupBox#customPatternGroup,
QGroupBox#regexPatternGroup,
QGroupBox#resultsOptionsGroup,
QGroupBox#scanOptionsGroup {{
    background-color: {THEME_COLORS['ui_surface']};
    border: none;
    color: {THEME_COLORS['ui_text']};
}}
QPushButton {{
    background-color: {THEME_COLORS['ui_button']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    border-radius: 5px;
    color: {THEME_COLORS['ui_text']};
    min-height: 20px;
    padding: 3px 10px;
}}
QPushButton:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
    border-color: {THEME_COLORS['ui_accent']};
}}
QPushButton:focus {{
    border-color: {THEME_COLORS['ui_accent']};
}}
QPushButton:pressed {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QPushButton:disabled {{
    background-color: {THEME_COLORS['ui_disabled']};
    border-color: {THEME_COLORS['ui_border']};
    color: {THEME_COLORS['ui_disabled_text']};
}}
QPushButton#openButton {{
    background-color: {THEME_COLORS['ui_button']};
    border: none;
    border-left: 1px solid {THEME_COLORS['ui_border']};
    border-bottom: 1px solid {THEME_COLORS['ui_border']};
    border-radius: 0;
    padding: 7px 12px;
}}
QPushButton#openButton:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
    border-color: {THEME_COLORS['ui_accent']};
}}
QPushButton#openButton:pressed {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QPushButton[patternGroupToggle="true"] {{
    background-color: transparent;
    border: none;
    border-radius: 0;
    color: {THEME_COLORS['ui_text']};
    min-height: 0;
    padding: 0;
}}
QPushButton[patternGroupToggle="true"]:hover,
QPushButton[patternGroupToggle="true"]:focus {{
    color: {THEME_COLORS['ui_accent']};
    text-decoration: underline;
}}
QPushButton[patternGroupToggle="true"]:disabled {{
    color: {THEME_COLORS['ui_disabled_text']};
}}
QPushButton#regexPresetButton {{
    padding-right: 14px;
}}
QPushButton#regexPresetButton::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
}}
QPushButton#customPatternAddButton,
QPushButton#regexPatternAddButton {{
    background-color: {THEME_COLORS['ui_island']};
}}
QPushButton#analyzeButton {{
    background-color: {THEME_COLORS['ui_button']};
    border: none;
    border-radius: 0;
    color: {THEME_COLORS['ui_accent']};
    font-weight: 500;
    min-height: 0;
    padding: 8px 12px;
}}
QPushButton#analyzeButton:hover,
QPushButton#analyzeButton:focus {{
    background-color: {THEME_COLORS['ui_button_hover']};
}}
QPushButton#analyzeButton:pressed {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QPushButton#analyzeButton:disabled {{
    background-color: {THEME_COLORS['ui_button']};
    color: {THEME_COLORS['ui_disabled_text']};
}}
QPushButton#customPatternAddButton,
QPushButton#regexPatternAddButton {{
    min-width: 42px;
}}
QPushButton#customPatternRemoveButton,
QPushButton#regexPatternRemoveButton {{
    background-color: transparent;
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    border-radius: 3px;
    color: {THEME_COLORS['ui_muted']};
    max-height: 16px;
    max-width: 24px;
    min-height: 16px;
    min-width: 24px;
    padding: 0;
}}
QPushButton#customPatternRemoveButton:hover,
QPushButton#regexPatternRemoveButton:hover {{
    background-color: #4a2028;
    border-color: #ff7b72;
    color: #ffffff;
}}
QLineEdit,
QSpinBox {{
    background-color: {THEME_COLORS['ui_island']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    border-radius: 4px;
    color: {THEME_COLORS['ui_text']};
    min-height: 20px;
    padding: 3px 6px;
    selection-background-color: {THEME_COLORS['selection']};
    selection-color: #ffffff;
}}
QSpinBox {{
    padding-right: 24px;
}}
QLineEdit#customPattern:enabled,
QLineEdit#regexPattern:enabled,
QSpinBox#contextSpin:enabled,
QSpinBox#limitSpin:enabled,
QSpinBox#contextSpin QLineEdit:enabled,
QSpinBox#limitSpin QLineEdit:enabled {{
    background-color: {THEME_COLORS['ui_field']};
}}
QLineEdit:hover {{
    border-color: {THEME_COLORS['ui_muted']};
}}
QLineEdit:focus,
QSpinBox:focus {{
    border-color: {THEME_COLORS['ui_accent']};
}}
QLineEdit:disabled,
QSpinBox:disabled {{
    background-color: {THEME_COLORS['ui_disabled']};
    color: {THEME_COLORS['ui_disabled_text']};
}}
QSpinBox::up-button,
QSpinBox::down-button {{
    background-color: {THEME_COLORS['ui_island']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    subcontrol-origin: border;
    width: 20px;
}}
QSpinBox::up-button {{
    border-top-right-radius: 3px;
    subcontrol-position: top right;
}}
QSpinBox::down-button {{
    border-top: none;
    border-bottom-right-radius: 3px;
    subcontrol-position: bottom right;
}}
QSpinBox::up-button:hover,
QSpinBox::down-button:hover {{
    background-color: {THEME_COLORS['ui_button_hover']};
    border: 1px solid {THEME_COLORS['ui_accent']};
}}
QSpinBox::up-arrow {{
    height: 6px;
    image: none;
    width: 9px;
}}
QSpinBox::down-arrow {{
    height: 6px;
    image: none;
    width: 9px;
}}
QListWidget {{
    background-color: {THEME_COLORS['ui_field']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    border-radius: 4px;
    color: {THEME_COLORS['ui_text']};
    outline: none;
    selection-background-color: {THEME_COLORS['selection']};
    selection-color: #ffffff;
}}
QListWidget:focus {{
    border-color: {THEME_COLORS['ui_accent']};
}}
QListWidget::item:hover {{
    background-color: {THEME_COLORS['ui_button_pressed']};
}}
QListWidget::item:selected {{
    background-color: {THEME_COLORS['selection']};
    color: #ffffff;
}}
QListWidget QScrollBar:vertical {{
    background-color: {THEME_COLORS['ui_field']};
    width: 10px;
    margin: 0;
}}
QListWidget QScrollBar::handle:vertical {{
    background-color: {THEME_COLORS['scrollbar_handle']};
    border-radius: 4px;
    min-height: 20px;
    margin: 2px;
}}
QListWidget QScrollBar::handle:vertical:hover {{
    background-color: {THEME_COLORS['scrollbar_handle_hover']};
}}
QListWidget QScrollBar::add-line:vertical,
QListWidget QScrollBar::sub-line:vertical {{
    height: 0;
}}
QCheckBox {{
    background-color: transparent;
    color: {THEME_COLORS['ui_text']};
    spacing: 6px;
}}
QCheckBox::indicator {{
    background-color: {THEME_COLORS['ui_field']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    border-radius: 3px;
    height: 14px;
    width: 14px;
}}
QCheckBox::indicator:hover {{
    border-color: {THEME_COLORS['ui_accent']};
}}
QCheckBox::indicator:checked {{
    background-color: {THEME_COLORS['ui_button_pressed']};
    border-color: {THEME_COLORS['ui_accent']};
}}
QCheckBox[islandIndicator="true"]::indicator:unchecked {{
    background-color: {THEME_COLORS['ui_island']};
}}
QCheckBox#separateEntriesCheck::indicator:unchecked,
QCheckBox#combinedViewCheck::indicator:unchecked,
QGroupBox#pairedPatternGroup QCheckBox::indicator:unchecked,
QGroupBox#textPatternGroup QCheckBox::indicator:unchecked,
QGroupBox#networkPatternGroup QCheckBox::indicator:unchecked,
QGroupBox#applicationPatternGroup QCheckBox::indicator:unchecked,
QGroupBox#databasePatternGroup QCheckBox::indicator:unchecked,
QGroupBox#systemRuntimePatternGroup QCheckBox::indicator:unchecked {{
    background-color: {THEME_COLORS['ui_field']};
}}
QCheckBox::indicator:disabled {{
    background-color: {THEME_COLORS['ui_disabled']};
    border-color: {THEME_COLORS['ui_border']};
}}
QCheckBox:hover,
QCheckBox:focus {{
    color: #ffffff;
}}
QCheckBox:disabled {{
    color: {THEME_COLORS['ui_disabled_text']};
}}
QStatusBar {{
    background-color: {THEME_COLORS['ui_canvas']};
    border-top: none;
    color: {THEME_COLORS['ui_muted']};
}}
QStatusBar::item {{
    border: none;
}}
QLabel#resultsLoadingStatus {{
    color: {THEME_COLORS['ui_muted']};
}}
QToolTip {{
    background-color: {THEME_COLORS['ui_island']};
    border: 1px solid {THEME_COLORS['ui_border_strong']};
    color: {THEME_COLORS['ui_text']};
    font-weight: 400;
    padding: 4px;
}}
"""


def _document_path(source_path: str | Path) -> Path:
    path = Path(source_path)
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return Path(os.path.abspath(path))


class DocumentTabBar(QTabBar):
    """Keep long filenames from consuming the neighboring tabs' label space."""

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802 - Qt API name
        size = super().tabSizeHint(index)
        size.setWidth(min(size.width(), 280))
        return size


class DocumentTabMenu(TitleMenu):
    def event(self, event) -> bool:
        if (event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                             QEvent.Type.MouseButtonDblClick)
                and event.button() != Qt.MouseButton.LeftButton):
            event.accept()
            return True
        return super().event(event)


class TabCloseButton(QAbstractButton):
    """A standalone cross with a generous hit target and no button frame."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("tabCloseButton")
        self.setFixedSize(20, 20)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Close tab (Ctrl+W)")

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API name
        return QSize(20, 20)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(COLORS["ui_text" if self.underMouse() else "ui_muted"], 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(6, 6, 14, 14)
        painter.drawLine(14, 6, 6, 14)


class LogreaderWindow(TitleBarWindow):
    """Small desktop shell around the shared Logreader engine."""

    analysis_finished = Signal()

    def __init__(self, *, show_performance: bool = False) -> None:
        super().__init__()
        self._menu_theme = MenuTheme(self)
        self.setWindowIcon(application_icon())
        self._show_performance = show_performance
        self._apply_interface_palette()
        self.setStyleSheet(INTERFACE_STYLE_SHEET)
        self._set_window_title("Logreader")
        self.resize(975, 1097)
        self.setMinimumWidth(820)
        self._scheduler = WorkScheduler(self)
        self._build_interface()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._next_tab_shortcut = QShortcut(QKeySequence("Ctrl+Tab"), self)
        self._next_tab_shortcut.activated.connect(lambda: self._cycle_document(1))
        self._previous_tab_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Tab"), self)
        self._previous_tab_shortcut.activated.connect(lambda: self._cycle_document(-1))
        self._close_tab_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        self._close_tab_shortcut.activated.connect(
            lambda: self.close_tab(self._tabs.currentIndex())
        )
        QApplication.instance().aboutToQuit.connect(self._shutdown_documents)
        self.statusBar().showMessage("Ready")
        self._loading_status = QLabel()
        self._loading_status.setObjectName("resultsLoadingStatus")
        self._loading_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.statusBar().addPermanentWidget(self._loading_status)
        self._drop_overlay = QLabel("Drop file", self)
        self._drop_overlay.setObjectName("dropOverlay")
        self._drop_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._drop_overlay.setStyleSheet(
            "QLabel#dropOverlay { background-color: rgba(90, 94, 100, 205);"
            " color: #ffffff; font-size: 32px; font-weight: 600;"
            " border: 2px dashed #d0d3d7; }"
        )
        self._drop_overlay.hide()
        self._drop_leave_timer = QTimer(self)
        self._drop_leave_timer.setSingleShot(True)
        self._drop_leave_timer.timeout.connect(self._drop_overlay.hide)
        self.setAcceptDrops(True)
        QApplication.instance().installEventFilter(self)
        self.install_title_bar()
        self._pending_file_opens: dict[DocumentPage, int | None] = {}
        self._last_open_time = 0
        self._session_menu = SessionMenuController(self, self.title_menus.findChild(QMenu, "fileMenu"))
        self._build_view_menu()
        self._build_settings_menu()
        self._profiles_menu = ProfileMenuController(
            self, self.title_menus.findChild(QMenu, "profilesMenu"), lambda: self._document,
            lambda: tuple(self._pages.widget(index) for index in range(self._pages.count())),
        )
        self._shortcut_reference: ShortcutReference | None = None
        self._about_dialog: AboutDialog | None = None
        help_menu = self.title_menus.findChild(QMenu, "helpMenu")
        help_menu.clear()
        help_menu.setStyleSheet("QMenu::icon { left: 6px; }")
        help_menu.addAction(menu_icon(KEYBOARD_PATH), SHORTCUTS_TITLE).triggered.connect(
            self._show_shortcut_reference
        )
        help_menu.addAction(about_menu_icon(), ABOUT_TITLE).triggered.connect(self._show_about)

    @Slot()
    def _show_shortcut_reference(self) -> None:
        if self._shortcut_reference is None:
            self._shortcut_reference = ShortcutReference(self)
        self._shortcut_reference.show_and_activate()

    @Slot()
    def _show_about(self) -> None:
        if self._about_dialog is None:
            self._about_dialog = AboutDialog(self)
        self._about_dialog.show_and_activate()

    def _build_settings_menu(self) -> None:
        settings = self.title_menus.findChild(QMenu, "settingsMenu")
        settings.clear()
        settings.setStyleSheet("QMenu::icon { left: 6px; }")
        self._default_actions = []
        self._add_default_menu(
            settings, "Default Profile", menu_icon(PROFILE_PATH), path=default_profile_path,
            capture=lambda page: page.filter_panel.capture_snapshot(), save=save_default_profile,
            overwrite_question="Use this tab's settings as the default for new files?",
            restore_question="Replace your custom default with the factory settings for new files?",
        )
        self._add_default_menu(
            settings, "Default appearance", self._view_icons["zoom"], path=default_appearance_path,
            capture=lambda page: page.results_view.capture_appearance(), save=save_default_appearance,
            overwrite_question="Use the current zoom and line wrapping for new files?",
            restore_question="Restore the factory zoom and line wrapping settings for new files?",
        )
        self._update_default_actions()

    def _add_default_menu(self, settings, title, icon, *, path, capture, save, overwrite_question, restore_question):
        submenu = TitleMenu(title, settings)
        submenu.setIcon(icon)
        settings.addMenu(submenu)
        overwrite = submenu.addAction(menu_icon(SAVE_PATH), "Overwrite with current settings")
        overwrite.triggered.connect(lambda: self._overwrite_defaults(title, overwrite_question, capture, save))
        restore = submenu.addAction(self._view_icons["reset"], "Restore factory default settings")
        restore.triggered.connect(lambda: self._restore_factory_defaults(path, restore_question))
        self._default_actions.append((overwrite, restore, path))
        submenu.aboutToShow.connect(self._update_default_actions)

    def _update_default_actions(self) -> None:
        for overwrite, restore, path in self._default_actions:
            overwrite.setEnabled(self._document is not None)
            try:
                has_override = path().is_file()
            except (ValueError, OSError):
                has_override = False
            restore.setEnabled(has_override)

    def _overwrite_defaults(self, title, question, capture, save) -> None:
        page = self._document
        if page is None:
            return
        try:
            settings = capture(page)
            if not confirm_action(self, f"Overwrite {title.lower()}", question):
                return
            save(settings)
        except (ValueError, OSError) as error:
            show_warning(self, f"Could not save {title.lower()}", str(error))
            return
        self._update_default_actions()
        self.statusBar().showMessage(f"{title.capitalize()} saved for new files")

    def _restore_factory_defaults(self, path, question) -> None:
        if not confirm_action(self, "Restore factory default settings", question):
            return
        try:
            path().unlink(missing_ok=True)
        except (ValueError, OSError) as error:
            show_warning(self, "Could not restore factory default settings", str(error))
            return
        self._update_default_actions()
        self.statusBar().showMessage("Factory default settings restored for new files")

    def _build_view_menu(self) -> None:
        self._view_icons = view_menu_icons()
        self._view_menu = self.title_menus.findChild(QMenu, "viewMenu")
        self._view_menu.clear()
        self._view_menu.setStyleSheet("QMenu::icon { left: 6px; }")
        self._toggle_source_action = self._view_menu.addAction("Go to source")
        self._toggle_source_action.triggered.connect(self._toggle_source)
        self._expand_results_action = self._view_menu.addAction("Expand results")
        self._expand_results_action.triggered.connect(self._toggle_results_expansion)
        self._view_menu.addSeparator()
        self._zoom_menu = TitleMenu("Zoom", self._view_menu)
        self._zoom_menu.setObjectName("zoomMenu")
        self._zoom_menu.setIcon(self._view_icons["zoom"])
        self._view_menu.addMenu(self._zoom_menu)
        self._zoom_in_action = self._zoom_menu.addAction("Zoom in\tCtrl + Wheel ↑")
        self._zoom_in_action.setIcon(self._view_icons["zoom_in"])
        self._zoom_in_action.triggered.connect(lambda: self._zoom_active_view(1))
        self._zoom_out_action = self._zoom_menu.addAction("Zoom out\tCtrl + Wheel ↓")
        self._zoom_out_action.setIcon(self._view_icons["zoom_out"])
        self._zoom_out_action.triggered.connect(lambda: self._zoom_active_view(-1))
        self._zoom_menu.addSeparator()
        self._reset_zoom_action = self._zoom_menu.addAction("Reset zoom")
        self._reset_zoom_action.setIcon(self._view_icons["reset"])
        self._reset_zoom_action.triggered.connect(self._reset_zoom)
        self._view_menu.aboutToShow.connect(self._update_view_menu)
        self._update_view_menu()

    @Slot()
    def _update_view_menu(self) -> None:
        page = self._document
        view = page.results_view if page is not None else None
        self._toggle_source_action.setEnabled(view is not None)
        self._toggle_source_action.setText(
            "Go to results" if view is not None and view.source_active else "Go to source"
        )
        self._toggle_source_action.setIcon(
            self._view_icons["results" if view is not None and view.source_active else "source"]
        )
        self._expand_results_action.setEnabled(view is not None)
        self._expand_results_action.setText(
            "Restore results" if view is not None and view.is_maximized else "Expand results"
        )
        self._expand_results_action.setIcon(
            self._view_icons["restore" if view is not None and view.is_maximized else "expand"]
        )
        self._zoom_menu.setEnabled(view is not None)
        for action in (self._zoom_in_action, self._zoom_out_action, self._reset_zoom_action):
            action.setEnabled(view is not None)

    @Slot()
    def _toggle_source(self) -> None:
        if self._document is not None:
            self._document.results_view.toggle_source()

    @Slot()
    def _toggle_results_expansion(self) -> None:
        if self._document is not None:
            self._document.results_view.toggle_maximized()

    def _zoom_active_view(self, steps: int) -> None:
        if self._document is not None:
            self._document.results_view.zoom(steps)

    @Slot()
    def _reset_zoom(self) -> None:
        if self._document is not None:
            self._document.results_view.reset_zoom()

    @Slot()
    def _update_title_bar(self) -> None:
        apply_title_bar_colors(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Handle window-wide input and menu events."""

        if (event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                             QEvent.Type.MouseButtonRelease)
                and event.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton)
                and isinstance(watched, QWidget) and watched.window() is self and self._document is not None):
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._document.results_view.set_source_active(event.button() == Qt.MouseButton.ForwardButton)
            event.accept()
            return True

        if watched in (getattr(self, "_view_menu", None), getattr(self, "_zoom_menu", None)):
            action = None
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                action = watched.actionAt(event.position().toPoint())
            elif event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
            ):
                action = watched.activeAction()
            if action is not None and action in (
                self._toggle_source_action, self._expand_results_action,
                self._zoom_in_action, self._zoom_out_action, self._reset_zoom_action,
            ) and action.isEnabled():
                action.trigger()
                event.accept()
                return True

        if watched is self._empty_page and event.type() in (
            QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show,
        ):
            # Balance the file bar so the open/drop heading is centered in the
            # full content area above the status bar.
            top = self._empty_page.mapTo(
                self.centralWidget(), self._empty_page.rect().topLeft(),
            ).y()
            self._empty_page.setContentsMargins(12, 0, 12, max(0, top))

        if watched is self:
            if event.type() in (
                QEvent.Type.Show, QEvent.Type.WinIdChange,
                QEvent.Type.ActivationChange, QEvent.Type.ThemeChange,
            ):
                # Apply after Qt has updated activation and native frame styling.
                QTimer.singleShot(0, self._update_title_bar)
            if event.type() == QEvent.Type.Resize:
                self._drop_overlay.setGeometry(self.rect())
            elif event.type() == QEvent.Type.Hide:
                self._drop_overlay.hide()

        if (
            event.type() in (
                QEvent.Type.DragEnter,
                QEvent.Type.DragMove,
                QEvent.Type.Drop,
                QEvent.Type.DragLeave,
            )
            and isinstance(watched, QWidget)
            and watched.window() is self
        ):
            if event.type() == QEvent.Type.DragLeave:
                # A new child target can receive DragEnter in the same event loop.
                self._drop_leave_timer.start(0)
                return True
            self._drop_leave_timer.stop()
            if event.type() == QEvent.Type.Drop:
                self._drop_overlay.hide()
            urls = event.mimeData().urls()
            paths = [
                Path(url.toLocalFile()) for url in urls
                if url.isLocalFile() and Path(url.toLocalFile()).is_file()
            ]
            if (
                not paths
                or not event.possibleActions() & Qt.DropAction.CopyAction
            ):
                self._drop_overlay.hide()
                event.ignore()
            elif event.type() != QEvent.Type.Drop or self.load_files(paths):
                if event.type() != QEvent.Type.Drop:
                    self._drop_overlay.setText("Drop file" if len(paths) == 1 else f"Drop {len(paths)} files")
                    self._drop_overlay.setGeometry(self.rect())
                    self._drop_overlay.show()
                    self._drop_overlay.raise_()
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            else:
                event.ignore()
            return True
        return super().eventFilter(watched, event)

    def _build_interface(self) -> None:
        self._documents_by_path: dict[str, DocumentPage] = {}
        central = QWidget(self)
        central.setObjectName("centralWidget")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._tabs = DocumentTabBar(central)
        self._tabs.setObjectName("documentTabs")
        self._tabs.setDrawBase(False)
        self._tabs.setExpanding(False)
        self._tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self._tabs.setUsesScrollButtons(True)
        self._tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tabs.customContextMenuRequested.connect(self._show_tab_menu)
        self._tabs.hide()
        self._tab_controls = QWidget(central)
        tab_row = QHBoxLayout(self._tab_controls)
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(8)
        self._empty_tab_label = QLabel("No file selected")
        self._empty_tab_label.setObjectName("emptyTabLabel")
        self._empty_tab_label.setContentsMargins(12, 0, 0, 0)
        self._empty_tab_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        tab_row.addWidget(self._empty_tab_label, 1)
        tab_row.addWidget(self._tabs, 1)
        self._open_button = QPushButton("&Open file")
        configure_action_button(self._open_button)
        self._open_button.setObjectName("openButton")
        self._open_button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._open_button.clicked.connect(self.open_file)
        tab_row.addWidget(self._open_button, 0, Qt.AlignmentFlag.AlignRight)
        root.addWidget(self._tab_controls)
        self._analyze_button = QPushButton("&Analyze", central)
        self._analyze_button.setObjectName("analyzeButton")
        configure_action_button(self._analyze_button)
        self._analyze_button.setIcon(analyze_icon())
        self._analyze_button.setIconSize(QSize(16, 16))
        self._analyze_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self._analyze_button.setEnabled(False)
        self._analyze_button.clicked.connect(self.analyze_current)
        self._analyze_button.hide()
        self._workspace = QStackedWidget(central)
        self._workspace.setObjectName("documentWorkspace")
        self._empty_page = QWidget(self._workspace)
        self._empty_page.setObjectName("emptyDocumentPage")
        self._empty_page.setContentsMargins(12, 12, 12, 12)
        empty_layout = QGridLayout(self._empty_page)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(8)
        empty_layout.setRowStretch(0, 1)
        empty_layout.setRowStretch(2, 1)
        branding_layout = QVBoxLayout()
        branding_layout.setSpacing(8)
        branding_layout.addStretch(1)
        empty_layout.addLayout(branding_layout, 0, 0)
        self._empty_logo = QLabel()
        self._empty_logo.setObjectName("emptyLogo")
        self._empty_logo.setAccessibleName("Logreader turtle")
        logo = application_logo()
        self._empty_logo.setPixmap(logo)
        self._empty_logo.setScaledContents(True)
        if not logo.isNull():
            self._empty_logo.setFixedSize(150, round(150 * logo.height() / logo.width()))
        branding_layout.addWidget(self._empty_logo, 0, Qt.AlignmentFlag.AlignHCenter)
        branding_layout.addSpacing(8)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand_row.addStretch(1)
        self._empty_name_label = QLabel("Logreader")
        name_font = self._empty_name_label.font()
        name_font.setPointSizeF(name_font.pointSizeF() + 8)
        name_font.setBold(True)
        self._empty_name_label.setFont(name_font)
        brand_row.addWidget(self._empty_name_label, 0, Qt.AlignmentFlag.AlignBaseline)
        self._empty_version_label = QLabel(APP_VERSION.removeprefix("Logreader "))
        self._empty_version_label.setObjectName("emptyVersionLabel")
        version_font = self._empty_version_label.font()
        version_font.setPointSizeF(version_font.pointSizeF() + 1)
        self._empty_version_label.setFont(version_font)
        brand_row.addWidget(self._empty_version_label, 0, Qt.AlignmentFlag.AlignBaseline)
        brand_row.addStretch(1)
        branding_layout.addLayout(brand_row)
        branding_layout.addSpacing(16)
        self._empty_heading = QLabel("Open or drop log-files")
        self._empty_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_font = self._empty_heading.font()
        empty_font.setPointSizeF(empty_font.pointSizeF() + 2)
        empty_font.setBold(True)
        self._empty_heading.setFont(empty_font)
        empty_layout.addWidget(self._empty_heading, 1, 0)
        self._empty_subtitle = QLabel("Each file opens in its own tab.")
        self._empty_subtitle.setObjectName("emptySubtitle")
        self._empty_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_subtitle, 2, 0, Qt.AlignmentFlag.AlignTop)
        self._workspace.addWidget(self._empty_page)
        self._pages = QStackedWidget(self._workspace)
        self._pages.setObjectName("documentPages")
        self._workspace.addWidget(self._pages)
        self._tabs.currentChanged.connect(self._current_document_changed)
        root.addWidget(self._workspace, 1)
        self.setCentralWidget(central)
        self._title_bar_shadow = TitleBarShadow(central)

    @property
    def _document(self) -> DocumentPage | None:
        """The selected page; document callbacks never use this lookup."""
        return self._pages.currentWidget()

    def _select_document(self, page: DocumentPage) -> None:
        self._tabs.setCurrentIndex(self._pages.indexOf(page))

    def _cycle_document(self, step: int) -> None:
        count = self._tabs.count()
        if count > 1:
            self._tabs.setCurrentIndex((self._tabs.currentIndex() + step) % count)

    def _show_tab_menu(self, position) -> None:
        index = self._tabs.tabAt(position)
        if index < 0:
            return
        page = self._pages.widget(index)
        menu = DocumentTabMenu(self.title_menus)
        menu.setStyleSheet(
            "QMenu { min-width: 0; }"
            "QMenu::item { min-width: 160px; }"
        )
        close = menu.addAction("Close tab")
        others = menu.addAction("Close all other tabs")
        right = menu.addAction("Close all tabs to the right")
        others.setEnabled(self._tabs.count() > 1)
        right.setEnabled(index < self._tabs.count() - 1)
        try:
            selected = menu.exec(self._tabs.mapToGlobal(position))
            # Resolve the document again in case tabs changed while the menu was open.
            index = next((i for i in range(self._pages.count())
                          if self._pages.widget(i) is page), -1)
            if index < 0:
                return
            if selected is close:
                self.close_tab(index)
            elif selected is others:
                for other in range(self._tabs.count() - 1, -1, -1):
                    if other != index:
                        self.close_tab(other)
            elif selected is right:
                for other in range(self._tabs.count() - 1, index, -1):
                    self.close_tab(other)
        finally:
            menu.deleteLater()

    def close_tab(self, index: int) -> None:
        """Remove a tab atomically, then dispose its document's pending work."""
        if not 0 <= index < self._tabs.count():
            return
        page = self._pages.widget(index)
        key = os.path.normcase(str(page.session.path))
        self._documents_by_path.pop(key, None)
        self._pending_file_opens.pop(page, None)
        close_button = self._tabs.tabButton(index, QTabBar.ButtonPosition.RightSide)
        self._tabs.setTabButton(index, QTabBar.ButtonPosition.RightSide, None)
        if close_button is not None:
            close_button.deleteLater()
        # Do not present an intermediate state with mismatched tab/page indexes.
        with QSignalBlocker(self._tabs), QSignalBlocker(self._pages):
            self._pages.removeWidget(page)
            self._tabs.removeTab(index)
        self._refresh_tab_labels()
        self._current_document_changed(self._tabs.currentIndex())
        page.dispose()

    @Slot()
    def _shutdown_documents(self) -> None:
        self._scheduler.shutdown()
        while self._tabs.count():
            self.close_tab(self._tabs.count() - 1)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._shortcut_reference is not None:
            self._shortcut_reference.close()
        if self._about_dialog is not None:
            self._about_dialog.close()
        self._shutdown_documents()
        super().closeEvent(event)

    @Slot(int)
    def _current_document_changed(self, index: int) -> None:
        self._pages.setCurrentIndex(index)
        self._tabs.setVisible(self._tabs.count() > 0)
        page = self._document
        for index in range(self._pages.count()):
            other = self._pages.widget(index)
            if other is not page:
                other.set_render_active(False)
        if page is not None:
            page.filter_panel.set_analysis_button(self._analyze_button)
            page.set_render_active(True)
        else:
            self._analyze_button.setParent(self.centralWidget())
            self._analyze_button.hide()
        self._workspace.setCurrentWidget(self._pages if page else self._empty_page)
        self._update_file_controls_visibility()
        self.statusBar().showMessage(
            page.active_status_message if page else "Ready"
        )
        self._refresh_loading_status()
        self._present_analysis_busy()

        self._session_menu.update_state()
        self._update_view_menu()
        self._update_default_actions()

    def _set_window_title(self, title: str) -> None:
        # Qt appends the application display name to native Windows captions
        # unless it is already at the end of the title.
        QApplication.instance().setApplicationDisplayName(title)
        self.setWindowTitle(title)

    @Slot()
    def _update_file_controls_visibility(self) -> None:
        page = self._document
        self._empty_tab_label.setVisible(page is None)
        self._empty_version_label.setVisible(page is None)

    @Slot(str)
    def _present_document_status(self, message: str) -> None:
        self._refresh_tab_labels()
        if self.sender() is self._document:
            self.statusBar().showMessage(message)

    @Slot(str)
    def _present_loading_status(self, message: str) -> None:
        page = self._document
        if page is not None and self.sender() is page.results_view:
            self._refresh_loading_status()

    @Slot()
    def _refresh_loading_status(self) -> None:
        page = self._document
        self._loading_status.setText(page.results_view.loading_status
                                     if page and not page.results_view.source_active else "")

    def _refresh_tab_labels(self) -> None:
        pages = [self._pages.widget(index) for index in range(self._tabs.count())]
        paths = [page.session.path for page in pages]
        for index, page in enumerate(pages):
            path = page.session.path
            label = file_label(path, paths)
            if page.session.load_phase is LoadPhase.LOADING:
                label += " (Queued)" if page.load_queued else " (Loading…)"
            elif page.session.load_phase is LoadPhase.FAILED:
                label += " (Failed)"
            self._tabs.setTabText(index, label.replace("&", "&&"))
            self._tabs.setTabToolTip(index, str(path))
            close = self._tabs.tabButton(index, QTabBar.ButtonPosition.RightSide)
            if close is not None:
                close.setAccessibleName(f"Close {path.name}")

    def _apply_interface_palette(self) -> None:
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, COLORS["ui_canvas"])
        palette.setColor(QPalette.ColorRole.WindowText, COLORS["ui_text"])
        palette.setColor(QPalette.ColorRole.Base, COLORS["ui_field"])
        palette.setColor(QPalette.ColorRole.AlternateBase, COLORS["ui_island"])
        palette.setColor(QPalette.ColorRole.Text, COLORS["ui_text"])
        palette.setColor(QPalette.ColorRole.Button, COLORS["ui_button"])
        palette.setColor(QPalette.ColorRole.ButtonText, COLORS["ui_text"])
        palette.setColor(QPalette.ColorRole.Highlight, COLORS["ui_primary"])
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.PlaceholderText, COLORS["ui_muted"])
        palette.setColor(
            QPalette.ColorGroup.Disabled,
            QPalette.ColorRole.Text,
            COLORS["ui_disabled_text"],
        )
        palette.setColor(
            QPalette.ColorGroup.Disabled,
            QPalette.ColorRole.ButtonText,
            COLORS["ui_disabled_text"],
        )
        self.setPalette(palette)

    def build_config(self) -> LogreaderConfig:
        """Build the shared configuration represented by the controls."""

        return self._document.build_config() if self._document else LogreaderConfig()

    def open_file(self) -> None:
        """Prompt for a local log file and stage it for analysis."""

        initial_directory = (
            self._document.session.path.parent
            if self._document is not None and self._document.session.path is not None
            else Path.home()
        )
        filenames, _ = QFileDialog.getOpenFileNames(
            self,
            "Open log files",
            str(initial_directory),
            "Log and text files (*.log *.txt);;All files (*)",
        )
        if filenames:
            self.load_files(filenames)

    def load_file(self, source_path: str | Path) -> bool:
        """Open one path through the shared multi-file pipeline."""
        return self.load_files([source_path])

    def load_files(self, source_paths: Sequence[str | Path]) -> bool:
        """Append new documents in input order and select the first requested one."""
        first = None
        defaults = None
        appearance = None
        default_error = None
        for source_path in source_paths:
            path = _document_path(source_path)
            page = self._documents_by_path.get(os.path.normcase(str(path)))
            if page is None:
                if defaults is None:
                    try:
                        defaults = load_default_profile()
                    except (ValueError, OSError) as error:
                        default_error = str(error)
                        defaults = FilterSnapshot()
                    appearance = self._read_default_appearance()
                page = self._new_document(appearance)
                page.filter_panel.restore_snapshot(defaults)
                page.load_file(path, max_lines_scanned=defaults.max_lines_scanned)
                self._add_document(page)
            else:
                if page.session.load_phase is LoadPhase.FAILED:
                    page.load_file(path)
                self._note_file_open(page)
            if first is None:
                first = page
        if first is not None:
            self._select_document(first)
        if default_error is not None:
            show_warning(self, "Could not load default profile", f"New files use the factory settings.\n\n{default_error}")
        return first is not None

    def capture_session(self) -> tuple[tuple[SessionTab, ...], int]:
        """Capture the tabs in display order and the selected index for SessionStore.save."""
        if not self._tabs.count():
            raise ValueError("Open a file before saving a session.")
        tabs = tuple(self._pages.widget(i).capture_session_tab() for i in range(self._tabs.count()))
        return tabs, self._tabs.currentIndex()

    @staticmethod
    def validate_session(session: SavedSession | dict) -> SavedSession:
        if not isinstance(session, SavedSession):
            session = SavedSession.from_dict(session)
        # Apply the same path resolution as Open file, then recheck uniqueness.
        return replace(session, tabs=tuple(
            replace(tab, path=_document_path(tab.path)) for tab in session.tabs
        ))

    def restore_session(self, session: SavedSession | dict) -> None:
        """Prepare the saved tabs before disposing the workspace they will replace."""
        session = self.validate_session(session)
        appearance = self._read_default_appearance()
        pages = []
        try:
            for tab in session.tabs:
                page = self._new_document(appearance)
                pages.append(page)
                page.restore_session_tab(tab)
        except Exception:
            for page in pages:
                page.dispose()
            raise

        while self._tabs.count():
            self.close_tab(self._tabs.count() - 1)
        for page in pages:
            self._add_document(page)
        self._tabs.setCurrentIndex(session.selected_tab)

    def _note_file_open(self, page: DocumentPage) -> None:
        # Rank by the open request, even if a later file finishes loading first.
        self._last_open_time = max(time_ns(), self._last_open_time + 1)
        if page.session.has_document:
            record_recent_file(page.session.path, self._last_open_time)
        else:
            self._pending_file_opens[page] = self._last_open_time

    @Slot()
    def _finish_file_open(self) -> None:
        page = self.sender()
        if page not in self._pending_file_opens:
            return
        if page.session.has_document:
            opened = self._pending_file_opens.pop(page)
            record_recent_file(page.session.path, opened if opened is not None else time_ns())
        else:
            # An unavailable file can be retried later from the same tab.
            self._pending_file_opens[page] = None

    def _read_default_appearance(self) -> AppearanceSettings | None:
        try:
            return load_default_appearance()
        except (ValueError, OSError) as error:
            show_warning(self, "Could not load default appearance", f"New files use the factory appearance.\n\n{error}")
            return None

    def _new_document(self, appearance: AppearanceSettings | None) -> DocumentPage:
        page = DocumentPage(
            self._pages, scheduler=self._scheduler,
            show_performance=self._show_performance, claim_replacement=self._claim_replacement,
        )
        page.set_render_active(False)
        if appearance is not None:
            page.results_view.set_default_appearance(appearance)
        # Discard measurements cached before the filters inherited the window style.
        # A slow load can otherwise expose the taller layout on the first paint.
        for layout in reversed(page.filter_panel.findChildren(QLayout)):
            layout.invalidate()
        page.controls_layout.invalidate()
        page.layout().invalidate()
        return page

    def _add_document(self, page: DocumentPage) -> None:
        path = page.session.path
        page.load_finished.connect(self._finish_file_open)
        self._note_file_open(page)
        page.status_changed.connect(self._present_document_status)
        page.results_view.loading_status_changed.connect(self._present_loading_status)
        page.results_view.maximized_changed.connect(self._update_view_menu)
        page.results_view.view_state_changed.connect(self._update_view_menu)
        page.results_view.view_state_changed.connect(self._refresh_loading_status)
        page.busy_changed.connect(self._present_analysis_busy)
        page.profile_state_changed.connect(self._profiles_menu.update_state)
        page.replace_file_requested.connect(self._choose_replacement)
        page.analysis_failed.connect(self._present_analysis_failure)
        page.analysis_finished.connect(self.analysis_finished.emit)
        self._documents_by_path[os.path.normcase(str(path))] = page
        self._pages.addWidget(page)
        # Keep the neutral target eligible when Qt restores focus on tab return.
        page.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        page.setFocus(Qt.FocusReason.OtherFocusReason)
        index = self._tabs.addTab(path.name)
        close_button = TabCloseButton(self._tabs)
        close_button.clicked.connect(
            lambda _checked=False, document=page: self.close_tab(self._pages.indexOf(document))
        )
        self._tabs.setTabButton(index, QTabBar.ButtonPosition.RightSide, close_button)
        self._refresh_tab_labels()

    @Slot()
    def _choose_replacement(self) -> None:
        page = self.sender()
        if not page.unavailable_session_file:
            return
        expected = page.session.path
        generation = page.session.request_generation
        filename, _ = QFileDialog.getOpenFileName(
            self, "Replace file", str(expected.parent), "Log and text files (*.log *.txt);;All files (*)",
        )
        # The native picker can process a tab close or another restore.
        if not filename or self._documents_by_path.get(os.path.normcase(str(expected))) is not page:
            return
        if not page.unavailable_session_file or page.session.request_generation != generation:
            return
        path = _document_path(filename)
        owner = self._documents_by_path.get(os.path.normcase(str(path)))
        if owner is not None and owner is not page:
            page.file_warning.set_detail(f"{path}\nThis file is already open in another tab.")
            return
        page.try_replacement(path)
        self._note_file_open(page)

    def _claim_replacement(self, page: DocumentPage, path: Path) -> bool:
        """Rekey a successfully read file on the GUI thread, just before its page commits it."""
        old_key = os.path.normcase(str(page.session.path))
        new_key = os.path.normcase(str(path))
        if self._documents_by_path.get(old_key) is not page or new_key in self._documents_by_path:
            return False
        del self._documents_by_path[old_key]
        self._documents_by_path[new_key] = page
        return True

    def analyze_current(self) -> None:
        """Dispatch Analyze to the document owning the controls and results."""
        if self._document is not None:
            self._document.analyze()

    @Slot()
    def _present_analysis_busy(self) -> None:
        page = self._document
        busy = page is not None and page.session.is_busy
        self._analyze_button.setEnabled(
            page is not None and page.session.path is not None and not busy and not page.unavailable_session_file
        )
        if (page is not None and page.busy_visible and not page.analysis_queued
                and page.session.phase is not AnalysisPhase.RENDERING):
            self.setCursor(Qt.CursorShape.WaitCursor)
        else:
            self.unsetCursor()
        if hasattr(self, "_profiles_menu"):
            self._profiles_menu.update_state()

    @Slot(str)
    def _present_analysis_failure(self, message: str) -> None:
        page = self.sender()
        if page is self._document:
            show_warning(self, "Invalid filters", message)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the PySide6 desktop application."""

    arguments = list(argv) if argv is not None else sys.argv
    parser = argparse.ArgumentParser(description="Inspect log files for errors and context.")
    parser.add_argument(
        "-p", "--performance", action="store_true",
        help="Show analysis and rendering timings in the status bar.",
    )
    # Match our flags exactly: argparse would otherwise interpret Qt's
    # single-dash options such as -platform as a use of the -p short flag.
    app_flags = {"-p", "--performance", "-h", "--help"}
    options = parser.parse_args([arg for arg in arguments[1:] if arg in app_flags])
    qt_arguments = [arg for arg in arguments[1:] if arg not in app_flags]
    set_windows_app_id()
    app = QApplication(arguments[:1] + qt_arguments)
    app.setApplicationName("Logreader")
    app.setApplicationDisplayName("Logreader")
    app.setWindowIcon(application_icon())
    window = LogreaderWindow(show_performance=options.performance)
    window.show()
    try:
        return app.exec()
    finally:
        window._shutdown_documents()
        # Keep Qt alive until cooperative workers return, including on Quit.
        QThreadPool.globalInstance().waitForDone()


if __name__ == "__main__":
    raise SystemExit(main())
