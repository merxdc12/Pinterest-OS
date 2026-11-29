"""Canonical immutable user-facing PIN identity; preserve all existing Sheets IDs."""
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

def validate(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}",value):
        raise ValueError("Некоректний PIN ID: лише латиниця, цифри, дефіс та підкреслення.")
    return value

def backup_before_migration(conn,path):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pins'").fetchone():return None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='pin_identity_insert'").fetchone():return None
    from .workspace import backup_database
    return backup_database(conn,Path(path).with_name(Path(path).name+".pre-pin-identity-"+uuid4().hex[:8]+".sqlite3"))

def migrate(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS google_pin_export_ids (pin_id INTEGER PRIMARY KEY, export_id TEXT NOT NULL UNIQUE)")
    conn.execute("CREATE TABLE IF NOT EXISTS retired_pin_ids (export_id TEXT PRIMARY KEY)")
    conn.execute("CREATE TABLE IF NOT EXISTS pin_identity_sequence (singleton INTEGER PRIMARY KEY CHECK(singleton=1), value INTEGER NOT NULL)")
    for (ident,) in conn.execute("SELECT export_id FROM google_pin_export_ids"):validate(ident)
    # Legacy registry entries without a pin are retired; never attach them to a new pin.
    conn.execute("INSERT OR IGNORE INTO retired_pin_ids SELECT e.export_id FROM google_pin_export_ids e LEFT JOIN pins p ON p.id=e.pin_id WHERE p.id IS NULL")
    conn.execute("DELETE FROM google_pin_export_ids WHERE pin_id NOT IN (SELECT id FROM pins)")
    seq=max([0,*[int(r[0]) for r in conn.execute("SELECT id FROM pins")],
             *[int(x.split("-")[0]) for (x,) in conn.execute("SELECT export_id FROM google_pin_export_ids UNION SELECT export_id FROM retired_pin_ids") if re.fullmatch(r"[0-9]{1,12}-[0-9]{8}",x)]])
    conn.execute("INSERT OR IGNORE INTO pin_identity_sequence VALUES(1,?)",(seq,))
    conn.execute("UPDATE pin_identity_sequence SET value=MAX(value,?) WHERE singleton=1",(seq,))
    for (pid,) in conn.execute("SELECT id FROM pins WHERE id NOT IN (SELECT pin_id FROM google_pin_export_ids)").fetchall():
        conn.execute("UPDATE pin_identity_sequence SET value=value+1 WHERE singleton=1")
        conn.execute("INSERT INTO google_pin_export_ids SELECT ?,printf('%04d-%s',value,strftime('%Y%m%d','now','localtime')) FROM pin_identity_sequence WHERE singleton=1",(pid,))
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pin_identity_insert AFTER INSERT ON pins BEGIN
        UPDATE pin_identity_sequence SET value=value+1 WHERE singleton=1;
        INSERT INTO google_pin_export_ids(pin_id,export_id)
          SELECT NEW.id,printf('%04d-%s',value,strftime('%Y%m%d','now','localtime')) FROM pin_identity_sequence WHERE singleton=1;
        END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pin_identity_delete BEFORE DELETE ON pins BEGIN
        INSERT OR IGNORE INTO retired_pin_ids SELECT export_id FROM google_pin_export_ids WHERE pin_id=OLD.id;
        DELETE FROM google_pin_export_ids WHERE pin_id=OLD.id;
        END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pin_identity_retired_insert BEFORE INSERT ON google_pin_export_ids
        WHEN EXISTS(SELECT 1 FROM retired_pin_ids WHERE export_id=NEW.export_id)
        BEGIN SELECT RAISE(ABORT,'PIN ID retired'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pin_identity_retired_update BEFORE UPDATE OF export_id ON google_pin_export_ids
        WHEN EXISTS(SELECT 1 FROM retired_pin_ids WHERE export_id=NEW.export_id)
        BEGIN SELECT RAISE(ABORT,'PIN ID retired'); END""")

def get(storage,pin_id):
    row=storage.conn.execute("SELECT export_id FROM google_pin_export_ids WHERE pin_id=?",(pin_id,)).fetchone()
    return row[0] if row else ""

def display(storage,pin_id,title):
    ident=get(storage,pin_id)
    return f"{title} — {ident}" if ident else title

def adopt_imported(conn,pin_id,ident):
    """Only for the newly inserted, not-yet-committed Google Sheets row."""
    validate(ident)
    if conn.execute("SELECT 1 FROM retired_pin_ids WHERE export_id=?",(ident,)).fetchone():
        raise ValueError("PIN ID was retired; import cancelled.")
    conn.execute("UPDATE google_pin_export_ids SET export_id=? WHERE pin_id=?",(ident,pin_id))
    if re.fullmatch(r"[0-9]{1,12}-[0-9]{8}",ident):
        conn.execute("UPDATE pin_identity_sequence SET value=MAX(value,?) WHERE singleton=1",(int(ident.split("-")[0]),))
