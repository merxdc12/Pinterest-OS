"""Editor-link browser exchange. No Google OAuth, cookie extraction or private write API."""
from __future__ import annotations
import csv
import fcntl
import io
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from contextlib import contextmanager
from .google_sheets_link import parse_sheet_url, public_csv_url, pending_pin_rows, write_export_csv

MAX_BYTES=20_000_000
MAX_ROWS=10001
ORIGIN="https://docs.google.com"
APPEND=("Append to current sheet","Додати на поточний аркуш","Додати до поточного аркуша","Dołącz do bieżącego arkusza")
NEW_SHEET=("Insert new sheet(s)","Вставити новий(-і) аркуш(-і)","Вставити нові аркуші","Wstaw nowe arkusze")
IMPORT=("Import","Імпортувати","Імпорт","Importuj")
UPLOAD=("Upload","Додати","Завантажити","Prześlij")
IMPORT_DATA=("Import data","Імпортувати дані","Importuj dane")
CONVERT=("Convert text to numbers, dates, and formulas","Перетворити текст у числа, дати й формули","Перетворювати текст на числа, дати й формули","Konwertuj tekst na liczby, daty i formuły")

def profile_dir():
    path=Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local/share"))/"ITHutir"/"PinterestOS"/"sheets-browser-profile"
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.is_symlink() or path.stat().st_uid!=os.getuid():
        raise ValueError("Некоректний каталог браузера.")
    path.chmod(0o700)
    return path

def chrome_path():
    path=shutil.which("google-chrome") or shutil.which("chromium")
    if not path:raise ValueError("Потрібен Chrome або Chromium.")
    return path

def editor_url(url):
    sid,gid=parse_sheet_url(url)
    return f"{ORIGIN}/spreadsheets/d/{sid}/edit?hl=en#gid={gid}"

