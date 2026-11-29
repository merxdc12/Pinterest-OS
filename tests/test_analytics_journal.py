import pytest
from pinterest_os import analytics_journal as j
from pinterest_os.pinterest_api_analytics import FIELDS

def record(day="2026-11-25",status="PROCESSING",stamp="2026-11-26T20:00:00+00:00",impressions=None):
    r=dict.fromkeys(FIELDS,"")
    r.update(account="ithutir",scope="ACCOUNT",date=day,data_status=status,
             fetched_at=stamp,impressions=impressions,saves=None,outbound_clicks=None)
    if status=="READY":r.update(saves=0,outbound_clicks=0)
    return r

def test_append_new_and_revision_no_duplicate():
    old=record()
    remote=[list(FIELDS),j.serialized(old)]
    revised=record(status="READY",stamp="2026-11-27T18:00:00+00:00",impressions=10)
    fresh=record(day="2026-11-26")
    pending,new,changed,skipped=j.plan(remote,[revised,fresh])
    assert (new,changed,skipped)==(1,1,0)
    after=remote+[j.serialized(r) for r in pending]
    assert j.verify(remote,after,pending)
    assert j.plan(after,[revised,fresh])[1:]==(0,0,2)
    assert not j.verify(remote,after[1:],pending)

def test_skip_same_values_new_fetch_time_and_stale():
    old=record(status="READY",impressions=3)
    remote=[list(FIELDS),j.serialized(old)]
    assert j.plan(remote,[dict(old,fetched_at="2026-11-27T20:00:00+00:00")])[1:]==(0,0,1)
    assert j.plan(remote,[record(stamp="2026-11-27T20:00:00+00:00")])[1:]==(0,0,1)
    assert j.plan(remote,[dict(old,impressions=2,fetched_at="2026-11-25T20:00:00+00:00")])[1:]==(0,0,1)

def test_invalid_duplicate_and_conflict():
    old=record()
    row=j.serialized(old)
    with pytest.raises(ValueError):j.plan([["pin_id"]],[old])
    with pytest.raises(ValueError):j.plan([list(FIELDS),row,row],[old])
    with pytest.raises(ValueError):j.plan([list(FIELDS),row],[dict(old,data_status="READY")])
    with pytest.raises(ValueError):j.plan([], [old,old])

def test_browser_no_write_for_unchanged(tmp_path):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from unittest.mock import patch
    from pinterest_os import sheets_browser as b
    url="https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42"
    old=record()
    @contextmanager
    def fake_browser(_):
        yield object(),SimpleNamespace(url=url)
    with patch.object(b,"browser",fake_browser),patch.object(b,"read_snapshot",return_value=[list(FIELDS),j.serialized(old)]),patch.object(b,"import_csv_ui") as write:
        assert b.append_analytics(url,[old])==(0,0,1)
        write.assert_not_called()


def test_open_analytics_sheet_button(tmp_path):
    from unittest.mock import patch
    from PyQt6.QtWidgets import QApplication
    from pinterest_os.storage import Storage
    from pinterest_os.pinterest_api_analytics_page import AnalyticsAPIPanel
    from pinterest_os import sheets_browser
    app=QApplication.instance() or QApplication([])
    storage=Storage(tmp_path/"journal.sqlite3")
    panel=AnalyticsAPIPanel(storage)
    url="https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz123456/edit#gid=42"
    try:
        panel.journal_url.setText(url)
        panel.save_journal_link()
        with patch.object(sheets_browser,"open_profile") as launch:
            panel.open_journal.click()
            launch.assert_called_once_with(url)
        panel.busy(True)
        assert not panel.open_journal.isEnabled()
        panel.busy(False)
        assert panel.open_journal.isEnabled()
    finally:
        panel.close()
        storage.close()
