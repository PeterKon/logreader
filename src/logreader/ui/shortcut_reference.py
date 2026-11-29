from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QScrollArea, QWidget

from .dialogs import CompactDialog
from .theme import THEME_COLORS


SHORTCUTS_TITLE = "Keyboard and mouse shortcuts"

SHORTCUT_GROUPS = (
    ("Files and tabs", (
        ("Open a file", "Alt+O"),
        ("Analyze the current file", "Alt+A"),
        ("Next / previous file tab", "Ctrl+Tab / Ctrl+Shift+Tab"),
        ("Close the current tab", "Ctrl+W"),
    ), ""),
    ("Search and matches", (
        ("Focus the search field and select its text", "Ctrl+F"),
        ("Run a search or find the next match", "Enter in the search field"),
        ("Next / previous match in the search field", "↓ / ↑"),
        ("Next / previous match in results", "Shift+wheel down / up"),
    ), "Use Shift+wheel over the results or search bar after choosing a summary pattern "
       "or submitting a results search."),
    ("Reading and copying", (
        ("Show source / return to results", "Mouse Forward / Mouse Back"),
        ("Zoom in / out", "Ctrl+wheel up / down"),
        ("Scroll a page down / up without moving the caret", "Space / Shift+Space"),
        ("Scroll to the beginning / end", "Home / End"),
        ("Move the caret to the beginning / end", "Ctrl+Home / Ctrl+End"),
        ("Select to the beginning / end", "Ctrl+Shift+Home / Ctrl+Shift+End"),
        ("Copy all result lines", "Ctrl+A, then Ctrl+C"),
    ), "Copying all lines from the results viewer omits the summary and scan-limit warning."),
    ("Bookmarks and profiles", (
        ("Choose and open a bookmark in the bookmark strip", "← / →, then Enter"),
        ("Open options for the highlighted profile in Profiles", "→ or Shift+F10"),
    ), ""),
)


class ShortcutReference(CompactDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(SHORTCUTS_TITLE, parent, resizable=True)
        self.setMinimumSize(430, 275)
        self.resize(560, 485)
        self.buttons.hide()
        self.body_layout.setContentsMargins(1, 0, 1, 8)

        scroll = QScrollArea()
        scroll.setAccessibleName(SHORTCUTS_TITLE)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_layout.addWidget(scroll)
        contents = QWidget()
        contents.setObjectName("shortcutList")
        contents.setStyleSheet(f"""
            QWidget#shortcutList {{ background: {THEME_COLORS['ui_canvas']}; }}
            QLabel#shortcutHeading {{ color: {THEME_COLORS['ui_accent']}; font-weight: 600;
                padding: 12px 0 4px; }}
            QLabel#shortcutAction, QLabel#shortcutKeys {{
                border-bottom: 1px solid {THEME_COLORS['ui_border']}; padding: 5px 0; }}
            QLabel#shortcutKeys {{ font-weight: 600; padding-left: 12px; }}
            QLabel[secondary="true"] {{ padding-top: 6px; }}
        """)
        grid = QGridLayout(contents)
        grid.setContentsMargins(16, 0, 16, 10)
        grid.setSpacing(0)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 4)
        row = 0
        for title, shortcuts, note in SHORTCUT_GROUPS:
            heading = QLabel(title)
            heading.setObjectName("shortcutHeading")
            grid.addWidget(heading, row, 0, 1, 2)
            row += 1
            for action, keys in shortcuts:
                label = QLabel(action)
                label.setObjectName("shortcutAction")
                label.setWordWrap(True)
                binding = QLabel(keys)
                binding.setObjectName("shortcutKeys")
                binding.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                binding.setWordWrap(True)
                grid.addWidget(label, row, 0)
                grid.addWidget(binding, row, 1)
                row += 1
            if note:
                detail = QLabel(note)
                detail.setProperty("secondary", True)
                detail.setWordWrap(True)
                grid.addWidget(detail, row, 0, 1, 2)
                row += 1
        grid.setRowStretch(row, 1)
        scroll.setWidget(contents)
        scroll.setFocus()