@contextmanager
def operation_lock(profile):
    """Prevent a manual launch from racing an automated context in this app."""
    fd=os.open(profile/".ithutir-operation.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError("Триває операція з браузером Google Sheets. Дочекайтеся її завершення.") from None
        yield
    finally:os.close(fd)

def profile_is_open(profile):
    # Never kill, attach to, or remove the lock of a user-owned Chrome session.
    lock=profile/"SingletonLock"
    if lock.is_symlink():
        try:
            pid=os.readlink(lock).rsplit("-",1)[-1]
            proc=Path("/proc")/pid
            if pid.isdecimal() and proc.stat().st_uid==os.getuid() and "chrome" in os.readlink(proc/"exe").casefold():
                return True
        except OSError:pass
    flag=("--user-data-dir="+str(profile)).encode()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():continue
        try:
            if proc.stat().st_uid!=os.getuid():continue
            args=(proc/"cmdline").read_bytes().split(bytes([0]))
            if flag in args and not any(x.startswith(b"--type=") for x in args):
                return True
        except OSError:continue
    return False

def open_profile(url):
    """Independent normal browser; only the user closes its windows."""
    url=editor_url(url)
    profile=profile_dir()
    with operation_lock(profile):
        return subprocess.Popen([chrome_path(),"--user-data-dir="+str(profile),
            "--no-first-run","--new-window",url],stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,start_new_session=True)

class BrowserLoginRequired(ValueError):
    """The browser needs a normal user login; no write was attempted."""

def initial_page(ctx):
    # Persistent Chrome starts with an existing about:blank tab. Reuse it.
    pages=ctx.pages
    if len(pages)==1 and pages[0].url in ("about:blank","chrome://newtab/","chrome://new-tab-page/"):
        return pages[0]
    if not pages:return ctx.new_page()
    # A restored previous browsing session is not ours to close or overwrite.
    return ctx.new_page()

@contextmanager
def browser(url):
    try:from playwright.sync_api import sync_playwright,Error
    except ImportError:raise ValueError("Встановіть requirements-browser.txt для браузерної синхронізації.") from None
    profile=profile_dir()
    login_needed=False
    try:
        with operation_lock(profile):
            if profile_is_open(profile):
                raise ValueError("Відкрите ручне вікно Google Sheets. Збережіть зміни та закрийте його самостійно. Потім запустіть синхронізацію.")
            with sync_playwright() as pw:
                try:
                    # Use Chrome's normal OS-backed credential storage, same as manual Chrome.
                    ctx=pw.chromium.launch_persistent_context(str(profile),executable_path=chrome_path(),
                        headless=False,accept_downloads=True,locale="en-US",timeout=20000,
                        ignore_default_args=["--password-store=basic","--use-mock-keychain"])
                except Error:
                    raise ValueError("Не вдалося запустити автоматичне вікно. Закрийте ручне вікно Google Sheets і повторіть.") from None
                try:
                    page=initial_page(ctx)
                    page.set_default_timeout(12000)
                    page.bring_to_front()
                    try:
                        page.goto(editor_url(url),wait_until="domcontentloaded",timeout=35000)
                    except Error:
                        raise ValueError("Не вдалося відкрити Google Sheets. Перевірте мережу та посилання.") from None
                    if urlsplit(page.url).hostname=="accounts.google.com":
                        login_needed=True
                        raise BrowserLoginRequired("Google вимагає вхід. Запис не розпочато.")
                    assert_target(page,url)
                    yield ctx,page
                finally:ctx.close()
    except BrowserLoginRequired:
        # The automation context has closed and released its lock. Open a normal,
        # detached Chrome window for the user; never close it on a timer.
        if login_needed:
            try:open_profile(url)
            except (OSError,ValueError):
                raise ValueError("Google вимагає вхід. Натисніть ВІДКРИТИ ТАБЛИЦЮ, увійдіть і закрийте вікно самостійно.") from None
            raise ValueError("Google вимагає вхід. Відкрито ручне вікно без таймера. Увійдіть, закрийте його та повторіть експорт.") from None
        raise

def assert_target(page,url):
    try:expected=parse_sheet_url(url);actual=parse_sheet_url(page.url)
    except ValueError:
        raise ValueError("Google відкрив сторінку входу або інший документ. Відкрийте редакторське посилання в браузері синхронізації, увійдіть за потреби, закрийте вікно й повторіть.") from None
    if actual!=expected:raise ValueError("Google відкрив інший аркуш (ID/gid). Запис зупинено.")

def read_snapshot(ctx,url,*,max_rows=MAX_ROWS):
    response=ctx.request.get(public_csv_url(url),timeout=25000,max_redirects=5)
    try:
        if response.status in (401,403):raise ValueError("Браузер не має доступу до CSV. Відкрийте посилання у браузері синхронізації та перевірте доступ.")
        if not response.ok:raise ValueError("Google CSV: HTTP "+str(response.status))
        ct=response.headers.get("content-type","").lower()
        if "text/csv" not in ct and "application/octet-stream" not in ct:
            raise ValueError("Google не повернув CSV. Перевірте доступ до аркуша в браузері.")
        body=response.body()
        if len(body)>MAX_BYTES:raise ValueError("CSV перевищує 20 МБ.")
        rows=list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
        if len(rows)>max_rows:raise ValueError(f"Аркуш перевищує {max_rows-1} записів.")
        return rows
    finally:response.dispose()

def read_rows(url):
    with browser(url) as (ctx,page):
        assert_target(page,url)
        return read_snapshot(ctx,url)

def one_visible(page,labels,timeout=12):
    """Locate exactly one visible UI control by exact text, including picker frames."""
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        matches=[]
        for frame in page.frames:
            for label in labels:
                loc=frame.get_by_text(label,exact=True)
                try:
                    for i in range(min(loc.count(),15)):
                        item=loc.nth(i)
                        if item.is_visible():matches.append(item)
                except Exception:continue
        if len(matches)==1:return matches[0]
        time.sleep(.2)
    raise ValueError("Не знайдено однозначний елемент Google Sheets: "+labels[0]+". Запис не підтверджено.")

DESTINATION_LABELS=("Import location","Призначення імпорту","Lokalizacja importu")
ALL_MODES=(*APPEND,*NEW_SHEET,"Create new spreadsheet","Створити нову електронну таблицю",
    "Replace spreadsheet","Замінити електронну таблицю","Replace current sheet","Замінити поточний аркуш",
    "Replace data at selected cell","Замінити дані з вибраної клітинки")

def menu_item(page,labels,timeout=15):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        candidates=[]
        for frame in page.frames:
            try:
                items=frame.locator('.goog-menuitem:visible')
                for i in range(min(items.count(),100)):
                    item=items.nth(i)
                    if item.inner_text(timeout=1000).strip() in labels:candidates.append(item)
            except Exception:continue
        if len(candidates)==1:return candidates[0]
        time.sleep(.2)
    raise ValueError("Не знайдено однозначний пункт меню: "+labels[0])

def selected_mode_control(page,labels):
    candidates=[]
    for frame in page.frames:
        controls=frame.locator('[role="listbox"].docs-material-gm-labeled-select:visible')
        for i in range(controls.count()):
            item=controls.nth(i)
            label=item.locator('.docs-material-gm-labeled-select-label')
            caption=item.locator('.docs-material-gm-labeled-select-caption')
            if label.count()==1 and caption.count()==1 and label.inner_text().strip() in DESTINATION_LABELS:
                if caption.inner_text().strip() in labels and item.get_attribute("aria-expanded")=="false":
                    candidates.append(item)
    if len(candidates)!=1:raise ValueError("Не підтверджено безпечний режим імпорту. Запис зупинено.")
    return candidates[0]

def select_import_mode(page,labels):
    page.locator('[role="listbox"].docs-material-gm-labeled-select:visible').first.wait_for(state="visible",timeout=25000)
    current=selected_mode_control(page,ALL_MODES)
    if current.locator('.docs-material-gm-labeled-select-caption').inner_text().strip() not in labels:
        current.click()
        menu_item(page,labels).click()
    return selected_mode_control(page,labels)

def import_csv_ui(page,url,path,mode):
    assert_target(page,url)
    page.locator("#docs-file-menu").wait_for(state="visible",timeout=25000)
    page.locator("#docs-file-menu").click()
    menu_item(page,IMPORT).click()
    one_visible(page,UPLOAD,timeout=20).click()
    # Picker provides a standard browser file input. Never choose files outside the prepared CSV.
    deadline=time.monotonic()+20
    uploaded=False
    while time.monotonic()<deadline:
        inputs=[]
        for frame in page.frames:
            loc=frame.locator('input[type="file"]')
            try:
                if loc.count()==1:inputs.append(loc)
            except Exception:pass
        if len(inputs)==1:
            inputs[0].set_input_files(str(path));uploaded=True;break
        time.sleep(.3)
    if not uploaded:raise ValueError("Не знайдено поле завантаження CSV. Google не змінено.")
    select_import_mode(page,mode)
    # Explicitly turn off text-to-formula/date/number conversion; fail closed if unconfirmed.
    checkbox=None
    for frame in page.frames:
        dialog=frame.locator('[role="dialog"]:visible')
        for i in range(dialog.count()):
            d=dialog.nth(i)
            if any(label in d.inner_text() for label in CONVERT):
                candidate=d.locator('[role="checkbox"].docs-material-gm-labeled-checkbox-checkbox:visible')
                if candidate.count()==1:checkbox=candidate
    if checkbox is None:raise ValueError("Не вдалося підтвердити вимкнення перетворення формул. Запис зупинено.")
    state=checkbox.get_attribute("aria-checked")
    if state is None:
        try:state="true" if checkbox.is_checked() else "false"
        except Exception:raise ValueError("Невідомий стан перетворення формул.")
    if state=="true":
        checkbox.focus()
        checkbox.press("Space")
    state=checkbox.get_attribute("aria-checked")
    if state is None:state="true" if checkbox.is_checked() else "false"
    if state!="false":raise ValueError("Перетворення формул не вимкнено. Запис зупинено.")
    # Re-check selected mode and document immediately before the only mutating click.
    selected_mode_control(page,mode)
    assert_target(page,url)
    one_visible(page,IMPORT_DATA).click()

def verify_append(before,after,headers,pending):
    if not after or list(after[0])!=list(headers):return False
    if before and after[:len(before)]!=before:return False
    ids=[str(row[-1]).strip() for row in after[1:] if any(row) and len(row)==len(headers)]
    if len(ids)!=len(set(ids)):return False
    from .sheets_api import safe_cell
    expected=[[str(safe_cell(r.get(h,""))) for h in headers] for r in pending]
    tail=after[max(1,len(before)):]
    return tail==expected and len(after)==max(1,len(before))+len(pending)

def append_pins(url,headers,local):
    with browser(url) as (ctx,page):
        assert_target(page,url)
        before=read_snapshot(ctx,url)
        pending=pending_pin_rows(before,local,headers)
        if not pending:return 0,len(local)
        with tempfile.TemporaryDirectory(prefix="ithutir-sheets-") as tmp:
            path=Path(tmp)/"Pinterest_new_pins.csv"
            write_export_csv(path,headers,pending,include_headers=not bool(before))
            # Re-read immediately before presenting the append dialog.
            if read_snapshot(ctx,url)!=before:raise ValueError("Аркуш змінився під час перевірки. Повторіть синхронізацію.")
            import_csv_ui(page,url,path,APPEND)
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                try:
                    after=read_snapshot(ctx,url)
                    if verify_append(before,after,headers,pending):return len(pending),len(local)-len(pending)
                except ValueError:pass
                time.sleep(2)
        raise ValueError("Запис не підтверджено повторним читанням. Не повторюйте автоматично; спочатку перевірте аркуш.")

def create_analytics_sheet(url,title,headers,records):
    if not records or len(records)>10000:
        raise ValueError("Потрібно від 1 до 10 000 записів аналітики.")
    if not title.startswith("Pinterest_API_") or not title.replace("_","").replace("-","").isalnum():
        raise ValueError("Некоректна назва аркуша.")
    sid,old_gid=parse_sheet_url(url)
    from .sheets_api import safe_cell
    expected=[list(headers)]+[[str(safe_cell(row.get(h,""))) for h in headers] for row in records]
    with browser(url) as (ctx,page):
        assert_target(page,url)
        # Confirm the source is readable before any mutation.
        read_snapshot(ctx,url)
        with tempfile.TemporaryDirectory(prefix="ithutir-sheets-") as tmp:
            path=Path(tmp)/(title+".csv")
            write_export_csv(path,headers,records)
            import_csv_ui(page,url,path,NEW_SHEET)
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                try:
                    actual_sid,gid=parse_sheet_url(page.url)
                    if actual_sid==sid and gid!=old_gid:
                        current=f"{ORIGIN}/spreadsheets/d/{sid}/edit#gid={gid}"
                        if read_snapshot(ctx,current)==expected:return len(records)
                    else:
                        tab=page.get_by_text(title,exact=True)
                        if tab.count()==1 and tab.is_visible():tab.click()
                except Exception:pass
                time.sleep(2)
    raise ValueError("Створення аркуша не підтверджено читанням. Перевірте таблицю перед повтором.")

def append_analytics(url,records):
    """Append only new daily keys and changed versions to one configured ledger."""
    from . import analytics_journal as journal
    from .pinterest_api_analytics import FIELDS
    if not records:raise ValueError("Немає даних аналітики для експорту.")
    with browser(url) as (ctx,page):
        assert_target(page,url)
        before=read_snapshot(ctx,url,max_rows=100001)
        pending,new,changed,skipped=journal.plan(before,records)
        if not pending:return new,changed,skipped
        if len(pending)>10000 or len(before)+len(pending)>100001:
            raise ValueError("Ліміт накопичувального аркуша: 100 000 записів; до 10 000 за операцію.")
        with tempfile.TemporaryDirectory(prefix="ithutir-analytics-") as tmp:
            path=Path(tmp)/"Pinterest_API_append.csv"
            write_export_csv(path,FIELDS,pending,include_headers=not bool(before))
            if read_snapshot(ctx,url,max_rows=100001)!=before:
                raise ValueError("Аркуш змінився під час перевірки. Повторіть синхронізацію.")
            import_csv_ui(page,url,path,APPEND)
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                try:
                    after=read_snapshot(ctx,url,max_rows=100001)
                    if journal.verify(before,after,pending):return new,changed,skipped
                except ValueError:pass
                time.sleep(2)
    raise ValueError("Запис аналітики не підтверджено. Перевірте аркуш перед повтором.")
