import base64
import io
import json
import os
import sqlite3

import threading
import sys
import time


from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps
import auth

# Windowed PyInstaller builds have no console for HTTP request logging.
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')


ROOT = Path(__file__).resolve().parent
HOME_DIR = Path(os.environ['LOCALAPPDATA']) / 'ClothpickerDesktop'
HOME_DIR.mkdir(exist_ok=True)
DB = HOME_DIR / 'wardrobe.db'
CATEGORIES = 'Верх, Низ, Платья, Верхняя одежда, Обувь, Аксессуары, Другое'


def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS items(
          id TEXT PRIMARY KEY, name TEXT, category TEXT, notes TEXT, photo BLOB);
        CREATE TABLE IF NOT EXISTS outfits(
          id TEXT PRIMARY KEY, name TEXT, ids TEXT);
        """)


def wardrobe(db):
    return [dict(row, image='/photo/' + row['id']) for row in db.execute(
        'SELECT id,name,category,notes FROM items ORDER BY rowid DESC')]


def outfits(db):
    return [dict(row, ids=json.loads(row['ids'])) for row in db.execute(
        'SELECT * FROM outfits ORDER BY rowid DESC')]


def photo(url):
    if not url.startswith('data:image/'):
        raise ValueError('Выберите фотографию')
    raw = base64.b64decode(url.split(',', 1)[1], validate=True)
    with Image.open(io.BytesIO(raw)) as source:
        if source.width * source.height > 50000000:
            raise ValueError('Слишком большое разрешение')
        img = ImageOps.exif_transpose(source)
        img.thumbnail((1600, 1600))
        result = io.BytesIO()
        img.convert('RGB').save(result, 'JPEG', quality=90)
        return result.getvalue()


def ai(prompt, image=None):
    answer = auth.ask(prompt + ' Ответь только объектом JSON без Markdown.', image)
    return json.loads(answer[answer.index('{'):answer.rindex('}')+1])


SHOP = json.loads((ROOT/'shop.json').read_text(encoding='utf8'))


def action(path, data, db):
    if path == '/shop':
        items = [list(row) for row in db.execute('SELECT name,category,notes FROM items ORDER BY rowid DESC LIMIT 100')]
        if not items and not data['image']:
            raise ValueError('Добавьте фото или вещи в гардероб.')
        prompt = SHOP['prompt'].replace('REGION_LANGUAGE', 'Russian' if data['region']=='RU' else 'English')
        prompt = prompt.replace('UI_LANGUAGE','Russian' if data['ru'] else 'English')
        result = ai(prompt + json.dumps(dict(preference=data['query'],wardrobe=items),ensure_ascii=False),data['image'])
        return str(result['query']), str(result['reason'])

    key = data.get('id')
    if path == '/login':
        auth.login()
    elif path == '/logout':
        auth.logout()
    elif path == '/classify':
        encoded = base64.b64encode(photo(data['image'])).decode()
        result = ai(('Write name and notes in English. Keep category in Russian. ' if data.get('english') else '') + 'Опиши вещь. name — краткое название, category — одна из '
                    + CATEGORIES + ', notes — цвет, стиль и особенности.', 'data:image/jpeg;base64,' + encoded)
        return {field: str(result[field]) for field in ('name','category','notes')}
    elif path == '/save':
        values = (data['name'].strip(), data['category'], data.get('notes',''))
        if not values[0]:
            raise ValueError('Введите название')
        image = data.get('image') or ''
        if key:
            db.execute('UPDATE items SET name=?,category=?,notes=?,photo=coalesce(?,photo) WHERE id=?',
                       (*values, photo(image) if image.startswith('data:') else None, key))
        else:
            key = uuid4().hex
            db.execute('INSERT INTO items VALUES(?,?,?,?,?)', (key,*values,photo(image)))
        return {'id':key}
    elif path == '/delete':
        db.execute('DELETE FROM items WHERE id=?',(key,))
        for outfit in outfits(db):
            if key in outfit['ids']:
                db.execute('DELETE FROM outfits WHERE id=?',(outfit['id'],))
    elif path == '/removeOutfit':
        db.execute('DELETE FROM outfits WHERE id=?',(key,))
    elif path == '/generate':
        clothes = [{k:v for k,v in item.items() if k != 'image'} for item in wardrobe(db)]
        if not clothes:
            raise ValueError('Сначала добавьте вещи')
        result = ai('Составь образ только из доступных вещей. Верни name (короткое название) и ids (массив точных id). Запрос: '
                    + data.get('prompt','') + (' Return the name in English. ' if data.get('english') else '') + ' Гардероб: ' + json.dumps(clothes,ensure_ascii=False))
        db.execute('BEGIN IMMEDIATE')
        available = {item['id'] for item in wardrobe(db)}
        ids = list(dict.fromkeys(result['ids']))
        if not ids or not set(ids) <= available:
            raise ValueError('Состав гардероба изменился или модель вернула неверные ID. Повторите подбор.')
        key = uuid4().hex
        db.execute('INSERT INTO outfits VALUES(?,?,?)',(key,result['name'],json.dumps(ids)))
        return dict(id=key,name=result['name'],ids=ids)
    else:
        raise ValueError('Неизвестная команда')
    return {}


