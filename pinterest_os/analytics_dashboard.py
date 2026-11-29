"""Qt dashboard, no plotting dependencies or new network calls."""
from datetime import datetime,timezone,timedelta
from PyQt6.QtCore import Qt,QDate,QPointF,QRectF
from PyQt6.QtGui import QColor,QPainter,QPen,QFont
from PyQt6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QComboBox,QDateEdit,QFrame,QSizePolicy)
from . import analytics_dashboard_data as data

COLORS=("#30C985","#E4B84E","#6FA9F4")

def label(text="",bold=False):
    w=QLabel(text);w.setTextFormat(Qt.TextFormat.PlainText);w.setWordWrap(True)
    if bold:
        font=w.font();font.setBold(True);w.setFont(font)
    return w

def heading(text):
    w=label(text,True);f=w.font();f.setPointSize(f.pointSize()+2);w.setFont(f)
    return w

class Trend(QWidget):
    def __init__(self,index):
        super().__init__();self.index=index;self.rows=[]
        self.setMinimumHeight(180);self.setMinimumWidth(220)
    def set_rows(self,rows):
        self.rows=rows;self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fg=self.palette().color(self.foregroundRole())
        p.setPen(fg)
        p.drawText(8,18,data.LABELS[self.index])
        points=[(d,v[self.index] if v is not None else None) for d,v in self.rows]
        valid=[v for d,v in points if v is not None]
        if not valid:
            p.drawText(self.rect().adjusted(6,26,-6,-8),Qt.AlignmentFlag.AlignCenter,"Немає повних READY");p.end();return
        r=self.rect().adjusted(48,30,-12,-29)
        if r.width()<20 or r.height()<20:p.end();return
        maximum=max(valid) or 1
        for fraction in (0,.5,1):
            y=r.bottom()-round(fraction*r.height())
            p.setPen(QPen(fg,1,Qt.PenStyle.DotLine))
            p.drawLine(r.left(),y,r.right(),y)
            p.setPen(fg)
            p.drawText(QRectF(0,y-9,44,18),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,f"{maximum*fraction:.0f}")
        last=None
        for idx,(day,value) in enumerate(points):
            if value is None:last=None;continue
            x=r.left()+idx*r.width()/max(1,len(points)-1)
            y=r.bottom()-value*r.height()/maximum
            pt=QPointF(x,y)
            p.setPen(QPen(QColor(COLORS[self.index]),2))
            if last is not None:p.drawLine(last,pt)
            p.setBrush(QColor(COLORS[self.index]));p.drawEllipse(pt,2.8,2.8)
            last=pt
        p.setPen(fg);p.drawText(r.left(),self.height()-8,points[0][0][5:])
        p.drawText(r.right()-38,self.height()-8,points[-1][0][5:])
        p.end()

class Ranking(QWidget):
    def __init__(self):
        super().__init__();self.rows=[];self.index=2
        self.setMinimumHeight(300);self.setMinimumWidth(270)
    def set_rows(self,rows,index):
        self.rows=data.ranked(rows,index);self.index=index
        self.setMinimumHeight(max(100,len(self.rows)*38+22));self.update()
        self.setToolTip("\n".join(f"{r['label']} — {data.fmt(r['values'][index])} | READY {r['ready']}/{r['received']}" for r in self.rows))
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fg=self.palette().color(self.foregroundRole());p.setPen(fg)
        if not self.rows:
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"Немає повних даних");p.end();return
        maximum=max(r["values"][self.index] for r in self.rows) or 1
        width=max(1,self.width()-18)
        for idx,row in enumerate(self.rows):
            y=idx*38+6
            v=row["values"][self.index];value=data.fmt(v)
            value_width=p.fontMetrics().horizontalAdvance(value)+10
            name=p.fontMetrics().elidedText(row["label"],Qt.TextElideMode.ElideRight,max(10,width-value_width-6))
            p.setPen(fg);p.drawText(8,y+13,name)
            p.drawText(QRectF(8,y,width,18),Qt.AlignmentFlag.AlignRight,value)
            p.setPen(Qt.PenStyle.NoPen)
            track=QColor(fg);track.setAlpha(30);p.setBrush(track)
            p.drawRoundedRect(QRectF(8,y+20,width,10),4,4)
            if v:
                p.setBrush(QColor(COLORS[self.index]));p.drawRoundedRect(QRectF(8,y+20,max(2,width*v/maximum),10),4,4)
        p.end()

