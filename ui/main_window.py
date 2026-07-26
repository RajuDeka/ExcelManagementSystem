"""Professional main window for managing the active Excel workbook."""

from pathlib import Path
from PySide6.QtCore import QByteArray, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QProgressDialog, QPushButton,
                               QMenu, QMessageBox, QTableView, QToolBar, QVBoxLayout, QWidget)

from models.session import Session
from services.settings_service import SettingsService
from repositories.repository import RecordRepository, RepositoryError, RepositoryExportCancelledError
from ui.dataframe_model import DataFrameModel
from ui.field_manager_dialog import FieldManagerDialog
from ui.audit_history_window import AuditHistoryWindow
from ui.column_visibility_dialog import ColumnVisibilityDialog
from ui.person_details_window import PersonDetailsWindow
from ui.record_dialog import RecordDialog
from ui.user_management_dialog import UserManagementDialog
from ui.background_worker import run_in_background
from utils.dialogs import confirm, show_error, show_info
from models.person_fields import PHOTO_PATH_COLUMN
from repositories.remote_repository import RemoteRecordConflictError, ServerUnavailableError


class MainWindow(QMainWindow):
    """Provides a role-aware, pageable desktop interface for an Excel workbook."""

    def __init__(self, session: Session, repository: RecordRepository, settings_service: SettingsService) -> None:
        """Create the main application window for an authenticated local user."""
        super().__init__()
        self._session, self._repository, self._settings_service = session, repository, settings_service
        self._settings = settings_service.load()
        # Light mode is intentionally retired because its contrast is unsuitable for the data grid.
        if self._settings.get("theme") != "dark":
            self._settings["theme"] = "dark"
            self._settings_service.save(self._settings)
        self._last_workbook_attempted = False
        stored_page_size = str(self._settings.get("page_size", 250))
        page_size = int(stored_page_size) if stored_page_size in {"100", "250", "500", "1000"} else 250
        self.setWindowTitle(f"Excel Management System - {session.user.username} ({session.user.role.value})")
        self.resize(1280, 760)
        self.setMinimumSize(900, 570)
        self._model = DataFrameModel()
        self._details_windows: dict[object, PersonDetailsWindow] = {}
        self._background_threads: set = set()
        self._is_remote = bool(getattr(repository, "is_remote", False))
        self._search_generation = 0
        self._poll_in_progress = False
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.apply_filter)
        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self._poll_server_version)
        self._build_ui()
        self._apply_theme()
        self._restore_window_state()
        self._refresh_view()
        if self._is_remote:
            self._sync_timer.setInterval(self._poll_interval_milliseconds())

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
            ("View Details", self.view_details, "Ctrl+Return", "View the selected person's details"),
            ("Edit", self.edit_record, "Ctrl+Alt+E", "Edit the selected record in the table workflow"),
            ("Add", self.add_record, "Ctrl+N", "Add a new record"),
            ("Undo", self.undo_unsaved_edits, QKeySequence.Undo, "Undo the most recent unsaved record change"),
            ("Delete", self.delete_record, "Delete", "Delete the selected record"),
            ("Refresh", self.refresh_file, "F5", "Reload the current workbook from disk"),
        ):
            # In server mode the authoritative workbook never leaves the server.
            # Clients therefore must not offer local Open/Save/Save As/Undo commands.
            if self._is_remote and name in {"Open", "Save", "Save As", "Undo"}:
                continue
            action = QAction(name, self)
            action.setText(name.upper())
            action.setShortcut(shortcut)
            action.setToolTip(tip)
            action.triggered.connect(callback)
            toolbar.addAction(action)
            self._actions[name] = action
        toolbar.addSeparator()
        columns_action = QAction("COLUMNS", self)
        columns_action.setToolTip("Hide or show columns in this computer's table view")
        columns_action.triggered.connect(self.manage_columns)
        toolbar.addAction(columns_action)
        if self._session.can_manage_users:
            users_action = QAction("MANAGE USERS", self)
            users_action.setToolTip("Add, remove, and manage account roles")
            users_action.triggered.connect(self.manage_users)
            toolbar.addAction(users_action)
            fields_action = QAction("MANAGE FIELDS", self)
            fields_action.setToolTip("Create and manage custom person fields")
            fields_action.triggered.connect(self.manage_fields)
            toolbar.addAction(fields_action)
            if self._is_remote:
                audit_action = QAction("AUDIT HISTORY", self)
                audit_action.setToolTip("View and export central business audit history")
                audit_action.triggered.connect(self.view_audit_history)
                toolbar.addAction(audit_action)
        password_action = QAction("CHANGE PASSWORD", self)
        password_action.setToolTip("Change the password for your account")
        password_action.triggered.connect(self.change_password)
        toolbar.addAction(password_action)
        logout_action = QAction("LOG OUT", self)
        logout_action.setToolTip("Sign out and close this desktop session")
        logout_action.triggered.connect(self.logout)
        toolbar.addAction(logout_action)

        file_menu = self.menuBar().addMenu("&FILE")
        for name in ("Open", "Save", "Save As", "Export Filtered", "Export All"):
            if name in self._actions:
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
        title = QLabel("WORKBOOK RECORDS")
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
        filters.addWidget(QLabel("SEARCH"))
        self._search = QLineEdit()
        self._search.setClearButtonEnabled(True)
        self._search.setPlaceholderText("Search all records...")
        self._search.setMinimumWidth(300)
        self._search.textChanged.connect(self._schedule_search)
        filters.addWidget(self._search, 1)
        self._match_label = QLabel("Matches: 0")
        self._match_label.setObjectName("matchLabel")
        filters.addWidget(self._match_label)
        filters.addWidget(QLabel("ROWS PER PAGE"))
        self._page_size_selector = QComboBox()
        self._page_size_selector.addItems(["100", "250", "500", "1000", "All"])
        stored_page_size = str(self._settings.get("page_size", 250))
        self._page_size_selector.setCurrentText(stored_page_size if stored_page_size in {"100", "250", "500", "1000", "All"} else "250")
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
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._table.doubleClicked.connect(self.view_details)
        self._table.selectionModel().selectionChanged.connect(self._update_record_action_selection)
        header = self._table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(130)
        header.setDefaultSectionSize(175)
        header.setStretchLastSection(False)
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
        self._connection_label = QLabel("Server: connecting..." if self._is_remote else "Local mode")
        self._connection_label.setObjectName("connectionStatus")
        self.statusBar().addPermanentWidget(self._connection_label)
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
        if self._has_unsaved_changes() and not confirm(self, "Open another workbook without saving current changes?"):
            return
        try:
            upgraded = self._run_with_loading("Opening Excel workbook...", lambda: self._repository.open_workbook(path))
            self._settings["last_directory"] = str(self._repository.path.parent)
            self._remember_workbook(self._repository.path)
            self.apply_filter()
            self._update_undo_action()
            self._update_status("Workbook opened. Save to keep the added additional-information fields." if upgraded else "Workbook opened.")
        except RepositoryError as error:
            if not quiet:
                show_error(self, str(error))

    def save_file(self) -> None:
        """Save the active workbook through the Excel engine."""
        # The Excel engine automatically creates a backup before replacing a file.
        if self._repository.path is None:
            self.save_as()
            return
        try:
            self._run_with_loading("Saving Excel workbook...", self._repository.save)
            self._update_undo_action()
            self._update_status("Saved. A backup was created before overwrite.")
        except RepositoryError as error:
            show_error(self, str(error))

    def save_as(self) -> None:
        """Save the active workbook under a selected .xlsx name."""
        # The engine copies the opened workbook first, retaining formatting where possible.
        path, _ = QFileDialog.getSaveFileName(self, "Save Workbook As", self._default_save_path(), "Excel Workbooks (*.xlsx)")
        if not path:
            return
        try:
            saved = self._run_with_loading("Saving Excel workbook...", lambda: self._repository.save_as(path))
            self._update_undo_action()
            self._remember_workbook(saved)
            self._workbook_label.setText(saved.name)
            self._update_status("Workbook saved successfully.")
        except RepositoryError as error:
            show_error(self, str(error))

    def export_filtered(self) -> None:
        """Export the complete current filter result to a new workbook."""
        # Export uses all filtered rows, not merely the rows on the visible page.
        frame = self._repository.list_records() if self._is_remote else self._repository.search_records(self._search.text())
        self._export_data(frame, "Export Filtered Results", "filtered_results.xlsx", "Filtered Results")

    def export_all(self) -> None:
        """Export every loaded workbook record to a new Excel workbook."""
        # Full export intentionally ignores the active search term and current page.
        self._export_data(self._repository.list_records(), "Export All Records", "all_records.xlsx", "All Records")

    def refresh_file(self) -> None:
        """Reload the current workbook from disk after confirmation."""
        # Refresh discards only unsaved in-memory changes after explicit user approval.
        if self._is_remote:
            self._run_remote_call("Loading records from server...", self._repository.refresh,
                                  lambda _result: self._remote_refreshed("Server records refreshed."))
            return
        if not self._repository.path:
            return
        if self._has_unsaved_changes() and not confirm(self, "Discard unsaved changes and reload from disk?"):
            return
        try:
            upgraded = self._run_with_loading("Reloading Excel workbook...", self._repository.refresh)
            self.apply_filter()
            self._update_undo_action()
            self._update_status("Workbook reloaded. Save to keep the added additional-information fields." if upgraded else "Workbook reloaded.")
        except RepositoryError as error:
            show_error(self, str(error))

    def apply_filter(self) -> None:
        """Filter all records, reset to page one, and refresh the visible page."""
        # Search executes over the master DataFrame so pagination never hides matching rows.
        query = self._search.text()
        if self._is_remote:
            self._search_generation += 1
            generation = self._search_generation
            self._run_remote_call("Searching server records...", lambda: self._repository.search_records(query),
                                  lambda _result: self._refresh_view() if generation == self._search_generation else None,
                                  show_loading=False)
            return
        self._repository.search_records(query)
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
            if self._is_remote:
                self._run_remote_call("Creating record on server...", lambda: self._repository.create_record(values),
                                      lambda _result: self._remote_refreshed("Record created."))
                return
            try:
                self._repository.create_record(values)
                self._update_undo_action()
                self.apply_filter()
            except RepositoryError as error:
                show_error(self, str(error), "Record Validation")

    def view_details(self, index=None) -> None:
        """Open one dedicated detail window for the selected source record."""
        # Original DataFrame indexes survive filtering, sorting, and paging, so they identify the open dialog.
        row = self._selected_visible_row(index)
        visible = self._model.frame()
        if row < 0 or row >= len(visible):
            show_error(self, "Select a record to view its details.")
            return
        source_index = visible.index[row]
        existing = self._details_windows.get(source_index)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        if self._is_remote:
            self._run_remote_call("Loading person details...", lambda: self._repository.get_record(source_index),
                                  lambda values: self._show_details_window(source_index, values))
            return
        self._show_details_window(source_index, self._repository.get_record(source_index))

    def _show_details_window(self, source_index, values: dict[object, object]) -> None:
        """Create the detail dialog after its local or server record data has been obtained."""
        dialog = PersonDetailsWindow(
            self._repository.columns, values,
            self._session.can_edit and self._repository.has_unique_columns, repository=self._repository,
            record_index=source_index, custom_definitions=self._repository.list_field_definitions(),
            is_admin=self._session.can_manage_users, parent=self,
        )
        dialog.save_requested.connect(
            lambda values, key=source_index, details_window=dialog: self._save_person_details(key, details_window, values)
        )
        dialog.finished.connect(lambda _result, key=source_index: self._details_windows.pop(key, None))
        self._details_windows[source_index] = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _save_person_details(self, source_index, dialog: PersonDetailsWindow, values: dict[object, str]) -> None:
        """Validate and retain a detail-window update in the existing in-memory workbook state."""
        # This follows the same validation and delayed Excel-save boundary as table-based editing.
        if self._is_remote:
            self._run_remote_call("Saving record on server...", lambda: self._repository.update_record(source_index, values),
                                  lambda _result: self._complete_remote_details_save(dialog))
            return
        try:
            self._repository.update_record(source_index, values)
            dialog.finalize_photo_change()
            self._update_undo_action()
            self.apply_filter()
            dialog.accept()
            self._update_status("Person details updated. Save the workbook to write changes to Excel.")
        except RepositoryError as error:
            show_error(dialog, str(error), "Record Validation")

    def edit_record(self, index=None) -> None:
        """Open the selected record in an editor and update the master DataFrame."""
        # Page model indexes retain the original DataFrame index for accurate writes.
        if not self._can_modify_records():
            return
        row = self._selected_visible_row(index)
        visible = self._model.frame()
        if row < 0 or row >= len(visible):
            show_error(self, "Select a record to edit.")
            return
        if self._is_remote:
            # The dedicated details form fetches the current server version in the background.
            # Reusing it prevents a synchronous server request from blocking the Edit action.
            self.view_details(index)
            return
        source_index = visible.index[row]
        values = self._request_valid_record(self._repository.get_record(source_index), source_index)
        if values is not None:
            if self._is_remote:
                self._run_remote_call("Saving record on server...", lambda: self._repository.update_record(source_index, values),
                                      lambda _result: self._remote_refreshed("Record updated."))
                return
            try:
                self._repository.update_record(source_index, values)
                self._update_undo_action()
                self.apply_filter()
            except RepositoryError as error:
                show_error(self, str(error), "Record Validation")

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
            source_index = visible.index[row]
            details_window = self._details_windows.pop(source_index, None)
            if details_window is not None:
                details_window.discard_unsaved_changes()
            has_photo = bool(self._repository.get_record(source_index).get(PHOTO_PATH_COLUMN, ""))
            remove_photo = has_photo and confirm(self, "Also remove this record's profile photo from local storage?")
            if self._is_remote:
                self._run_remote_call("Deleting record on server...", lambda: self._repository.delete_record(source_index, remove_photo),
                                      lambda _result: self._remote_refreshed("Record deleted."))
                return
            try:
                self._repository.delete_record(source_index, remove_photo)
            except RepositoryError as error:
                show_error(self, str(error))
                return
            self._update_undo_action()
            self.apply_filter()

    def undo_unsaved_edits(self) -> None:
        """Restore the state before the latest in-memory add, edit, or delete action."""
        # Undo changes only the DataFrame; it never reads or writes an Excel file.
        if not self._repository.undo():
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
                UserManagementDialog(self._repository, self._session.user.username, self).exec()
            except RepositoryError as error:
                show_error(self, str(error))

    def manage_fields(self) -> None:
        """Open the administrator-only custom-field manager for the active workbook."""
        # Definitions are workbook data, so they remain staged until the main Save command succeeds.
        if not self._session.can_manage_users:
            return
        if not self._repository.has_columns:
            show_error(self, "Open a workbook before managing custom fields.")
            return
        dialog = FieldManagerDialog(self._repository, self._session.user.username, self)
        dialog.definitions_changed.connect(lambda _definitions: self._refresh_view())
        dialog.exec()

    def manage_columns(self) -> None:
        """Choose visible table columns without changing the Excel workbook or server schema."""
        if not self._repository.has_columns:
            show_error(self, "Load records before choosing visible columns.")
            return
        hidden = {str(column) for column in self._settings.get("hidden_columns", [])}
        dialog = ColumnVisibilityDialog(self._repository.columns, hidden, self)
        if dialog.exec():
            self._settings["hidden_columns"] = sorted(dialog.hidden_columns())
            self._settings_service.save(self._settings)
            self._apply_hidden_columns()

    def view_audit_history(self) -> None:
        """Open the Admin-only, read-only central audit history window in server mode."""
        if self._is_remote and self._session.can_manage_users:
            AuditHistoryWindow(self._repository, self).exec()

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
            self._repository.change_password(self._session.user.username, current, new)
            show_info(self, "Password changed successfully.")
        except RepositoryError as error:
            show_error(self, str(error))

    def logout(self) -> None:
        """Invalidate the active session then close the desktop window without retaining credentials."""
        if self._is_remote:
            self._run_remote_call("Signing out...", self._repository.logout, lambda _result: self.close())
            return
        self._repository.logout()
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Ask before closing the window with unsaved workbook edits."""
        # Prevent accidental loss of in-memory record updates.
        if self._has_unsaved_changes() and not confirm(self, "Close without saving your changes?"):
            event.ignore()
            return
        self._persist_window_state()
        event.accept()

    def showEvent(self, event) -> None:  # noqa: N802
        """Reopen the last valid workbook after the main window first becomes visible."""
        # Deferring avoids opening a modal progress dialog before Qt has displayed the window.
        super().showEvent(event)
        if self._is_remote and not self._last_workbook_attempted:
            self._last_workbook_attempted = True
            QTimer.singleShot(0, self.refresh_file)
        elif not self._last_workbook_attempted:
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

    def _run_remote_call(self, message: str, operation, completed, show_loading: bool = True) -> None:
        """Run one LAN operation on a QThread so network latency never freezes the Qt event loop."""
        loading = None
        if show_loading:
            loading = QProgressDialog(message, None, 0, 0, self)
            loading.setWindowTitle("Excel Management System")
            loading.setWindowModality(Qt.WindowModal)
            loading.setCancelButton(None)
            loading.setMinimumDuration(0)
            loading.show()
        def finish(result) -> None:
            """Close feedback and apply successful server results on the GUI thread."""
            if loading is not None:
                loading.close()
                loading.deleteLater()
            self._connection_label.setText("Server: connected")
            completed(result)

        def fail(error: Exception) -> None:
            """Show friendly server availability and optimistic-concurrency feedback."""
            self._poll_in_progress = False
            if loading is not None:
                loading.close()
                loading.deleteLater()
            if isinstance(error, ServerUnavailableError):
                self._connection_label.setText("Server: unavailable")
                show_error(self, "Server unavailable. Check that the server PC is on and connected to the LAN.")
            elif isinstance(error, RemoteRecordConflictError):
                self._connection_label.setText("Server: connected")
                show_error(self, f"{error}\nThe latest server record is available after Refresh.", "Record Conflict")
            else:
                self._connection_label.setText("Server: connected")
                show_error(self, str(error))

        thread = run_in_background(self, operation, finish, fail)
        self._background_threads.add(thread)
        thread.finished.connect(lambda: self._background_threads.discard(thread))

    def _remote_refreshed(self, message: str) -> None:
        """Refresh the table after a server response that already reloaded repository cache data."""
        self._refresh_view()
        self._last_server_version = self._repository.get_data_version()
        if self._is_remote and not self._sync_timer.isActive():
            self._sync_timer.start()
        self._update_status(message)

    def _poll_server_version(self) -> None:
        """Check only the global server version on a background thread before downloading changed data."""
        if (not self._is_remote or self._poll_in_progress
                or any(dialog.has_active_photo_operation() for dialog in self._details_windows.values())):
            return
        self._poll_in_progress = True
        self._run_remote_call("", self._repository.poll_data_version, self._server_version_received, show_loading=False)

    def _server_version_received(self, server_version: int) -> None:
        """Refresh cached server data only when another client committed a newer global version."""
        self._poll_in_progress = False
        local_version = self._repository.get_data_version()
        # A delayed polling response can describe a version from before this client
        # completed its own write (for example, a profile-photo upload). Versions are
        # monotonic, so only a strictly newer value represents another client's edit.
        if server_version <= local_version:
            return
        self._run_remote_call("Refreshing updated server data...", self._load_external_server_update, self._apply_external_server_update,
                              show_loading=False)

    def _load_external_server_update(self):
        """Download changed records and field definitions once, plus latest values for open detail dialogs."""
        self._repository.refresh()
        values = {}
        available = set(self._repository.list_records().index)
        for record_id in self._details_windows:
            if record_id in available:
                values[record_id] = self._repository.get_record(record_id)
        return values

    def _apply_external_server_update(self, latest_values: dict) -> None:
        """Refresh safe views and offer Reload or Keep Editing for protected unsaved detail dialogs."""
        self._poll_in_progress = False
        self._remote_refreshed("Data was updated by another user.")
        for record_id, dialog in list(self._details_windows.items()):
            values = latest_values.get(record_id)
            if values is None:
                continue
            if not dialog.has_unsaved_changes():
                dialog.reload_values(values)
                continue
            prompt = QMessageBox(QMessageBox.Information, "Data Updated",
                                  "Data was updated by another user. Reload the latest record or keep editing your changes?", parent=dialog)
            reload_button = prompt.addButton("Reload", QMessageBox.AcceptRole)
            prompt.addButton("Keep Editing", QMessageBox.RejectRole)
            prompt.exec()
            if prompt.clickedButton() is reload_button:
                dialog.reload_values(values)

    def _poll_interval_milliseconds(self) -> int:
        """Read a bounded server polling interval while allowing deployment configuration in seconds."""
        try:
            seconds = min(max(float(self._settings.get("server_poll_interval_seconds", 5)), 1), 300)
        except (TypeError, ValueError):
            seconds = 5
        return int(seconds * 1000)

    def _complete_remote_details_save(self, dialog: PersonDetailsWindow) -> None:
        """Close a successfully persisted details window and refresh the server-backed table."""
        dialog.finalize_photo_change()
        dialog.accept()
        self._remote_refreshed("Person details updated on server.")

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
        if not self._repository.workbook_exists(path_text):
            show_error(self, "This recent workbook no longer exists and has been removed from the list.")
            self._settings["recent_files"] = [item for item in self._settings.get("recent_files", []) if item != path_text]
            if self._settings.get("last_opened_file") == path_text:
                self._settings["last_opened_file"] = ""
            self._settings_service.save(self._settings)
            self._refresh_recent_menu()
            return
        self._open_workbook(Path(path_text))

    def _open_last_workbook(self) -> None:
        """Quietly reopen the last existing workbook when the application starts."""
        # Startup remains clean if a remembered workbook was moved or removed.
        path_text = self._settings.get("last_opened_file", "")
        if isinstance(path_text, str) and path_text and self._repository.workbook_exists(path_text):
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
        columns = self._repository.columns
        if section >= len(columns):
            return
        self._repository.sort_records(columns[section])
        self._refresh_view()

    def _export_data(self, frame, title: str, suggested_name: str, sheet_name: str) -> None:
        """Export an in-memory DataFrame through a cancellable Excel-only progress dialog."""
        # One shared workflow keeps filtered and full exports behaviorally identical.
        if not self._repository.has_columns:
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
            saved = self._repository.export_records(frame, path, sheet_name, update_progress)
            progress.setValue(max(len(frame), 1))
            show_info(self, f"Exported {len(frame):,} record(s) successfully to:\n{saved}")
            self._update_status(f"Exported {len(frame):,} record(s).")
        except RepositoryExportCancelledError:
            show_info(self, "Export cancelled. No Excel file was created.")
        except RepositoryError as error:
            show_error(self, str(error))
        finally:
            QApplication.restoreOverrideCursor()
            progress.close()

    def _request_valid_record(self, values: dict[object, object] | None = None, exclude_index=None) -> dict[object, str] | None:
        """Open a record dialog until valid data is saved or the user cancels it."""
        # Reopen with entered values after validation feedback so users do not lose their work.
        current_values = values
        while True:
            hidden_columns = {column for column in self._repository.columns
                              if column == PHOTO_PATH_COLUMN or str(column).startswith("Custom_CF_")}
            dialog = RecordDialog(self._repository.columns, current_values, hidden_columns, self)
            if not dialog.exec():
                return None
            current_values = dialog.values()
            return current_values

    def _selected_visible_row(self, index=None) -> int:
        """Return the selected table row even when the current cell was not explicitly set."""
        # Toolbar actions must work after selecting a row anywhere in the table, not only after selecting a cell.
        if index is not None and index.isValid():
            return index.row()
        selected = self._table.selectionModel().selectedRows()
        if selected:
            return selected[0].row()
        return self._table.currentIndex().row()

    def _update_undo_action(self) -> None:
        """Enable Undo only when a reversible unsaved change exists."""
        # Viewers cannot create a history, and Save clears the current history.
        if "Undo" in self._actions:
            self._actions["Undo"].setEnabled(self._session.can_edit and self._repository.can_undo)

    def _change_page_size(self, choice: str) -> None:
        """Apply the selected pagination size and store it in local settings."""
        # All mode is useful for small workbooks, while pages protect large-table responsiveness.
        self._repository.set_page_size(choice)
        self._settings["page_size"] = choice
        self._settings_service.save(self._settings)
        self._refresh_view()

    def _previous_page(self) -> None:
        """Show the preceding page when one exists."""
        # Button state also prevents invalid page changes.
        current, _pages, _total, _size = self._repository.page_details()
        if current > 1:
            self._repository.set_current_page(current - 1)
            self._refresh_view()

    def _next_page(self) -> None:
        """Show the following page when one exists."""
        # Button state also prevents invalid page changes.
        current, pages, _total, _size = self._repository.page_details()
        if current < pages:
            self._repository.set_current_page(current + 1)
            self._refresh_view()

    def _refresh_view(self) -> None:
        """Render the correct filtered page, pager state, labels, and status bar."""
        # Slice with iloc while retaining source indexes for edit and delete operations.
        current_page, page_count, total, effective_page_size = self._repository.page_details()
        page = self._repository.visible_records()
        start = (current_page - 1) * effective_page_size
        self._model.set_frame(page)
        self._apply_hidden_columns()
        self._update_record_action_selection()
        highlight = "#625215"
        matching_indexes = self._repository.filtered_indexes() if self._repository.query.strip() else set()
        self._model.set_highlighted_indexes(matching_indexes, highlight)
        first = start + 1 if total else 0
        last = start + len(page)
        self._range_label.setText(f"Showing {first:,}-{last:,} of {total:,} filtered records")
        self._match_label.setText(f"Matches: {total:,}" if self._repository.query.strip() else f"Records: {self._repository.record_count:,}")
        self._page_label.setText(f"Page {current_page} of {page_count}")
        self._previous_button.setEnabled(current_page > 1)
        self._next_button.setEnabled(current_page < page_count)
        self._workbook_label.setText(self._repository.path.name if self._repository.path else "No workbook open")
        self._update_status()

    def _set_edit_actions(self) -> None:
        """Enable modifying toolbar actions only for Editors and Admins."""
        # Viewer accounts retain open, search, refresh, and export access.
        self._actions["Add"].setEnabled(self._session.can_edit)
        self._actions["Delete"].setEnabled(self._session.can_edit)
        self._update_record_action_selection()
        self._update_undo_action()

    def _update_record_action_selection(self, *_args) -> None:
        """Enable record-targeted actions only after the user selects a visible row."""
        # This makes the required selection explicit and avoids no-op toolbar clicks.
        has_selection = bool(self._table.selectionModel().selectedRows())
        self._actions["View Details"].setEnabled(has_selection)
        self._actions["Edit"].setEnabled(self._session.can_edit and has_selection)

    def _can_modify_records(self) -> bool:
        """Return whether the role and workbook schema allow safe CRUD operations."""
        # Duplicate headers are readable/exportable but ambiguous for field-based record dialogs.
        if not self._session.can_edit:
            return False
        if not self._repository.has_columns:
            return False
        if not self._repository.has_unique_columns:
            show_error(self, "This worksheet has duplicate column headers. Rename them in Excel before editing records.")
            return False
        return True

    def _has_unsaved_changes(self) -> bool:
        """Return whether the repository has unsaved local Records or definitions changes."""
        return self._repository.is_dirty

    def _update_status(self, message: str | None = None) -> None:
        """Show current file, record counts, and optional action feedback."""
        # Status remains useful even before a workbook is opened.
        details = message or f"{self._repository.filtered_count:,} filtered of {self._repository.record_count:,} total records"
        self.statusBar().showMessage(details)

    def _default_save_path(self) -> str:
        """Return the existing workbook path or a meaningful new-file default."""
        # A simple default avoids saving unnamed workbooks without an extension.
        return str(self._repository.path) if self._repository.path else "workbook.xlsx"

    def _apply_hidden_columns(self) -> None:
        """Apply the persisted local visibility choices to the current table model."""
        hidden = {str(column) for column in self._settings.get("hidden_columns", [])}
        for section, column in enumerate(self._model.frame().columns):
            self._table.setColumnHidden(section, str(column) in hidden)

    def _apply_theme(self) -> None:
        """Apply the single supported high-contrast dark application theme."""
        # Keeping one supported theme avoids low-contrast views on production desktops.
        style_path = Path(__file__).resolve().parents[1] / "styles" / "dark.qss"
        self.setStyleSheet(style_path.read_text(encoding="utf-8"))

    def _setting_integer(self, key: str, default: int) -> int:
        """Read a positive integer preference without letting malformed JSON break startup."""
        # Photo limits are user-configurable but must remain safe when edited by hand.
        try:
            return max(int(self._settings.get(key, default)), 1)
        except (TypeError, ValueError):
            return default
