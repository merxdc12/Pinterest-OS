from unittest.mock import patch
from PyQt6.QtWidgets import QApplication, QLineEdit
from PyQt6.QtTest import QTest
from pinterest_os.app import MainWindow
from pinterest_os.storage import Storage
from pinterest_os.theme import ThemeManager
from pinterest_os import pinterest_credentials


def test_pin_import_shared_navigation(tmp_path):
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"import.sqlite3")
    theme=ThemeManager(app)
    with patch.object(pinterest_credentials,"load",return_value=None):
        window=MainWindow(storage,theme)
        try:
            panel=window.settings_page.pinterest_import
            assert window.pin_tabs.indexOf(window.pin_import_tab)==window.pin_tabs.indexOf(window.carousel_page)+1
            window.show()
            window.pin_tabs.setCurrentWidget(window.pin_import_tab)
            app.processEvents()
            assert window.pin_import_layout.indexOf(panel)>=0
            assert panel.key_panel.isHidden()
            assert all(not f.isVisible() for f in panel.findChildren(QLineEdit))
            assert not panel.save_keys_button.isVisible()
            assert panel.fetch_button.isVisible()
            assert panel.fetch_button.text()=="ОТРИМАТИ ДОШКИ ТА ПІНИ (API)"
            snapshot={"account":"ithutir","source":"API_READ","boards":[{"id":"1","name":"Test board"}],"pins":[{"id":"2","board_id":"1","title":"Test pin"}]}
            panel.show_snapshot(snapshot)
            panel.confirm.setChecked(True)
            preview=panel.preview.toPlainText()
            window.open_page("SETTINGS")
            assert window.settings_page.pinterest_layout.indexOf(panel)>=0
            assert not panel.key_panel.isHidden()
            assert panel.snapshot is snapshot and panel.confirm.isChecked()
            window.open_page("PIN")
            assert window.pin_import_layout.indexOf(panel)>=0
            assert panel.key_panel.isHidden()
            assert panel.preview.toPlainText()==preview
            assert panel.confirm.isChecked() and panel.apply_button.isEnabled()
            original_style=panel.apply_button.styleSheet()
            panel.apply_button.click()
            assert "#43E58A" in panel.apply_button.styleSheet()
            assert "#43E58A" not in panel.fetch_button.styleSheet()
            assert panel._busy and not panel.busy_indicator.isHidden()
            assert not panel.apply_button.isEnabled()
            assert not panel.fetch_button.isEnabled()
            panel.apply()
            for _ in range(300):
                if not panel._busy:break
                QTest.qWait(10)
            assert not panel._busy and panel.busy_indicator.isHidden()
            assert panel.apply_button.styleSheet()==original_style
            assert len(storage.all("pins"))==1
            assert window.pin_google_table.rowCount()==1
        finally:
            app.removeEventFilter(theme)
            window.close();window.deleteLater()
            QTest.qWait(20)


def test_import_failure_unlocks_controls_and_keeps_preview(tmp_path):
    from pinterest_os.pinterest_import_page import PinterestImportPage
    from pinterest_os import workspace
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"failure.sqlite3")
    with patch.object(pinterest_credentials,"load",return_value=None):
        page=PinterestImportPage(storage)
        try:
            page.show();app.processEvents()
            snapshot={"account":"ithutir","source":"API_READ","boards":[{"id":"1","name":"Test board"}],"pins":[{"id":"2","board_id":"1","title":"Test pin"}]}
            page.show_snapshot(snapshot)
            assert not page.apply_button.isEnabled()
            page.confirm.setChecked(True)
            with patch.object(workspace,"backup_database",side_effect=OSError("Test backup failure")):
                original_style=page.apply_button.styleSheet()
                page.apply_button.click()
                assert "#43E58A" in page.apply_button.styleSheet()
                assert page._busy and not page.busy_indicator.isHidden()
                for _ in range(300):
                    if not page._busy:break
                    QTest.qWait(10)
                assert not page._busy
            assert page.busy_indicator.isHidden()
            assert page.apply_button.styleSheet()==original_style
            assert page.apply_button.isEnabled() and page.fetch_button.isEnabled()
            assert page.snapshot is snapshot and page.confirm.isChecked()
            assert "ІМПОРТ НЕ ВИКОНАНО" in page.preview.toPlainText()
            assert not storage.all("pins")
            page.apply_button.click()
            for _ in range(300):
                if not page._busy:break
                QTest.qWait(10)
            assert not page._busy and len(storage.all("pins"))==1
            assert not page.apply_button.isEnabled()
            assert "Імпортовано нових пінів: 1" in page.preview.toPlainText()
        finally:
            page.close();storage.close()


def test_fetch_button_green_until_finished(tmp_path):
    from pinterest_os.pinterest_import_page import PinterestImportPage,engine
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"fetch.sqlite3")
    with patch.object(pinterest_credentials,"load",return_value=None):
        page=PinterestImportPage(storage)
        try:
            page.show();app.processEvents()
            page.token.setText("test-token")
            original_style=page.fetch_button.styleSheet()
            snapshot={"account":"ithutir","source":"API_READ","boards":[],"pins":[]}
            for failure in (False,True):
                with patch.object(engine,"fetch_snapshot",**({"side_effect":ValueError("Test error")} if failure else {"return_value":snapshot})):
                    page.fetch_button.click()
                    assert page._busy and "#43E58A" in page.fetch_button.styleSheet()
                    assert not page.fetch_button.isEnabled()
                    assert not page.busy_indicator.isHidden()
                    assert "#43E58A" not in page.apply_button.styleSheet()
                    for _ in range(300):
                        if not page._busy:break
                        QTest.qWait(10)
                    assert not page._busy and page.busy_indicator.isHidden()
                    assert page.fetch_button.isEnabled()
                    assert page.fetch_button.styleSheet()==original_style
        finally:
            page.close();storage.close()
