from unittest.mock import patch
from PyQt6.QtWidgets import QApplication,QMessageBox,QFileDialog
from PyQt6.QtTest import QTest
from pinterest_os.app import MainWindow
from pinterest_os.storage import Storage
from pinterest_os.theme import ThemeManager
from pinterest_os import sheets_exchange,google_sheets_link as link,sheets_browser as browser

def wait_for(window):
    for _ in range(300):
        if window.pin_google_task is None:return
        QTest.qWait(10)
    raise AssertionError("background task not finished")

def test_link_only_pin_ui_background_operations(tmp_path):
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"ui.sqlite3")
    theme=ThemeManager(app)
    window=MainWindow(storage,theme)
    window.pin_google_link.setText("https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42")
    try:
        window.pin_google_load()
        assert window.recent_settings.value("sheets/url").endswith("#gid=42")
        headers=[*sheets_exchange.PIN_FIELDS,"tags","pin_id"]
        remote=[headers,["UI test","description","https://ithutir.com","DRAFT","","","tag","test-remote-id"]]
        with patch.object(browser,"read_rows",return_value=remote),patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            window.pin_google_import()
            assert not window.pin_google_busy.isHidden()
            wait_for(window)
            assert len(storage.all("pins"))==1
            window.pin_google_import();wait_for(window)
            assert len(storage.all("pins"))==1
        with patch.object(browser,"append_pins",return_value=(1,0)) as append,patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            window.pin_google_export();wait_for(window)
            assert append.call_count==1
            assert "підтверджено додано 1" in window.pin_google_status.text()
        with patch.object(browser,"read_rows",side_effect=ValueError("HTTP 401: CSV")):
            window.pin_google_import();wait_for(window)
            assert "HTTP 401" in window.pin_google_status.text()
            assert window.pin_google_busy.isHidden()
            assert window.pin_google_buttons[0].isEnabled()
    finally:
        app.removeEventFilter(theme)
        window.close()
        window.deleteLater()
        QTest.qWait(20)

def test_append_only_pending_rows():
    headers=[*sheets_exchange.PIN_FIELDS,"tags","pin_id"]
    row=["test","","","","","","","abc"]
    assert link.pending_pin_rows([headers,row],[{"pin_id":"abc"},{"pin_id":"def"}],headers)==[{"pin_id":"def"}]
    import pytest
    with pytest.raises(ValueError):link.pending_pin_rows([headers,row,row],[],headers)


def test_browser_append_verification():
    headers=[*sheets_exchange.PIN_FIELDS,"tags","pin_id"]
    old=["old","","","","","","","abc"]
    new=dict(zip(headers,["new","","","","","","","def"]))
    assert browser.verify_append([headers,old],[headers,old,list(new.values())],headers,[new])
    assert not browser.verify_append([headers,old],[headers,list(new.values())],headers,[new])
    assert not browser.verify_append([headers,old],[headers,old,["corrupt","","","","","","","def"]],headers,[new])
    assert not browser.verify_append([headers,old],[headers,old,list(new.values()),list(new.values())],headers,[new])

def test_browser_no_mutation_when_all_ids_known():
    from contextlib import contextmanager
    from types import SimpleNamespace
    url="https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42"
    headers=[*sheets_exchange.PIN_FIELDS,"tags","pin_id"]
    row=["old","","","","","","","abc"]
    @contextmanager
    def fake_browser(_):
        yield object(),SimpleNamespace(url=url)
    with patch.object(browser,"browser",fake_browser),patch.object(browser,"read_snapshot",return_value=[headers,row]),patch.object(browser,"import_csv_ui") as mutate:
        assert browser.append_pins(url,headers,[dict(zip(headers,row))])==(0,1)
        mutate.assert_not_called()


def test_manual_browser_independent_lifetime(tmp_path):
    url="https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42"
    with patch.object(browser,"profile_dir",return_value=tmp_path),patch.object(browser,"chrome_path",return_value="/usr/bin/google-chrome"),patch.object(browser.subprocess,"Popen") as launch:
        process=browser.open_profile(url)
        assert process is launch.return_value
        args=launch.call_args.args[0]
        assert "--new-window" in args
        assert "--user-data-dir="+str(tmp_path) in args
        assert launch.call_args.kwargs["start_new_session"] is True
        process.terminate.assert_not_called()
        process.kill.assert_not_called()
        process.wait.assert_not_called()


