from datetime import datetime, timezone
from unittest.mock import patch
import pytest
from pinterest_os import pinterest_credentials as keys

class MemoryStore:
    def __init__(self): self.data={}
    def get_password(self,s,k): return self.data.get((s,k))
    def set_password(self,s,k,v): self.data[s,k]=v
    def delete_password(self,s,k): del self.data[s,k]

def test_secure_store_roundtrip_and_isolation():
    backend=MemoryStore()
    record=dict(access_token='test-only',app_secret='test-secret',refresh_token='test-refresh',expires_at='2030-01-01T00:00:00+01:00')
    keys.save('ithutir','1645174',record,backend)
    assert keys.load('ITHutir','1645174',backend)==record
    assert keys.load('other','1645174',backend) is None
    assert keys.load('ithutir','1645175',backend) is None
    keys.delete('ithutir','1645174',backend)
    assert keys.load('ithutir','1645174',backend) is None

def test_expiration_and_validation():
    now=datetime(2026,11,26,tzinfo=timezone.utc)
    assert keys.ensure_current(dict(access_token='fake',expires_at='2026-11-27T00:00+01:00'),now)=='fake'
    with pytest.raises(ValueError,match='прострочений'):
        keys.ensure_current(dict(access_token='fake',expires_at='2026-11-25T00:00+01:00'),now)
    with pytest.raises(ValueError): keys.validated(dict(access_token='fake',expires_at='2026-11-27T12:00'))
    with pytest.raises(ValueError): keys.validated(dict(access_token='fake token'))
    with pytest.raises(ValueError): keys.identity('ithutir','../wrong')

def test_backend_failure_does_not_leak_secret():
    class Failing(MemoryStore):
        def set_password(self,s,k,v): raise RuntimeError(v)
    with pytest.raises(ValueError) as exc:
        keys.save('ithutir','1645174',dict(access_token='do-not-print'),Failing())
    assert 'do-not-print' not in str(exc.value)

def test_import_page_uses_saved_keys(tmp_path):
    from PyQt6.QtWidgets import QApplication,QLineEdit,QMessageBox
    from pinterest_os.storage import Storage
    from pinterest_os.pinterest_import_page import PinterestImportPage
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/'workspace.sqlite3')
    backend=MemoryStore()
    try:
        with patch.object(keys,'backend',return_value=backend):
            page=PinterestImportPage(storage)
            assert page.token.echoMode()==QLineEdit.EchoMode.Password
            page.token.setText('test-only')
            page.app_secret.setText('test-secret')
            page.save_keys()
            assert page.token.text()=='test-only' and page.app_secret.text()=='test-secret'
            assert 'Access Token: збережено' in page.saved_status.text()
            assert 'Refresh Token: не задано' in page.saved_status.text()
            assert 'test-only' not in page.saved_status.text()
            assert page.token.displayText()!=page.token.text()
            assert keys.load('ithutir','1645174')['access_token']=='test-only'
            page.load_keys()
            assert page.token.text()=='test-only'
            page.account.setText('other')
            assert page.token.text()==''
            page.account.setText('ithutir')
            with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
                page.disconnect_keys()
            assert keys.load('ithutir','1645174') is None
            page.close()
    finally:
        storage.close()


def test_saved_keys_show_masked_on_first_open_and_401_is_separate(tmp_path):
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication,QLineEdit,QMessageBox
    from pinterest_os.storage import Storage
    from pinterest_os.pinterest_import_page import PinterestImportPage
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/'masked.sqlite3')
    backend=MemoryStore()
    settings=QSettings("ITHutir","PinterestOS")
    settings.setValue("pinterest/account","ithutir")
    settings.setValue("pinterest/app_id","1645174")
    record=dict(access_token='fake-access',app_secret='fake-secret',refresh_token='fake-refresh',expires_at='2030-01-01T00:00:00+01:00')
    keys.save('ithutir','1645174',record,backend)
    try:
        with patch.object(keys,'backend',return_value=backend):
            page=PinterestImportPage(storage)
            page.show()
            app.processEvents()
            assert page.key_record()==record
            for field in (page.token,page.app_secret,page.refresh_token):
                assert field.echoMode()==QLineEdit.EchoMode.Password
                assert field.displayText()!=field.text()
            assert page.expiry.text()==record['expires_at']
            assert page.saved_status.text().count('збережено')==4
            assert 'не перевірено' in page.connection_status.text()
            page.failed('Pinterest API: HTTP 401. Access Token не прийнято.',page.generation)
            assert 'HTTP 401' in page.connection_status.text()
            assert page.key_record()==record
            assert page.saved_status.text().count('збережено')==4
            page.token.setText('fake-new-token')
            assert 'НЕЗБЕРЕЖЕНІ' in page.saved_status.text()
            assert 'не перевірено' in page.connection_status.text()
            page.save_keys()
            assert page.token.text()=='fake-new-token'
            assert page.app_secret.text()=='fake-secret'
            assert page.refresh_token.text()=='fake-refresh'
            assert 'НЕЗБЕРЕЖЕНІ' not in page.saved_status.text()
            page.close()
            reopened=PinterestImportPage(storage)
            reopened.show();app.processEvents()
            assert reopened.token.text()=='fake-new-token'
            assert reopened.app_secret.text()=='fake-secret'
            assert reopened.refresh_token.text()=='fake-refresh'
            with patch.object(keys,'load',side_effect=ValueError("Keyring недоступний")):
                reopened.load_keys()
            assert 'не підтверджено' in reopened.saved_status.text()
            assert 'не підтверджено' in reopened.connection_status.text()
            reopened.close()
    finally:storage.close()


def test_http_error_description_and_no_secret():
    from urllib.error import HTTPError
    from pinterest_os import pinterest_import
    for code,expected in ((401,"Access Token не прийнято"),(403,"Недостатньо прав"),(429,"Ліміт запитів")):
        with patch.object(pinterest_import,'build_opener') as opener:
            opener.return_value.open.side_effect=HTTPError('https://api.pinterest.com/v5/user_account',code,'fake',{},None)
            with pytest.raises(ValueError) as error:
                pinterest_import.api_get('test-token-never-real','user_account')
            assert expected in str(error.value)
            assert 'test-token-never-real' not in str(error.value)
