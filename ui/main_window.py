"""Professional main window for managing the active Excel workbook."""

from pathlib import Path

import pandas as pd
from PySide6.QtCore import QByteArray, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QProgressDialog, QPushButton,
                               QMenu, QTableView, QToolBar, QVBoxLayout, QWidget)

from models.session import Session
from models.workbook_state import WorkbookState
from services.auth_service import AuthError, AuthService
from services.excel_service import ExcelService, ExcelServiceError, ExportCancelledError
from services.settings_service import SettingsService
from ui.dataframe_model import DataFrameModel
from ui.record_dialog import RecordDialog
from ui.user_management_dialog import UserManagementDialog
from utils.dialogs import confirm, show_error, show_info
from utils.record_validation import RecordValidator


class MainWindow(QMainWindow):
    """Provides a role-aware, pageable desktop interface for an Excel workbook."""

    def __init__(self, session: Session, auth_service: AuthService, settings_service: SettingsService) -> None:
        """Create the main application window for an authenticated local user."""
        super().__init__()
        self._session, self._auth, self._settings_service = session, auth_service, settings_service
        self._settings = settings_service.load()
        self._excel = ExcelService()
        self._path: Path | None = None
        self._sheet_name = "Sheet1"
        self._last_workbook_attempted = False
        stored_page_size = str(self._settings.get("page_size", 250))
        page_size = int(stored_page_size) if stored_page_size in {"100", "250", "500", "1000"} else 250
        self._workbook = WorkbookState(page_size=page_size, show_all_rows=stored_page_size == "All")
        self.setWindowTitle(f"Excel Management System - {session.user.username} ({session.user.role.value})")
        self.resize(1280, 760)
        self.setMinimumSize(900, 570)
        self._model = DataFrameModel()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.apply_filter)
        self._build_ui()
        self._apply_theme(self._settings.get("theme", "light"))
        self._restore_window_state()
        self._refresh_view()

    def _build_ui(self) -> None:
        """Build the toolbar, search panel, pageable table, and status bar."""
        # The toolbar contains only actions that invoke implemented backend operations.
        toolbar = QToolBar("Workbook Actions")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(toolbar)
        self._actions: dict[str, QAction] = {}
        for name, callback, shortcut, tip in (
            ("Open", self.open_file, QKeySequence.Open, "Open an Excel workbook"),
            ("Save", self.save_file, QKeySequence.Save, "Save changes and create a backup"),
            ("Save As", self.save_as, QKeySequence.SaveAs, "Save the workbook under a new name"),
            ("Export Filtered", self.export_filtered, "Ctrl+E", "Export all current filtered records"),
            ("Export All", self.export_all, "Ctrl+Shift+E", "Export every workbook record"),
            ("Add", self.add_record, "Ctrl+N", "Add a new record"),
            ("Undo", self.undo_unsaved_edits, QKeySequence.Undo, "Undo the most recent unsaved record change"),
            ("Delete", self.delete_record, "Delete", "Delete the selected record"),
            ("Refresh", self.refresh_file, "F5", "Reload the current workbook from disk"),
        ):
            action = QAction(name, self)
            action.setShortcut(shortcut)
            action.setToolTip(tip)
            action.triggered.connect(callback)
            toolbar.addAction(action)
            self._actions[name] = action
        toolbar.addSeparator()
        theme_action = QAction("Dark Mode" if self._settings.get("theme") == "light" else "Light Mode", self)
        theme_action.setToolTip("Switch between light and dark themes")
        theme_action.triggered.connect(self.toggle_theme)
        self._actions["Theme"] = theme_action
        toolbar.addAction(theme_action)
        if self._session.can_manage_users:
            users_action = QAction("Manage Users", self)
            users_action.setToolTip("Add, remove, and manage account roles")
            users_action.triggered.connect(self.manage_users)
            toolbar.addAction(users_action)
        password_action = QAction("Change Password", self)
        password_action.setToolTip("Change the password for your account")
        password_action.triggered.connect(self.change_password)
        toolbar.addAction(password_action)

        file_menu = self.menuBar().addMenu("&File")
        for name in ("Open", "Save", "Save As", "Export Filtered", "Export All"):
            file_menu.addAction(self._actions[name])
        file_menu.addSeparator()
        self._recent_menu = file_menu.addMenu("Recent Files")
        self._clear_recent_action = QAction("Clear Recent Files", self)
        self._clear_recent_action.triggered.connect(self._clear_recent_files)
        self._refresh_recent_menu()
        focus_search_action = QAction(self)
        focus_search_action.setShortcut(QKeySequence.Find)
        focus_search_action.setShortcutContext(Qt.ApplicationShortcut)
        focus_search_action.triggered.connect(self._focus_search)
        self.addAction(focus_search_action)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 14, 18, 12)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel("Workbook Records")
        title.setObjectName("pageTitle")
        self._workbook_label = QLabel("No workbook open")
        self._workbook_label.setObjectName("workbookLabel")
        heading.addWidget(title)
        heading.addSpacing(10)
        heading.addWidget(self._workbook_label)
        heading.addStretch()
        layout.addLayout(heading)

        filter_panel = QWidget()
        filter_panel.setObjectName("filterPanel")
        filters = QHBoxLayout(filter_panel)
        filters.setContentsMargins(12, 9, 12, 9)
        filters.setSpacing(8)
        filters.addWidget(QLabel("Search"))
        self._search = QLineEdit()
        self._search.setClearButtonEnabled(True)
        self._search.setPlaceholderText("Search all records...")
        self._search.setMinimumWidth(300)
        self._search.textChanged.connect(self._schedule_search)
        filters.addWidget(self._search, 1)
        self._match_label = QLabel("Matches: 0")
        self._match_label.setObjectName("matchLabel")
        filters.addWidget(self._match_label)
        filters.addWidget(QLabel("Rows per page"))
        self._page_size_selector = QComboBox()
        self._page_size_selector.addItems(["100", "250", "500", "1000", "All"])
        self._page_size_selector.setCurrentText("All" if self._workbook.show_all_rows else str(self._workbook.page_size))
        self._page_size_selector.currentTextChanged.connect(self._change_page_size)
        filters.addWidget(self._page_size_selector)
        layout.addWidget(filter_panel)

        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(False)
        self._table.setSelectionBehavior(QTableView.SelectRows)
        self._table.setSelectionMode(QTableView.SingleSelection)
        self._table.setEditTriggers(QTableView.NoEditTriggers)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.setVerticalScrollMode(QTableView.ScrollPerPixel)
        self._table.doubleClicked.connect(self.edit_record)
        header = self._table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setMinimumSectionSize(80)
        header.setStretchLastSection(True)
        header.sectionClicked.connect(self._sort_by_section)
        layout.addWidget(self._table, 1)

        pager = QHBoxLayout()
        self._range_label = QLabel("0 records")
        self._page_label = QLabel("Page 0 of 0")
        self._previous_button = QPushButton("Previous")
        self._next_button = QPushButton("Next")
        self._previous_button.clicked.connect(self._previous_page)
        self._next_button.clicked.connect(self._next_page)
        pager.addWidget(self._range_label)
        pager.addStretch()
        pager.addWidget(self._page_label)
        pager.addWidget(self._previous_button)
        pager.addWidget(self._next_button)
        layout.addLayout(pager)
        self.setCentralWidget(central)
        self._role_label = QLabel(f"{self._session.user.username} | {self._session.user.role.value}")
        self.statusBar().addPermanentWidget(self._role_label)
        self._set_edit_actions()

    def open_file(self) -> None:
        """Ask for and load an Excel workbook into memory."""
        # The engine returns a DataFrame and workbook metadata without any UI dependency.
        path, _ = QFileDialog.getOpenFileName(self, "Open Excel Workbook", self._settings.get("last_directory", ""), "Excel Workbooks (*.xlsx)")
        if not path:
            return
        self._open_workbook(Path(path))

    def _open_workbook(self, path: Path, quiet: bool = False) -> None:
        """Load one selected, recent, or remembered workbook with loading feedback."""
        # All entry points share the same confirmation, busy cursor, and persistence behavior.
        if self._workbook.is_dirty and not confirm(self, "Open another workbook without saving current changes?"):
            return
        try:
            frame = self._run_with_loading("Opening Excel workbook...", lambda: self._excel.open_workbook(path))
            info = self._excel.workbook_info
            self._workbook.set_frame(frame)
            self._path, self._sheet_name = Path(path), info.sheet_name
            self._settings["last_directory"] = str(self._path.parent)
            self._remember_workbook(self._path)
            self.apply_filter()
            self._update_status("Workbook opened.")
        except ExcelServiceError as error:
            if not quiet:
                show_error(self, str(error))

    def save_file(self) -> None:
        """Save the active workbook through the Excel engine."""
        # The Excel engine automatically creates a backup before replacing a file.
        if self._path is None:
            self.save_as()
            return
        try:
            self._run_with_loading("Saving Excel workbook...", lambda: self._excel.save(self._workbook.frame, self._path, self._sheet_name))
            self._workbook.mark_saved()
            self._update_undo_action()
            self._update_status("Saved. A backup was created before overwrite.")
        except ExcelServiceError as error:
            show_error(self, str(error))

    def save_as(self) -> None:
        """Save the active workbook under a selected .xlsx name."""
        # The engine copies the opened workbook first, retaining formatting where possible.
        path, _ = QFileDialog.getSaveFileName(self, "Save Workbook As", self._default_save_path(), "Excel Workbooks (*.xlsx)")
        if not path:
            return
        try:
            saved = self._run_with_loading("Saving Excel workbook...", lambda: self._excel.save_as(self._workbook.frame, path, self._sheet_name))
            self._path = saved
            self._workbook.mark_saved()
            self._update_undo_action()
            self._remember_workbook(saved)
            self._workbook_label.setText(saved.name)
            self._update_status("Workbook saved successfully.")
        except ExcelServiceError as error:
            show_error(self, str(error))

    def export_filtered(self) -> None:
        """Export the complete current filter result to a new workbook."""
        # Export uses all filtered rows, not merely the rows on the visible page.
        self._export_data(self._workbook.filtered_frame, "Export Filtered Results", "filtered_results.xlsx", "Filtered Results")

    def export_all(self) -> None:
        """Export every loaded workbook record to a new Excel workbook."""
        # Full export intentionally ignores the active search term and current page.
        self._export_data(self._workbook.frame, "Export All Records", "all_records.xlsx", "All Records")

    def refresh_file(self) -> None:
        """Reload the current workbook from disk after confirmation."""
        # Refresh discards only unsaved in-memory changes after explicit user approval.
        if not self._path:
            return
        if self._workbook.is_dirty and not confirm(self, "Discard unsaved changes and reload from disk?"):
            return
        try:
            self._workbook.set_frame(self._run_with_loading("Reloading Excel workbook...", lambda: self._excel.open_workbook(self._path, self._sheet_name)))
            self.apply_filter()
            self._update_status("Workbook reloaded.")
        except ExcelServiceError as error:
            show_error(self, str(error))

    def apply_filter(self) -> None:
        """Filter all records, reset to page one, and refresh the visible page."""
        # Search executes over the master DataFrame so pagination never hides matching rows.
        query = self._search.text()
        self._workbook.search(query, self._excel.search_all_columns)
        self._refresh_view()

    def _schedule_search(self) -> None:
        """Debounce search input so rapid typing stays responsive on large sheets."""
        # The timer restarts for each keypress and searches once after the user pauses.
        self._search_timer.start()

    def add_record(self) -> None:
        """Add a record through the existing record dialog and mark the workbook dirty."""
        # Viewers cannot modify DataFrame data.
        if not self._can_modify_records():
            show_error(self, "Open a workbook with column headers before adding records.")
            return
        values = self._request_valid_record()
        if values is not None:
            self._workbook.add_record(values)
            self._update_undo_action()
            self.apply_filter()

    def edit_record(self, index=None) -> None:
        """Open the selected record in an editor and update the master DataFrame."""
        # Page model indexes retain the original DataFrame index for accurate writes.
        if not self._can_modify_records():
            return
        row = index.row() if index is not None and index.isValid() else self._table.currentIndex().row()
        visible = self._model.frame()
        if row < 0 or row >= len(visible):
            show_error(self, "Select a record to edit.")
            return
        source_index = visible.index[row]
        values = self._request_valid_record(self._workbook.frame.loc[source_index].to_dict(), source_index)
        if values is not None:
            self._workbook.update_record(source_index, values)
            self._update_undo_action()
            self.apply_filter()

    def delete_record(self) -> None:
        """Delete the selected row after confirmation and update the active page."""
        # Only the selected source DataFrame row is removed.
        if not self._can_modify_records():
            return
        row = self._table.currentIndex().row()
        visible = self._model.frame()
        if row < 0 or row >= len(visible):
            show_error(self, "Select a record to delete.")
            return
        if confirm(self, "Delete the selected record? Save the workbook to make this permanent."):
            self._workbook.delete_record(visible.index[row])
            self._update_undo_action()
            self.apply_filter()

    def undo_unsaved_edits(self) -> None:
        """Restore the state before the latest in-memory add, edit, or delete action."""
        # Undo changes only the DataFrame; it never reads or writes an Excel file.
        if not self._workbook.undo():
            show_info(self, "There are no unsaved changes to undo.")
            return
        self.apply_filter()
        self._update_undo_action()
        self._update_status("Unsaved change undone.")

    def manage_users(self) -> None:
        """Open the administrator-only account-management dialog."""
        # User administration remains restricted to the Admin role.
        if self._session.can_manage_users:
            try:
                UserManagementDialog(self._auth, self._session.user.username, self).exec()
            except AuthError as error:
                show_error(self, str(error))

    def change_password(self) -> None:
        """Prompt the signed-in user to replace their password."""
        # Password input is masked by Qt's password echo mode.
        current, ok = QInputDialog.getText(self, "Change Password", "Current password:", QLineEdit.Password)
        if not ok:
            return
        new, ok = QInputDialog.getText(self, "Change Password", "New password (8+ characters):", QLineEdit.Password)
        if not ok:
            return
        try:
            self._auth.change_password(self._session.user.username, current, new)
            show_info(self, "Password changed successfully.")
        except AuthError as error:
            show_error(self, str(error))

    def toggle_theme(self) -> None:
        """Switch and persist the active light or dark application theme."""
        # The selected theme is stored in local configuration for the next session.
        theme = "dark" if self._settings.get("theme", "light") == "light" else "light"
        self._settings["theme"] = theme
        self._settings_service.save(self._settings)
        self._apply_theme(theme)

    def closeEvent(self, event) -> None:  # noqa: N802
        """Ask before closing the window with unsaved workbook edits."""
        # Prevent accidental loss of in-memory record updates.
        if self._workbook.is_dirty and not confirm(self, "Close without saving your changes?"):
            event.ignore()
            return
        self._persist_window_state()
        event.accept()

    def showEvent(self, event) -> None:  # noqa: N802
        """Reopen the last valid workbook after the main window first becomes visible."""
        # Deferring avoids opening a modal progress dialog before Qt has displayed the window.
        super().showEvent(event)
        if not self._last_workbook_attempted:
            self._last_workbook_attempted = True
            QTimer.singleShot(0, self._open_last_workbook)

    def _focus_search(self) -> None:
        """Focus and select the live search field for the Ctrl+F shortcut."""
        # Select existing query text so users can immediately replace it.
        self._search.setFocus()
        self._search.selectAll()

    def _run_with_loading(self, message: str, operation):
        """Run a synchronous workbook operation with indeterminate loading feedback."""
        # The busy dialog is lightweight while the Excel engine performs file I/O.
        loading = QProgressDialog(message, None, 0, 0, self)
        loading.setWindowTitle("Excel Management System")
        loading.setWindowModality(Qt.ApplicationModal)
        loading.setCancelButton(None)
        loading.setMinimumDuration(0)
        loading.show()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            return operation()
        finally:
            QApplication.restoreOverrideCursor()
            loading.close()
            loading.deleteLater()

    def _remember_workbook(self, path: Path) -> None:
        """Store a last-opened workbook and move it to the top of recent files."""
        # Store paths as strings to keep config.json portable and human-readable.
        path_text = str(path)
        prior = self._settings.get("recent_files", [])
        recent = [item for item in prior if isinstance(item, str) and item.casefold() != path_text.casefold()]
        self._settings["recent_files"] = [path_text, *recent][:8]
        self._settings["last_opened_file"] = path_text
        self._settings_service.save(self._settings)
        self._refresh_recent_menu()

    def _refresh_recent_menu(self) -> None:
        """Rebuild the recent-files menu from the persisted local configuration."""
        # Show a disabled hint instead of an empty submenu when no workbook has been opened.
        self._recent_menu.clear()
        recent = [item for item in self._settings.get("recent_files", []) if isinstance(item, str)]
        if not recent:
            empty_action = self._recent_menu.addAction("No recent files")
            empty_action.setEnabled(False)
        for item in recent:
            action = self._recent_menu.addAction(item)
            action.setToolTip(item)
            action.triggered.connect(lambda checked=False, value=item: self._open_recent_file(value))
        if recent:
            self._recent_menu.addSeparator()
        self._recent_menu.addAction(self._clear_recent_action)

    def _open_recent_file(self, path_text: str) -> None:
        """Open a selected recent workbook or remove it when the file is gone."""
        # Recent paths can become stale when users rename or move workbooks outside the app.
        path = Path(path_text)
        if not path.exists():
            show_error(self, "This recent workbook no longer exists and has been removed from the list.")
            self._settings["recent_files"] = [item for item in self._settings.get("recent_files", []) if item != path_text]
            if self._settings.get("last_opened_file") == path_text:
                self._settings["last_opened_file"] = ""
            self._settings_service.save(self._settings)
            self._refresh_recent_menu()
            return
        self._open_workbook(path)

    def _open_last_workbook(self) -> None:
        """Quietly reopen the last existing workbook when the application starts."""
        # Startup remains clean if a remembered workbook was moved or removed.
        path_text = self._settings.get("last_opened_file", "")
        if isinstance(path_text, str) and path_text and Path(path_text).exists():
            self._open_workbook(Path(path_text), quiet=True)

    def _clear_recent_files(self) -> None:
        """Clear the persisted recent-file list and last opened workbook reference."""
        # This affects only local UI preferences, never any Excel workbook data.
        self._settings["recent_files"] = []
        self._settings["last_opened_file"] = ""
        self._settings_service.save(self._settings)
        self._refresh_recent_menu()

    def _restore_window_state(self) -> None:
        """Restore saved window geometry and toolbar state when valid settings exist."""
        # Invalid preference data is ignored so a malformed config never blocks startup.
        try:
            geometry = self._settings.get("window_geometry", "")
            state = self._settings.get("window_state", "")
            if isinstance(geometry, str) and geometry:
                self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
            if isinstance(state, str) and state:
                self.restoreState(QByteArray.fromBase64(state.encode("ascii")))
        except (TypeError, ValueError):
            return

    def _persist_window_state(self) -> None:
        """Save the current window geometry and toolbar state to local settings."""
        # Qt byte arrays are base64 encoded so config.json remains standard text JSON.
        try:
            self._settings["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self._settings["window_state"] = bytes(self.saveState().toBase64()).decode("ascii")
            self._settings_service.save(self._settings)
        except (OSError, TypeError, ValueError):
            return

    def _sort_by_section(self, section: int) -> None:
        """Sort all filtered records by a clicked header, toggling repeat clicks."""
        # Sort the complete result set before pagination so every page follows one order.
        if section >= len(self._workbook.filtered_frame.columns):
            return
        self._workbook.sort_by_column(self._workbook.filtered_frame.columns[section])
        self._refresh_view()

    def _export_data(self, frame: pd.DataFrame, title: str, suggested_name: str, sheet_name: str) -> None:
        """Export an in-memory DataFrame through a cancellable Excel-only progress dialog."""
        # One shared workflow keeps filtered and full exports behaviorally identical.
        if not self._workbook.has_columns:
            show_error(self, "Open a workbook before exporting.")
            return
        path, _ = QFileDialog.getSaveFileName(self, title, suggested_name, "Excel Workbooks (*.xlsx)")
        if not path:
            return
        progress = QProgressDialog("Preparing Excel export...", "Cancel", 0, max(len(frame), 1), self)
        progress.setWindowTitle(title)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setValue(0)

        def update_progress(completed: int, total: int) -> bool:
            """Update progress UI and return false when the user cancels export."""
            progress.setMaximum(max(total, 1))
            progress.setValue(completed)
            progress.setLabelText(f"Exporting {completed:,} of {total:,} record(s)...")
            QApplication.processEvents()
            return not progress.wasCanceled()

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            saved = self._excel.export(frame, path, sheet_name, update_progress)
            progress.setValue(max(len(frame), 1))
            show_info(self, f"Exported {len(frame):,} record(s) successfully to:\n{saved}")
            self._update_status(f"Exported {len(frame):,} record(s).")
        except ExportCancelledError:
            show_info(self, "Export cancelled. No Excel file was created.")
        except ExcelServiceError as error:
            show_error(self, str(error))
        finally:
            QApplication.restoreOverrideCursor()
            progress.close()

    def _request_valid_record(self, values: dict[object, object] | None = None, exclude_index=None) -> dict[object, str] | None:
        """Open a record dialog until valid data is saved or the user cancels it."""
        # Reopen with entered values after validation feedback so users do not lose their work.
        current_values = values
        while True:
            dialog = RecordDialog(list(self._workbook.frame.columns), current_values, self)
            if not dialog.exec():
                return None
            current_values = dialog.values()
            error = RecordValidator.validate(self._workbook.frame, current_values, exclude_index)
            if error is None:
                return current_values
            show_error(self, error, "Record Validation")

    def _update_undo_action(self) -> None:
        """Enable Undo only when a reversible unsaved change exists."""
        # Viewers cannot create a history, and Save clears the current history.
        self._actions["Undo"].setEnabled(self._session.can_edit and self._workbook.can_undo)

    def _change_page_size(self, choice: str) -> None:
        """Apply the selected pagination size and store it in local settings."""
        # All mode is useful for small workbooks, while pages protect large-table responsiveness.
        self._workbook.set_page_size(choice)
        self._settings["page_size"] = "All" if self._workbook.show_all_rows else self._workbook.page_size
        self._settings_service.save(self._settings)
        self._refresh_view()

    def _previous_page(self) -> None:
        """Show the preceding page when one exists."""
        # Button state also prevents invalid page changes.
        if self._workbook.current_page > 1:
            self._workbook.current_page -= 1
            self._refresh_view()

    def _next_page(self) -> None:
        """Show the following page when one exists."""
        # Button state also prevents invalid page changes.
        if self._workbook.current_page < self._workbook.page_count():
            self._workbook.current_page += 1
            self._refresh_view()

    def _refresh_view(self) -> None:
        """Render the correct filtered page, pager state, labels, and status bar."""
        # Slice with iloc while retaining source indexes for edit and delete operations.
        page_count = self._workbook.page_count()
        page = self._workbook.visible_page()
        effective_page_size = self._workbook.effective_page_size()
        start = (self._workbook.current_page - 1) * effective_page_size
        self._model.set_frame(page)
        highlight = "#625215" if self._settings.get("theme", "light") == "dark" else "#fff0a6"
        matching_indexes = set(self._workbook.filtered_frame.index) if self._workbook.query.strip() else set()
        self._model.set_highlighted_indexes(matching_indexes, highlight)
        total = len(self._workbook.filtered_frame)
        first = start + 1 if total else 0
        last = start + len(page)
        self._range_label.setText(f"Showing {first:,}-{last:,} of {total:,} filtered records")
        self._match_label.setText(f"Matches: {total:,}" if self._workbook.query.strip() else f"Records: {len(self._workbook.frame):,}")
        self._page_label.setText(f"Page {self._workbook.current_page} of {page_count}")
        self._previous_button.setEnabled(self._workbook.current_page > 1)
        self._next_button.setEnabled(self._workbook.current_page < page_count)
        self._workbook_label.setText(self._path.name if self._path else "No workbook open")
        self._update_status()

    def _set_edit_actions(self) -> None:
        """Enable modifying toolbar actions only for Editors and Admins."""
        # Viewer accounts retain open, search, refresh, and export access.
        for name in ("Add", "Delete"):
            self._actions[name].setEnabled(self._session.can_edit)
        self._update_undo_action()

    def _can_modify_records(self) -> bool:
        """Return whether the role and workbook schema allow safe CRUD operations."""
        # Duplicate headers are readable/exportable but ambiguous for field-based record dialogs.
        if not self._session.can_edit:
            return False
        if not self._workbook.has_columns:
            return False
        if not self._workbook.has_unique_columns:
            show_error(self, "This worksheet has duplicate column headers. Rename them in Excel before editing records.")
            return False
        return True

    def _update_status(self, message: str | None = None) -> None:
        """Show current file, record counts, and optional action feedback."""
        # Status remains useful even before a workbook is opened.
        details = message or f"{len(self._workbook.filtered_frame):,} filtered of {len(self._workbook.frame):,} total records"
        self.statusBar().showMessage(details)

    def _default_save_path(self) -> str:
        """Return the existing workbook path or a meaningful new-file default."""
        # A simple default avoids saving unnamed workbooks without an extension.
        return str(self._path) if self._path else "workbook.xlsx"

    def _apply_theme(self, theme: str) -> None:
        """Apply a bundled QSS theme and update the toolbar theme action text."""
        # QSS keeps theming separate from UI business logic.
        style_path = Path(__file__).resolve().parents[1] / "styles" / f"{theme}.qss"
        self.setStyleSheet(style_path.read_text(encoding="utf-8"))
        self._actions["Theme"].setText("Light Mode" if theme == "dark" else "Dark Mode")