def test_automation_never_closes_manual_browser(tmp_path):
    import pytest
    url="https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42"
    with patch.object(browser,"profile_dir",return_value=tmp_path),patch.object(browser,"profile_is_open",return_value=True):
        with pytest.raises(ValueError,match="самостійно"):
            with browser.browser(url):
                pytest.fail("Must not start automation while manual browser is open")


def test_reuse_initial_blank_tab():
    from types import SimpleNamespace
    from unittest.mock import Mock
    page=SimpleNamespace(url="about:blank")
    ctx=SimpleNamespace(pages=[page],new_page=Mock())
    assert browser.initial_page(ctx) is page
    ctx.new_page.assert_not_called()


def test_pin_google_thumbnail_and_compact_columns(tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage,QColor,QPixmap
    from PyQt6.QtWidgets import QApplication,QHeaderView
    from PyQt6.QtTest import QTest
    from pinterest_os.storage import Storage
    from pinterest_os.app import MainWindow
    from pinterest_os.theme import ThemeManager
    from pinterest_os import sheets_exchange
    from pinterest_os.pin_thumbnails import allowed_url
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"thumbs.sqlite3")
    pid=storage.create("pins",title="Thumbnail test",status="READY")
    png=tmp_path/"pin.png"
    image=QImage(1000,1500,QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(png))
    storage.save_pin_design(pid,'{"version":1}',str(png))
    theme=ThemeManager(app)
    window=MainWindow(storage,theme)
    try:
        window.pin_google_local_preview()
        grid=window.pin_google_table
        assert grid.columnCount()==9
        assert grid.horizontalHeaderItem(7).text()=="pin_id"
        assert grid.horizontalHeaderItem(8).text()=="Прев'ю"
        for col in (3,7):
            assert grid.horizontalHeader().sectionResizeMode(col)==QHeaderView.ResizeMode.ResizeToContents
        thumb=grid.item(0,8).data(Qt.ItemDataRole.DecorationRole)
        assert isinstance(thumb,QPixmap) and not thumb.isNull()
        assert thumb.height()<=66 and thumb.width()<=44
        headers=[*sheets_exchange.PIN_FIELDS,"tags","pin_id"]
        rows=sheets_exchange.export_pin_rows_with_ids(storage)
        assert len(rows[0])==len(headers)==8
        window.pin_google_render(headers,rows)
        assert grid.item(0,8).data(Qt.ItemDataRole.DecorationRole) is not None
        assert allowed_url("https://i.pinimg.com/example.png")
        assert not allowed_url("https://i.pinimg.com.evil.example/example.png")
        assert not allowed_url("https://i.pinimg.com:8443/example.png")
    finally:
        app.removeEventFilter(theme)
        window.close()
        window.deleteLater()
        QTest.qWait(20)


def test_open_original_by_selected_id_and_thumbnail(tmp_path):
    from unittest.mock import patch
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QDesktopServices,QImage
    from PyQt6.QtTest import QTest
    from pinterest_os.storage import Storage
    from pinterest_os.app import MainWindow
    from pinterest_os.theme import ThemeManager
    from pinterest_os import pin_assets
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"open.sqlite3")
    pid=storage.create("pins",title="Open image")
    png=tmp_path/"original.png"
    img=QImage(20,30,QImage.Format.Format_RGB32)
    img.fill(0xff112233)
    assert img.save(str(png))
    storage.save_pin_design(pid,'{"version":1}',str(png))
    theme=ThemeManager(app)
    window=MainWindow(storage,theme)
    try:
        window.pin_google_local_preview()
        grid=window.pin_google_table
        grid.setCurrentCell(0,0)
        with patch.object(QDesktopServices,"openUrl",return_value=True) as opened:
            window.open_pin_original_button.click()
            assert opened.call_args.args[0].toLocalFile()==str(png)
            window.open_google_thumbnail(0,8)
            assert opened.call_count==2
            assert opened.call_args.args[0].toLocalFile()==str(png)
            window.open_pin_assets_button.click()
            assert opened.call_args.args[0].toLocalFile()==str(pin_assets.root(storage))
            window.open_google_thumbnail(0,0)
            assert opened.call_count==3
    finally:
        app.removeEventFilter(theme)
        window.close()
        window.deleteLater()
        QTest.qWait(20)
