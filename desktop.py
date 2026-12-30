import themes, icons
from urllib.parse import quote
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QColorDialog
from PySide6.QtCore import QSize
import sys
import base64
import ctypes
from pathlib import Path
from PySide6.QtCore import Qt, QObject, Signal, QTimer
from PySide6.QtGui import QFontDatabase, QPixmap, QIcon, QPainter, QColor, QFont
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QLineEdit,
    QTextEdit, QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea, QFileDialog, QFrame)
import wardrobe as db
import auth

CATS = db.CATEGORIES.split(', ')
EN = ['Tops','Bottoms','Dresses','Outerwear','Shoes','Accessories','Other']
PREF = db.HOME_DIR / 'language.txt'
CSS = """
QWidget {background: #0a0c10;color:#eef0f2;font:14px 'Golos Text'}
QLabel {background:transparent}
QLabel#brand {font: 21px 'Oswald';letter-spacing:1px}
QLabel#title {font: 58px 'Oswald';letter-spacing:-1px}
QLabel#meta {color:#adb1ba;font-size:12px;letter-spacing:1px}
QLabel#alert {color:#ff8190}
QPushButton {background:#171b22;border:1px solid #33373d;border-radius:19px;padding:0 17px;height:38px}
QPushButton:hover {background:#292d35;border-color:#81858d}
QPushButton:disabled {color:#85878c}
QPushButton#red,QPushButton#selected {background:#d5283f;border:1px solid #d5283f;border-radius:19px;color:white}
QPushButton#red:hover,QPushButton#selected:hover {background:#ed344c}
QPushButton#nav,QPushButton#current {background:transparent;border:none;border-radius:0;color:#aaadb4;font-size:12px;letter-spacing:1px;padding:0 6px}
QPushButton#current {border-bottom:2px solid #d5283f;color:white}
QPushButton#nav:hover {color:white}
QFrame#switch {border:1px solid #383b42;border-radius:20px}
QPushButton#lang,QPushButton#chosen {border:none;border-radius:15px;padding:0 10px;background:transparent;font-size:12px}
QPushButton#chosen {background:#d5283f}
QLineEdit,QTextEdit {background:#14181e;border:1px solid #30343c;border-radius:16px;padding:10px 15px;selection-background-color:#d5283f}
QLineEdit:focus,QTextEdit:focus {border-color:#d5283f}
QScrollArea {border:none}
QScrollBar:vertical {background:#101217;width:7px}
QScrollBar::handle:vertical {background:#464a51;border-radius:3px;min-height:25px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QPushButton#photo {background:#12161d;border-radius:16px;border:1px solid #292e36;padding:0}
QPushButton#photo:hover {border-color:#d5283f}
"""


def row(layout):
    line=QHBoxLayout()
    line.setSpacing(10)
    layout.addLayout(line)
    return line


def label(layout,text,kind=''):
    widget=QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(kind)
    widget.setWordWrap(True)
    layout.addWidget(widget)
    return widget


def button(layout,text,fn,kind=''):
    b=QPushButton(text.replace('&','&&'))
    b.setObjectName(kind)
    b.setFixedHeight(30 if kind in ('lang','chosen') else 40)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False:fn())
    layout.addWidget(b)
    return b


