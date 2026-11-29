"""Stable-ID file naming for pin originals and derived thumbnails."""
import hashlib
import re
import os
import tempfile
import unicodedata
from pathlib import Path
from .pin_identity import validate

def filename(title,ident,ext="png",thumbnail=False):
    validate(ident)
    if ext not in ("png","jpg","webp"):raise ValueError("Unsupported image format")
    normalized=unicodedata.normalize("NFKD",str(title).strip())
    slug=re.sub(r"[^\w-]+","-",normalized,flags=re.UNICODE)
    slug=re.sub(r"-+","-",slug).strip("-_")[:80].strip("-_")
    slug=slug.encode("utf-8")[:120].decode("utf-8","ignore").strip("-_") or "pin"
    return f"{slug}{'-thumb' if thumbnail else ''}-{ident}.{ext}"

def root(storage):
    """Default workspace on the application SSD; separate assets for other databases."""
    default=Path.home()/".local/share/ITHutir/PinterestOS/pinterest_os.sqlite3"
    if storage.path.resolve()==default.resolve():
        return Path(__file__).resolve().parents[2]/"PINTEREST_PIN"
    return storage.path.with_suffix(".assets")

def ensure_root(storage):
    base=root(storage)
    (base/"ORIGINALS").mkdir(parents=True,exist_ok=True)
    (base/"THUMBNAILS").mkdir(parents=True,exist_ok=True)
    return base

def original_directory(storage):
    return ensure_root(storage)/"ORIGINALS"

def source_dir(base,ident,url="",thumbnail=False):
    validate(ident)
    # Separate a downloaded Pinterest copy from a locally rendered design.
    source="pinterest-"+hashlib.sha256(url.encode()).hexdigest()[:20] if url else "local"
    return Path(base)/("THUMBNAILS" if thumbnail else "ORIGINALS")/ident/source

def original_path(base,ident,title,url):
    directory=source_dir(base,ident,url)
    for ext in ("jpg","png","webp"):
        path=directory/filename(title,ident,ext)
        if path.is_file():return path
    # A changed human-readable title must not break the identity.
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix in (".jpg",".png",".webp") and path.stem.endswith("-"+ident) and not path.stem.endswith("-thumb-"+ident):
                return path
    return None

def atomic_bytes(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".pin-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)

def save_original(base,ident,title,url,data,ext):
    path=source_dir(base,ident,url)/filename(title,ident,ext)
    atomic_bytes(path,data)
    return path

def save_thumbnail(base,ident,title,url,pixmap):
    from PyQt6.QtCore import QBuffer,QIODevice
    buffer=QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap.save(buffer,"PNG"):raise OSError("Thumbnail encoding failed")
    path=source_dir(base,ident,url,thumbnail=True)/filename(title,ident,"png",thumbnail=True)
    atomic_bytes(path,bytes(buffer.data()))
    return path

def resolve_original(storage,ident):
    """Use the canonical ID, never the row number or title, to resolve an image."""
    validate(ident)
    row=storage.conn.execute("""SELECT p.title,d.png_path,r.media_url
       FROM google_pin_export_ids e JOIN pins p ON p.id=e.pin_id
       LEFT JOIN pin_designs d ON d.pin_id=p.id
       LEFT JOIN pinterest_remote_pins r ON r.pin_id=p.id WHERE e.export_id=?""",(ident,)).fetchone()
    if not row:return None
    title,path,url=row
    if path:
        path=Path(path)
        if not path.is_absolute():path=storage.path.parent/path
        if path.is_file():return path.resolve()
    if url:
        return original_path(root(storage),ident,title,url)
    return None

def copy_verified(source,destination):
    source,destination=Path(source),Path(destination)
    data=source.read_bytes()
    if destination.exists():
        if destination.read_bytes()!=data:raise ValueError("Asset collision: "+str(destination))
    else:atomic_bytes(destination,data)
    if destination.read_bytes()!=data:raise OSError("Asset verification failed")
    return destination

def migrate_legacy_assets(storage):
    """Copy verified existing files; never delete a source or replace different bytes."""
    base=ensure_root(storage)
    legacy=storage.path.with_suffix(".assets")
    copied=[]
    rows=storage.conn.execute("""SELECT p.id,e.export_id,p.title,d.png_path,r.media_url
       FROM google_pin_export_ids e JOIN pins p ON p.id=e.pin_id
       LEFT JOIN pin_designs d ON d.pin_id=p.id
       LEFT JOIN pinterest_remote_pins r ON r.pin_id=p.id""").fetchall()
    updates=[]
    for pid,ident,title,path,url in rows:
        validate(ident)
        for source in (legacy/ident).glob("*/*"):
            if source.is_symlink() or not source.is_file():continue
            thumb=source.stem.endswith("-thumb-"+ident)
            if not source.stem.endswith("-"+ident) or source.suffix not in (".png",".jpg",".webp"):continue
            if source.parent.name!="local" and not re.fullmatch(r"pinterest-[a-f0-9]{20}",source.parent.name):continue
            target=base/("THUMBNAILS" if thumb else "ORIGINALS")/ident/source.parent.name/source.name
            copied.append(copy_verified(source,target))
        if path:
            source=Path(path)
            if not source.is_absolute():source=storage.path.parent/source
            if source.is_file() and source.parent.resolve()==base.resolve():
                target=base/"ORIGINALS"/filename(title,ident,source.suffix.lstrip("."))
                copied.append(copy_verified(source,target))
                updates.append((str(target),pid))
    with storage.conn:
        storage.conn.executemany("UPDATE pin_designs SET png_path=? WHERE pin_id=?",updates)
    return copied,updates
