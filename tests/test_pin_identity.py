from pathlib import Path
from pinterest_os.storage import Storage
from pinterest_os import pin_identity as identity,pin_assets as assets,sheets_exchange
import pytest

def test_identity_created_immediately_and_never_reused(tmp_path):
    s=Storage(tmp_path/"id.sqlite3")
    try:
        first=s.create("pins",title="First")
        ident=identity.get(s,first)
        assert ident and identity.display(s,first,"First").endswith(ident)
        s.update("pins",first,title="Renamed")
        assert identity.get(s,first)==ident
        assert sheets_exchange.export_pin_rows_with_ids(s)[0]["pin_id"]==ident
        s.delete_pin(first)
        second=s.create("pins",title="Second")
        assert identity.get(s,second)!=ident
        assert s.conn.execute("SELECT 1 FROM retired_pin_ids WHERE export_id=?",(ident,)).fetchone()
        with pytest.raises(ValueError):
            with s.conn:identity.adopt_imported(s.conn,second,ident)
    finally:s.close()

def test_direct_import_and_independent_version(tmp_path):
    s=Storage(tmp_path/"import.sqlite3")
    try:
        with s.conn:
            pid=s.conn.execute("INSERT INTO pins(title,status,created_at) VALUES('Imported','PUBLISHED','2026-11-27')").lastrowid
        ident=identity.get(s,pid)
        new=s.create_pin_version(pid)
        assert identity.get(s,new)!=ident
        assert identity.get(s,pid)==ident
        with s.conn:
            other=s.conn.execute("INSERT INTO pins(title,created_at) VALUES('Sheet','2026-11-27')").lastrowid
            identity.adopt_imported(s.conn,other,"0999-20261127")
        assert identity.get(s,other)=="0999-20261127"
        latest=s.create("pins",title="Next")
        assert int(identity.get(s,latest).split("-")[0])>=1000
    finally:s.close()

def test_legacy_ids_preserved_and_asset_names(tmp_path):
    s=Storage(tmp_path/"legacy.sqlite3")
    pid=s.create("pins",title="Title")
    ident=identity.get(s,pid)
    with s.conn:s.conn.execute("DROP TRIGGER pin_identity_insert")
    s.close()
    s=Storage(tmp_path/"legacy.sqlite3")
    try:
        assert s.pin_identity_backup and s.pin_identity_backup.exists()
        assert identity.get(s,pid)==ident
        url="https://i.pinimg.com/image.jpg"
        path=assets.save_original(assets.root(s),ident,"Title",url,b"sample","jpg")
        assert path.name=="Title-"+ident+".jpg"
        assert assets.original_path(assets.root(s),ident,"Renamed",url)==path
        assert assets.filename("Title",ident,thumbnail=True)=="Title-thumb-"+ident+".png"
        with pytest.raises(ValueError):assets.filename("Title","../bad")
    finally:s.close()


def test_asset_migration_preserves_identity_and_contents(tmp_path):
    from unittest.mock import patch
    s=Storage(tmp_path/"migration.sqlite3")
    try:
        local=s.create("pins",title="Local")
        imported=s.create("pins",title="Imported",status="PUBLISHED")
        ident=identity.get(s,local)
        remote_id=identity.get(s,imported)
        base=tmp_path/"SSD"/"PINTEREST_PIN"
        base.mkdir(parents=True)
        orig=base/assets.filename("Local",ident)
        orig.write_bytes(b"local image")
        s.save_pin_design(local,'{"version":1}',str(orig))
        legacy=s.path.with_suffix(".assets")
        source=legacy/remote_id/"pinterest-01234567890123456789"
        source.mkdir(parents=True)
        pic=source/assets.filename("Imported",remote_id,"jpg")
        pic.write_bytes(b"remote image")
        thumb=source/assets.filename("Imported",remote_id,thumbnail=True)
        thumb.write_bytes(b"thumb")
        with patch.object(assets,"root",return_value=base):
            copied,updated=assets.migrate_legacy_assets(s)
            assert len(copied)==3 and len(updated)==1
            assert assets.resolve_original(s,ident).read_bytes()==b"local image"
            assert (base/"ORIGINALS"/remote_id/source.name/pic.name).read_bytes()==b"remote image"
            assert (base/"THUMBNAILS"/remote_id/source.name/thumb.name).read_bytes()==b"thumb"
            assert orig.exists() and pic.exists() and thumb.exists()
            assert identity.get(s,local)==ident and identity.get(s,imported)==remote_id
            assert len(assets.migrate_legacy_assets(s)[0])==2
            with pytest.raises(ValueError):
                assets.copy_verified(pic,base/"ORIGINALS"/orig.name)
    finally:s.close()
