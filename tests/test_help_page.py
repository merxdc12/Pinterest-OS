"""Help content and read-only diagnostic smoke tests."""
from pinterest_os.help_page import GUIDES, LESSONS, diagnostics
from pinterest_os.storage import Storage


def test_help_covers_every_main_tab():
    expected = {"FILE", "PIN", "BOARD", "CALENDAR", "PUBLISHING",
                "ANALYTICS", "REPORTS", "TIME", "SETTINGS", "HELP"}
    assert set(GUIDES) == expected
    assert len(LESSONS) >= 5


def test_diagnostics_read_only(tmp_path):
    db = Storage(tmp_path / "help.sqlite3")
    try:
        before = db.conn.total_changes
        result = diagnostics(db)
        assert "SQLite quick_check: ok" in result
        assert "Foreign key violations: 0" in result
        assert "pins:" in result
        assert db.conn.total_changes == before
    finally:
        db.close()


def test_analytics_help_steps_and_checklist_read_only(tmp_path):
    from PyQt6.QtWidgets import QApplication, QTabWidget
    from pinterest_os.help_page import HelpPage
    from pinterest_os.analytics_help import ANALYTICS_GUIDE, ANALYTICS_CHECKLIST
    app = QApplication.instance() or QApplication([])
    db = Storage(tmp_path / "guide.sqlite3")
    before = db.conn.total_changes
    page = HelpPage(db)
    try:
        tabs = page.findChildren(QTabWidget)
        assert any(t.tabText(i) == "АНАЛІТИКА — Pinterest API" for t in tabs for i in range(t.count()))
        assert page.analytics_guide.isReadOnly()
        rendered = page.analytics_guide.toPlainText()
        for name in ("СИНХРОНІЗАЦІЯ (Pinterest API)", "ЗБЕРЕГТИ КЛЮЧІ API", "ОНОВИТИ НАКОПИЧУВАЛЬНИЙ АРКУШ GOOGLE SHEETS", "HTTP 429", "READY"):
            assert name in rendered
        assert GUIDES["ANALYTICS"] == ANALYTICS_GUIDE
        assert page.analytics_check_total == sum(len(tasks) for _, tasks in ANALYTICS_CHECKLIST)
        for check in page.analytics_checkboxes:
            check.setChecked(True)
        assert page.analytics_check_progress.value() == page.analytics_check_total
        page.reset_analytics_checklist()
        assert page.analytics_check_progress.value() == 0
        assert db.conn.total_changes == before
    finally:
        page.close()
        db.close()


def test_pin_import_help_steps_and_checklist_read_only(tmp_path):
    from PyQt6.QtWidgets import QApplication, QTabWidget
    from pinterest_os.help_page import HelpPage
    from pinterest_os.pin_import_help import PIN_IMPORT_GUIDE, PIN_IMPORT_CHECKLIST
    app = QApplication.instance() or QApplication([])
    db = Storage(tmp_path / "pin-import-guide.sqlite3")
    before = db.conn.total_changes
    page = HelpPage(db)
    try:
        assert any(t.tabText(i) == "ПІН — імпорт та синхронізація"
                   for t in page.findChildren(QTabWidget) for i in range(t.count()))
        assert page.pin_import_guide.isReadOnly()
        rendered = page.pin_import_guide.toPlainText()
        for value in ("ОТРИМАТИ ДОШКИ ТА ПІНИ (API)", "ІМПОРТУВАТИ ПЕРЕВІРЕНІ ЗАПИСИ",
                      "App Secret", "Refresh Token", "ВІДКРИТИ ОРИГІНАЛ",
                      "СИНХРОНІЗУВАТИ", "СИНХРОНІЗАЦІЯ (Pinterest API)",
                      "конфліктів назв", "246009198393118417", "HTTP 401"):
            assert value in rendered
        assert page.pin_import_check_total == sum(len(tasks) for _, tasks in PIN_IMPORT_CHECKLIST) == 13
        for check in page.pin_import_checkboxes:
            check.setChecked(True)
        assert page.pin_import_check_progress.value() == 13
        page.reset_pin_import_checklist()
        assert page.pin_import_check_progress.value() == 0
        assert db.conn.total_changes == before
    finally:
        page.close()
        db.close()