def thumbnail(raw,width,height):
    src=QPixmap()
    src.loadFromData(raw)
    result=QPixmap(width,height)
    result.fill(Qt.transparent)
    painter=QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor('#15191f'))
    painter.drawRoundedRect(result.rect(),16,16)
    scaled=src.scaled(width-16,height-16,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    painter.drawPixmap((width-scaled.width())//2,(height-scaled.height())//2,scaled)
    painter.end()
    return result


class Window(QWidget):
    done=Signal(object,object,object)
    paired=Signal(int,str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle('Clothpicker')
        self.resize(1180,790)
        self.setMinimumSize(950,680)
        self.ru=PREF.exists() and PREF.read_text()=='ru'
        self.pref=db.HOME_DIR/'colors.txt'
        self.bg,self.accent=next(iter(themes.PRESETS.values()))
        if self.pref.exists():
            pair=self.pref.read_text().split()
            if len(pair)==2 and all(QColor.isValidColor(v) for v in pair):
                self.bg,self.accent=pair
        self.apply_colors()
        self.market_file=db.HOME_DIR/'region.txt'
        self.region='US' if self.market_file.exists() and self.market_file.read_text()=='US' else 'RU'
        self.shop_query=''
        self.shop_reason=''
        self.shop_photo=None
        self.page='wardrobe'
        self.search=''
        self.category=''
        self.draft={}
        self.prompt=''
        self.busy=False
        self.layout_root=QVBoxLayout(self)
        self.layout_root.setContentsMargins(34,20,34,16)
        self.pair_id=0
        self.stop_pair=None
        self.paired.connect(self.pair_done)
        self.done.connect(self.completed)
        self.account_name=auth.account_name()
        self.connected=bool(self.account_name)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.check_login)
        self.timer.start(1500)
        self.draw()

    def t(self,en,ru):
        return ru if self.ru else en

    def cat(self,c):
        return c if self.ru or c not in CATS else EN[CATS.index(c)]

    def check_login(self):
        if self.busy:
            return
        name=auth.account_name()
        if name!=self.account_name:
            self.account_name=name
            self.connected=bool(name)
            self.draw()

    def language(self,ru):
        self.ru=ru
        PREF.write_text('ru' if ru else 'en')
        self.draw()

    def go(self,page):
        self.page=page
        self.search=''
        self.category=''
        self.draw()

    def cancel_pair(self):
        self.pair_id+=1
        if self.stop_pair:
            self.stop_pair()
            self.stop_pair=None

    def closeEvent(self,event):
        self.cancel_pair()
        super().closeEvent(event)

    def pair_done(self,number,status):
        if number!=self.pair_id:
            return
        self.draw()
        t=self.t
        self.message.setText({
            'ok':t('Synced. Open Wardrobe to see your clothes.','Готово. Откройте гардероб для просмотра вещей.'),
            'expired':t('Code expired. Try again.','Код истёк. Повторите попытку.'),
            'account':t('Sign in with the same account.','Войдите в один аккаунт на обоих устройствах.'),
        }.get(status,t('Sync failed. Try again.','Ошибка синхронизации. Попробуйте снова.')))

    def pair(self):
        import sync, qrcode, io
        self.cancel_pair()
        number=self.pair_id
        try:
            link,self.stop_pair=sync.start(lambda status:self.paired.emit(number,status))
            buf=io.BytesIO()
            qrcode.make(link).save(buf,format='PNG')
            pix=QPixmap()
            pix.loadFromData(buf.getvalue())
            self.code.setPixmap(pix.scaled(260,260,Qt.KeepAspectRatio,Qt.FastTransformation))
            self.code.show()
        except Exception:
            self.cancel_pair()
            self.message.setText(self.t('Check Wi-Fi and sign in again.','Проверьте Wi-Fi и войдите повторно.'))

    def draw(self):
        self.cancel_pair()
        t=self.t
        if self.layout_root.count():
            old=self.layout_root.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.body=QWidget()
        self.layout_root.addWidget(self.body)
        main=QVBoxLayout(self.body)
        main.setContentsMargins(0,0,0,0)
        main.setSpacing(16)
        top=row(main)
        brand=label(top,'CLOTHPICKER','brand')
        brand.setFixedWidth(185)
        top.addStretch()
        tabs={'wardrobe':t('Wardrobe','Гардероб'),'looks':t('Looks','Образы'),
              'edit':t('Item','Вещь') if self.draft.get('id') else t('Add item','Добавить'),
              'style':t('Stylist','Стилист'),'shop':t('Shop','Покупки'),'account':'ChatGPT'}
        if self.page=='detail':
            tabs['looks']=t('Looks','Образы')
        for key,title in list(tabs.items()):
            button(top,title.upper(),lambda k=key:self.go(k),'current' if self.page==key or (key=='looks' and self.page=='detail') else 'nav')
        top.addStretch()
        side=QWidget()
        side.setFixedWidth(185)
        right=QHBoxLayout(side)
        right.setContentsMargins(0,0,0,0)
        right.addStretch()
        switch=QFrame()
        switch.setObjectName('switch')
        inside=QHBoxLayout(switch)
        inside.setContentsMargins(4,4,4,4)
        inside.setSpacing(2)
        for ru in (False,True):
            button(inside,'RU' if ru else 'EN',lambda r=ru:self.language(r),'chosen' if ru==self.ru else 'lang')
        button(right,'◐',lambda:self.go('theme'),'selected' if self.page=='theme' else '').setToolTip(t('Theme','Тема'))
        right.addWidget(switch)
        top.addWidget(side)
        line=QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet('background:#2d3035')
        main.addWidget(line)
        header=row(main)
        tabs['theme']=t('Theme','Тема')
        label(header,tabs['looks' if self.page=='detail' else self.page].upper(),'title')
        header.addStretch()
        self.header=header
        self.main=main
        self.message=QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.setObjectName('alert')
        if self.page in ('wardrobe','looks'):
            self.collection()
        elif self.page=='detail':
            self.detail()
        elif self.page=='theme':
            self.theme()
        elif self.page=='edit':
            self.editor()
        elif self.page=='shop':
            self.shopping()
        elif self.page=='style':
            self.stylist()
        else:
            self.account()
        main.addWidget(self.message)
        if self.busy:
            self.message.setText(t('Working…','Подождите…'))
        self.body.setEnabled(not self.busy)

    def run(self,path,data,callback):
        self.busy=True
        self.body.setEnabled(False)
        self.message.setText(self.t('Working…','Подождите…'))
        def worker():
            try:
                with db.connect() as con:
                    result=db.action('/'+path,data,con)
                self.done.emit(callback,result,None)
            except Exception as e:
                self.done.emit(callback,None,str(e))
        db.threading.Thread(target=worker,daemon=True).start()

    def completed(self,callback,result,error):
        self.busy=False
        self.body.setEnabled(True)
        self.message.clear()
        if error:
            self.message.setText(error if self.ru else 'Could not complete this action. Check the photo, connection or ChatGPT access and try again.')
        else:
            callback(result)

    def collection(self):
        t=self.t
        looks=self.page=='looks'
        with db.connect() as con:
            self.items={i['id']:i for i in db.wardrobe(con)}
            self.records=db.outfits(con) if looks else list(self.items.values())
        label(self.header,f'{len(self.records):02d}','meta')
        button(self.header,t('Build a look','Подобрать образ') if looks else t('+  Add item','+  Добавить вещь'),
               lambda:self.go('style') if looks else self.open_item({}),'red')
        tools=row(self.main)
        self.query=QLineEdit(self.search)
        self.query.setPlaceholderText(t('Search…','Поиск…'))
        self.query.setMaximumWidth(210 if looks else 167)
        tools.addWidget(self.query)
        self.filters=[]
        if not looks:
            tools.setSpacing(6)
            for index,c in enumerate(['']+CATS):
                if index==4 and self.width()<1190:
                    tools.addStretch()
                    tools=row(self.main)
                    tools.setSpacing(6)
                b=button(tools,self.cat(c) or t('All','Все'),lambda v=c:self.filter(v),'selected' if c==self.category else '')
                b.setStyleSheet('QPushButton {padding:0 9px;font-size:12px;border-radius:20px}')
                b.setMinimumWidth(66)
                b.setIconSize(QSize(20,20))
                b.setIcon(icons.icon(index,themes.ink(self.accent if c==self.category else self.bg)))
                self.filters.append((c,b))
        tools.addStretch()
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.main.addWidget(self.scroll,1)
        self.query.textChanged.connect(self.populate)
        self.populate()

    def filter(self,c):
        self.category=c
        for idx,(value,b) in enumerate(self.filters):
            b.setIcon(icons.icon(idx,themes.ink(self.accent if value==c else self.bg)))
            b.setObjectName('selected' if value==c else '')
            b.style().unpolish(b)
            b.style().polish(b)
        self.populate()

    def populate(self):
        self.search=self.query.text()
        container=QWidget()
        grid=QGridLayout(container)
        grid.setContentsMargins(0,8,8,0)
        grid.setSpacing(18)
        grid.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(container)
        records=[i for i in self.records if self.search.casefold() in i['name'].casefold()
                 and (not self.category or i.get('category')==self.category)]
        if not records:
            self.empty(grid)
            return
        cols=max(3,(self.width()-68)//250)
        with db.connect() as con:
            for idx,item in enumerate(records):
                tile=QWidget()
                box=QVBoxLayout(tile)
                box.setContentsMargins(0,0,0,0)
                grid.addWidget(tile,idx//cols,idx%cols)
                ids=item.get('ids',[item['id']])
                photos=row(box)
                for key in ids[:3]:
                    raw=con.execute('SELECT photo FROM items WHERE id=?',(key,)).fetchone()[0]
                    b=button(photos,'',lambda i=item:self.open_item(i),'photo')
                    b.setFixedHeight(245)
                    b.setMinimumWidth(0)
                    b.setSizePolicy(db_policy.Ignored,db_policy.Fixed)
                    pix=thumbnail(raw,max(40,((self.width()-88)//cols-24)//min(3,len(ids))),240)
                    b.setIcon(QIcon(pix))
                    b.setIconSize(pix.size())
                label(box,item['name'])
                label(box,self.cat(item['category']) if 'category' in item else str(len(ids))+self.t(' pieces',' шт.'),'meta')
        for i in range(cols):
            grid.setColumnStretch(i,1)

    def empty(self,grid):
        t=self.t
        panel=QFrame()
        panel.setStyleSheet(themes.stylesheet('QFrame{background:#12161d;border-radius:22px}',self.bg,self.accent))
        grid.addWidget(panel,0,0)
        layout=QHBoxLayout(panel)
        layout.setContentsMargins(48,34,48,34)
        copy=QVBoxLayout()
        layout.addLayout(copy,1)
        copy.addStretch()
        looks=self.page=='looks'
        if self.records:
            label(copy,t('No matches','Ничего не найдено'),'title')
            button(row(copy),t('Reset filters','Сбросить фильтры'),lambda:self.go(self.page))
        else:
            label(copy,t('SAVED LOOKS','СОХРАНЁННЫЕ ОБРАЗЫ') if looks else t('PERSONAL COLLECTION','ЛИЧНАЯ КОЛЛЕКЦИЯ'),'meta')
            label(copy,t('YOUR FIRST LOOK','ПЕРВЫЙ ОБРАЗ') if looks else t('YOUR FIRST PIECE','ПЕРВАЯ ВЕЩЬ'),'title')
            label(copy,t('Choose an occasion and let ChatGPT style your clothes.','Укажите повод, и ChatGPT подберёт сочетание вещей.') if looks else t('Add a photo to start your wardrobe.','Добавьте фото, чтобы начать собирать гардероб.'))
            copy.addSpacing(16)
            bar=row(copy)
            button(bar,t('Build a look','Подобрать образ') if looks else t('Choose photo','Выбрать фото'),
                   lambda:self.go('style') if looks else self.pick(),'red')
            bar.addStretch()
        copy.addStretch()
        art=QLabel()
        art.setPixmap(illustration(self.accent))
        layout.addWidget(art)

    def open_item(self,item):
        if 'ids' in item:
            self.outfit=item
            self.show_look()
            return
        self.draft=item.copy()
        if item:
            with db.connect() as con:
                self.draft['raw']=con.execute('SELECT photo FROM items WHERE id=?',(item['id'],)).fetchone()[0]
        self.go('edit')

    def pick(self):
        path,_=QFileDialog.getOpenFileName(self,self.t('Choose photo','Выберите фото'),'','JPEG / PNG / WebP (*.jpg *.jpeg *.png *.webp *.bmp)')
        if path:
            try:
                raw=db.photo('data:image/jpeg;base64,'+base64.b64encode(Path(path).read_bytes()).decode())
                if self.page!='edit':
                    self.draft={}
                self.draft.update(raw=raw,image='data:image/jpeg;base64,'+base64.b64encode(raw).decode())
                self.go('edit')
            except Exception:
                self.message.setText(self.t('Cannot read this photo','Не удалось открыть фото'))

    def editor(self):
        t=self.t
        d=self.draft
        if d:
            button(self.header,t('New item','Новая вещь'),lambda:self.open_item({}))
        area=row(self.main)
        pic=button(area,t('＋  Choose photo','＋  Выбрать фото'),self.pick,'photo')
        pic.setFixedSize(350,390)
        if d.get('raw'):
            pix=thumbnail(d['raw'],340,380)
            pic.setIcon(QIcon(pix))
            pic.setIconSize(pix.size())
            pic.setText('')
        form=QVBoxLayout()
        area.addSpacing(20)
        area.addLayout(form,1)
        label(form,t('NAME','НАЗВАНИЕ'),'meta')
        name=QLineEdit(d.get('name',''))
        name.textChanged.connect(lambda value:d.update(name=value))
        form.addWidget(name)
        label(form,t('CATEGORY','КАТЕГОРИЯ'),'meta')
        for group in (CATS[:4],CATS[4:]):
            bar=row(form)
            for c in group:
                button(bar,self.cat(c),lambda v=c:self.set_category(v),'selected' if d.get('category','Другое')==c else '')
            bar.addStretch()
        label(form,t('NOTES','ЗАМЕТКИ'),'meta')
        notes=QTextEdit()
        notes.setPlainText(d.get('notes',''))
        notes.textChanged.connect(lambda:d.update(notes=notes.toPlainText()))
        notes.setFixedHeight(75)
        form.addWidget(notes)
        bar=row(form)
        button(bar,t('Save','Сохранить'),self.save,'red')
        button(bar,t('Identify with ChatGPT','Распознать с ChatGPT'),self.classify)
        if d.get('id'):
            button(bar,t('Delete','Удалить'),lambda:self.confirm('delete',d))
        bar.addStretch()
        self.main.addStretch()

    def set_category(self,c):
        self.draft['category']=c
        self.draw()

    def save(self):
        if not self.draft.get('raw') or not self.draft.get('name','').strip():
            self.message.setText(self.t('Add a photo and a name.','Добавьте фото и название.'))
            return
        self.draft.setdefault('category','Другое')
        self.run('save',self.draft,lambda result:self.saved())

    def saved(self):
        self.draft={}
        self.go('wardrobe')

    def classify(self):
        if not self.draft.get('raw'):
            return self.pick()
        if not self.connected:
            return self.go('account')
        def fill(result):
            self.draft.update(result)
            self.draw()
        self.run('classify',{'image':'data:image/jpeg;base64,'+base64.b64encode(self.draft['raw']).decode(),'english':not self.ru},fill)

    def confirm(self,route,item):
        bar=row(self.main)
        label(bar,self.t('Delete this item and related looks?' if route=='delete' else 'Delete this look?',
                         'Удалить вещь и связанные образы?' if route=='delete' else 'Удалить образ?'))
        button(bar,self.t('Delete','Удалить'),lambda:self.run(route,item,lambda result:self.saved() if route=='delete' else self.go('looks')),'red')
        button(bar,self.t('Cancel','Отмена'),self.draw)

    def shopping(self):
        t=self.t
        def switch_region(region):
            self.market_file.write_text(region)
            self.region=region
            self.shop_reason=''
            self.draw()
        for country,title in [('RU',t('Russia','Россия')),('US',t('United States','США'))]:
            button(self.header,title,lambda c=country:switch_region(c),'selected' if self.region==country else '')
        area=row(self.main)
        preview=button(area,t('＋  Choose photo','＋  Выбрать фото'),self.shop_pick,'photo')
        preview.setFixedSize(280,290)
        if self.shop_photo:
            preview.setIcon(QIcon(thumbnail(self.shop_photo,270,280)))
            preview.setIconSize(QSize(270,280))
            preview.setText('')
            preview.setToolTip(t('Click to remove','Нажмите, чтобы убрать'))
        form=QVBoxLayout()
        area.addSpacing(12)
        area.addLayout(form,1)
        query=QLineEdit(self.shop_query)
        query.setPlaceholderText(t('Describe the item or point it out, e.g. jacket on the left','Опишите вещь или укажите, например, «куртка слева»'))
        form.addWidget(query)
        tools=row(form)
        button(tools,t('Identify with ChatGPT','Распознать с ChatGPT') if self.shop_photo else t('What should I buy?','Что докупить?'),self.shop_ai,'red')
        tools.addStretch()
        label(form,t('AI sends your query, selected photo and wardrobe descriptions to OpenAI.','Для подбора в OpenAI отправляются запрос, выбранное фото и описания вещей.'))
        reason=label(form,self.shop_reason)
        reason.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label(form,t('SEARCH STORES','ИСКАТЬ В МАГАЗИНАХ'),'meta')
        links=[]
        for i,(name,url) in enumerate(db.SHOP['markets'][self.region].items()):
            if i%4==0:
                bar=row(form)
            b=button(bar,'Poizon · Яндекс' if name=='Poizon' else name,lambda u=url:QDesktopServices.openUrl(QUrl(u+quote(self.shop_query.strip(),safe=''))))
            b.setEnabled(bool(self.shop_query.strip()))
            links.append(b)
        def changed(value):
            self.shop_query=value
            self.shop_reason=''
            reason.clear()
            for link in links:
                link.setEnabled(bool(value.strip()))
        query.textChanged.connect(changed)
        label(form,t('Check current prices, sizes and shipping on the store website.','Цены, размеры и доставку проверьте на сайте магазина.'))
        self.main.addStretch()

    def shop_pick(self):
        if self.shop_photo:
            self.shop_photo=None
        else:
            path,_=QFileDialog.getOpenFileName(self,'Photo','','Photos (*.png *.jpg *.jpeg *.webp)')
            if not path:
                return
            try:
                self.shop_photo=db.photo('data:image/jpeg;base64,'+base64.b64encode(Path(path).read_bytes()).decode())
            except Exception:
                self.message.setText(self.t('Cannot open photo','Не удалось открыть фото'))
                return
        self.shop_reason=''
        self.draw()

    def shop_ai(self):
        if not self.connected:
            return self.go('account')
        def show(result):
            self.shop_query,self.shop_reason=result
            self.draw()
        image='data:image/jpeg;base64,'+base64.b64encode(self.shop_photo).decode() if self.shop_photo else None
        self.run('shop',dict(image=image,query=self.shop_query,region=self.region,ru=self.ru),show)

    def stylist(self):
        t=self.t
        label(self.main,t('What are you dressing for?','Куда собираетесь?'))
        prompt=QTextEdit()
        prompt.setPlaceholderText(t('A cool evening by the sea…','Прохладный вечер у моря…'))
        prompt.setPlainText(self.prompt)
        prompt.textChanged.connect(lambda:setattr(self,'prompt',prompt.toPlainText()))
        prompt.setFixedHeight(130)
        self.main.addWidget(prompt)
        with db.connect() as con:
            available=bool(db.wardrobe(con))
        if not available:
            button(row(self.main),t('Add your first item','Добавьте первую вещь'),lambda:self.open_item({}),'red')
        elif not self.connected:
            button(row(self.main),t('Connect ChatGPT','Подключить ChatGPT'),lambda:self.go('account'),'red')
        else:
            button(row(self.main),t('Build a look','Подобрать образ'),lambda:self.run('generate',{'prompt':self.prompt,'english':not self.ru},self.generated),'red')
        self.main.addStretch()

    def generated(self,result):
        self.prompt=''
        with db.connect() as con:
            self.items={i['id']:i for i in db.wardrobe(con)}
        self.outfit=result
        self.go('looks')
        self.show_look()

    def show_look(self):
        item=self.outfit
        self.page='detail'
        self.draw()

    def detail(self):
        button(self.header,self.t('Back to looks','К образам'),lambda:self.go('looks'))
        label(self.main,self.outfit['name'],'brand')
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        container=QWidget()
        grid=QGridLayout(container)
        with db.connect() as con:
            for n,key in enumerate(self.outfit['ids']):
                raw=con.execute('SELECT photo FROM items WHERE id=?',(key,)).fetchone()[0]
                pic=QLabel()
                pic.setPixmap(thumbnail(raw,245,215))
                grid.addWidget(pic,n//3*2,n%3)
                grid.addWidget(QLabel(self.items[key]['name']),n//3*2+1,n%3)
        scroll.setWidget(container)
        self.main.addWidget(scroll,1)
        button(row(self.main),self.t('Delete look','Удалить образ'),lambda:self.confirm('removeOutfit',self.outfit))

    def apply_colors(self):
        QApplication.instance().setStyleSheet(themes.stylesheet(CSS,self.bg,self.accent))

    def colors(self,bg,accent):
        self.bg,self.accent=bg,accent
        self.pref.write_text(bg+' '+accent)
        self.apply_colors()
        self.draw()

    def choose_color(self,background):
        color=QColorDialog.getColor(QColor(self.bg if background else self.accent),self,self.t('Choose color','Выберите цвет'))
        if color.isValid():
            self.colors(color.name() if background else self.bg,self.accent if background else color.name())

    def theme(self):
        t=self.t
        label(self.main,t('PRESETS','ГОТОВЫЕ ТЕМЫ'),'meta')
        bar=row(self.main)
        for n,(name,(bg,accent)) in enumerate(themes.PRESETS.items()):
            title=['Оригинал','Полночь','Лес','Эмбер','Облако'][n] if self.ru else name
            b=button(bar,('✓  ' if (bg,accent)==(self.bg,self.accent) else '')+title,lambda x=bg,y=accent:self.colors(x,y))
            ink='white' if QColor(bg).lightness()<140 else '#171821'
            b.setStyleSheet(f'background:{bg};color:{ink};border:2px solid {accent};border-radius:19px')
        bar.addStretch()
        label(self.main,t('CUSTOM COLORS','СВОИ ЦВЕТА'),'meta')
        controls=row(self.main)
        button(controls,t('Background','Фон')+'   '+self.bg,lambda:self.choose_color(True))
        button(controls,t('Buttons','Кнопки')+'   '+self.accent,lambda:self.choose_color(False),'red')
        controls.addStretch()
        self.main.addStretch()

    def account(self):
        t=self.t
        label(self.main,self.account_name if self.connected else t('Sign in to identify clothing and build looks.','Войдите для распознавания одежды и подбора образов.'),'brand')
        label(self.main,t('Identification sends the selected photo to OpenAI. Styling sends wardrobe descriptions.','Для распознавания в OpenAI отправляется выбранное фото, для подбора — описания вещей.'))
        if self.connected:
            label(self.main,t('ANDROID  /  SYNC','ANDROID  /  СИНХРОНИЗАЦИЯ'),'meta')
            label(self.main,t('Use the same Wi-Fi and ChatGPT account. Scan in Settings on Android. Photos and looks merge both ways. Deletions stay local.','Одна сеть Wi-Fi и один аккаунт ChatGPT. Отсканируйте код в настройках Android. Фото и образы объединяются. Удаления остаются локальными.'))
            self.code=QLabel()
            self.main.addWidget(self.code)
            self.code.hide()
            button(row(self.main),t('Show QR code · 5 min','Показать QR-код · 5 мин'),self.pair,'red')
            button(row(self.main),t('Sign out','Выйти'),lambda:self.run('logout',{},lambda result:self.check_login()))
        else:
            button(row(self.main),t('Sign in with ChatGPT','Войти с ChatGPT'),lambda:self.run('login',{},lambda result:self.message.setText(t('Finish signing in in your browser.','Завершите вход в браузере.'))),'red')
        self.main.addStretch()


def illustration(accent):
    from PySide6.QtGui import QPainterPath, QPen, QLinearGradient
    pix=QPixmap(310,290)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(accent))
    p.drawEllipse(40,24,235,235)
    p.setPen(QPen(QColor('#eef0f2'),4))
    p.drawArc(141,6,30,30,0,16*270)
    p.drawLine(156,35,156,52)
    path=QPainterPath()
    path.moveTo(116,65)
    path.quadTo(155,105,194,65)
    for x,y in [(260,92),(299,158),(249,185),(226,156),(232,270),(78,270),(84,156),(61,185),(11,158),(50,92)]:
        path.lineTo(x,y)
    path.closeSubpath()
    gradient=QLinearGradient(30,70,260,245)
    for pos,color in [(0,'#666b74'),(.25,'#323741'),(.49,'#1d2129'),(.7,'#343943'),(1,'#101217')]:
        gradient.setColorAt(pos,QColor(color))
    p.setPen(QPen(QColor('#5a6069'),1))
    p.setBrush(gradient)
    p.drawPath(path)
    p.setPen(QPen(QColor('#dadce1'),3))
    for x in (186,193,200):
        p.drawLine(x,126,x,139)
    p.end()
    return pix


if __name__=='__main__':
    from PySide6.QtWidgets import QSizePolicy as db_policy
    db.initialize()
    app=QApplication(sys.argv)
    for font in ('oswald','golos'):
        QFontDatabase.addApplicationFont(str(db.ROOT/'web'/(font+'.ttf')))
    app.setStyleSheet(CSS)
    window=Window()
    if '--test' in sys.argv:
        for ru in (False,True):
            window.language(ru)
            for page in ('shop','theme','wardrobe','looks','edit','style','account'):
                window.go(page)
                app.processEvents()
        window.language(False)
        (db.HOME_DIR/'qt-ok').write_text('OK')
    else:
        import update
        update.start()
        window.show()
        sys.exit(app.exec())

