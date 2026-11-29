"""Read-only thumbnail rendering for the local Google Sheets staging table."""
from collections import OrderedDict, deque
from . import pin_assets
from urllib.parse import urlsplit
from PyQt6.QtCore import QObject, QUrl, Qt, QSize, QBuffer, QIODevice, QTimer
from PyQt6.QtGui import QImageReader, QPixmap, QIcon
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PyQt6.QtWidgets import QTableWidgetItem

SIZE=QSize(44,66)
MAX_BYTES=8*1024*1024
MAX_PIXELS=24_000_000
MAX_CACHE=256

def allowed_url(url):
    try:
        p=urlsplit(url)
        return bool(p.scheme=="https" and p.hostname=="i.pinimg.com" and p.port in (None,443)
                    and not p.username and not p.password and p.path and not p.fragment)
    except (TypeError,ValueError):
        return False

def sources(storage):
    return {key:(path or "",url or "") for key,path,url in storage.conn.execute(
        """SELECT e.export_id,d.png_path,r.media_url
        FROM google_pin_export_ids e JOIN pins p ON p.id=e.pin_id
        LEFT JOIN pin_designs d ON d.pin_id=p.id
        LEFT JOIN pinterest_remote_pins r ON r.pin_id=p.id""")}

def scaled_image(reader):
    size=reader.size()
    if not size.isValid() or size.width()*size.height()>MAX_PIXELS:
        return QPixmap()
    reader.setScaledSize(size.scaled(SIZE,Qt.AspectRatioMode.KeepAspectRatio))
    image=reader.read()
    return QPixmap.fromImage(image) if not image.isNull() else QPixmap()

def local_image(path):
    if not path:return QPixmap()
    return scaled_image(QImageReader(path))

class ThumbnailLoader(QObject):
    """Fetch only owned pins' public CDN images, asynchronously, with bounded cache."""
    def __init__(self,table):
        super().__init__(table)
        self.table=table
        self.network=QNetworkAccessManager(self)
        self.cache=OrderedDict()
        self.queue=deque()
        self.active={}
        self.wanted={}
        self.column=-1
        self.generation=0


    def cancel(self,*_):
        self.generation+=1
        self.queue.clear()
        self.wanted.clear()
        for reply in list(self.active):
            reply.readyRead.disconnect()
            reply.finished.disconnect()
            self.active.pop(reply,None)
            reply.abort();reply.deleteLater()

    def populate(self,rows,lookup,column,asset_root=None,titles=None):
        self.generation+=1
        self.queue.clear()
        self.wanted.clear()
        self.column=column
        self.asset_root=asset_root
        self.titles=titles or {}
        for index,row in enumerate(rows):
            key=str(row.get("pin_id",""))
            path,url=lookup.get(key,("",""))
            item=QTableWidgetItem("—")
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item.setData(Qt.ItemDataRole.UserRole,key)
            item.setToolTip("Зображення недоступне")
            self.table.setItem(index,column,item)
            image=local_image(path)
            if not image.isNull():
                self.persist_thumbnail(key,"",image)
                self.paint(index,key,image,"Локальне PNG")
            elif allowed_url(url):
                cached_path=None
                if self.asset_root and key in self.titles:
                    cached_path=pin_assets.original_path(self.asset_root,key,self.titles[key],url)
                cached=local_image(str(cached_path)) if cached_path else QPixmap()
                if not cached.isNull():
                    self.persist_thumbnail(key,url,cached)
                    self.paint(index,key,cached,"Збережена копія Pinterest")
                elif url in self.cache and not self.asset_root:
                    image=self.cache[url]
                    self.cache.move_to_end(url)
                    self.paint(index,key,image,"Pinterest")
                else:
                    self.wanted.setdefault(url,[]).append((index,key))
                    item.setText("…")
                    item.setToolTip("Завантаження Pinterest")
                    if url not in self.queue and url not in self.active.values():self.queue.append(url)
        self.pump()

    def persist_thumbnail(self,key,url,image):
        if self.asset_root and key in self.titles and not image.isNull():
            try:pin_assets.save_thumbnail(self.asset_root,key,self.titles[key],url,image)
            except (OSError,ValueError):pass

    def paint(self,index,key,image,source):
        item=self.table.item(index,self.column)
        if item is None or item.data(Qt.ItemDataRole.UserRole)!=key:return
        if image.isNull():
            item.setText("—");item.setToolTip("Зображення недоступне");return
        item.setText("")
        item.setIcon(QIcon(image))
        item.setData(Qt.ItemDataRole.DecorationRole,image)
        item.setToolTip(source)

    def pump(self):
        while self.queue and len(self.active)<4:
            url=self.queue.popleft()
            if url not in self.wanted:continue
            request=QNetworkRequest(QUrl(url))
            request.setTransferTimeout(12000)
            request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                 QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
            request.setRawHeader(b"Accept",b"image/jpeg,image/png,image/webp")
            reply=self.network.get(request)
            self.active[reply]=url
            data=bytearray()
            def receive(reply=reply,data=data):
                if reply not in self.active:return
                chunk=bytes(reply.readAll())
                if len(data)+len(chunk)>MAX_BYTES:
                    reply.setProperty("oversize",True);reply.abort();return
                data.extend(chunk)
            def finish(reply=reply,data=data,url=url,receive=receive):
                receive()
                if self.active.pop(reply,None) is None:return
                image=QPixmap();extension=None
                if (reply.error()==reply.NetworkError.NoError and not reply.property("oversize")
                    and reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)==200
                    and str(reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader) or "").split(";")[0].lower()
                         in ("image/jpeg","image/png","image/webp")):
                    buffer=QBuffer()
                    buffer.setData(bytes(data));buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                    reader=QImageReader(buffer)
                    extension={b"jpeg":"jpg",b"jpg":"jpg",b"png":"png",b"webp":"webp"}.get(bytes(reader.format()).lower())
                    image=scaled_image(reader) if extension else QPixmap()
                reply.deleteLater()
                if not image.isNull():
                    self.cache[url]=image
                    self.cache.move_to_end(url)
                    while len(self.cache)>MAX_CACHE:self.cache.popitem(last=False)
                for index,key in self.wanted.pop(url,[]):
                    if self.asset_root and key in self.titles and not image.isNull() and extension:
                        try:pin_assets.save_original(self.asset_root,key,self.titles[key],url,bytes(data),extension)
                        except (OSError,ValueError):pass
                        self.persist_thumbnail(key,url,image)
                    self.paint(index,key,image,"Pinterest")
                QTimer.singleShot(0,self.pump)
            reply.readyRead.connect(receive)
            reply.finished.connect(finish)
