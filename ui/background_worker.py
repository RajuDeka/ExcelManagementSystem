"""Reusable Qt background worker for LAN calls that must not block the GUI thread."""

from PySide6.QtCore import QObject, QThread, Signal, Slot


class BackgroundWorker(QObject):
    """Run one callable on a QThread and safely emit its result back to the GUI thread."""

    completed = Signal(object)
    failed = Signal(Exception)
    finished = Signal()

    def __init__(self, operation) -> None:
        """Store one background operation without executing it in the caller's thread."""
        super().__init__()
        self._operation = operation

    def run(self) -> None:
        """Execute the operation and publish either its return value or exception."""
        try:
            self.completed.emit(self._operation())
        except Exception as error:
            self.failed.emit(error)
        finally:
            self.finished.emit()


class CallbackDispatcher(QObject):
    """Deliver worker outcomes on the owning Qt GUI thread before application callbacks run."""

    def __init__(self, completed, failed, parent: QObject) -> None:
        """Keep the GUI-thread callbacks attached to a QObject with the parent window's affinity."""
        super().__init__(parent)
        self._completed = completed
        self._failed = failed

    @Slot(object)
    def complete(self, result) -> None:
        """Invoke the supplied success callback safely on the GUI thread."""
        self._completed(result)

    @Slot(Exception)
    def fail(self, error: Exception) -> None:
        """Invoke the supplied failure callback safely on the GUI thread."""
        self._failed(error)


def run_in_background(parent: QObject, operation, completed, failed) -> QThread:
    """Start an operation on a QThread and retain it through completion to avoid premature deletion."""
    thread = QThread(parent)
    worker = BackgroundWorker(operation)
    dispatcher = CallbackDispatcher(completed, failed, parent)
    # Retain the Python wrapper for the complete thread lifetime. Without this reference,
    # Python can collect the worker before Qt invokes run(), leaving a UI action disabled.
    thread._background_worker = worker
    thread._background_dispatcher = dispatcher
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.completed.connect(dispatcher.complete)
    worker.failed.connect(dispatcher.fail)
    # Delete the worker before its event loop is asked to stop. Connecting deleteLater
    # after QThread.finished can queue destruction into an already-stopped thread.
    worker.finished.connect(worker.deleteLater)
    worker.finished.connect(thread.quit)
    thread.finished.connect(lambda: setattr(thread, "_background_worker", None))
    thread.finished.connect(lambda: setattr(thread, "_background_dispatcher", None))
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread
