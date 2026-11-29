"""Read-only import with optional Linux Secret Service credential storage."""
from PyQt6.QtCore import QThread, pyqtSignal, QSettings, Qt
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QLabel,QLineEdit,QPushButton,QPlainTextEdit,
                             QFileDialog,QMessageBox,QCheckBox)
import webbrowser
from . import pinterest_import as engine
from . import pinterest_credentials as credentials

class FetchWorker(QThread):
    result=pyqtSignal(object)
    failed=pyqtSignal(str)
    def __init__(self,token,username,parent=None):
        super().__init__(parent)
        self.token,self.username=token,username
    def run(self):
        try: self.result.emit(engine.fetch_snapshot(self.token,self.username))
        except Exception as exc: self.failed.emit(str(exc) if isinstance(exc,ValueError) else 'Помилка API. Імпорт не виконано.')
        finally: self.token=''

class ImportWorker(QThread):
    result=pyqtSignal(object)
    failed=pyqtSignal(str)
    def __init__(self,path,snapshot,username,parent=None):
        super().__init__(parent)
        self.path,self.snapshot,self.username=path,snapshot,username
    def run(self):
        import sqlite3
        from .storage import Storage
        from .workspace import backup_database
        from uuid import uuid4
        conn=None
        try:
            # A separate connection in this thread; never share the UI connection.
            conn=sqlite3.connect(self.path,timeout=5)
            conn.execute("PRAGMA foreign_keys=ON")
            class ImportStorage:
                all=Storage.all
            db=ImportStorage()
            db.conn=conn
            path=self.path
            dest=path.parent.parent/(path.parent.name+'.pre-pinterest-import-'+uuid4().hex[:8]+'.sqlite3') if (path.parent/'manifest.json').is_file() else path.with_name(path.name+'.pre-pinterest-import-'+uuid4().hex[:8]+'.sqlite3')
            backup_database(conn,dest)
            result=engine.apply(db,self.snapshot,self.username)
            self.result.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if conn is not None:conn.close()
            self.snapshot=None

class PinterestImportPage(QWidget):
    imported=pyqtSignal()
    identity_saved=pyqtSignal(str,str)
    def __init__(self,storage,parent=None):
        super().__init__(parent)
        self.storage=storage
        self.snapshot=None
        self.worker=None
        self.import_worker=None
        self._busy=False
        self._active_button=None
        self._active_style=""
        self.generation=0
        self.settings=QSettings("ITHutir","PinterestOS")
        self._loaded_identity=None
        self._dirty=False
        self._filling=False
        self._checked_on_show=False
        self._saved_presence=None
        self._import_only=False
        layout=QVBoxLayout(self)
        note=QLabel("Імпорт власних опублікованих пінів. Лише читання Pinterest; наявні локальні записи не перезаписуються. API: власні публічні дошки, без repin і ad-only.")
        note.setWordWrap(True);layout.addWidget(note)
        self.fetch_button=self.button(layout,"ОТРИМАТИ ДОШКИ ТА ПІНИ (API)",self.fetch)
        from .busy_operation import BusyIndicator
        self.busy_indicator=BusyIndicator()
        layout.addWidget(self.busy_indicator)
        self.key_panel=QWidget()
        key_layout=QVBoxLayout(self.key_panel)
        key_layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.key_panel)
        self.account=QLineEdit()
        self.account.setPlaceholderText("Username профілю Pinterest (без @)")
        self.account.setText(self.settings.value("pinterest/account","ithutir",str))
        key_layout.addWidget(QLabel("Профіль Pinterest"));key_layout.addWidget(self.account)
        self.app_id=QLineEdit(self.settings.value("pinterest/app_id","1645174",str))
        key_layout.addWidget(QLabel("App ID (ідентифікатор додатка)"));key_layout.addWidget(self.app_id)
        self.app_secret=QLineEdit()
        self.app_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.app_secret.setPlaceholderText("Необов’язково для Trial")
        key_layout.addWidget(QLabel("App Secret (секретний ключ)"));key_layout.addWidget(self.app_secret)
        self.token=QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Вставте маркер доступу")
        key_layout.addWidget(QLabel("Access Token (pins:read, boards:read, user_accounts:read)"));key_layout.addWidget(self.token)
        self.refresh_token=QLineEdit()
        self.refresh_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.refresh_token.setPlaceholderText("Необов’язково; лише повноцінний OAuth")
        key_layout.addWidget(QLabel("Refresh Token (маркер оновлення)"));key_layout.addWidget(self.refresh_token)
        self.expiry=QLineEdit()
        self.expiry.setPlaceholderText("YYYY-MM-DDTHH:MM+01:00 — якщо відомо")
        key_layout.addWidget(QLabel("Термін дії Access Token (із часовим поясом)"));key_layout.addWidget(self.expiry)
        key_layout.addWidget(QLabel("Середовище: Production (Trial — обмежений доступ)"))
        self.saved_status=QLabel("ЗБЕРЕЖЕННЯ: ще не перевірено")
        self.saved_status.setTextFormat(Qt.TextFormat.PlainText)
        self.saved_status.setWordWrap(True)
        key_layout.addWidget(self.saved_status)
        self.connection_status=QLabel("ПІДКЛЮЧЕННЯ API: ще не перевірено")
        self.connection_status.setTextFormat(Qt.TextFormat.PlainText)
        self.connection_status.setWordWrap(True)
        layout.addWidget(self.connection_status)
        self.credential_status=QLabel("Ключі не завантажено. Збереження — лише Linux Keyring.")
        self.credential_status.setWordWrap(True)
        layout.addWidget(self.credential_status)
        self.save_keys_button=self.button(key_layout,"ЗБЕРЕГТИ КЛЮЧІ API",self.save_keys)
        self.load_keys_button=self.button(key_layout,"ЗАВАНТАЖИТИ КЛЮЧІ З KEYRING",self.load_keys)
        self.check_button=self.button(key_layout,"ПЕРЕВІРИТИ ПІДКЛЮЧЕННЯ",self.fetch)
        self.rotate_button=self.button(key_layout,"ОНОВИТИ ACCESS TOKEN (ВРУЧНУ)",self.open_token_page)
        self.disconnect_button=self.button(key_layout,"ВІДКЛЮЧИТИ PINTEREST (ЛОКАЛЬНО)",self.disconnect_keys)
        self.button(key_layout,"ВІДКРИТИ PINTEREST DEVELOPERS",lambda:webbrowser.open("https://developers.pinterest.com/"))
        self.archive_button=self.button(key_layout,"ЗАПИТАТИ АРХІВ PINTEREST",lambda:webbrowser.open("https://help.pinterest.com/en/article/download-your-pinterest-data"))
        self.file_button=self.button(key_layout,"ВІДКРИТИ JSON / ZIP ІМПОРТУ",self.load)
        self.preview=QPlainTextEdit()
        self.preview.setReadOnly(True);self.preview.setMinimumHeight(180)
        layout.addWidget(self.preview)
        self.confirm=QCheckBox("Підтверджую: це наші власні опубліковані піни, дошки та права на контент.")
        layout.addWidget(self.confirm)
        self.apply_button=self.button(layout,"ІМПОРТУВАТИ ПЕРЕВІРЕНІ ЗАПИСИ",self.apply)
        self.apply_button.setEnabled(False)
        self.confirm.toggled.connect(self.update_controls)
        self.account.textChanged.connect(self.identity_changed)
        self.app_id.textChanged.connect(self.identity_changed)
        self.account.editingFinished.connect(self.load_changed_identity)
        self.app_id.editingFinished.connect(self.load_changed_identity)
        for field in (self.token,self.app_secret,self.refresh_token,self.expiry):
            field.textChanged.connect(self.keys_edited)
        layout.addStretch()
    def button(self,layout,title,handler):
        button=QPushButton(title);button.clicked.connect(handler);layout.addWidget(button);return button
    def key_record(self):
        return {"access_token":self.token.text(),"app_secret":self.app_secret.text(),
                "refresh_token":self.refresh_token.text(),"expires_at":self.expiry.text()}

    def set_import_only(self,enabled):
        self._import_only=bool(enabled)
        self.key_panel.setVisible(not enabled)
        self.credential_status.setVisible(not enabled)
        if not enabled and self.isVisible() and not self._checked_on_show and not self._dirty:
            self._checked_on_show=True
            self.load_keys()

    def showEvent(self,event):
        super().showEvent(event)
        if not self._import_only and not self._checked_on_show and not self._dirty:
            self._checked_on_show=True
            self.load_keys()

    def fields(self,record=None):
        record=record or {}
        self._filling=True
        try:
            for field,key in ((self.token,"access_token"),(self.app_secret,"app_secret"),
                              (self.refresh_token,"refresh_token"),(self.expiry,"expires_at")):
                field.setText(record.get(key,""))
                if key!="expires_at":field.setEchoMode(QLineEdit.EchoMode.Password)
        finally:self._filling=False

    def clear_keys(self):
        self.fields()
        self._dirty=False

    def keys_edited(self,*_):
        if self._filling:return
        self._dirty=True
        self.connection_status.setText("ПІДКЛЮЧЕННЯ API: ключі змінено, не перевірено")
        self.update_saved_status()

    def update_saved_status(self):
        presence=self._saved_presence
        if presence is None:
            message="ЗБЕРЕЖЕННЯ: наявність запису не підтверджено."
        else:
            names=(("access_token","Access Token"),("app_secret","App Secret"),("refresh_token","Refresh Token"),("expires_at","Термін дії"))
            message="ЗБЕРЕЖЕННЯ (Linux Keyring): "+" | ".join(label+": "+("збережено" if presence[key] else "не задано") for key,label in names)
        if self._dirty:message+="\nЄ НЕЗБЕРЕЖЕНІ ЗМІНИ — натисніть ЗБЕРЕГТИ КЛЮЧІ API."
        self.saved_status.setText(message)

    def identity_changed(self,*_):
        self.generation+=1
        self.clear_keys()
        self._loaded_identity=None
        self._saved_presence=None
        self.connection_status.setText("ПІДКЛЮЧЕННЯ API: інший профіль / App ID, не перевірено")
        self.update_saved_status()
        self.credential_status.setText("Ідентифікатор змінено. Ключі іншого профілю не використовуються.")
        self.reset_preview()

    def load_changed_identity(self):
        if self._dirty or self._loaded_identity is not None:return
        try:credentials.identity(self.account.text(),self.app_id.text())
        except ValueError:return
        self.load_keys()

    def save_identity(self):
        username,app_id=credentials.identity(self.account.text(),self.app_id.text()).split(":",1)
        self.settings.setValue("pinterest/account",username)
        self.settings.setValue("pinterest/app_id",app_id)
        self.settings.sync()
        if self.settings.status()!=QSettings.Status.NoError:
            raise ValueError("Ключі збережено, але не вдалося зберегти профіль / App ID у налаштуваннях.")
        self.identity_saved.emit(username,app_id)

    def save_keys(self):
        try:
            record=self.key_record()
            credentials.save(self.account.text(),self.app_id.text(),record)
            saved=credentials.load(self.account.text(),self.app_id.text())
            if saved!=credentials.validated(record):
                raise ValueError("Не вдалося підтвердити запис ключів у Linux Keyring.")
            self.display_saved(saved)
            self.save_identity()
        except ValueError as exc:
            self._saved_presence=None
            self.update_saved_status()
            self.credential_status.setText(str(exc));return
        try:credentials.ensure_current(saved)
        except ValueError as exc:
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: "+str(exc))
        else:self.connection_status.setText("ПІДКЛЮЧЕННЯ API: ключі збережено, чинність ще не перевірено")
        self.credential_status.setText("Ключі збережено та повторно прочитано з Linux Keyring. Секрети залишаються замаскованими.")

    def display_saved(self,record):
        self.fields(record)
        self._dirty=False
        self._loaded_identity=credentials.identity(self.account.text(),self.app_id.text())
        self._saved_presence={key:bool(record.get(key)) for key in credentials.FIELDS}
        self.update_saved_status()

    def load_keys(self):
        try:
            record=credentials.load(self.account.text(),self.app_id.text())
        except ValueError as exc:
            self._saved_presence=None
            self.update_saved_status()
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: стан ключів не підтверджено")
            self.credential_status.setText(str(exc));return
        if not record:
            self.clear_keys()
            self._loaded_identity=credentials.identity(self.account.text(),self.app_id.text())
            self._saved_presence=dict.fromkeys(credentials.FIELDS,False)
            self.update_saved_status()
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: збереженого Access Token немає")
            self.credential_status.setText("Для цього профілю та App ID ключі не збережено.");return
        self.display_saved(record)
        try:credentials.ensure_current(record)
        except ValueError as exc:
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: "+str(exc))
        else:
            expiry="термін дії не задано" if not record["expires_at"] else "локальний термін дії ще не минув"
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: не перевірено ("+expiry+")")
        self.credential_status.setText("Збережені ключі прочитано з Linux Keyring. Крапки — наявні секрети; порожнє поле — не задано.")

    def open_token_page(self):
        try: credentials.identity(self.account.text(),self.app_id.text())
        except ValueError as exc:
            self.credential_status.setText(str(exc));return
        webbrowser.open("https://developers.pinterest.com/apps/"+self.app_id.text().strip()+"/")
        self.credential_status.setText("Створіть новий маркер Limited Production, вставте його, оновіть дату дії та збережіть. Для OAuth-оновлення потрібен окремий потік авторизації.")

    def disconnect_keys(self):
        if QMessageBox.question(self,"Відключити Pinterest?",
            "Видалити локально збережені ключі для цього профілю та App ID? Дозвіл Pinterest і імпортовані піни не зміняться.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        try: credentials.delete(self.account.text(),self.app_id.text())
        except ValueError as exc:
            self.credential_status.setText(str(exc));return
        self.clear_keys()
        self.reset_preview()
        self._saved_presence=dict.fromkeys(credentials.FIELDS,False)
        self.update_saved_status()
        self.connection_status.setText("ПІДКЛЮЧЕННЯ API: локальні ключі видалено")
        self.credential_status.setText("Локальні ключі видалено з Linux Keyring.")

    def update_controls(self,*_):
        busy=self._busy
        self.confirm.setEnabled(not busy)
        self.apply_button.setEnabled(self.snapshot is not None and self.confirm.isChecked() and not busy)
        self.fetch_button.setEnabled(not busy);self.file_button.setEnabled(not busy)
        for control in (self.save_keys_button,self.load_keys_button,self.check_button,self.rotate_button,
                        self.disconnect_button,self.account,self.app_id,self.token,self.app_secret,
                        self.refresh_token,self.expiry):
            control.setEnabled(not busy)
    def reset_preview(self,*_):
        self.snapshot=None
        self.confirm.setChecked(False)
        self.preview.clear()
        self.update_controls()
    def set_storage(self,storage):
        self.generation+=1
        self.storage=storage
        self.reset_preview()
    def fetch(self):
        if self._busy: return
        try:
            username=engine._account(self.account.text())
            if self._import_only:
                saved_account=self.settings.value("pinterest/account","ithutir",str)
                saved_app=self.settings.value("pinterest/app_id","1645174",str)
                if credentials.identity(username,self.app_id.text())!=credentials.identity(saved_account,saved_app):
                    raise ValueError("Профіль або App ID змінено. Збережіть налаштування у НАЛАШТУВАННЯ → Pinterest — імпорт.")
                record=credentials.load(saved_account,saved_app)
            else:
                record=self.key_record() if self.token.text().strip() else credentials.load(username,self.app_id.text())
            if not record: raise ValueError("Збережіть Access Token у НАЛАШТУВАННЯ → Pinterest — імпорт.")
            token=credentials.ensure_current(record)
        except ValueError as exc:
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: "+str(exc))
            QMessageBox.warning(self,"Pinterest",str(exc));return
        self.reset_preview()
        self.preview.setPlainText("Отримання даних Pinterest API…")
        self.connection_status.setText("ПІДКЛЮЧЕННЯ API: перевірка…")
        generation=self.generation
        worker=FetchWorker(token,username,self)
        self.worker=worker
        worker.result.connect(lambda snapshot:self.received(snapshot,generation))
        worker.failed.connect(lambda msg:self.failed(msg,generation))
        worker.finished.connect(self.operation_finished)
        self.begin_operation(self.check_button if self.sender() is self.check_button else self.fetch_button,"Отримання дощок і пінів…")
        worker.start()
    def begin_operation(self,button,message):
        self._busy=True
        self._active_button=button
        self._active_style=button.styleSheet()
        button.setStyleSheet(self._active_style+"\nQPushButton, QPushButton:disabled { background-color: #43E58A; color: #08150D; border: 2px solid #43E58A; font-weight: bold; }")
        self.busy_indicator.begin(message)
        self.update_controls()

    def operation_finished(self):
        if self._active_button is not None:
            self._active_button.setStyleSheet(self._active_style)
            self._active_button=None
            self._active_style=""
        self._busy=False
        self.busy_indicator.end()
        self.update_controls()

    def received(self,snapshot,generation):
        if generation!=self.generation: return
        self.connection_status.setText("ПІДКЛЮЧЕННЯ API: успішно — Pinterest повернув дані потрібного профілю.")
        self.show_snapshot(snapshot)
    def failed(self,msg,generation):
        if generation==self.generation:
            self.preview.setPlainText(msg)
            self.connection_status.setText("ПІДКЛЮЧЕННЯ API: "+msg)
            self.credential_status.setText(msg)
    def load(self):
        if self._busy:return
        path,_=QFileDialog.getOpenFileName(self,"Відкрити імпорт Pinterest","","JSON / ZIP (*.json *.zip)")
        if not path:return
        self.reset_preview()
        try:self.show_snapshot(engine.read_manifest(path))
        except Exception as exc: self.preview.setPlainText(str(exc))
    def show_snapshot(self,snapshot):
        try:
            plan=engine.prepare(self.storage,snapshot,self.account.text())
        except Exception as exc:
            self.preview.setPlainText(str(exc));return
        self.snapshot=snapshot
        self.credential_status.setText(f"Отримано {len(snapshot['pins'])} пінів. Нових: {len(plan['pins'])}; відомих: {plan['skipped']}. Перевірте попередній перегляд.")
        self.preview.setPlainText("\n".join([
            "Профіль: "+plan['account'],"Джерело: "+plan['source'],
            f"Дошок: {len(plan['boards'])} | Нових пінів: {len(plan['pins'])} | Відомих ID: {plan['skipped']} | Збігів назв (не блокують): {len(plan['same_titles'])}",
            "Зображення: імпорт зберігає URL Pinterest. У ПІН → Google Таблиці доступні зображення та мініатюри завантажуються у PINTEREST_PIN / ORIGINALS та THUMBNAILS на SSD (для стандартної інсталяції). Перевірте фактичне збереження через ВІДКРИТИ ОРИГІНАЛ. Це копії Pinterest, не редаговані дизайн-файли.",
            "Архів: підтвердження користувачем, не API.",
            *["+ "+p['title']+" | "+p['id'] for p in plan['pins'][:200]],
            *["ЗБІГ НАЗВИ (буде імпортовано окремо): "+p["title"]+" | "+p["id"] for p in plan["same_titles"][:200]]
        ]))
        self.update_controls()
    def apply(self):
        if self._busy or self.snapshot is None or not self.confirm.isChecked():return
        self.begin_operation(self.apply_button,"Резервне копіювання та імпорт пінів…")
        worker=ImportWorker(self.storage.path,self.snapshot,self.account.text(),self)
        self.import_worker=worker
        worker.result.connect(self.import_received)
        worker.failed.connect(self.import_failed)
        worker.finished.connect(self.operation_finished)
        worker.start()

    def import_received(self,result):
        self.reset_preview()
        self.preview.setPlainText(f"Імпортовано нових пінів: {len(result['pins'])}. Пропущено відомих ID: {result['skipped']}. Збігів назв, імпортованих окремо: {len(result['same_titles'])}. Резервна копія створена. Для зображень відкрийте ПІН → Google Таблиці та перевірте мініатюри.")
        self.imported.emit()

    def import_failed(self,message):
        # Keep the validated preview and checkbox for a safe retry.
        self.preview.appendPlainText("\nІМПОРТ НЕ ВИКОНАНО: "+message)
