"""Qt table model that efficiently exposes a pandas DataFrame."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QBrush


class DataFrameModel(QAbstractTableModel):
    """Read-only Qt model backed by the currently visible DataFrame page."""

    def __init__(self, frame=None) -> None:
        """Initialize the model with optional data and edit permission."""
        super().__init__()
        self._frame = frame.copy() if frame is not None else _EmptyFrame()
        self._highlighted_indexes: set = set()
        self._highlight_brush = QBrush(QColor("#fff0a6"))

    def set_frame(self, frame) -> None:
        """Replace the visible data efficiently in one model reset."""
        # A reset is faster and less error-prone for broad filter changes.
        self.beginResetModel()
        self._frame = frame.copy()
        self.endResetModel()

    def frame(self):
        """Return a defensive copy of the visible data."""
        # Prevent callers from changing model state without notifications.
        return self._frame.copy()

    def set_highlighted_indexes(self, indexes, color: str) -> None:
        """Highlight visible rows whose source DataFrame index is in indexes."""
        # Source indexes survive sorting and pagination, so highlights remain accurate.
        self._highlighted_indexes = set(indexes)
        self._highlight_brush = QBrush(QColor(color))
        if self.rowCount() and self.columnCount():
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1), [Qt.BackgroundRole])

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        """Return the number of visible records."""
        return 0 if parent.isValid() else len(self._frame.index)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        """Return the number of visible fields."""
        return 0 if parent.isValid() else len(self._frame.columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        """Return cell text for Qt's table view."""
        if not index.isValid():
            return None
        if role == Qt.BackgroundRole and self._frame.index[index.row()] in self._highlighted_indexes:
            return self._highlight_brush
        if role not in (Qt.DisplayRole, Qt.EditRole):
            return None
        value = self._frame.iat[index.row(), index.column()]
        try:
            return "" if value is None or value != value else str(value)
        except ValueError:
            return str(value)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        """Return horizontal headers and one-based vertical row labels."""
        if role != Qt.DisplayRole:
            return None
        return str(self._frame.columns[section]).upper() if orientation == Qt.Horizontal else str(section + 1)


class _EmptyFrame:
    """Provide the minimal DataFrame-like empty shape required before a repository supplies records."""

    columns = ()
    index = ()

    def copy(self):
        """Return this immutable empty frame placeholder."""
        return self
