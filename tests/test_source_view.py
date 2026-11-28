import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qt_helpers import qt_application, retire_window, wait_source
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPalette, QTextCursor, QTextDocument
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from logreader.config import LogreaderConfig
from logreader.core import analyze_lines
from logreader.file_loader import LoadedLog
from logreader.ui.qt_app import LogreaderWindow
from logreader.ui.source_search import iter_source_matches, utf16_length
from logreader.workers.work_queue import WorkQueue


class SourceSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt_application()

    def test_chunked_search_agrees_with_qt_for_unicode_case_and_overlaps(self):
        lines = (
            "😀 NEEDLE needle Straße STRASSE İ i ı I Σ σ ς",
            "a" * 4095 + "😀needle NEEDLE" + "a" * 4100,
            "a" * 8200,
            "", "é É e\u0301 E\u0301", "a\tb\tc",
        )
        for query in ("needle", "😀n", "aa", "a" * 5000, "straße", "i", "σ", "é", "a\tb"):
            with self.subTest(query=query[:20]):
                expected = []
                document = QTextDocument()
                for row, text in enumerate(lines):
                    document.setPlainText(text)
                    position = 0
                    while True:
                        match = document.find(query, position)
                        if match.isNull():
                            break
                        expected.append((row, match.selectionStart(), match.selectionEnd()))
                        position = match.selectionEnd()
                actual = [match for match in iter_source_matches(lines, query) if match is not None]
                self.assertEqual(actual, expected)

    def test_sparse_long_lines_yield_without_materializing_the_file(self):
        work = iter_source_matches(("x" * 100_000, "target"), "target")
        self.assertIsNone(next(work))
        self.assertIsNone(next(work))
        work.close()


class SourceViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt_application()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "source.log"
        self.path.write_text("ERROR: initial\n", encoding="utf-8")
        self.window = LogreaderWindow()
        self.window.resize(1080, 800)
        self.window.show()
        self.window.load_file(self.path)
        self.page = self.window._document
        self.view = self.page.results_view
        self.source = self.view.source_view
        self.wait(lambda: self.page.session.has_document)

    def tearDown(self):
        retire_window(self.window)
        self.temp.cleanup()

    def wait(self, predicate):
        for _ in range(2000):
            if predicate():
                return
            QTest.qWait(5)
        self.fail("Source operation did not finish")

    def wait_source_search(self):
        self.wait(lambda: not self.source.is_searching
                  and self.source.editor.navigation.pending is None
                  and not self.source._visible_timer.isActive())

    def stage(self, lines, total=None):
        lines = tuple(lines)
        self.page.stage_loaded_log(self.path, LoadedLog(lines, "UTF-8", total))
        return lines

    def render(self, config=None):
        config = config or LogreaderConfig(context=1, enabled_patterns=("error_colon",))
        self.view.start_rendering(1, str(self.path), analyze_lines(
            self.page.session.lines, config.search_patterns(), combined=config.combined_view,
            line_offset=self.page.session.total_line_count - len(self.page.session.lines),
        ), config)
        self.wait(lambda: not self.view.is_rendering)

    def test_toggle_before_analysis_is_adjacent_and_reuses_bounded_source(self):
        lines = self.stage((f"row {i} " + "x" * 300 for i in range(4000)), total=9000)
        self.assertIs(self.source.lines, lines)
        self.assertEqual(self.source.editor.ranges.loaded_count, 0)
        button = self.view._source_button
        self.assertTrue(button.isEnabled())
        self.assertGreater(button.x(), self.view._maximize_button.x())

        def assert_destination(destination):
            self.assertEqual(button.text(), f"Go to {destination}")
            self.assertEqual(button.palette().color(QPalette.ColorRole.Button).name(), "#0d1117")
            menu_symbol = self.window._view_icons[destination].pixmap(16, 16).toImage()
            button_icon = button.icon().pixmap(button.iconSize()).toImage()
            self.assertEqual(button_icon.copy(menu_symbol.rect()), menu_symbol)

        assert_destination("source")
        button.click()
        wait_source(self.view)
        self.assertTrue(self.view.source_active)
        assert_destination("results")
        self.assertLess(self.source.editor.ranges.loaded_count, 256)
        self.assertLess(self.source.editor.ranges.loaded_count, len(lines))
        self.assertEqual(self.source.editor._block(0).text(), lines[0])
        self.assertTrue(self.source.editor.isReadOnly())
        self.assertFalse(self.source.editor.document().isUndoRedoEnabled())
        self.assertEqual(self.window.statusBar().currentMessage(), "4,000 of 9,000 lines shown - UTF-8")
        self.assertIsNone(self.page.session.analysis)
        button.click()
        wait_source(self.view)
        self.assertFalse(self.view.source_active)
        assert_destination("source")
        self.assertEqual(self.view.editor.toPlainText(), "")
        self.assertEqual(self.window.statusBar().currentMessage(), self.page.status_message)

    def test_source_navigation_shares_header_and_only_appears_in_source(self):
        controls = self.source.navigation_controls
        header = self.view._source_button.parentWidget()
        self.assertIs(controls.parentWidget(), header)
        self.assertIsNone(self.source.findChild(QWidget, "sourceNavigationHeader"))
        self.assertFalse(controls.isVisible())
        self.view.toggle_source()
        wait_source(self.view)
        self.assertTrue(controls.isVisible())
        self.assertEqual(header.layout().indexOf(controls), header.layout().indexOf(self.view._source_button) + 1)
        self.assertEqual(controls.findChild(QWidget, "sourceNavigationSeparator").width(), 1)
        self.view.toggle_source()
        self.assertFalse(controls.isVisible())

    def test_viewer_scrollbars_share_corner_and_follow_wrapping_and_resize(self):
        self.stage(("ERROR: " + "long content " * 25 for _ in range(200)))
        self.render()
        for source_active in (False, True):
            self.view.set_source_active(source_active)
            owner = self.source if source_active else self.view
            surface = owner.surface
            horizontal = owner.editor.horizontalScrollBar()
            vertical = owner.global_scroll
            for width, wrapped in ((975, False), (820, False), (820, True), (975, False)):
                with self.subTest(source=source_active, width=width, wrapped=wrapped):
                    self.window.resize(width, 800)
                    self.view.set_line_wrapping(wrapped)
                    wait_source(self.view)
                    self.wait(lambda: vertical.geometry().bottom() ==
                              surface.height() - (0 if wrapped else horizontal.height()) - 1)
                    self.assertTrue(vertical.isVisible())
                    self.assertEqual(horizontal.isVisible(), not wrapped)
                    self.assertEqual(surface.corner.isVisible(), not wrapped)
                    if wrapped:
                        self.assertEqual(vertical.geometry().bottom(), surface.rect().bottom())
                    else:
                        top_left = horizontal.mapTo(surface, QPoint())
                        self.assertEqual(top_left.x(), 0)
                        self.assertEqual(top_left.y() + horizontal.height(), surface.height())
                        self.assertEqual(top_left.x() + horizontal.width(), surface.corner.x())
                        self.assertEqual(vertical.geometry().bottom() + 1, top_left.y())
                        self.assertEqual(surface.corner.size().width(), vertical.width())
                        self.assertEqual(surface.corner.height(), horizontal.height())
        self.stage(("short",))
        wait_source(self.view)
        self.app.processEvents()
        self.assertFalse(self.source.global_scroll.isVisible())
        self.assertFalse(self.source.surface.corner.isVisible())
        self.assertEqual(self.source.editor.width(), self.source.surface.width())

    def test_analyze_completes_without_leaving_source_view(self):
        self.stage((f"ERROR: row {i}" for i in range(200)))
        self.view.set_source_active(True)
        wait_source(self.view)
        self.source.go_to_line(100)
        wait_source(self.view)
        self.wait_source_search()
        position = self.source.editor.textCursor().position()
        scroll = self.source.editor.verticalScrollBar().value()
        finished = QSignalSpy(self.page.analysis_finished)

        for run in range(2):
            self.assertTrue(self.window._analyze_button.isEnabled())
            self.window._analyze_button.click()
            self.wait(lambda: finished.count() == run + 1)
            self.assertFalse(self.page.session.is_busy)
            self.assertFalse(self.page.busy_visible)
            self.assertFalse(self.view.is_rendering)
            self.assertTrue(self.view.source_active)
            self.assertEqual(self.source.editor.textCursor().position(), position)
            self.assertEqual(self.source.editor.verticalScrollBar().value(), scroll)
            self.assertIn("ERROR: row 199", self.view.editor.toPlainText())
            self.assertEqual(self.page.status_message, "All 200 lines scanned - UTF-8")
            self.assertEqual(self.window.statusBar().currentMessage(), "200 lines shown - UTF-8")

        self.view.set_source_active(False)
        wait_source(self.view)
        self.assertIn("ERROR: row 199", self.view.editor.toPlainText())
        self.assertEqual(self.window.statusBar().currentMessage(), "All 200 lines scanned - UTF-8")

    def test_source_status_keeps_count_during_navigation_and_reports_errors(self):
        self.stage((f"row {i}" for i in range(4000)), total=9000)
        self.view.toggle_source()
        wait_source(self.view)
        status_changes = QSignalSpy(self.source.status_changed)
        self.source.loader.set_paused(True)
        self.source.go_to_line(8000)
        self.assertIsNotNone(self.source.editor.navigation.pending)
        self.assertEqual(self.window.statusBar().currentMessage(), "4,000 of 9,000 lines shown - UTF-8")
        self.source.loader.set_paused(False)
        wait_source(self.view)
        self.assertEqual(self.window.statusBar().currentMessage(), "4,000 of 9,000 lines shown - UTF-8")
        self.assertEqual(status_changes.count(), 0)
        self.source.loader.error = "Could not prepare source"
        self.source.loader.failed.emit(self.source.loader.error)
        self.assertEqual(self.window.statusBar().currentMessage(), "Could not prepare source - UTF-8")
        self.stage(("replacement",))
        wait_source(self.view)
        self.assertEqual(self.window.statusBar().currentMessage(), "1 line shown - UTF-8")

    def test_switching_to_source_during_rendering_still_completes(self):
        finished = QSignalSpy(self.page.analysis_finished)
        workers = []
        with patch.object(WorkQueue, "submit", side_effect=workers.append):
            self.window._analyze_button.click()
            self.app.processEvents()
            workers[0].run()
        self.assertTrue(self.view.is_rendering)
        self.view.set_source_active(True)
        wait_source(self.view)
        self.wait(lambda: finished.count() == 1)
        self.assertTrue(self.view.source_active)
        self.assertFalse(self.page.session.is_busy)
        self.assertIn("ERROR: initial", self.view.editor.toPlainText())

    def test_source_can_be_opened_while_loading_and_empty_files_are_supported(self):
        workers = []
        with patch.object(WorkQueue, "submit", side_effect=workers.append):
            self.page.load_file(self.path)
            self.view.toggle_source()
            wait_source(self.view)
            self.assertTrue(self.view._source_button.isEnabled())
            self.assertIn("Loading", self.source.editor.placeholderText())
            self.assertIn("Loading source", self.window.statusBar().currentMessage())
            self.app.processEvents()
            workers[0].run()
        self.assertTrue(self.view.source_active)
        wait_source(self.view)
        self.assertIn("ERROR: initial", self.source.editor.toPlainText())
        self.stage(())
        self.assertIn("Empty source", self.source.editor.placeholderText())
        self.assertEqual(self.window.statusBar().currentMessage(), "0 lines shown - UTF-8")
        self.assertFalse(self.source.go_to_line(1))
        self.view.toggle_source()
        wait_source(self.view)
        self.assertFalse(self.view.source_active)

    def test_mapping_handles_context_duplicates_headers_and_timing_insertion(self):
        lines = self.stage(("before", "ERROR: needle " + "x" * 200,
                            "after", "other", "ERROR: second"), total=10005)
        config = LogreaderConfig(context=1, combined_view=False,
                                enabled_patterns=("error_colon",), custom_patterns=("needle",))
        self.render(config)
        self.view.prepend_performance_timings(.1, .2)
        mapping = self.view._source_map
        block = self.view.editor.document().begin()
        mapped = []
        while block.isValid():
            original = mapping.source_line(block.blockNumber())
            if original is not None:
                self.assertIn(lines[original - 10001], block.text())
                mapped.append(original)
            block = block.next()
        self.assertGreater(mapped.count(10002), 1)
        self.assertIn(10001, mapped)
        self.assertIsNone(mapping.source_line(0))
        self.view.set_line_wrapping(True)
        block = self.view.editor.document().findBlockByNumber(mapping.block(1))
        cursor = QTextCursor(block)
        self.view.editor.setTextCursor(cursor)
        self.view.editor.ensureCursorVisible()
        self.app.processEvents()
        point = self.view.editor.cursorRect(cursor).center()
        self.assertEqual(self.view.source_line_at(point), 10002)
        self.view.show_source_line(10002)
        wait_source(self.view)
        self.assertEqual(self.source.target_line, 10002)
        self.assertEqual(self.source.editor.textCursor().block().text(), lines[1])
        self.assertEqual(self.source.editor._context_target, self.source.editor.textCursor().block())
        self.view.toggle_source()
        wait_source(self.view)
        self.view.reset_for_loaded_file("replacement")
        self.assertIsNone(self.view._source_map.source_line(block.blockNumber()))

    def test_switching_preserves_results_search_selection_and_scroll(self):
        self.stage(f"ERROR: result {i} needle " + "x" * 200 for i in range(300))
        self.render()
        self.view._search_input.setText("needle")
        self.view.search_results()
        self.wait(lambda: not self.view.is_searching and not self.view._visible_timer.isActive())
        matches = self.view._search_matches
        cursor = self.view.editor.document().find("result 120")
        self.view.editor.setTextCursor(cursor)
        self.view.editor.ensureCursorVisible()
        before = (cursor.position(), cursor.anchor(), self.view.editor.top_point())
        output = self.view.editor.toPlainText()
        self.view.show_source_line(121)
        wait_source(self.view)
        self.view._search_input.setText("result 299")
        self.view.search_results()
        self.wait_source_search()
        self.view.find_next()
        wait_source(self.view)
        self.assertEqual(self.source.current_match, 0)
        self.assertIsNone(self.source.editor._context_target)
        self.view.set_line_wrapping(True)
        self.view.toggle_source()
        wait_source(self.view)
        self.assertEqual(self.view._search_input.text(), "needle")
        self.assertIs(self.view._search_matches, matches)
        self.assertEqual(self.view.editor.toPlainText(), output)
        cursor = self.view.editor.textCursor()
        self.assertEqual((cursor.position(), cursor.anchor(), self.view.editor.top_point()), before)
        self.assertEqual(self.view.editor.lineWrapMode(), QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.view.toggle_source()
        wait_source(self.view)
        self.assertEqual(self.view._search_input.text(), "result 299")
        self.assertTrue(self.view._line_wrap_check.isChecked())

    def test_search_covers_unshown_source_and_navigates_with_unicode_columns(self):
        target = 102500
        lines = [f"plain row {i}".ljust(120, "x") for i in range(target + 1000)]
        lines[target] = "😀\tNEEDLE needle"
        self.stage(lines, total=len(lines) + 10000)
        self.view.toggle_source()
        wait_source(self.view)
        self.assertFalse(self.source.editor.ranges.contains(target))
        self.view._search_input.setText("needle")
        self.view.search_results()
        self.wait_source_search()
        self.assertEqual(list(self.source.matches.lines), [target, target])
        self.assertEqual(self.source.editor.top_point().row, 0)  # Initial Enter never jumps.
        self.assertEqual(self.source.matches.starts[0], utf16_length("😀\t"))
        self.view.find_next()
        wait_source(self.view)
        self.assertTrue(self.source.editor.ranges.contains(target))
        self.wait_source_search()
        selection = self.source.editor.extraSelections()[-1]
        self.assertEqual(selection.cursor.selectedText(), "NEEDLE")
        self.view.find_next()
        wait_source(self.view)
        selection = self.source.editor.extraSelections()[-1]
        self.assertEqual(selection.cursor.selectedText(), "needle")
        self.view.find_next()
        wait_source(self.view)
        self.assertEqual(self.source.current_match, 0)
        self.view.find_previous()
        wait_source(self.view)
        self.assertEqual(self.source.current_match, 1)
        self.assertEqual(self.source.editor._block(target).text(), lines[target])

    def test_go_to_line_formats_on_commit_without_navigating_on_focus_loss(self):
        self.stage(("first", "second"), total=125_000)
        self.view.toggle_source()
        wait_source(self.view)
        field = self.source.goto_input
        field.setFocus()
        QTest.keyClicks(field, "125000")
        self.assertEqual(field.text(), "125000")
        self.source.editor.setFocus()
        self.app.processEvents()
        self.assertEqual(field.text(), "125 000")
        self.assertIsNone(self.source.target_line)

        for text in ("125000", "125 000", "125\u00a0000"):
            with self.subTest(text=text):
                field.setText(text)
                QTest.keyClick(field, Qt.Key.Key_Return)
                self.assertEqual(field.text(), "125 000")
                self.assertEqual(self.source.target_line, 125_000)

        for text in ("", "1.5", "x", "9" * 21):
            with self.subTest(text=text):
                field.setText(text)
                field.editingFinished.emit()
                self.assertEqual(field.text(), text)

    def test_retained_range_boundaries_and_original_go_to_line_do_not_skip_text(self):
        line_length = 16000
        lines = self.stage((str(i) + "x" * line_length for i in range(1400)), total=9400)
        self.view.toggle_source()
        wait_source(self.view)
        first_end = self.source.editor.ranges.loaded_ranges[0][1]
        self.assertLess(first_end, len(lines))
        self.source.go_to_line(self.source.first_line + first_end)
        wait_source(self.view)
        self.assertEqual(self.source.editor._block(first_end).text(), lines[first_end])
        self.source.go_to_line(self.source.first_line)
        wait_source(self.view)
        self.assertEqual(self.source.editor.top_point().row, 0)
        self.source.goto_input.setText("9 350")
        self.source.go_to_input()
        wait_source(self.view)
        self.assertEqual(self.source.editor.textCursor().block().text(), lines[1349])
        before = self.source.editor.toPlainText()
        before_status = self.window.statusBar().currentMessage()
        self.assertFalse(self.source.go_to_line(1))
        self.assertEqual(self.source.editor.toPlainText(), before)
        self.assertEqual(self.window.statusBar().currentMessage(), before_status)
        self.assertIn("not loaded", self.source.goto_input.toolTip())
        self.assertIn("Available lines: 8,001-9,400", self.source.goto_input.toolTip())
        self.assertTrue(self.source.go_to_line(9350))
        self.assertEqual(self.source.goto_input.text(), "9 350")
        self.assertNotIn("not loaded", self.source.goto_input.toolTip())

    def test_cleared_results_count_does_not_reappear_on_switching(self):
        self.stage(("ERROR: needle",))
        self.render()
        self.view._search_input.setText("needle")
        self.view.search_results()
        self.wait(lambda: not self.view.is_searching)
        self.view._search_input.clear()
        self.view.toggle_source()
        wait_source(self.view)
        self.view.toggle_source()
        wait_source(self.view)
        self.assertTrue(self.view._search_count_label.isHidden())

    def test_failure_during_source_search_clears_query_and_retry_loads_snapshot(self):
        workers = []
        with patch.object(WorkQueue, "submit", side_effect=workers.append):
            self.page.load_file(self.path)
            self.view.toggle_source()
            wait_source(self.view)
            self.view._search_input.setText("needle")
            self.view.search_results()
            self.path.unlink()
            self.app.processEvents()
            workers[0].run()
        self.assertFalse(self.source.is_searching)
        self.assertEqual(self.view._search_input.text(), self.source.query)
        self.assertIn("Could not load", self.source.editor.placeholderText())
        self.assertIn("Could not load", self.window.statusBar().currentMessage())
        self.path.write_text("ERROR: replacement\n", encoding="utf-8")
        self.page.analyze()
        self.wait(lambda: self.page.session.analysis is not None)
        wait_source(self.view)
        self.assertIn("replacement", self.source.editor.toPlainText())
        self.view.toggle_source()
        wait_source(self.view)
        self.wait(lambda: not self.page.session.is_busy)

    def test_query_edit_and_replacement_cancel_search_and_release_snapshot(self):
        self.stage(("needle " * 500 for _ in range(3000)))
        self.view.toggle_source()
        wait_source(self.view)
        self.view._search_input.setText("needle")
        self.view.search_results()
        self.source._advance_search()
        self.assertTrue(self.source.is_searching)
        self.view._search_input.setText("replacement")
        self.assertFalse(self.source.is_searching)
        self.assertFalse(self.source.matches)
        self.stage(("replacement",))
        self.assertEqual(self.source.lines, ("replacement",))
        self.assertEqual(self.view._search_input.text(), "")
        self.view._search_input.setText("replacement")
        self.view.search_results()
        self.wait_source_search()
        self.assertEqual(len(self.source.matches), 1)
        self.window.close_tab(0)
        self.assertFalse(self.source.lines)
        self.assertIsNone(self.source._search_work)
        self.assertIsNone(self.source.editor.navigation.pending)

    def test_source_and_results_rendering_switch_without_stranding_session(self):
        self.stage(f"ERROR: row {i}" for i in range(2000))
        self.view.toggle_source()
        wait_source(self.view)
        self.page.analyze()
        self.wait(lambda: self.page.session.analysis is not None)
        self.assertTrue(self.view.source_active)
        self.assertTrue(self.view.is_rendering)
        self.view.toggle_source()
        wait_source(self.view)
        self.wait(lambda: not self.page.session.is_busy)
        self.assertIn("row 1999", self.view.editor.toPlainText())

    def test_each_document_owns_source_query_position_and_mode(self):
        self.stage(f"first needle {i}" for i in range(2500))
        self.view.toggle_source()
        wait_source(self.view)
        self.source.go_to_line(2200)
        wait_source(self.view)
        self.view._search_input.setText("needle")
        other = Path(self.temp.name) / "other.log"
        other.write_text("second\n", encoding="utf-8")
        self.window.load_file(other)
        second = self.window._document
        self.wait(lambda: second.session.has_document)
        second.results_view.toggle_source()
        wait_source(second.results_view)
        self.assertEqual(second.results_view.source_view.editor._block(0).text(), "second")
        self.window._select_document(self.page)
        self.assertTrue(self.view.source_active)
        self.assertEqual(self.source.editor.caret.row, 2199)
        self.assertEqual(self.view._search_input.text(), "needle")


if __name__ == "__main__":
    unittest.main()
