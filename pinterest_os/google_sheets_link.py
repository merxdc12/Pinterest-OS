"""Strict Google Sheets URL parsing and public CSV preview (no OAuth)."""
from __future__ import annotations

import csv
import io
import re
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request
from urllib.error import HTTPError, URLError

_ID = re.compile(r"^[A-Za-z0-9_-]{20,200}$")
_MAX_BYTES = 20_000_000


def parse_sheet_url(value: str) -> tuple[str, str]:
    """Return (spreadsheet_id, gid). Reject redirects and non-Google hosts."""
    url = urlsplit(value.strip())
    if url.scheme != "https" or url.hostname != "docs.google.com" or url.username or url.password or url.port:
        raise ValueError("Use a Google Sheets URL on https://docs.google.com/")
    match = re.fullmatch(r"/spreadsheets/d/([A-Za-z0-9_-]+)/?(?:edit|view)?/?", url.path)
    if not match or not _ID.fullmatch(match.group(1)):
        raise ValueError("Invalid Google spreadsheet link")
    fragment = parse_qs(url.fragment)
    query = parse_qs(url.query)
    gid = (fragment.get("gid") or query.get("gid") or ["0"])[0]
    if not gid.isdecimal() or len(gid) > 15:
        raise ValueError("Invalid sheet gid")
    return match.group(1), gid


def public_csv_url(value: str) -> str:
    spreadsheet_id, gid = parse_sheet_url(value)
    return f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=csv&gid={gid}"


def read_link_rows(value: str, *, max_rows: int = 10001) -> list[list[str]]:
    """Read a link-shared CSV. Never send user credentials or silently truncate."""
    from urllib.request import build_opener, HTTPRedirectHandler

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            parsed = urlsplit(newurl)
            host = parsed.hostname or ""
            allowed = (host == "docs.google.com" or host == "googleusercontent.com"
                       or host.endswith(".googleusercontent.com"))
            if parsed.scheme != "https" or not allowed or parsed.username or parsed.password:
                raise ValueError("Redirect to untrusted or sign-in host blocked")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    request = Request(public_csv_url(value), headers={"User-Agent": "ITHutir-PinterestOS/1.0"})
    opener = build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=15) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/csv" not in content_type and "application/octet-stream" not in content_type:
                raise ValueError("Google не повернув CSV. Завантажте CSV через відкритий браузер.")
            data = response.read(_MAX_BYTES + 1)
    except HTTPError as exc:
        if exc.code in (401,403):
            raise ValueError("Google не дозволяє пряме читання за посиланням (HTTP %d). Відкрийте аркуш у браузері, завантажте CSV і оберіть файл у програмі." % exc.code) from None
        raise ValueError("Google CSV: HTTP %d." % exc.code) from None
    except (URLError,TimeoutError,OSError):
        raise ValueError("Не вдалося завантажити CSV за посиланням. Перевірте мережу або використайте CSV з браузера.") from None
    if len(data) > _MAX_BYTES:
        raise ValueError("CSV перевищує 20 МБ.")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    if len(rows)>max_rows:raise ValueError("Аркуш перевищує допустиму кількість рядків.")
    return rows

def preview_public_sheet(value: str, *, max_rows: int = 10) -> list[list[str]]:
    return read_link_rows(value)[:max_rows]

def read_csv_file(path, max_rows=10001):
    with open(path,"rb") as stream:data=stream.read(_MAX_BYTES+1)
    if len(data)>_MAX_BYTES:raise ValueError("CSV перевищує 20 МБ.")
    rows=list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    if len(rows)>max_rows:raise ValueError("Забагато рядків CSV.")
    return rows

def pending_pin_rows(remote,local,headers):
    headers=list(headers)
    if remote and list(remote[0])!=headers:
        raise ValueError("Не той аркуш PIN: заголовки не збігаються. Наявні дані не змінено.")
    ids=set()
    for row in remote[1:]:
        if not any(row):continue
        if len(row)!=len(headers) or not str(row[-1]).strip():
            raise ValueError("Рядок без pin_id або неправильна кількість колонок. Потрібна ручна перевірка.")
        ident=str(row[-1]).strip()
        if ident in ids:raise ValueError("Дублікат pin_id в аркуші.")
        ids.add(ident)
    pending=[]
    local_ids=set()
    for row in local:
        ident=str(row["pin_id"]).strip()
        if not ident or ident in local_ids:raise ValueError("Некоректний локальний pin_id.")
        local_ids.add(ident)
        if ident not in ids:pending.append(row)
    return pending

def write_export_csv(path,headers,records,include_headers=True):
    from .sheets_api import safe_cell
    with open(path,"w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        if include_headers:writer.writerow(headers)
        for record in records:writer.writerow([safe_cell(record.get(h,"")) for h in headers])
