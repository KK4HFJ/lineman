"""Run slow work off the window's thread and bring the result back to it."""
import threading

from PySide6.QtCore import QObject, Qt, Signal, Slot


class _Hop(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._do, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _do(self, fn):
        fn()


_hop = None


def start():
    global _hop
    _hop = _Hop()


def on_gui(fn):
    try:
        _hop.call.emit(fn)
    except RuntimeError:                                  # the window is gone
        pass


def run(job, done=lambda r: None, failed=lambda e: None):
    def body():
        try:
            r = job()
        except Exception as e:
            on_gui(lambda e=e: failed(e))
        else:
            on_gui(lambda: done(r))
    threading.Thread(target=body, daemon=True).start()
