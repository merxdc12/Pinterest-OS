"""Manual, read-only Pinterest analytics sync and source-separated reporting."""
from datetime import datetime,timezone,timedelta
from PyQt6.QtCore import QThread,pyqtSignal,QDate,QSettings
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,QDateEdit,QTableWidget,QTableWidgetItem,QMessageBox,QLineEdit,QAbstractItemView,QCheckBox)
from . import pinterest_api_analytics as engine,pinterest_credentials as credentials

class SyncWorker(QThread):
    result=pyqtSignal(object)
    failed=pyqtSignal(str)
    progress=pyqtSignal(str)
    def __init__(self,token,account,start,end,parent):
        super().__init__(parent)
        self.token,self.account,self.start_date,self.end_date=token,account,start,end
    def run(self):
        try:self.result.emit(engine.fetch(self.token,self.account,self.start_date,self.end_date,self.progress.emit))
        except Exception as exc:self.failed.emit(str(exc) if isinstance(exc,ValueError) else "Помилка синхронізації Pinterest API.")
        finally:self.token=""

class StatusLabel(QLabel):
    changed=pyqtSignal(str)
    def setText(self,message):
        super().setText(message)
        self.changed.emit(message)

class AnalyticsAPIPanel(QWidget):
    data_updated=pyqtSignal()
    busy_changed=pyqtSignal(bool)
    def __init__(self,storage,parent=None):
        super().__init__(parent)
        self.storage=storage;self.worker=None;self.export_task=None;self._auto_pending=False
        self.settings=QSettings("ITHutir","PinterestOS")
        layout=QVBoxLayout(self)
        note=QLabel("PINTEREST ANALYTICS CENTER — дані API, окремо від CSV/Google Sheets і фінансового обліку. Лише завершені дні READY включено в суми. Дошки та UTM — групування за даними пінів на момент отримання, не історична атрибуція; не додавайте до підсумку акаунта.")
        note.setWordWrap(True);layout.addWidget(note)
        self.account=QLineEdit(self.settings.value("pinterest/account","ithutir",str));self.app_id=QLineEdit(self.settings.value("pinterest/app_id","1645174",str))
        for label,widget in (("Профіль Pinterest",self.account),("App ID (ключ у Keyring)",self.app_id)):
            layout.addWidget(QLabel(label));layout.addWidget(widget)
        self.range=QComboBox()
        for days in (7,14,30,90):self.range.addItem(f"{days} днів",days)
        self.range.addItem("Свій період",0);self.range.setCurrentIndex(2)
        layout.addWidget(self.range)
        dates=QHBoxLayout();self.start=QDateEdit();self.end=QDateEdit()
        for name,widget in (("Від",self.start),("До",self.end)):
            widget.setCalendarPopup(True);widget.setDisplayFormat("yyyy-MM-dd")
            dates.addWidget(QLabel(name));dates.addWidget(widget)
        layout.addLayout(dates)
        self.group=QComboBox()
        for name,key in (("Акаунт","ACCOUNT"),("Піни — рейтинг","PIN"),("Дошки (сума пінів)","BOARD"),("UTM (сума пінів)","UTM")):self.group.addItem(name,key)
        layout.addWidget(self.group)
        self.sync=QPushButton("СИНХРОНІЗУВАТИ АНАЛІТИКУ");self.sync.clicked.connect(self.start_sync);layout.addWidget(self.sync)
        layout.addWidget(QLabel("Посилання на єдиний накопичувальний аркуш аналітики (не PIN)"))
        self.journal_url=QLineEdit(self.settings.value("sheets/analytics_url","",str))
        self.journal_url.setPlaceholderText("https://docs.google.com/spreadsheets/d/…/edit#gid=…")
        layout.addWidget(self.journal_url)
        self.save_journal=QPushButton("ЗБЕРЕГТИ ПОСИЛАННЯ АНАЛІТИКИ")
        self.save_journal.clicked.connect(self.save_journal_link)
        self.open_journal=QPushButton("ВІДКРИТИ ТАБЛИЦЮ")
        self.open_journal.setToolTip("Відкрити накопичувальний аркуш аналітики в Chrome. Закрийте вікно самостійно перед синхронізацією.")
        self.open_journal.clicked.connect(self.open_journal_sheet)
        journal_actions=QHBoxLayout()
        journal_actions.addWidget(self.save_journal)
        journal_actions.addWidget(self.open_journal)
        layout.addLayout(journal_actions)
        self.auto_export=QCheckBox("Автоматично доповнювати аркуш після синхронізації Pinterest API")
        self.auto_export.setChecked(self.settings.value("sheets/analytics_auto",True,bool))
        self.auto_export.toggled.connect(lambda checked:self.settings.setValue("sheets/analytics_auto",checked))
        layout.addWidget(self.auto_export)
        self.export=QPushButton("ОНОВИТИ НАКОПИЧУВАЛЬНИЙ АРКУШ GOOGLE SHEETS");self.export.clicked.connect(self.export_sheets);layout.addWidget(self.export)
        history_note=QLabel("Тільки додавання внизу. Незмінені записи пропускаються; уточнені показники — нова версія. Для звітів використовуйте останній fetched_at для кожного account/scope/remote_id/date, не сумуйте версії.")
        history_note.setWordWrap(True);layout.addWidget(history_note)
        self.status=StatusLabel("Синхронізація вручну; потрібен дійсний Access Token.");self.status.setWordWrap(True);layout.addWidget(self.status)
        from .busy_operation import BusyIndicator
        self.busy_indicator=BusyIndicator();layout.addWidget(self.busy_indicator)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.table=QTableWidget(0,7);self.table.setHorizontalHeaderLabels(["Група","Покази","Збереження","Вихідні кліки","CTR %","Save rate %","Повні READY / отримані записи"])
        self.table.setMinimumHeight(300);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);layout.addWidget(self.table)
        self.range.currentIndexChanged.connect(self.set_period)
        self.group.currentIndexChanged.connect(self.refresh)
        self.start.dateChanged.connect(self.refresh);self.end.dateChanged.connect(self.refresh)
        self.account.textChanged.connect(self.refresh)
        self.set_period()
    def set_period(self,*_):
        days=self.range.currentData()
        if days:
            end=datetime.now(timezone.utc).date()-timedelta(days=1)
            start=end-timedelta(days=days-1)
            self.start.setDate(QDate(start.year,start.month,start.day))
            self.end.setDate(QDate(end.year,end.month,end.day))
        self.start.setEnabled(not days);self.end.setEnabled(not days)
        self.refresh()
    def dates(self):
        return self.start.date().toString("yyyy-MM-dd"),self.end.date().toString("yyyy-MM-dd")
    def refresh(self,*_):
        self.table.setRowCount(0)
        try:
            account=engine.api._account(self.account.text());start,end=self.dates()
            summary=engine.report(self.storage,account,start,end,"ACCOUNT")
            def fmt(x):return "—" if x is None else str(x)
            if summary:
                _,i,s,c,ready,n=summary[0]
                self.summary.setText(f"Акаунт | Покази: {fmt(i)} | Збереження: {fmt(s)} | Вихідні кліки: {fmt(c)} | READY: {ready}/{(QDate.fromString(start,'yyyy-MM-dd').daysTo(QDate.fromString(end,'yyyy-MM-dd'))+1)} днів. Не остаточні дані виключено.")
            else:self.summary.setText("За вибраний період даних акаунта немає.")
            rows=engine.report(self.storage,account,start,end,self.group.currentData())
            self.table.setRowCount(len(rows))
            for idx,(name,i,s,c,ready,n) in enumerate(rows):
                rate=lambda v: f"{100*v/i:.2f}" if i and v is not None else "—"
                for j,value in enumerate((name,fmt(i),fmt(s),fmt(c),rate(c),rate(s),f"{ready}/{n}")):
                    self.table.setItem(idx,j,QTableWidgetItem(str(value)))
            self.table.resizeColumnsToContents()
        except (ValueError,TypeError):self.summary.setText("Вкажіть профіль і період.")
    def set_storage(self,storage):
        self.storage=storage;self.refresh()
    def busy(self,on):
        self.busy_changed.emit(on)
        for widget in (self.sync,self.export,self.account,self.app_id,self.range,self.start,self.end,self.group,self.journal_url,self.save_journal,self.open_journal,self.auto_export):
            widget.setEnabled(not on)
        if not on:
            self.busy_indicator.end()
            self.start.setEnabled(not self.range.currentData());self.end.setEnabled(not self.range.currentData())
    def sync_from_dashboard(self,account,start,end):
        if not self.sync.isEnabled() or self.export_task is not None or (self.worker and self.worker.isRunning()):
            return
        try:
            account=engine.api._account(account)
            engine.period(start,end)
        except ValueError as exc:
            self.status.setText(str(exc));return
        self.range.setCurrentIndex(self.range.findData(0))
        self.account.setText(account)
        self.start.setDate(QDate.fromString(start,"yyyy-MM-dd"))
        self.end.setDate(QDate.fromString(end,"yyyy-MM-dd"))
        self.start_sync()

    def start_sync(self):
        if self.export_task is not None or (self.worker and self.worker.isRunning()):return
        try:
            account=engine.api._account(self.account.text())
            start,end=self.dates();engine.period(start,end)
            record=credentials.load(account,self.app_id.text())
            if not record:raise ValueError("Спочатку збережіть Access Token у Pinterest — імпорт.")
            token=credentials.ensure_current(record)
        except ValueError as exc:self.status.setText(str(exc));return
        self._auto_pending=False
        self.worker=SyncWorker(token,account,start,end,self)
        self.worker.result.connect(self.received);self.worker.failed.connect(self.status.setText)
        self.worker.progress.connect(self.status.setText);self.worker.progress.connect(self.busy_indicator.begin);self.worker.finished.connect(self.sync_finished)
        self.busy_indicator.begin("Синхронізація Pinterest API…")
        self.busy(True);self.worker.start()
    def received(self,result):
        try:
            count=engine.save(self.storage,result)
            errors=result["errors"]
            self.status.setText(f"Отримано {count} денних записів; помилок пінів: {len(errors)}. "+("Часткові дані: "+errors[0][1] if errors else "Синхронізація завершена."))
            self.refresh()
            self.data_updated.emit()
            self._auto_pending=bool(result["rows"]) and self.auto_export.isChecked() and bool(self.settings.value("sheets/analytics_url","",str))
        except Exception:self.status.setText("Не вдалося записати аналітику. Зміни скасовано.")
    def sync_finished(self):
        self.busy(False)
        if self._auto_pending:
            self._auto_pending=False
            self.export_sheets(automatic=True)

    def journal_target(self):
        from .google_sheets_link import parse_sheet_url
        url=self.journal_url.text().strip()
        target=parse_sheet_url(url)
        pin=self.settings.value("sheets/url","",str)
        if pin and parse_sheet_url(pin)==target:
            raise ValueError("Аркуш аналітики не може бути аркушем PIN.")
        return url

    def open_journal_sheet(self):
        from .sheets_browser import open_profile
        if self.export_task is not None or getattr(self.window(),"pin_google_task",None) is not None:
            self.status.setText("Триває операція Google Sheets. Дочекайтеся завершення.");return
        try:
            url=self.journal_target()
            if url!=self.settings.value("sheets/analytics_url","",str):
                raise ValueError("Спочатку збережіть посилання накопичувального аркуша.")
            open_profile(url)
            self.status.setText("Відкрито накопичувальний аркуш. Вікно без таймера: закрийте його самостійно перед синхронізацією.")
        except Exception as exc:self.status.setText(str(exc) if isinstance(exc,ValueError) else "Не вдалося відкрити таблицю у браузері.")

    def save_journal_link(self):
        try:
            url=self.journal_target()
            self.settings.setValue("sheets/analytics_url",url);self.settings.sync()
            if self.settings.status()!=QSettings.Status.NoError:raise ValueError("Не вдалося зберегти посилання.")
            self.status.setText("Посилання накопичувального аркуша збережено.")
        except ValueError as exc:self.status.setText(str(exc))

    def export_sheets(self,automatic=False):
        from .sheets_browser import append_analytics
        from .busy_operation import Task
        if self.export_task is not None:return
        if getattr(self.window(),"pin_google_task",None) is not None:
            self.status.setText("Триває інша операція Google Sheets.");return
        try:
            start,end=self.dates();account=engine.api._account(self.account.text())
            rows=engine.export_rows(self.storage,account,start,end)
            if not rows:raise ValueError("Немає даних API за цей період.")
            url=self.journal_target()
            if url!=self.settings.value("sheets/analytics_url","",str):
                raise ValueError("Спочатку збережіть посилання накопичувального аркуша.")
            if not automatic and QMessageBox.question(self,"Оновлення аналітики",f"Перевірити {len(rows)} записів і додати тільки нові або уточнені внизу? Наявні рядки не змінюються.",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            self.busy_indicator.begin("Перевірка та доповнення аналітики Google Sheets…");self.busy(True)
            task=Task(lambda:append_analytics(url,rows),self)
            self.export_task=task
            def finish(message):
                task.wait();self.export_task=None;self.busy(False);self.status.setText(message);task.deleteLater()
            def done(result):
                new,changed,skipped=result
                finish(f"Google Sheets: нових {new}; уточнених версій {changed}; пропущено {skipped}. Наявні рядки збережено.")
            task.success.connect(done)
            task.failure.connect(finish);task.start()
        except Exception as exc:self.status.setText(str(exc) if isinstance(exc,ValueError) else "Не вдалося запустити браузерний експорт.")
