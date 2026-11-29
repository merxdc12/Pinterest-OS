"""Reusable Qt background operation with safe, user-readable errors."""
from PyQt6.QtCore import QThread,pyqtSignal
from PyQt6.QtWidgets import QProgressBar,QLabel,QHBoxLayout,QWidget

class BusyIndicator(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        row=QHBoxLayout(self);row.setContentsMargins(0,0,0,0)
        self.label=QLabel("⌛ Обробка…")
        self.bar=QProgressBar();self.bar.setRange(0,0);self.bar.setTextVisible(False)
        row.addWidget(self.label);row.addWidget(self.bar,1);self.hide()
    def begin(self,message):
        self.label.setText("⌛ "+message);self.show()
    def end(self):
        self.hide()

class Task(QThread):
    success=pyqtSignal(object)
    failure=pyqtSignal(str)
    def __init__(self,fn,parent=None):
        super().__init__(parent);self.fn=fn
    def run(self):
        try:self.success.emit(self.fn())
        except Exception as exc:
            from .sheets_api import user_error
            self.failure.emit(user_error(exc))
        finally:self.fn=None