class Compare(QWidget):
    def __init__(self):
        super().__init__();self.data=None;self.setMinimumHeight(138)
    def set_data(self,value):self.data=value;self.update()
    def paintEvent(self,event):
        p=QPainter(self);fg=self.palette().color(self.foregroundRole());p.setPen(fg)
        if not self.data or not self.data["matched"]:
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"Немає зіставних днів попереднього періоду");p.end();return
        label_width=min(128,max(80,self.width()//3));available=max(1,self.width()-label_width-70)
        for idx,(a,b) in enumerate(zip(self.data["comparable_current"],self.data["comparable_previous"])):
            y=idx*42+5;maximum=max(a,b,1)
            p.setPen(fg);p.drawText(4,y+19,data.LABELS[idx])
            for offset,value,color in ((0,a,COLORS[idx]),(18,b,"#78848D")):
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(color))
                if value:p.drawRect(QRectF(label_width,y+offset,available*value/maximum,11))
                p.setPen(fg);p.drawText(label_width+available+5,y+offset+11,data.fmt(value))
        p.end()

class Dashboard(QWidget):
    def __init__(self,storage,parent=None):
        super().__init__(parent);self.storage=storage;self.snapshot=None
        root=QVBoxLayout(self);root.setSpacing(10)
        root.addWidget(heading("PINTEREST — ВІЗУАЛЬНА АНАЛІТИКА"))
        root.addWidget(label("Джерело: збережені дані Pinterest API. Акаунт окремо від суми пінів. ОНОВИТИ читає локальні дані. СИНХРОНІЗАЦІЯ отримує нові дані Pinterest API."))
        controls=QHBoxLayout()
        self.account=QComboBox();self.account.setEditable(False)
        controls.addWidget(label("Акаунт"));controls.addWidget(self.account)
        self.period=QComboBox()
        for days in (7,14,30,90):self.period.addItem(f"{days} днів",days)
        self.period.setCurrentIndex(2);controls.addWidget(self.period)
        controls.addWidget(label("До"))
        self.end=QDateEdit();self.end.setCalendarPopup(True);self.end.setDisplayFormat("yyyy-MM-dd")
        yesterday=datetime.now(timezone.utc).date()-timedelta(days=1)
        self.end.setMaximumDate(QDate(yesterday.year,yesterday.month,yesterday.day));self.end.setDate(self.end.maximumDate())
        controls.addWidget(self.end)
        refresh=QPushButton("ОНОВИТИ");refresh.clicked.connect(self.refresh);controls.addWidget(refresh)
        latest=QPushButton("ОСТАННІ ДАНІ");latest.clicked.connect(self.latest);controls.addWidget(latest)
        root.addLayout(controls)
        self.sync_button=QPushButton("СИНХРОНІЗАЦІЯ (Pinterest API)")
        self.sync_button.setToolTip("Отримати статистику за вибраний період; використовується чинне підключення Pinterest API.")
        root.addWidget(self.sync_button)
        self.sync_status=label("Готово до синхронізації.");root.addWidget(self.sync_status)
        from .busy_operation import BusyIndicator
        self.sync_busy=BusyIndicator();root.addWidget(self.sync_busy)
        self.coverage=label();root.addWidget(self.coverage)
        kpis=QGridLayout();self.kpis=[]
        for idx,name in enumerate((*data.LABELS,"CTR вихідних кліків","Save rate")):
            frame=QFrame();frame.setObjectName("Card");layout=QVBoxLayout(frame)
            layout.addWidget(label(name));value=label("—",True);font=value.font();font.setPointSize(font.pointSize()+9);value.setFont(font)
            layout.addWidget(value);detail=label();layout.addWidget(detail)
            self.kpis.append((value,detail));kpis.addWidget(frame,0,idx)
        root.addLayout(kpis)
        root.addWidget(heading("Динаміка за днями"))
        root.addWidget(label("Розриви ліній — відсутні або неповні дані. Нуль — підтверджене значення."))
        chart_row=QHBoxLayout();self.trends=[]
        for i in range(3):
            chart=Trend(i);self.trends.append(chart);chart_row.addWidget(chart,1)
        root.addLayout(chart_row)
        root.addWidget(heading("Порівняння з попереднім рівним періодом"))
        self.comparison_note=label();root.addWidget(self.comparison_note)
        self.compare=Compare();root.addWidget(self.compare)
        ranking_controls=QHBoxLayout();ranking_controls.addWidget(heading("Рейтинг за показником"))
        self.metric=QComboBox()
        for idx,name in enumerate(data.LABELS):self.metric.addItem(name,idx)
        self.metric.setCurrentIndex(2);ranking_controls.addWidget(self.metric);ranking_controls.addStretch()
        root.addLayout(ranking_controls)
        root.addWidget(label("Топ-8 за доступними повними записами пінів. Часткове покриття може змінити рейтинг. Не додавайте суми до акаунта."))
        rankings=QHBoxLayout()
        self.pin_rank=Ranking();self.board_rank=Ranking()
        for name,chart in (("Піни",self.pin_rank),("Дошки",self.board_rank)):
            col=QVBoxLayout();col.addWidget(heading(name));col.addWidget(chart);col.addStretch();rankings.addLayout(col,1)
        root.addLayout(rankings)
        root.addWidget(heading("Наступні дії — гіпотези для перевірки"))
        self.actions=label();root.addWidget(self.actions)
        self.account.currentIndexChanged.connect(self.refresh);self.period.currentIndexChanged.connect(self.refresh)
        self.end.dateChanged.connect(self.refresh);self.metric.currentIndexChanged.connect(self.refresh_rankings)
        self.reload_accounts()
        self.refresh()
    def sync_busy_changed(self,on):
        for widget in (self.sync_button,self.account,self.period,self.end):
            widget.setEnabled(not on)
        if on:self.sync_busy.begin("Синхронізація / експорт аналітики…")
        else:self.sync_busy.end()

    def sync_status_changed(self,message):
        self.sync_status.setText(message)

    def reload_accounts(self):
        old=self.account.currentData()
        accounts=[r[0] for r in self.storage.conn.execute("SELECT DISTINCT account FROM pinterest_api_daily ORDER BY account")]
        from PyQt6.QtCore import QSettings
        configured=QSettings("ITHutir","PinterestOS").value("pinterest/account","ithutir",str)
        if configured not in accounts:accounts.append(configured)
        self.account.blockSignals(True);self.account.clear()
        for name in accounts:self.account.addItem(name,name)
        self.account.setCurrentIndex(max(0,self.account.findData(old or configured)));self.account.blockSignals(False)
    def set_storage(self,storage):
        self.storage=storage;self.reload_accounts();self.refresh()
    def latest(self):
        row=self.storage.conn.execute("SELECT MAX(date) FROM pinterest_api_daily WHERE account=? AND scope='ACCOUNT'",(self.account.currentData(),)).fetchone()
        if row and row[0]:self.end.setDate(QDate.fromString(row[0],"yyyy-MM-dd"))
        self.refresh()
    def refresh_rankings(self,*_):
        d=self.snapshot or {};index=self.metric.currentData()
        self.pin_rank.set_rows(d.get("pins",[]),index);self.board_rank.set_rows(d.get("boards",[]),index)
    def refresh(self,*_):
        try:
            end=self.end.date().toString("yyyy-MM-dd")
            start=self.end.date().addDays(1-self.period.currentData()).toString("yyyy-MM-dd")
            d=data.snapshot(self.storage,self.account.currentData(),start,end)
        except (ValueError,TypeError):
            self.coverage.setText("Некоректний період або акаунт.");return
        self.snapshot=d
        self.coverage.setText(f"{start} — {end} | Повні READY: {d['ready']}/{d['days']} днів | Відсутні/неповні: {d['days']-d['ready']}")
        for idx,(w,detail) in enumerate(self.kpis):
            value=d["totals"][idx] if idx<3 else d["ctr"] if idx==3 else d["save_rate"]
            w.setText(data.fmt(value) if idx<3 else "—" if value is None else f"{value:.2f}%")
            delta=d["delta"][idx] if idx<3 else None
            detail.setText(f"{delta:+.1f}% · {d['matched']} зіставних днів" if delta is not None else "Δ невідомо / база 0" if idx<3 else "За повними днями READY")
        for chart in self.trends:chart.set_rows(d["daily"])
        self.comparison_note.setText(f"Попередній: {d['prev_start']} — {d['prev_end']} | READY {d['previous_ready']}/{d['days']} | Пар днів: {d['matched']}/{d['days']}. Кольоровий — поточний, сірий — попередній; шкала окрема для кожної метрики.")
        self.compare.set_data(d);self.refresh_rankings()
        self.actions.setText("\n\n".join("• "+a for a in data.next_steps(d)))
