import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qt_helpers import click_summary_count, qt_application, retire_window, wait_source, trigger_pattern_action
    from qt_helpers import wait_for_search, capture_analysis, wait_for_load, wait_until
    from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSize, Qt
    from PySide6.QtGui import QKeySequence, QTextCursor, QWheelEvent
    from PySide6.QtTest import QSignalSpy, QTest
    from PySide6.QtWidgets import (
        QCheckBox, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSpinBox, QTabBar, QTabWidget,
    )

    from logreader.config import APP_VERSION, LogreaderConfig
    from logreader.document_session import AnalysisPhase
    from logreader.file_loader import load_log
    from logreader.ui.about import AboutDialog
    from logreader.ui.qt_app import LogreaderWindow
    from logreader.ui.shortcut_reference import ShortcutReference
    from logreader.ui.theme import THEME_COLORS
except ModuleNotFoundError:
    PYSIDE_AVAILABLE = False
else:
    PYSIDE_AVAILABLE = True


@unittest.skipUnless(PYSIDE_AVAILABLE, "PySide6 is not installed")
class TabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt_application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.window = LogreaderWindow()
        self.addCleanup(retire_window, self.window)

    def tearDown(self):
        for index in range(self.window._tabs.count()):
            page = self.window._pages.widget(index)
            page.session.cancel_request()
            page._finish_analysis_request()

    def make_log(self, name, text="ERROR: example\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def open_log(self, name, text="ERROR: example\n"):
        path = self.make_log(name, text)
        self.assertTrue(self.window.load_file(path))
        wait_for_load(self.window._document)
        return self.window._document

    def wait_for_completion(self, spy):
        for _ in range(500):
            self.app.processEvents()
            if spy.count():
                return
            QTest.qWait(10)
        self.fail("Analysis did not finish")

    def test_first_file_controls_keep_their_geometry_from_the_first_paint(self):
        self.window.show()
        self.app.processEvents()
        path = self.make_log("slow.log")
        release = Event()
        frames = []

        def slow_load(*args, **kwargs):
            if not release.wait(5):
                raise TimeoutError("Test load was not released")
            return load_log(*args, **kwargs)

        class PaintGeometry(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Paint:
                    frames.append([widget.geometry() for widget in widgets])
                return False

        observer = PaintGeometry()
        with patch("logreader.workers.load_worker.load_log", side_effect=slow_load):
            self.assertTrue(self.window.load_file(path))
            page = self.window._document
            widgets = (page.controls_container, page.filter_panel, page.results_view)
            page.filter_panel.installEventFilter(observer)
            try:
                wait_until(lambda: bool(frames))
            finally:
                release.set()
                wait_for_load(page)
                page.filter_panel.removeEventFilter(observer)

        self.assertTrue(frames)
        settled = [widget.geometry() for widget in widgets]
        for frame in frames:
            self.assertEqual(frame, settled)

    def test_http_summary_click_selects_the_status_and_literal_search_finds_both_numbers(self):
        self.window.show()
        line = "HTTP/1.1 503 response_size=503"
        page = self.open_log("http.log", line + "\n")
        panel, view = page.filter_panel, page.results_view
        for key, box in panel._pattern_checkboxes.items():
            box.setChecked(key == "http_5xx")
        panel._tabs.setCurrentIndex(2)
        QTest.keyClicks(panel._custom_pattern, "503")
        QTest.keyClick(panel._custom_pattern, Qt.Key.Key_Return)
        for combined, copies in ((True, 1), (False, 2)):
            with self.subTest(combined=combined):
                panel._combined_view.setChecked(combined)
                done = QSignalSpy(page.analysis_finished)
                QTest.mouseClick(self.window._analyze_button, Qt.MouseButton.LeftButton)
                self.wait_for_completion(done)
                editor = view.editor
                click_summary_count(view, "HTTP 5xx 1")
                wait_for_search(view)
                self.assertEqual(view._search_count_label.text(), f"1 / {copies}")
                self.assertEqual(list(view._search_matches), [(row, 9, 12) for row in range(copies)])
                self.assertEqual(editor.caret.column, 9)
                current = editor.extraSelections()[-1]
                self.assertEqual(current.cursor.selectedText(), "503")

                view._search_input.selectAll()
                QTest.keyClicks(view._search_input, "503")
                QTest.keyClick(view._search_input, Qt.Key.Key_Return)
                wait_for_search(view)
                self.assertEqual(view._search_count_label.text(), f"0 / {copies * 2}")
                self.assertEqual(list(view._search_matches), [
                    (row, start, start + 3) for row in range(copies) for start in (9, line.rindex("503"))
                ])

        QTest.mouseClick(view._source_button, Qt.MouseButton.LeftButton)
        wait_source(view)
        QTest.keyClicks(view._search_input, "503")
        QTest.keyClick(view._search_input, Qt.Key.Key_Return)
        wait_source(view)
        matches = view.source_view.matches
        self.assertEqual(list(zip(matches.lines, matches.starts, matches.ends)),
                         [(0, 9, 12), (0, line.rindex("503"), len(line))])

    def test_line_wrapping_is_shared_between_views_but_independent_between_tabs(self):
        self.window.show()
        first = self.open_log("first.log").results_view
        first.set_line_wrapping(True)
        second = self.open_log("second.log").results_view
        for index, view, enabled in ((0, first, True), (1, second, False), (0, first, True)):
            self.window._tabs.setCurrentIndex(index)
            for source_active in (True, False):
                view.set_source_active(source_active)
                wait_source(view)
                editor = view.source_view.editor if source_active else view.editor
                self.assertEqual(view._line_wrap_check.isChecked(), enabled)
                self.assertEqual(editor.lineWrapMode() != editor.LineWrapMode.NoWrap, enabled)

    def test_view_menu_actions_follow_header_controls_and_empty_state(self):
        self.window.show()
        menu = self.window._view_menu
        navigate, expand, separator, zoom = menu.actions()
        self.assertEqual([item.text() for item in menu.actions()],
                         ["Go to source", "Expand results", "", "Zoom"])
        self.assertTrue(separator.isSeparator())
        self.assertTrue(all(not item.isEnabled() for item in (navigate, expand, zoom)))
        self.assertTrue(all(not item.icon().isNull() for item in (navigate, expand, zoom)))
        source_icon, expand_icon = navigate.icon().cacheKey(), expand.icon().cacheKey()
        page = self.open_log("view.log")
        view = page.results_view
        self.assertTrue(navigate.isEnabled())
        self.assertTrue(zoom.isEnabled())
        navigate.trigger()
        self.assertTrue(view.source_active)
        wait_source(view)
        self.assertIn("ERROR: example", view.source_view.editor.toPlainText())
        self.assertEqual(navigate.text(), "Go to results")
        self.assertNotEqual(navigate.icon().cacheKey(), source_icon)
        navigate.trigger()
        self.assertFalse(view.source_active)
        self.assertEqual(navigate.text(), "Go to source")
        self.assertEqual(navigate.icon().cacheKey(), source_icon)
        view._source_button.click()
        self.assertEqual(navigate.text(), "Go to results")

        expand.trigger()
        self.assertTrue(view.is_maximized)
        self.assertTrue(page.controls_container.isHidden())
        self.assertTrue(self.window.title_menus.isVisible())
        self.assertTrue(view._line_wrap_check.isVisible())
        self.assertEqual(expand.text(), "Restore results")
        self.assertNotEqual(expand.icon().cacheKey(), expand_icon)
        expand.trigger()
        self.assertEqual(expand.icon().cacheKey(), expand_icon)
        self.assertFalse(view.is_maximized)
        self.assertFalse(page.controls_container.isHidden())
        view._maximize_button.click()
        self.assertEqual(expand.text(), "Restore results")

        self.window.close_tab(0)
        self.assertTrue(all(not item.isEnabled() for item in (navigate, expand, zoom)))
        self.assertEqual(navigate.text(), "Go to source")
        self.assertEqual(expand.text(), "Expand results")

    def test_view_menu_follows_active_tab_and_ignores_background_changes(self):
        self.window.show()
        first = self.open_log("first.log")
        view = first.results_view
        navigate, expand = self.window._view_menu.actions()[:2]

        second = self.open_log("second.log")
        self.assertEqual(expand.text(), "Expand results")
        navigate.trigger()
        self.assertTrue(second.results_view.source_active)
        self.assertFalse(view.source_active)
        # A background tab's controls must not replace the active tab's menu state.
        view.set_source_active(True)
        wait_source(self.window._document.results_view)
        self.assertEqual(self.window.statusBar().currentMessage(), "1 line shown - UTF-8")
        view.set_source_active(False)
        wait_source(self.window._document.results_view)
        view.set_maximized(True)
        self.assertEqual(navigate.text(), "Go to results")
        self.assertEqual(expand.text(), "Expand results")
        self.window._select_document(first)
        self.assertEqual(navigate.text(), "Go to source")
        self.assertEqual(expand.text(), "Restore results")
        self.assertEqual(self.window.statusBar().currentMessage(), first.status_message)
        self.window.close_tab(0)
        self.assertIs(self.window._document, second)
        self.assertEqual(navigate.text(), "Go to results")
        self.assertEqual(expand.text(), "Expand results")
        wait_source(second.results_view)
        self.assertEqual(self.window.statusBar().currentMessage(), "1 line shown - UTF-8")
        navigate.trigger()
        self.assertFalse(second.results_view.source_active)
        self.assertEqual(self.window.statusBar().currentMessage(), second.status_message)

    def test_zoom_menu_updates_both_editors_in_only_the_active_tab(self):
        zoom_in, zoom_out, separator, reset = self.window._zoom_menu.actions()
        self.assertEqual([action.text() for action in (zoom_in, zoom_out, reset)],
                         ["Zoom in\tCtrl + Wheel ↑", "Zoom out\tCtrl + Wheel ↓", "Reset zoom"])
        self.assertTrue(separator.isSeparator())
        self.assertTrue(all(action.shortcut().isEmpty() for action in (zoom_in, zoom_out, reset)))
        self.assertTrue(all(not action.icon().isNull() for action in (zoom_in, zoom_out, reset)))
        self.assertTrue(all(not action.isEnabled() for action in (zoom_in, zoom_out, reset)))
        first = self.open_log("first.log")
        results = first.results_view.editor
        source = first.results_view.source_view.editor
        results_size, source_size = results.font().pointSizeF(), source.font().pointSizeF()
        zoom_in.trigger()
        self.assertGreater(results.font().pointSizeF(), results_size)
        self.assertEqual(source.font().pointSizeF(), results.font().pointSizeF())
        zoom_out.trigger()
        self.assertEqual(results.font().pointSizeF(), results_size)
        self.assertEqual(source.font().pointSizeF(), source_size)
        first.results_view.set_source_active(True)
        wait_source(self.window._document.results_view)
        zoom_in.trigger()
        self.assertGreater(source.font().pointSizeF(), source_size)
        self.assertEqual(results.font().pointSizeF(), source.font().pointSizeF())

        second = self.open_log("second.log")
        second_size = second.results_view.editor.font().pointSizeF()
        self.assertEqual(second_size, results_size)
        zoom_out.trigger()
        self.assertLess(second.results_view.editor.font().pointSizeF(), second_size)
        self.assertGreater(source.font().pointSizeF(), source_size)
        self.window._select_document(first)
        reset.trigger()
        self.assertEqual(source.font().pointSizeF(), source_size)
        self.assertEqual(results.font().pointSizeF(), results_size)
        self.assertLess(second.results_view.editor.font().pointSizeF(), second_size)
        self.window.close_tab(0)
        reset.trigger()
        self.assertEqual(second.results_view.editor.font().pointSizeF(), second_size)

    def test_help_menu_reuses_the_reference_while_the_log_stays_usable(self):
        window = self.window
        window.show()
        window.activateWindow()
        menu = window.title_menus.findChild(QMenu, "helpMenu")
        action = menu.actions()[0]
        self.assertEqual(action.text(), "Keyboard and mouse shortcuts")
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_H, Qt.KeyboardModifier.AltModifier)
        self.assertTrue(menu.isVisible())
        QTest.keyClick(menu, Qt.Key.Key_Return)
        dialog = window.findChild(ShortcutReference)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(menu.isVisible())
        self.assertIsNone(self.app.activeModalWidget())

        view = self.open_log("reference.log").results_view
        window.activateWindow()
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(view._search_input, "example")
        self.assertTrue(view._search_input.hasFocus())
        self.assertEqual(view._search_input.text(), "example")
        self.assertTrue(dialog.isVisible())

        dialog.move(60, 80)
        position = dialog.pos()
        QTest.mouseClick(window.title_menus, Qt.MouseButton.LeftButton,
                         pos=window.title_menus.actionGeometry(menu.menuAction()).center())
        point = QPoint(menu.width() - 2, menu.actionGeometry(action).center().y())
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=point)
        wait_until(dialog.isActiveWindow)
        self.assertEqual(window.findChildren(ShortcutReference), [dialog])
        self.assertEqual(dialog.pos(), position)
        QTest.keyClick(dialog.windowHandle(), Qt.Key.Key_Escape)
        self.assertFalse(dialog.isVisible())
        self.assertTrue(window.isVisible())
        action.trigger()
        self.assertTrue(dialog.isVisible())
        window.close()
        self.assertFalse(dialog.isVisible())

    def test_about_menu_opens_release_documents_in_one_nonmodal_window(self):
        window = self.window
        window.show()
        menu = window.title_menus.findChild(QMenu, "helpMenu")
        action = next(action for action in menu.actions() if action.text() == "About Logreader")
        image = action.icon().pixmap(16, 16).toImage()
        colors = (image.pixelColor(x, y) for y in range(image.height()) for x in range(image.width()))
        self.assertEqual({color.name() for color in colors if color.alpha() == 255},
                         {THEME_COLORS["ui_muted"]})
        action.trigger()
        dialog = window.findChild(AboutDialog)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.isModal())
        tabs = dialog.findChild(QTabWidget)
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ["About", "License", "Third-party notices"])
        root = Path(__file__).resolve().parents[1]
        documents = (root / "LICENSE", root / "packaging/windows-x64/THIRD-PARTY-NOTICES.txt")
        for index, path in enumerate(documents, 1):
            tabs.setCurrentIndex(index)
            reader = tabs.currentWidget().findChild(QPlainTextEdit)
            self.assertEqual(reader.toPlainText(), path.read_text(encoding="utf-8"))
        self.open_log("about.log")
        window.activateWindow()
        action.trigger()
        wait_until(dialog.isActiveWindow)
        self.assertEqual(window.findChildren(AboutDialog), [dialog])
        self.assertEqual(tabs.currentIndex(), 2)
        dialog.close()
        action.trigger()
        self.assertEqual(tabs.currentIndex(), 0)
        window.close()
        self.assertFalse(dialog.isVisible())

    def test_about_tabs_restore_default_size_on_selection_and_reopening(self):
        self.window.show()
        menu = self.window.title_menus.findChild(QMenu, "helpMenu")
        action = next(action for action in menu.actions() if action.text() == "About Logreader")
        action.trigger()
        dialog = self.window.findChild(AboutDialog)
        tabs = dialog.findChild(QTabWidget)
        bar = tabs.tabBar()
        about_size = dialog.size()
        manual_size = about_size + QSize(100, 40)
        for index in range(tabs.count()):
            with self.subTest(tab=tabs.tabText(index)):
                size = QSize(about_size.width(), about_size.height() * (1 if index == 0 else 3))
                tabs.setCurrentIndex((index + 1) % tabs.count())
                dialog.resize(manual_size)
                tabs.setCurrentIndex(index)
                self.assertEqual(dialog.size(), size)

                dialog.resize(manual_size)
                QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(index).center())
                self.assertEqual(dialog.size(), size)

                dialog.resize(manual_size)
                action.trigger()
                self.assertEqual(tabs.currentIndex(), index)
                self.assertEqual(dialog.size(), size)

                dialog.resize(manual_size)
                QTest.mouseClick(dialog.close_button, Qt.MouseButton.LeftButton)
                self.assertFalse(dialog.isVisible())
                action.trigger()
                self.app.processEvents()
                self.assertTrue(dialog.isVisible())
                self.assertEqual(tabs.currentIndex(), 0)
                self.assertEqual(dialog.size(), about_size)

    def test_view_toggles_keep_menu_open_and_update_labels(self):
        view = self.open_log("view.log").results_view
        self.window.show()
        menu = self.window._view_menu
        self.addCleanup(menu.close)
        menu.popup(QPoint(80, 80))
        self.app.processEvents()
        for key in (None, Qt.Key.Key_Return):
            for source_active in (True, False):
                action = self.window._toggle_source_action
                menu.setActiveAction(action)
                if key is None:
                    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
                else:
                    QTest.keyClick(menu, key)
                wait_source(view)
                self.assertEqual(view.source_active, source_active)
                self.assertEqual(action.text(), "Go to results" if source_active else "Go to source")
                self.assertTrue(menu.isVisible())
                for expanded in (True, False):
                    action = self.window._expand_results_action
                    menu.setActiveAction(action)
                    if key is None:
                        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
                    else:
                        QTest.keyClick(menu, key)
                    self.assertEqual(view.is_maximized, expanded)
                    self.assertEqual(action.text(), "Restore results" if expanded else "Expand results")
                    self.assertTrue(menu.isVisible())
        QTest.keyClick(menu, Qt.Key.Key_Escape)
        self.assertFalse(menu.isVisible())

    def test_zoom_clicks_keep_menus_open_for_repeated_adjustments(self):
        editor = self.open_log("zoom.log").results_view.editor
        initial_size = editor.font().pointSizeF()
        self.window.show()
        self.app.processEvents()
        view, zoom = self.window._view_menu, self.window._zoom_menu
        self.addCleanup(view.close)
        self.addCleanup(zoom.close)
        QTest.mouseClick(self.window.title_menus, Qt.MouseButton.LeftButton,
                         pos=self.window.title_menus.actionGeometry(view.menuAction()).center())
        view.setActiveAction(zoom.menuAction())
        QTest.keyClick(view, Qt.Key.Key_Right)
        self.assertTrue(zoom.isVisible())
        for action, direction in ((self.window._zoom_in_action, 1),
                                  (self.window._zoom_out_action, -1)):
            for _ in range(2):
                before = editor.font().pointSizeF()
                QTest.mouseClick(zoom, Qt.MouseButton.LeftButton,
                                 pos=zoom.actionGeometry(action).center())
                self.assertGreater((editor.font().pointSizeF() - before) * direction, 0)
                self.assertTrue(view.isVisible())
                self.assertTrue(zoom.isVisible())
        for key in (None, Qt.Key.Key_Return):
            self.window._zoom_in_action.trigger()
            action = self.window._reset_zoom_action
            zoom.setActiveAction(action)
            if key is None:
                QTest.mouseClick(zoom, Qt.MouseButton.LeftButton, pos=zoom.actionGeometry(action).center())
            else:
                QTest.keyClick(zoom, key)
            self.assertEqual(editor.font().pointSizeF(), initial_size)
            self.assertTrue(zoom.isVisible())
            self.assertTrue(view.isVisible())
        QTest.keyClick(zoom, Qt.Key.Key_Escape)
        self.assertFalse(zoom.isVisible())
        self.assertTrue(view.isVisible())
        QTest.keyClick(view, Qt.Key.Key_Escape)
        self.assertFalse(view.isVisible())

    def test_reset_zoom_restores_initial_size_after_wheel_zoom_and_reanalysis(self):
        self.window.show()
        page = self.open_log("zoom.log")
        view = page.results_view
        results_font, source_font = view.editor.font(), view.source_view.editor.font()
        for active in (False, True):
            view.set_source_active(active)
            wait_source(self.window._document.results_view)
            editor = view.source_view.editor if active else view.editor
            initial = editor.font().pointSizeF()
            point = QPointF(editor.viewport().rect().center())
            wheel = QWheelEvent(point, point, QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
            self.app.sendEvent(editor.viewport(), wheel)
            self.assertGreater(editor.font().pointSizeF(), initial)
            self.assertEqual(view.editor.font().pointSizeF(), view.source_view.editor.font().pointSizeF())

        results_zoom = view.editor.font().pointSizeF()
        finished = QSignalSpy(page.analysis_finished)
        page.analyze()
        self.wait_for_completion(finished)
        self.assertEqual(view.editor.font().pointSizeF(), results_zoom)
        self.window._reset_zoom_action.trigger()
        self.assertEqual(view.source_view.editor.font(), source_font)
        self.assertEqual(view.editor.font(), results_font)
        view.set_source_active(False)
        wait_source(self.window._document.results_view)
        self.assertEqual(view.editor.font(), results_font)

    def test_empty_state_and_file_picker_open_without_analysis(self):
        self.assertEqual(self.window.size().width(), 975)
        self.assertEqual(self.window.size().height(), 1097)
        self.window.show()
        self.app.processEvents()
        self.assertIsNone(self.window._document)
        self.assertEqual(self.window._tabs.count(), 0)
        self.assertTrue(self.window._empty_page.isVisible())
        self.assertEqual(self.window._open_button.text(), "&Open file")
        self.assertIs(self.window._open_button.parentWidget(), self.window._tab_controls)
        self.assertEqual(self.window._empty_heading.text(), "Open or drop log-files")
        self.assertEqual(self.window._empty_subtitle.text(), "Each file opens in its own tab.")
        self.assertFalse(self.window._analyze_button.isVisible())
        self.assertTrue(self.window._empty_tab_label.isVisible())
        self.assertTrue(self.window._empty_version_label.isVisible())
        self.assertEqual(
            f"{self.window._empty_name_label.text()} {self.window._empty_version_label.text()}",
            APP_VERSION,
        )
        self.assertIs(self.window._empty_version_label.parentWidget(), self.window._empty_page)
        self.assertTrue(self.window._empty_logo.isVisible())
        self.assertFalse(self.window._empty_logo.pixmap().isNull())
        self.assertEqual(self.window._empty_logo.width(), 150)
        self.assertEqual(self.window.statusBar().currentMessage(), "Ready")
        self.assertEqual(
            self.window._empty_heading.alignment(),
            Qt.AlignmentFlag.AlignCenter,
        )
        self.assertTrue(self.window._empty_heading.font().bold())
        for width, height in ((1080, 760), (900, 640)):
            self.window.resize(width, height)
            self.app.processEvents()
            center = self.window._empty_heading.mapTo(
                self.window.centralWidget(), self.window._empty_heading.rect().center(),
            )
            expected = self.window.centralWidget().rect().center()
            self.assertLessEqual(abs(center.x() - expected.x()), 1)
            self.assertLessEqual(abs(center.y() - expected.y()), 1)
        self.assertEqual(
            self.window._empty_heading.font().pointSizeF(),
            self.window.font().pointSizeF() + 2,
        )
        self.assertFalse(self.window._analyze_button.isEnabled())
        self.assertEqual(self.window.windowTitle(), "Logreader")
        self.window.analyze_current()  # Safe in the empty state.
        path = self.make_log("empty.log", "")
        with patch("logreader.ui.qt_app.QFileDialog.getOpenFileNames", return_value=([str(path)], "")):
            self.window._open_button.click()
        page = self.window._document
        wait_for_load(page)
        self.assertEqual(self.window._tabs.count(), 1)
        self.assertFalse(self.window._empty_page.isVisible())
        self.assertFalse(self.window._empty_tab_label.isVisible())
        self.assertFalse(self.window._empty_version_label.isVisible())
        self.assertFalse(self.window._empty_logo.isVisible())
        self.assertTrue(self.window._analyze_button.isVisible())
        self.assertIs(self.window._analyze_button.parentWidget(), page.filter_panel._analyze_cell)
        self.assertTrue(self.window._tabs.isVisible())
        self.assertTrue(self.window._analyze_button.isEnabled())
        self.assertEqual(page.session.path, path)
        self.assertEqual(page.session.lines, ())
        self.assertEqual(page.results_view.editor.toPlainText(), "")
        self.assertEqual(page.results_view.editor.placeholderText(), "")
        self.assertIsNone(page.session.analysis)
        self.assertEqual(page.session.phase, AnalysisPhase.IDLE)
        self.assertEqual(page.results_view.editor.toPlainText(), "")

    def test_title_shadow_tracks_resize_and_blends_with_tab_states(self):
        self.open_log("first.log")
        self.open_log("second.log")
        self.window.show()
        self.app.processEvents()
        central = self.window.centralWidget()
        shadow = self.window._title_bar_shadow
        tabs = self.window._tabs

        for width in (975, 1100):
            self.window.resize(width, 720)
            self.app.processEvents()
            self.assertEqual(shadow.width(), central.width())
            self.assertEqual(shadow.pos(), QPoint(0, 0))

        sample = QPoint(tabs.tabRect(0).center().x(), 2)
        central_sample = tabs.mapTo(central, sample)
        self.assertIs(central.childAt(central_sample), tabs)

        colors = []
        for hovered in (False, True):
            if hovered:
                QTest.mouseMove(tabs, sample)
            else:
                QTest.mouseMove(tabs, tabs.tabRect(1).center())
            self.app.processEvents()
            shaded = central.grab().toImage()
            shadow.hide()
            plain = central.grab().toImage()
            shadow.show()
            actual = shaded.pixelColor(central_sample)
            original = plain.pixelColor(central_sample)
            colors.append(actual)
            for channel in ("red", "green", "blue"):
                self.assertLess(getattr(actual, channel)(), getattr(original, channel)())
            below = QPoint(central_sample.x(), shadow.height() + 2)
            self.assertEqual(shaded.pixelColor(below), plain.pixelColor(below))
        self.assertNotEqual(colors[0], colors[1])
        QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=sample)
        self.assertEqual(tabs.currentIndex(), 0)

    def test_performance_option_applies_to_each_document(self):
        self.window.close()
        self.window = LogreaderWindow(show_performance=True)
        self.addCleanup(retire_window, self.window)
        self.window.show()
        for name in ("first.log", "second.log"):
            page = self.open_log(name)
            done = QSignalSpy(page.analysis_finished)
            page.analyze()
            self.wait_for_completion(done)
            output = page.results_view.editor.toPlainText()
            self.assertIn("Analysis:", page.results_view.loading_status)
            self.assertIn("Rendering:", page.results_view.loading_status)
            self.assertIn("ERROR: example", output)

    def test_performance_cli_flag_preserves_qt_options(self):
        from logreader.ui.qt_app import main

        for flags, enabled in (([], False), (["-p"], True), (["--performance"], True)):
            with (
                self.subTest(flags=flags),
                patch("logreader.ui.qt_app.QApplication") as app,
                patch("logreader.ui.qt_app.LogreaderWindow") as window,
                patch("logreader.ui.qt_app.QThreadPool"),
                patch("logreader.ui.qt_app.set_windows_app_id") as set_app_id,
            ):
                app.return_value.exec.return_value = 0
                self.assertEqual(main(["logreader", *flags, "-platform", "offscreen"]), 0)
                window.assert_called_once_with(show_performance=enabled)
                app.assert_called_once_with(["logreader", "-platform", "offscreen"])
                set_app_id.assert_called_once_with()
                self.assertFalse(app.return_value.setWindowIcon.call_args.args[0].isNull())

    def test_normalized_duplicate_selects_existing_page_without_reloading(self):
        first = self.open_log("first.log")
        self.open_log("second.log")
        variants = [
            first.session.path,
            self.root / "subdir" / ".." / "first.log",
            Path(os.path.relpath(first.session.path)),
        ]
        if os.name == "nt":
            variants.append(Path(str(first.session.path).upper()))
        with patch("logreader.workers.load_worker.load_log", side_effect=AssertionError("Duplicate reread")):
            for path in variants:
                self.assertTrue(self.window.load_file(path))
                self.assertIs(self.window._document, first)
                self.assertEqual(self.window._tabs.count(), 2)

    def test_identical_filenames_have_distinct_labels_and_full_path_tooltips(self):
        first = self.open_log("one/shared/server.log")
        self.assertEqual(self.window._tabs.tabText(0), "server.log")
        second = self.open_log("two/shared/server.log")
        self.assertIs(self.window._document, second)
        self.assertNotEqual(self.window._tabs.tabText(0), self.window._tabs.tabText(1))
        for index, page in enumerate((first, second)):
            self.assertIn("server.log", self.window._tabs.tabText(index))
            self.assertEqual(self.window._tabs.tabToolTip(index), str(page.session.path))

    def test_long_selected_tab_keeps_close_control_visible_with_overflow(self):
        self.window.resize(820, 560)
        self.window.show()
        self.open_log("ordinary.log")
        page = self.open_log("long_" + "a" * 180 + ".log")
        path = page.session.path
        self.app.processEvents()
        self.assertLessEqual(self.window._tabs.tabRect(1).width(), 280)
        self.assertGreater(self.window._tabs.tabRect(0).width(),
                           self.window._tabs.fontMetrics().horizontalAdvance("ordinary.log") + 20)
        for index in range(11):
            self.open_log(f"document-{index}.log")
        index = self.window._pages.indexOf(page)
        for selected in (0, index, 5, index):
            self.window._tabs.setCurrentIndex(selected)
            self.app.processEvents()
            button = self.window._tabs.tabButton(selected, QTabBar.ButtonPosition.RightSide)
            self.assertTrue(self.window._tabs.rect().contains(button.geometry()))
            self.assertIs(self.window._tabs.childAt(button.geometry().center()), button)
        self.assertEqual(self.window._tabs.tabToolTip(index), str(path))
        button.click()
        self.assertEqual(self.window._tabs.count(), 12)
        self.assertNotIn(str(path), [self.window._tabs.tabToolTip(i) for i in range(12)])

    def test_ampersands_in_filenames_and_duplicate_parent_labels_are_literal(self):
        pages = [self.open_log(f"{parent}/error&warning.log") for parent in ("one&two", "three&four")]
        for index, page in enumerate(pages):
            label = self.window._tabs.tabText(index)
            self.assertTrue(QKeySequence.mnemonic(label).isEmpty())
            self.assertIn(page.session.path.name, label.replace("&&", "&"))
            self.assertIn(page.session.path.parent.name, label.replace("&&", "&"))
            self.assertEqual(self.window._tabs.tabToolTip(index), str(page.session.path))

    def test_switching_preserves_filters_drafts_and_results_interaction(self):
        first = self.open_log(
            "first.log", "".join(f"ERROR: first {i} {'x' * 200}\n" for i in range(300))
        )
        self.window.show()
        self.app.processEvents()
        first.filter_panel._tabs.setCurrentIndex(2)
        first.findChild(QSpinBox, "contextSpin").setValue(1)
        first.findChild(QCheckBox, "combinedViewCheck").setChecked(False)
        first.findChild(QLineEdit, "customPattern").setText("noise")
        first.findChild(QPushButton, "customPatternAddButton").click()
        # Exercise the per-item match-case and exclusion flags as well.
        trigger_pattern_action(first.filter_panel._custom_pattern_list, 0, "Case sensitive")
        trigger_pattern_action(first.filter_panel._custom_pattern_list, 0, "Exclude")
        first.findChild(QLineEdit, "regexPattern").setText("ignored.*")
        first.findChild(QPushButton, "regexPatternAddButton").click()
        trigger_pattern_action(first.filter_panel._regex_pattern_list, 0, "Exclude")
        first.findChild(QLineEdit, "customPattern").setText("unfinished text")
        first.findChild(QLineEdit, "regexPattern").setText("unfinished [")
        before_config = first.build_config()
        done = QSignalSpy(first.analysis_finished)
        self.window.analyze_current()
        self.wait_for_completion(done)
        view = first.results_view
        view.findChild(QLineEdit, "resultsSearch").setText("first")
        view.search_results()
        wait_for_search(self.window)
        view.find_next()
        wait_source(self.window._document.results_view)
        wait_for_search(self.window)
        editor = view.editor
        cursor = editor.textCursor()
        cursor.setPosition(100)
        cursor.setPosition(125, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.verticalScrollBar().setValue(40)
        before_output = editor.toPlainText()
        before_selection = (cursor.position(), cursor.anchor())
        before_scroll = editor.verticalScrollBar().value()
        editor.horizontalScrollBar().setValue(30)
        before_horizontal = editor.horizontalScrollBar().value()
        before_match = view._current_search_match
        before_matches = view._search_matches
        self.assertGreater(before_scroll, 0)
        self.assertGreater(before_horizontal, 0)
        self.assertGreater(len(before_matches), 100)
        self.assertEqual(before_config.custom_pattern_match_case, (True,))
        self.assertEqual(before_config.custom_pattern_exclude, (True,))
        self.assertEqual(before_config.regex_pattern_exclude, (True,))

        second = self.open_log("second.log")
        self.assertEqual(second.build_config(), LogreaderConfig())
        self.assertEqual(second.filter_panel._tabs.currentIndex(), 0)
        self.assertEqual(second.findChild(QLineEdit, "customPattern").text(), "")
        self.assertEqual(second.findChild(QLineEdit, "regexPattern").text(), "")
        self.assertEqual(second.findChild(QLineEdit, "resultsSearch").text(), "")
        second.findChild(QCheckBox, "lineWrapCheck").setChecked(True)
        second.filter_panel._options_tab.click()
        second.findChild(QSpinBox, "contextSpin").setValue(8)
        self.window._select_document(first)
        self.app.processEvents()
        self.assertEqual(first.build_config(), before_config)
        self.assertEqual(first.filter_panel._tabs.currentIndex(), 2)
        self.assertEqual(first.findChild(QLineEdit, "customPattern").text(), "unfinished text")
        self.assertEqual(first.findChild(QLineEdit, "regexPattern").text(), "unfinished [")
        self.assertEqual(editor.toPlainText(), before_output)
        self.assertEqual((editor.textCursor().position(), editor.textCursor().anchor()), before_selection)
        self.assertEqual(editor.verticalScrollBar().value(), before_scroll)
        self.assertEqual(editor.horizontalScrollBar().value(), before_horizontal)
        self.assertEqual(view._current_search_match, before_match)
        self.assertIs(view._search_matches, before_matches)
        self.assertEqual(view.findChild(QLineEdit, "resultsSearch").text(), "first")
        self.assertFalse(first.findChild(QCheckBox, "lineWrapCheck").isChecked())
        self.window._select_document(second)
        self.assertTrue(second.findChild(QCheckBox, "lineWrapCheck").isChecked())
        self.assertEqual(second.build_config().context, 8)
        self.assertEqual(second.filter_panel._pages.currentIndex(), 3)
        self.assertTrue(second.filter_panel._options_tab.isChecked())
        self.assertIs(self.window._analyze_button.parentWidget(), second.filter_panel._analyze_cell)

    def test_failed_open_keeps_error_in_its_tab_and_preserves_other_documents(self):
        first = self.open_log("first.log")
        with patch("logreader.ui.qt_app.show_warning") as error:
            self.assertTrue(self.window.load_file(self.root / "missing.log"))
            failed = self.window._document
            wait_for_load(failed)
            error.assert_not_called()
        self.assertEqual(self.window._tabs.count(), 2)
        self.assertIs(self.window._document, failed)
        self.assertFalse(failed.session.has_document)
        self.assertIn("Could not load missing.log", failed.status_message)
        self.assertTrue(self.window._analyze_button.isEnabled())
        self.window._select_document(first)
        self.assertTrue(self.window._analyze_button.isEnabled())
        self.assertEqual(self.window.statusBar().currentMessage(), first.status_message)

    def test_background_completion_and_switching_keep_correct_owner_and_status(self):
        first = self.open_log("first.log", "ERROR: first\n")
        workers = []
        with capture_analysis(workers):
            self.window.analyze_current()
            second = self.open_log("second.log", "ERROR: second\n")
            self.window.analyze_current()
        self.assertEqual(workers[0].request_id, workers[1].request_id)
        done = QSignalSpy(second.analysis_finished)
        workers[1].run()
        self.wait_for_completion(done)
        status = self.window.statusBar().currentMessage()
        first_done = QSignalSpy(first.analysis_finished)
        workers[0].run()
        self.assertIsNone(first.results_view._renderer)
        self.assertEqual(first_done.count(), 0)
        self.assertIs(self.window._document, second)
        self.assertEqual(self.window.statusBar().currentMessage(), status)
        self.assertIn("ERROR: second", second.results_view.editor.toPlainText())
        self.window._select_document(first)
        self.wait_for_completion(first_done)
        self.assertIn("ERROR: first", first.results_view.editor.toPlainText())
        self.assertEqual(self.window.statusBar().currentMessage(), first.status_message)
        self.assertEqual(self.window.windowTitle(), "Logreader")
        self.assertEqual(self.app.applicationDisplayName(), self.window.windowTitle())
        first.results_view.set_maximized(True)
        self.window._select_document(second)
        self.assertFalse(second.results_view.is_maximized)
        self.assertFalse(second.controls_container.isHidden())
        self.window._select_document(first)
        self.assertTrue(first.results_view.is_maximized)
        self.assertTrue(first.controls_container.isHidden())
        self.assertFalse(self.window._tabs.isHidden())

    def test_ctrl_f_selects_the_active_views_search_text_without_submitting(self):
        self.window.show()
        self.window.activateWindow()
        self.open_log("first.log")
        page = self.open_log("second.log")
        view = page.results_view
        page.filter_panel._tabs.setCurrentIndex(2)
        for source_active, query in ((False, "ERROR"), (True, "example")):
            with self.subTest(source=source_active):
                view.set_source_active(source_active)
                view._search_input.setText(query)
                page.filter_panel._custom_pattern.setFocus()
                QTest.keyClick(self.window.windowHandle(), Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                self.assertTrue(view._search_input.hasFocus())
                self.assertEqual(view._search_input.selectedText(), query)
                self.assertIsNone(view.source_view.searched_query if source_active else view._searched_query)

    def test_keyboard_navigation_wraps_from_controls_and_maximized_results(self):
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()
        QTest.keyClick(self.window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        self.assertIsNone(self.window._document)
        first = self.open_log("first.log")
        QTest.keyClick(self.window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        self.assertIs(self.window._document, first)
        second = self.open_log("second.log")
        third = self.open_log("third.log")
        for target in (
            third.findChild(QLineEdit, "customPattern"),
            third.findChild(QLineEdit, "resultsSearch"),
            third.findChild(QSpinBox, "contextSpin"),
            third.results_view.editor,
            self.window._open_button,
            self.window._tabs,
        ):
            with self.subTest(target=target.objectName()):
                self.window._select_document(third)
                if target is third.filter_panel._custom_pattern:
                    third.filter_panel._tabs.setCurrentIndex(2)
                target.setFocus()
                self.app.processEvents()
                QTest.keyClick(target, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
                self.assertIs(self.window._document, first)
                QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab,
                               Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
                self.assertIs(self.window._document, third)
        third.results_view.set_maximized(True)
        third.results_view.editor.setFocus()
        QTest.keyClick(third.results_view.editor, Qt.Key.Key_Backtab,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(self.window._document, second)
        self.window._select_document(third)
        self.assertTrue(third.results_view.is_maximized)
        self.assertTrue(self.window._tabs.isVisible())
        self.assertTrue(self.window._open_button.isVisible())

    def test_completion_preserves_focus_after_user_moves_to_filter_input(self):
        page = self.open_log("first.log")
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()
        workers = []
        with capture_analysis(workers):
            self.window.analyze_current()
        draft = page.findChild(QLineEdit, "customPattern")
        draft.setText("continue editing")
        draft.selectAll()
        draft.setFocus()
        done = QSignalSpy(page.analysis_finished)
        workers[0].run()
        self.wait_for_completion(done)
        self.assertIs(self.app.focusWidget(), draft)
        self.assertEqual(draft.selectedText(), "continue editing")

    def test_switching_during_analysis_and_rendering_restores_busy_state(self):
        first = self.open_log("first.log", "ERROR: first\n" * 100)
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()
        workers = []
        with capture_analysis(workers):
            self.window.analyze_current()
            first._show_analysis_busy()
            second = self.open_log("second.log")
        self.assertTrue(self.window._analyze_button.isEnabled())
        self.assertNotEqual(self.window.cursor().shape(), Qt.CursorShape.WaitCursor)
        self.window._select_document(first)
        self.assertFalse(self.window._analyze_button.isEnabled())
        self.assertEqual(self.window.cursor().shape(), Qt.CursorShape.WaitCursor)
        self.assertIn("Analyzing: first.log", self.window.statusBar().currentMessage())
        self.window._select_document(second)
        draft = second.findChild(QLineEdit, "customPattern")
        draft.setText("second draft")
        draft.selectAll()
        draft.setFocus()
        status = self.window.statusBar().currentMessage()
        done = QSignalSpy(first.analysis_finished)
        with patch.object(first.results_view, "focus_editor", wraps=first.results_view.focus_editor) as focus:
            workers[0].run()
            self.assertEqual(first.session.phase, AnalysisPhase.RENDERING)
            self.assertIsNone(first.results_view._renderer)
            self.assertIs(self.app.focusWidget(), draft)
            self.assertEqual(draft.selectedText(), "second draft")
            self.assertEqual(self.window.statusBar().currentMessage(), status)
            self.window._select_document(first)
            renderer = first.results_view._renderer
            self.assertIsNotNone(renderer)
            first._show_analysis_busy()
            self.assertIn("Displaying results: first.log", self.window.statusBar().currentMessage())
            self.assertFalse(self.window._analyze_button.isEnabled())
            self.assertEqual(self.window.cursor().shape(), Qt.CursorShape.ArrowCursor)
            self.assertEqual(first.results_view.editor.viewport().cursor().shape(), Qt.CursorShape.IBeamCursor)
            self.window._select_document(second)
            draft.setFocus()
            partial = first.results_view.editor.toPlainText()
            QTest.qWait(20)
            self.assertFalse(first.results_view.loader.timer.isActive())
            self.assertEqual(first.results_view.editor.toPlainText(), partial)
            self.assertEqual(done.count(), 0)
            self.assertIs(self.app.focusWidget(), draft)
            self.assertEqual(self.window.statusBar().currentMessage(), status)
            self.assertTrue(self.window._analyze_button.isEnabled())
            self.assertNotEqual(self.window.cursor().shape(), Qt.CursorShape.WaitCursor)
            self.window._select_document(first)
            self.wait_for_completion(done)
            focus.assert_not_called()
        self.assertTrue(self.window._analyze_button.isEnabled())
        self.assertEqual(self.window._analyze_button.text(), "&Analyze")
        self.assertFalse(first.busy_visible)

    def test_background_worker_and_renderer_failures_retain_details_in_owner(self):
        for phase in ("analysis", "rendering"):
            with self.subTest(phase=phase):
                first = self.open_log(f"{phase}-first.log")
                workers = []
                with capture_analysis(workers):
                    self.window.analyze_current()
                    second = self.open_log(f"{phase}-second.log")
                    self.window.analyze_current()
                self.assertEqual(workers[0].request_id, workers[1].request_id)
                status = self.window.statusBar().currentMessage()
                message = f"{phase} failed for first"
                with patch("logreader.ui.qt_app.show_warning") as warning:
                    if phase == "analysis":
                        with patch("logreader.workers.analysis_worker.analyze_lines", side_effect=RuntimeError(message)):
                            workers[0].run()
                    else:
                        workers[0].run()
                        self.window._select_document(first)
                        renderer = first.results_view._renderer
                        self.window._select_document(second)
                        # A failure already dispatched before a switch still
                        # belongs to this renderer, even after it is paused.
                        renderer.signals.failed.emit(renderer.request_id, message)
                    warning.assert_not_called()
                    self.assertEqual(self.window.statusBar().currentMessage(), status)
                    self.assertEqual(second.session.phase, AnalysisPhase.ANALYZING)
                    self.assertFalse(self.window._analyze_button.isEnabled())
                    self.window._select_document(first)
                    self.assertIn(message, self.window.statusBar().currentMessage())
                    self.assertEqual(first.session.phase, AnalysisPhase.IDLE)
                    self.assertTrue(self.window._analyze_button.isEnabled())
                    warning.assert_not_called()
                    # An active-tab failure still displays its own dialog.
                    self.window._select_document(second)
                    workers[1].signals.failed.emit(workers[1].request_id, "second failure")
                    warning.assert_called_once_with(self.window, "Invalid filters", "second failure")
                    self.assertIn("second failure", second.status_message)

    def test_open_dialog_uses_active_directory_even_with_maximized_results(self):
        first = self.open_log("first/server.log")
        self.open_log("second/server.log")
        self.window._select_document(first)
        first.results_view.set_maximized(True)
        with patch("logreader.ui.qt_app.QFileDialog.getOpenFileNames", return_value=([], "")) as dialog:
            self.window._open_button.click()
        self.assertEqual(dialog.call_args.args[2], str(first.session.path.parent))
        self.assertIs(self.window._document, first)
        self.assertTrue(first.results_view.is_maximized)
