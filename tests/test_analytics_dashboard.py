"""Dashboard coverage, time comparisons, rankings, and real offscreen widgets."""
from datetime import date,timedelta
from pinterest_os.storage import Storage
from pinterest_os import analytics_dashboard_data as data,pinterest_api_analytics as api

def row(day,metrics,scope="ACCOUNT",rid="",board="",title="",account="ithutir",status="READY"):
    return (account,scope,rid,day,board,title,"","","","",status,*metrics,day+"T18:00:00+00:00")

def test_snapshot_no_double_count_no_unknown_as_zero(tmp_path):
    db=Storage(tmp_path/"db.sqlite3")
    try:
        rows=[
            row("2026-11-01",(10,1,0)),
            row("2026-11-02",(20,2,2)),
            row("2026-11-03",(30,3,3)),
            row("2026-11-04",(40,4,4)),
            row("2026-11-05",(20,2,1)),
            row("2026-11-06",(None,None,None),status="PROCESSING"),
            row("2026-11-07",(60,None,6)),
            row("2026-11-08",(100,5,2)),
            row("2026-11-05",(400,30,10),scope="PIN",rid="1",board="2",title="Duplicate title"),
            row("2026-11-05",(500,20,2),scope="PIN",rid="2",board="2",title="Duplicate title"),
            row("2026-11-06",(None,None,None),scope="PIN",rid="3",board="2",title="No data",status="PROCESSING"),
            row("2026-11-05",(900,99,99),account="other"),
        ]
        api.save(db,{"snapshot":{"account":"ithutir"},"rows":[r for r in rows if r[0]=="ithutir"]})
        api.save(db,{"snapshot":{"account":"other"},"rows":[rows[-1]]})
        d=data.snapshot(db,"ithutir","2026-11-05","2026-11-08")
        assert d["totals"]==(120,7,3)
        assert d["ready"]==2 and d["days"]==4 and d["matched"]==2
        assert d["daily"][1][1] is None and d["daily"][2][1] is None
        assert d["comparable_previous"]==(50,5,4)
        assert d["delta"]==(140.0,40.0,-25.0)
        assert d["ctr"]==2.5
        assert data.ranked(d["pins"],2)[0]["id"]=="1"
        assert len(data.ranked(d["pins"],2))==2
        assert len(d["pins"])==3
        assert d["boards"][0]["values"]==(900,50,12)
        assert any("2/4" in s for s in data.next_steps(d))
        empty=data.snapshot(db,"ithutir","2026-10-01","2026-10-07")
        assert empty["totals"]==(None,None,None) and empty["delta"]==(None,None,None)
        assert empty["ctr"] is None
        assert data.next_steps(empty)[0].startswith("Немає")
    finally:db.close()

def test_zero_baseline_and_real_zero(tmp_path):
    db=Storage(tmp_path/"zero.sqlite3")
    try:
        api.save(db,{"snapshot":{"account":"ithutir"},"rows":[row("2026-11-01",(0,0,0)),row("2026-11-02",(10,0,0))]})
        d=data.snapshot(db,"ithutir","2026-11-02","2026-11-02")
        assert d["delta"]==(None,None,None) and d["matched"]==1
        assert d["ctr"]==0 and d["save_rate"]==0
        assert any("немає вихідних" in s for s in data.next_steps(d))
    finally:db.close()

def test_dashboard_widget_refresh_and_storage_switch(tmp_path):
    from PyQt6.QtCore import QDate
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtTest import QTest
    from pinterest_os.analytics import AnalyticsPage
    app=QApplication.instance() or QApplication([])
    db=Storage(tmp_path/"ui.sqlite3")
    second=Storage(tmp_path/"other.sqlite3")
    page=AnalyticsPage(db)
    try:
        w=page.dashboard
        day=(date.today()-timedelta(days=2)).isoformat()
        w.end.setDate(QDate.fromString(day,"yyyy-MM-dd"))
        page.api_panel.auto_export.setChecked(False)
        page.api_panel.received({"snapshot":{"account":"ithutir"},"rows":[row(day,(25,3,1)),row(day,(30,5,2),scope="PIN",rid="12",board="21",title="Pin")],"errors":[]})
        assert w.snapshot["totals"]==(25,3,1)
        assert w.kpis[0][0].text()=="25"
        assert w.pin_rank.rows[0]["id"]=="12"
        w.metric.setCurrentIndex(0)
        assert w.pin_rank.index==0
        page.resize(1400,900);page.show();QTest.qWait(60)
        assert not w.grab().isNull()
        page.storage=second;page.refresh()
        assert w.snapshot["totals"]==(None,None,None)
        assert w.kpis[0][0].text()=="—"
        assert not w.pin_rank.rows
    finally:
        page.close();page.deleteLater();QTest.qWait(20)
        db.close();second.close()


def test_dashboard_sync_shared_period_status_and_guard(tmp_path):
    from unittest.mock import patch
    from PyQt6.QtCore import QDate
    from PyQt6.QtWidgets import QApplication
    from pinterest_os.analytics import AnalyticsPage
    app=QApplication.instance() or QApplication([])
    db=Storage(tmp_path/"sync.sqlite3")
    page=AnalyticsPage(db)
    try:
        dashboard=page.dashboard
        panel=page.api_panel
        end=date.today()-timedelta(days=3)
        dashboard.end.setDate(QDate.fromString(end.isoformat(),"yyyy-MM-dd"))
        dashboard.period.setCurrentIndex(dashboard.period.findData(14))
        with patch.object(panel,"start_sync") as start_sync:
            dashboard.sync_button.click()
            start_sync.assert_called_once()
            assert panel.dates()==((end-timedelta(days=13)).isoformat(),end.isoformat())
            assert panel.account.text()==dashboard.account.currentData()
            panel.busy(True)
            assert not dashboard.sync_button.isEnabled()
            assert not panel.sync.isEnabled()
            dashboard.sync_button.click()
            start_sync.assert_called_once()
            panel.status.setText("API: перевірка")
            assert dashboard.sync_status.text()=="API: перевірка"
            panel.busy(False)
            assert dashboard.sync_button.isEnabled() and panel.sync.isEnabled()
            panel.export_task=object()
            dashboard.sync_button.click()
            start_sync.assert_called_once()
            panel.export_task=None
    finally:
        page.close()
        db.close()
