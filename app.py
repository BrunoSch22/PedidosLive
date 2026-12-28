"""Pedidos LIVE: local-only queue, SQLite persistence, optional TikTokLive adapter."""
import argparse
import asyncio
import csv
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import secrets
import sqlite3
import socket
import threading
import time
import unicodedata
import webbrowser
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parent


def norm(text):
    text = unicodedata.normalize('NFKD', text.lower())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


def catalog_parse(text):
    songs = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        parts = [x.strip() for x in line.split('|')]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            raise ValueError('Cada canción necesita: Título | Artista | alias opcionales')
        songs.append(dict(title=parts[0][:150], artist=parts[1][:150],
                          aliases=[x.strip() for x in '|'.join(parts[2:]).split(';') if x.strip()]))
    if len(songs) > 2000:
        raise ValueError('Máximo 2000 canciones.')
    return songs


INTENT = re.compile(r'\b(toca(?:te|s|r)?|tocala|canta(?:te|s|r)?|hace(?:te|s)?|sabes|sabrias|podes|podrias|quiero|manda(?:te)?|una de|algo de|pon(?:e|eme)?|pedido|cancion)\b')
NEGATIVE = re.compile(r'\b(no (?:toques|cantes|pongas|quiero)|ya (?:tocaste|cantaste)|gracias por|me encanto|que bien|no me gusta)\b')
REQUEST_PREFIX = re.compile(
    r'^(?:(?:hola+|olaa*|hey|oye|amigo|bro+|alex|alexito|por\s*fa\w*|plis|pls)[,\s]+)*'
    r'(?:(?:pod[eé]s|puedes|podr[ií]as|sab[eé]s|sabr[ií]as)\s+)?'
    r'(?:t[oó]c[aá](?:te|r)?|cant[aá](?:te|r)?|hac[eé](?:te|r)?|pon[eé](?:me|r)?|pon|'
    r'anota|anot[aá]me|mand[aá](?:te)?|quiero(?: escuchar)?|pedido)\s*:?\s+', re.I)
ASK_PREFIX = re.compile(r'^(?:te\s+)?(?:sab[eé]s|sabr[ií]as|conoces)\s+(?:tocar\s+)?', re.I)
CHAT_START = re.compile(r'^(?:hola\b|buenas\b|buenos\b|saludos\b|gracias\b|jaj\w*\b|'
    r'que (?:crack|capo|genio|grande|bueno)\b|sos (?:un |una )?|me (?:gusta|encanta)\b|'
    r'de donde\b|como (?:estas|te llamas)\b|cuantos\b|cuanto\b|que guitarra\b)')
GENERIC_REQUESTS = {'algo', 'algo nuevo', 'otra', 'otra cosa', 'otra cancion', 'una', 'una cancion',
                    'mejor', 'bien', 'mas', 'lo que quieras', 'cualquier cosa', 'tocar', 'cantar',
                    'toca', 'canta', 'hace', 'hacete', 'esa', 'ese', 'esta', 'esto', 'vos', 'tu', 'yo',
                    'la', 'el', 'una que te sepas', 'una que te sepas alex', 'un solo', 'guitarra',
                    'ejercicio', 'cuanto fue', 'increible', 'dale', 'a ver', 'mi cancion', 'tu tema es ese'}
GENERIC_REQUESTS.update({'alguna','alguno','uno','un tema','una banda','la cancion','cambiarla','alex soltate'})
POLITE = r'(?:por\s*(?:fa[a-z]*|fi[a-z]*)|xfa[a-z]*|pl+i+s+[a-z]*|pls|please)'
CONVERSATION = re.compile(
    r'^(?:ho+l+a+\w*|holis|adios|chau\w*|chao\w*|bye|nos+ vemos|descans\w*|volvi\w*|'
    r'gracias|buenas|buenos|saludos|j[ajks]+|ha[ha]+|s+i+|n+o+|dale+|'
    r'que\b|q\b|como\b|cual\b|cuanto\w*\b|por que\b|xq\b|'
    r'yo\b|vos\b|tu\b|me\b|te\b|nos\b|se\b|es\b|son\b|estoy\b|estaba\b|'
    r'tengo\b|tenes\b|tienes\b|hace cuanto\b|haces ejercicio\b|hace una banda\b|'
    r'tocas\b|cantas\b|si lo\b|sos\b|muy buena\b|aguante\b|pense\b|ya\b)\b', re.I)


def trim_request(text):
    text = text.strip().strip('¿?¡!.,:; ')
    text = re.sub(r'\s+:[3)(]+$', '', text).strip().strip('¿?¡!.,:; ')
    # Remove decorative emoji at the end; preserve accents and punctuation inside names.
    return re.sub(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\s]+$', '', text).strip().strip('¿?¡!.,:; ')


def unusable_title(text):
    n = norm(text)
    return (not n or n in GENERIC_REQUESTS or bool(re.fullmatch(POLITE, n))
            or bool(re.fullmatch(r'(?:dale+|s+i+|n+o+|ok[is]*|j[ajks]+|ha[ha]+|[a-z])', n)))


def obvious_chat(text):
    """Only unambiguous noise; unknown titles and artists remain reviewable."""
    raw=trim_request(text)
    n=norm(raw)
    if not raw or not any(c.isalnum() for c in raw):return True
    if re.fullmatch(r'(?:\[[^\]]+\]\s*)+',raw):return True
    if re.fullmatch(POLITE,n):return True
    if re.fullmatch(r'(?:brun+i+t+o+|brun+o+|ho+l+a+|hol+i+s*|o+l+a+s*|hi|hey|oye|'
                    r'm+i+a+u+|me+o+w+|maulla(?:la| alex)?|un miau|genio+|grande+|crack|capo|wow|xd+|'
                    r'(?:un )?aplausos?|aplaudan(?: carajo)?|palmas|cl+a+p+(?: cl+a+p+)*|'
                    r'j[ajks]+|ha[ha]+|gracias(?: bro| alex| alexito)?|'
                    r'porf[ai]+|excelente|impresionante|increible|buenisima|buenisimo)',n):return True
    if re.fullmatch(r'(?:toca|tocas|tocar) (?:super|tan|muy|re) (?:bien|bonito|lindo|cheto)(?: la guitarra| eu| bro)?',n):return True
    if re.fullmatch(r'quiero aprender(?: a tocar(?: la guitarra)?)?',n):return True
    if re.fullmatch(r'quiero aprender a tocar la guitarra solo se tocar\b.*',n):return True
    if n in {'si no estoy mal','si no recuerdo mal','si mal no recuerdo'}:return True
    if re.fullmatch(r'(?:un |hace un |haceme un )?corazon (?:con (?:los |tus )?)?biceps',n):return True
    if re.fullmatch(r'(?:(?:a ver|dale|hace|toca|tocate|hace un|hace el) )?(?:un )?(?:grr+|au+|guau+)(?: alex| alexito)?',n):return True
    return False


def request_context(text):
    """Remove conversational wrappers only when they introduce a concrete music request."""
    original = trim_request(text)
    raw = original
    raw = re.sub(r'^(?:(?:hola\w*|holi\w*|oye+|amigo|bro+|alexito|alex|pues|tonces|sino|bueno|hoy si)[,:\s]+)+', '', raw, flags=re.I)
    raw = re.sub(r'^(?:'+POLITE+r'[,:\s]+)+','',raw,flags=re.I)
    raw = re.sub(r'^(?:dale\s+(?=(?:una|uno|algo|alguna)\s+(?:de|del)\s)|la siguiente\s+|ahora s[ií]\s+|o\s+)','',raw,flags=re.I)
    rewritten = re.sub(r'^(?:tir[aá](?:te)?|t[ií]rate|[eé]chate)\s+(?:(?:un|una)\s+)?','toca ',raw,flags=re.I)
    if rewritten!=raw:return rewritten,True
    plea=re.match(r'^te lo ruego\s+(?:bro\s+)?(?:'+POLITE+r'\s+)?(.+)',raw,re.I)
    if plea:return plea[1],True
    reminder = re.match(r'^(?:no te olvides de|(?:ten[eé]s|tienes) (?:algo|alguno|alguna|un tema) (?:de|del))\s+(.+)', raw, re.I)
    if reminder:
        return 'algo de '+reminder[1], True
    asking = re.match(r'^(?:te\s+)?puedo pedir\s+(?:(?:para\s+)?(?:dsp|despu[eé]s)\s+)?(.+)',raw,re.I)
    if asking:
        body=asking[1]
        if re.match(r'^(?:otra|una|uno|un tema|una canci[oó]n)(?:\s+(?:pa|para)\b|$)',body,re.I):
            return '', True
        return body, True
    raw = re.sub(r'^puede hacer\s+', 'toca ', raw, flags=re.I)
    raw = re.sub(r'^toc[aá]me\s+', 'toca ', raw, flags=re.I)
    if raw != original and re.match(r'^(?:hola\w*|holi\w*|oye+)[,\s]', original, re.I) and not (
            REQUEST_PREFIX.match(raw) or ASK_PREFIX.match(raw) or re.search(r'\b(?:de|by|pedir)\b',raw,re.I)):
        return original, False
    return raw, False


def free_request(text):
    raw = trim_request(text)
    match = REQUEST_PREFIX.match(raw)
    ask = ASK_PREFIX.match(raw) if not match else None
    body = raw[(match or ask).end():] if (match or ask) else raw
    # Politeness alone is not a song; trailing chatter is not part of an artist's name.
    body = re.sub(r'\s+'+POLITE+r'(?=\s+(?:de|by)\s)','',body,flags=re.I)
    body = re.sub(r'\s+' + POLITE + r'\b.*$', '', body, flags=re.I)
    body = re.sub(r'[,\s]+(?:an[oó]talo|as[ií] me|si no te quedan|toca esa)\b.*$', '', body, flags=re.I)
    body = re.sub(r'\s+(?:tamb[ií][eé]n|te la sabes|(?:si )?se puede|bro+|che|ah(?:re)?|j[ajks]{3,})\b.*$', '', body, flags=re.I)
    body = trim_request(body)
    ambiguous = False
    if re.match(r'^la\s+de\s+', body, re.I):
        body = re.sub(r'^la\s+de\s+', '', body, flags=re.I)
        ambiguous = True
    if re.match(r'^(?:el solo|la intro)\s+de\s+', body, re.I):
        body = re.sub(r'^(?:el solo|la intro)\s+de\s+', '', body, flags=re.I)
        ambiguous = True
    if ask:
        body = re.sub(r'^(?:la de)\s+|^(?:la|el)\s+(?!de\b)', '', body, flags=re.I)
        ambiguous = True
    artist_only = re.fullmatch(r'(?:(?:una|uno|alguna|alguno|algo|cualquiera|un tema)(?: canci[oó]n)?\s+)?(?:de|del)\s+(.+)', body, flags=re.I)
    if artist_only and not (body.lower().startswith('de ') and len(re.split(r'\s+de\s+', body, flags=re.I)) > 1):
        artist = re.sub(r'^(?:la banda|el grupo|mi querid[ií]simo)\s+', '', artist_only[1], flags=re.I)
        return dict(title='', artist=artist[:150], aliases=[], review=True, confidence=0)
    title, artist = body, ''
    by_parts = re.split(r'\s+by\s+', body, maxsplit=1, flags=re.I)
    if len(by_parts)==2:
        return dict(title=by_parts[0][:150],artist=by_parts[1][:150],aliases=[],review=not bool(match),confidence=0)
    parts = re.split(r'\s+de\s+', body, flags=re.I)
    if len(parts) > 1 and not re.match(r'^(?:mi|tu|su|mis|tus|sus|seduccion|amor)\b', norm(parts[-1])):
        title, artist = ' de '.join(parts[:-1]), parts[-1]
    generic = unusable_title(title)
    return dict(title=title[:150], artist=artist[:150], aliases=[],
                review=not bool(match) or generic or ambiguous, confidence=0)


def similarity(a, b):
    score = SequenceMatcher(None, a, b).ratio()
    if len(a) == len(b) and len(a) >= 5:
        differences = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(differences) == 2:
            i, j = differences
            if j == i+1 and a[i] == b[j] and a[j] == b[i]:
                score = max(score, .94)
    return score


def title_in_comment(title,text):
    """Permit spelling correction, but never introduce an unmentioned song."""
    target,raw=norm(title),norm(text)
    if not target:return False
    if target.startswith('dos '):raw=re.sub(r'\b2\b','dos',raw)
    if ' '+target+' ' in ' '+raw+' ':return True
    words=raw.split();length=len(target.split())
    candidates=[' '.join(words[i:i+size]) for size in {max(1,length-1),length,length+1}
                for i in range(max(0,len(words)-size+1))]
    return max((similarity(target,candidate) for candidate in candidates),default=0)>=.80


def detect(text, catalog):
    """Capture free requests; catalog and previous requests only improve correction."""
    if obvious_chat(text):return None
    text, contextual = request_context(text)
    n = norm(text)
    if not n or NEGATIVE.search(n) or text.lstrip().startswith('@') or unusable_title(text) or re.fullmatch(r'(?:\[[^\]]+\]\s*)+', text.strip()):
        return None
    free = free_request(text)
    if contextual:
        free['review'] = True
    explicit = bool(REQUEST_PREFIX.match(trim_request(text)))
    # Generic instructions and elapsed-time stories do not identify a song.
    # Keep them reviewable instead of treating the remaining sentence as a title.
    if explicit and (re.match(r'^hace (?:\d+|un|una|dos|tres|muchos|muchas) (?:meses?|dias?|anos?|semanas?|horas?)\b',n)
                     or re.match(r'^(?:y dedicamela\b|a ver\b|porfa y la cancion\b|y se van$|y me voy$)',norm(free['title']))):
        contextual=True
        free['review']=True
    if explicit and re.match(r'^(?:una guitarra|nueve a[nñ]os|live desde|alex[, ]|cambiarla)\b', norm(free['title'])):
        return None
    known_exact = any(n in [norm(song['title'])] + [norm(alias) for alias in song['aliases']]
                      for song in catalog if not unusable_title(song['title']))
    if (free['title'] and unusable_title(free['title'])) or (not free['title'] and not free['artist']):
        return None
    embedded_request = bool(re.search(r'\b(?:toca(?:r|s)?|pido|cover|puedes|podes|complacer|dedica(?:me|nos)?|pidiendo|busca(?:r)?)\b', n))
    structured=bool(re.fullmatch(r'.{1,80}\s+[-–—]\s+.{1,60}',text))
    if not explicit and not known_exact and not structured and not ASK_PREFIX.match(trim_request(text)) and (CHAT_START.search(n) or CONVERSATION.search(n)):
        if not embedded_request or re.match(r'^(?:hace cuanto|haces ejercicio|hace una banda|como|cual|por que|xq|ya)\b', n):
            return None
        # A request buried in a sentence remains reviewable, never automatically queued.
        free['review'] = True
    if explicit and re.match(r'^(?:cuanto|ejercicio|una banda|increible|vos|esa|una que te sepas)\b', norm(free['title'])):
        return None
    intent = bool(INTENT.search(n))
    cleaned = re.sub(r'^(?:hola\s+)?(?:porfa\s+)?(?:podes\s+|podrias\s+|sabes\s+)?(?:tocar|toca|tocate|cantar|canta|cantate|hacer|hacete|hace|poner|pone|poneme)\s+', '', n)
    cleaned = re.sub(r'\s+(?:por favor|porfa|pls|please).*$', '', cleaned)
    ranked = []
    for song in catalog:
        if unusable_title(song['title']):
            continue
        if free['title'] and free['artist'] and song['artist'] and similarity(norm(free['artist']), norm(song['artist'])) < .85:
            continue
        variants = [song['title']] + song['aliases']
        best = 0
        for variant in variants:
            v = norm(variant)
            if not v:
                continue
            if n == v or cleaned == v or cleaned == norm(song['title'] + ' de ' + song['artist']):
                score = 1.0
            elif len(v) >= 7 and (' ' + v + ' ') in (' ' + n + ' '):
                score = .99
            else:
                words, length = cleaned.split(), len(v.split())
                windows = [' '.join(words[i:i+k]) for k in {max(1, length-1), length, length+1}
                           for i in range(max(0, len(words)-k+1))]
                score = max((similarity(v, w) for w in windows), default=0)
                # Short titles are too ambiguous to auto-correct inside conversation.
                if len(v) < 6 and cleaned != v:
                    score = min(score, .79)
            best = max(best, score)
        artist = norm(song['artist'])
        if artist and artist in n and best >= .8:
            best = min(1.0, best + .025)
        ranked.append((best, song))
    ranked.sort(key=lambda x: x[0], reverse=True)
    if ranked:
        score, song = ranked[0]
        second = ranked[1][0] if len(ranked) > 1 else 0
        if score >= .86 and (intent or score >= .99):
            # Bare mentions inside longer sentences may describe music, not request it.
            bare = cleaned in [norm(song['title'])] + [norm(a) for a in song['aliases']]
            artist_title_match = not free['title'] and free['artist'] and max(
                (similarity(norm(free['artist']), norm(v)) for v in [song['title']] + song['aliases']), default=0) >= .9
            automatic = not contextual and (explicit or bare or artist_title_match) and score >= .90 and score-second >= .035
            return {**song, 'review': not automatic, 'confidence': round(score, 2)}
    if contextual or intent or explicit or ASK_PREFIX.match(trim_request(text)) or embedded_request:
        return free
    # Bare titles/artists cannot be distinguished reliably offline. Keep candidates for review.
    if 1 <= len(norm(free['title']+' '+free['artist']).split()) <= 12 and len(text) <= 160 and n not in {'si', 'no', 'ok', 'dale', 'genio', 'crack', 'capo', 'jaja', 'jajaja'} and not re.search(r'https?://|@', text):
        return free
    return None


class Store:
    def __init__(self, path):
        self.ai = None
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
          CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,label TEXT,created REAL);
          CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, session INTEGER,
            songkey TEXT,title TEXT,artist TEXT,count INTEGER DEFAULT 0,played INTEGER DEFAULT 0,
            created REAL, UNIQUE(session,songkey));
          CREATE TABLE IF NOT EXISTS votes(session INTEGER, songkey TEXT, viewer TEXT,
            PRIMARY KEY(session,songkey,viewer));
          CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY,session INTEGER,
            source TEXT,event_id TEXT,viewer TEXT,text TEXT,created REAL,kind TEXT,
            title TEXT,artist TEXT, UNIQUE(session,source,event_id));
        ''')
        # Existing installations keep their queues and votes when adding display handles.
        for table in ('votes', 'comments'):
            columns = {row['name'] for row in self.db.execute(f'PRAGMA table_info({table})')}
            if 'username' not in columns:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN username TEXT NOT NULL DEFAULT ''")
                self.db.execute(f"UPDATE {table} SET username=ltrim(viewer,'@') WHERE viewer GLOB '*[^0-9]*' AND viewer != 'anonimo'")
            if 'nickname' not in columns:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN nickname TEXT NOT NULL DEFAULT ''")
        if 'discarded' not in {row['name'] for row in self.db.execute('PRAGMA table_info(requests)')}:
            self.db.execute('ALTER TABLE requests ADD COLUMN discarded INTEGER NOT NULL DEFAULT 0')
        self.db.commit()
        if not self.get('session'):
            self.new_session()

    def get(self, key, default=''):
        with self.lock:
            row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            return row[0] if row else default

    def set(self, key, value):
        with self.lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, str(value)))

    @property
    def session(self):
        return int(self.get('session'))

    def new_session(self):
        with self.lock, self.db:
            cur = self.db.execute('INSERT INTO sessions(label,created) VALUES (?,?)',
                                  (time.strftime('%Y-%m-%d %H:%M'), time.time()))
            self.set('session', cur.lastrowid)
            return cur.lastrowid

    def vote(self, title, artist, viewer, username='', nickname='', created=None):
        title, artist = title.strip(), artist.strip()
        if not title and not artist:
            raise ValueError('Indicá al menos una canción o un artista.')
        key = norm(title) + '|' + norm(artist)
        # Only canonical catalog matches merge fuzzily. Unknown titles are never guessed together.
        sid = self.session
        self.db.execute('INSERT OR IGNORE INTO requests(session,songkey,title,artist,created) VALUES (?,?,?,?,?)',
                        (sid, key, title, artist, time.time() if created is None else created))
        if created is not None:
            self.db.execute('UPDATE requests SET created=MIN(created,?) WHERE session=? AND songkey=?',(created,sid,key))
        inserted = self.db.execute('INSERT OR IGNORE INTO votes(session,songkey,viewer,username,nickname) VALUES (?,?,?,?,?)', (sid, key, viewer, username, nickname)).rowcount
        if username:
            self.db.execute('UPDATE votes SET username=? WHERE session=? AND songkey=? AND viewer=?',
                            (username, sid, key, viewer))
        if nickname:
            self.db.execute('UPDATE votes SET nickname=? WHERE session=? AND songkey=? AND viewer=?',
                            (nickname, sid, key, viewer))
        if inserted:
            self.db.execute('UPDATE requests SET count=count+1 WHERE session=? AND songkey=?', (sid, key))
        return bool(inserted)

    def ingest(self, text, viewer, catalog, source='live', event_id=None, username=None, nickname=''):
        use_ai = bool(self.ai and self.ai.snapshot()['enabled'])
        text, viewer = str(text)[:1000], str(viewer)[:150]
        username = str(username if username is not None else (viewer if not viewer.isdecimal() and viewer != 'anonimo' else '')).strip().lstrip('@')[:150]
        nickname = str(nickname or '').strip()[:150]
        # Learn spellings from accepted requests in this session, even with no preset repertoire.
        with self.lock:
            seen = [dict(title=r['title'], artist=r['artist'], aliases=[]) for r in self.db.execute(
                'SELECT title,artist FROM requests WHERE session=? AND discarded=0', (self.session,))]
        references = {(norm(s['title']), norm(s['artist'])): s for s in seen}
        references.update({(norm(s['title']), norm(s['artist'])): s for s in catalog})
        result = detect(text, list(references.values()))
        kind = 'review' if result and result['review'] else ('request' if result else 'chat')
        if use_ai and kind=='request' and result.get('confidence',0)<.90:
            # An imperative alone can ask for stickers, an asado or a song.
            # Let Gemini check new free-form requests; recognized songs stay fast.
            kind='review'
        if use_ai and kind == 'chat' and not obvious_chat(text):
            kind = 'review'
        with self.lock, self.db:
            cur = self.db.execute('INSERT OR IGNORE INTO comments(session,source,event_id,viewer,text,created,kind,title,artist,username,nickname) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (self.session, source, str(event_id) if event_id else None, viewer, text, time.time(), kind,
                 result['title'] if result else '', result['artist'] if result else '', username, nickname))
            if not cur.rowcount:
                return 'duplicate'
            if kind == 'request' and not self.vote(result['title'], result['artist'], viewer, username, nickname):
                kind = 'repeat'
                self.db.execute('UPDATE comments SET kind=? WHERE id=?', (kind, cur.lastrowid))
            # Bound raw chat retention; request totals and archived queues remain intact.
            self.db.execute('DELETE FROM comments WHERE id < (SELECT COALESCE(MAX(id),0)-3000 FROM comments)')
        if use_ai and kind == 'review':
            self.ai.submit(cur.lastrowid)
        return kind

    def review(self, ident, title=None, artist=''):
        with self.lock, self.db:
            row = self.db.execute('SELECT * FROM comments WHERE id=? AND session=? AND kind="review"', (ident, self.session)).fetchone()
            if not row:
                raise ValueError('El pedido ya se revisó o pertenece a otra sesión.')
            accepted = title is not None or bool(artist)
            if accepted:
                title = (title or '').strip()
                artist = artist.strip()
                if not title and not artist:
                    raise ValueError('Indicá al menos una canción o un artista.')
                self.vote(title, artist, row['viewer'], row['username'], row['nickname'],created=row['created'])
            self.db.execute('UPDATE comments SET kind=? WHERE id=?', ('accepted' if accepted else 'dismissed', ident))

    def state(self):
        with self.lock:
            rows = [dict(r) for r in self.db.execute('SELECT * FROM requests WHERE session=? ORDER BY created,id', (self.session,))]
            voters = {}
            for vote in self.db.execute('SELECT songkey,username,nickname FROM votes WHERE session=? ORDER BY rowid', (self.session,)):
                voters.setdefault(vote['songkey'], []).append(dict(username=vote['username'], nickname=vote['nickname']))
            for row in rows:
                row['requesters'] = voters.get(row['songkey'], [])
                row['requested_by'] = [p['username'] for p in row['requesters']]
            comments = [dict(r) for r in self.db.execute('SELECT * FROM comments WHERE session=? ORDER BY id DESC LIMIT 60', (self.session,))]
            reviews = [dict(r) for r in self.db.execute('SELECT * FROM comments WHERE session=? AND kind="review" ORDER BY id DESC LIMIT 150', (self.session,))]
            return dict(requests=rows, comments=comments, reviews=reviews, session=self.session)


def error_info(exc):
    name = type(exc).__name__
    if name == 'UserOfflineError':
        return 'offline', 'El usuario no está en LIVE. Vuelvo a comprobar en un minuto.', 60
    if name == 'UserNotFoundError':
        return 'error', 'No se encontró el usuario. Revisá el @ y volvé a conectar.', None
    if name == 'SignatureRateLimitError':
        wait = max(60, float(getattr(exc, 'retry_after', 60) or 60))
        return 'waiting', f'El servicio de firma limitó las conexiones. Reintento en {int(wait)} s.', wait
    if name in ('AgeRestrictedError', 'AuthenticatedWebSocketConnectionError'):
        return 'error', 'El LIVE requiere autenticación o tiene restricción de edad. Esta app solo usa acceso público.', None
    if name in ('SignAPIError', 'WebcastBlockedError', 'SignatureMissingTokensError'):
        return 'waiting', f'La conexión no oficial fue rechazada ({name}). Reintento en 2 minutos.', 120
    return 'waiting', f'No se pudo conectar ({name}). Revisá Internet. Reintento automático.', 30


class LiveMonitor:
    def __init__(self, store, catalog):
        self.store, self.catalog = store, catalog
        self.lock = threading.Lock()
        self.thread = None
        self.stop_event = threading.Event()
        self.loop = self.task = self.client = None
        self.status = dict(code='stopped', message='Listo para conectar', retry_at=None, last_comment=None)

    def update(self, code, message, retry_at=None):
        with self.lock:
            self.status.update(code=code, message=message, retry_at=retry_at)

    def snapshot(self):
        with self.lock:
            return dict(self.status)

    def start(self, username):
        username = username.strip().lstrip('@')
        if not re.fullmatch(r'[A-Za-z0-9_.]{2,24}', username):
            raise ValueError('Usá tu @usuario, sin enlaces ni espacios.')
        if self.thread and self.thread.is_alive():
            raise ValueError('Desconectá antes de volver a conectar.')
        self.store.set('username', username)
        self.stop_event.clear()
        with self.lock:
            self.status['last_comment'] = None
        self.update('connecting', f'Buscando el LIVE de @{username}…')
        self.thread = threading.Thread(target=self._run, args=(username,), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.loop and self.task and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.task.cancel)
        if self.thread:
            self.thread.join(timeout=8)
        self.update('stopped', 'Desconectado. Tus pedidos están guardados.')

    def _run(self, username):
        try:
            asyncio.run(self._listen(username))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.update('error', f'No se pudo iniciar la conexión: {type(exc).__name__}')
            logging.warning('TikTok monitor: %s',type(exc).__name__)
        finally:
            self.loop = self.task = self.client = None

    async def _listen(self, username):
        try:
            from TikTokLive import TikTokLiveClient
            from TikTokLive.events import CommentEvent, ConnectEvent, DisconnectEvent
        except ImportError:
            self.update('error', 'Falta TikTokLive. Ejecutá Instalar-conexion.bat y volvé a abrir la app.')
            return
        self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
        client = self.client = TikTokLiveClient(unique_id='@' + username)

        @client.on(ConnectEvent)
        async def connected(event):
            self.update('connected', f'Leyendo comentarios de @{username}')

        @client.on(DisconnectEvent)
        async def disconnected(event):
            if not self.stop_event.is_set():
                self.update('waiting', 'Se cerró la conexión. Preparando reconexión…')

        @client.on(CommentEvent)
        async def comment(event):
            user = str(getattr(event.user, 'id', '') or getattr(event.user, 'unique_id', '') or 'anonimo')
            username = str(getattr(event.user, 'unique_id', '') or '')
            nickname = str(getattr(event.user, 'nickname', '') or '')
            common = getattr(event, 'common', None)
            msg_id = getattr(common, 'msg_id', None)
            text = getattr(event, 'content', None) or getattr(event, 'comment', '')
            self.store.ingest(text, user, self.catalog(), event_id=msg_id, username=username, nickname=nickname)
            with self.lock:
                self.status['last_comment'] = time.time()

        failures = 0
        try:
            while not self.stop_event.is_set():
                try:
                    self.update('connecting', f'Comprobando LIVE de @{username}…')
                    if not await client.is_live():
                        self.update('offline', 'No figura en LIVE. Espero y vuelvo a comprobar.', time.time()+60)
                        await asyncio.sleep(60)
                        continue
                    # Initial batches can contain old comments. Listen only to new socket events.
                    await client.connect(process_connect_events=False)
                    if self.stop_event.is_set():
                        break
                    failures = 0
                    delay = 30
                    self.update('waiting', 'Se cerró el LIVE o la conexión. Reintento en 30 s.', time.time()+delay)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    code, message, delay = error_info(exc)
                    if delay is None:
                        self.update(code, message)
                        return
                    failures += 1
                    delay = max(delay, min(300, 15 * 2**min(failures, 5)))
                    self.update(code, message, time.time()+delay)
                    logging.warning('TikTok connection: %s', type(exc).__name__)
                await asyncio.sleep(delay)
        finally:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=4)
            except (Exception, asyncio.CancelledError):
                pass
            await client.web.close()


class Application:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.catalog_path = self.data_dir / 'catalogo.txt'
        if not self.catalog_path.exists():
            self.catalog_path.write_text((ROOT / 'catalogo.txt').read_text(encoding='utf-8'), encoding='utf-8')
        self.catalog_lock = threading.Lock()
        self.songs = catalog_parse(self.catalog_path.read_text(encoding='utf-8'))
        self.store = Store(self.data_dir / 'pedidos.sqlite3')
        from ai_filter import AIFilter
        self.ai = AIFilter(self.store, credential_path=self.data_dir/'gemini-key.dpapi')
        self.store.ai = self.ai
        self.monitor = LiveMonitor(self.store, self.catalog)
        self.token = secrets.token_urlsafe(32)

    def start_default_ai(self):
        # Start only after the local server binds, not when tools/tests construct the app.
        if self.ai.key and not self.ai.enabled:
            self.ai.set_enabled(True)
        return self.ai.enabled

    def catalog(self):
        with self.catalog_lock:
            return list(self.songs)

    def state(self, overlay=False):
        s = self.store.state()
        if overlay:
            return dict(requests=[dict(title=r['title'], artist=r['artist'], count=r['count'])
                                 for r in s['requests'] if not r['played'] and not r['discarded']][:5],
                        connected=self.monitor.snapshot()['code'] == 'connected')
        return dict(**s, status=self.monitor.snapshot(), username=self.store.get('username', ''),ai=self.ai.snapshot())

    def action(self, path, body):
        if path == '/api/ai/config':
            self.ai.configure(body)
            return dict(ok=True)
        elif path == '/api/ai/forget':
            self.ai.forget_key()
            return dict(ok=True)
        elif path == '/api/ai/toggle':
            self.ai.set_enabled(bool(body.get('enabled')))
            return dict(ok=True)
        elif path == '/api/request':
            title=str(body.get('title','')).strip()[:150]
            artist=str(body.get('artist','')).strip()[:150]
            nickname=str(body.get('nickname','')).strip()[:150]
            identity='manual:'+nickname.casefold() if nickname else 'manual:operador'
            with self.store.lock,self.store.db:
                added=self.store.vote(title,artist,identity,nickname=nickname or 'Agregado manualmente')
                row=self.store.db.execute('SELECT id,played,discarded FROM requests WHERE session=? AND songkey=?',
                    (self.store.session,norm(title)+'|'+norm(artist))).fetchone()
            return dict(ok=True,added=added,played=bool(row['played']),discarded=bool(row['discarded']))
        elif path == '/api/search':
            field = body.get('field')
            source = body.get('source', 'request')
            if field not in ('title', 'artist') or source not in ('request', 'review'):
                raise ValueError('Elegí buscar la canción o el artista.')
            table = 'requests' if source == 'request' else 'comments'
            with self.store.lock:
                row = self.store.db.execute(f'SELECT title,artist FROM {table} WHERE id=? AND session=?',
                                            (int(body['id']), self.store.session)).fetchone()
            if not row:
                raise ValueError('El pedido ya no está en esta sesión.')
            query = row[field].strip()
            if not query:
                raise ValueError('Este pedido no tiene ' + ('artista' if field == 'artist' else 'canción') + ' indicado.')
            url = 'https://ignition4.customsforge.com/?' + urlencode({'search': query})
            if not webbrowser.open_new_tab(url):
                raise ValueError('No se pudo abrir el navegador habitual. Comprobá el navegador predeterminado de Windows.')
            return dict(ok=True)
        elif path == '/api/connect':
            self.monitor.start(str(body.get('username', '')))
        elif path == '/api/disconnect':
            self.monitor.stop()
        elif path == '/api/comment':
            text = str(body.get('text', '')).strip()
            if not text:
                raise ValueError('Escribí un comentario para probar.')
            return dict(kind=self.store.ingest(text, str(body.get('viewer', 'prueba')), self.catalog(), 'manual',
                                              nickname=str(body.get('nickname', ''))))
        elif path == '/api/discard':
            with self.store.lock, self.store.db:
                changed = self.store.db.execute('UPDATE requests SET discarded=?,played=0 WHERE id=? AND session=?',
                    (int(bool(body['discarded'])), int(body['id']), self.store.session)).rowcount
                if not changed:
                    raise ValueError('El pedido ya no está en esta sesión.')
        elif path == '/api/played':
            with self.store.lock, self.store.db:
                self.store.db.execute('UPDATE requests SET played=? WHERE id=? AND session=? AND discarded=0',
                    (int(bool(body['played'])), int(body['id']), self.store.session))
        elif path == '/api/review':
            title = str(body['title']).strip()[:150] if 'title' in body else None
            self.store.review(int(body['id']), title, str(body.get('artist', '')).strip()[:150])
        elif path == '/api/catalog':
            text = str(body.get('text', ''))
            songs = catalog_parse(text)
            with self.catalog_lock:
                temporary = self.catalog_path.with_suffix('.tmp')
                temporary.write_text(text, encoding='utf-8')
                temporary.replace(self.catalog_path)
                self.songs = songs
        elif path == '/api/session':
            if self.monitor.thread and self.monitor.thread.is_alive():
                raise ValueError('Desconectá el LIVE antes de comenzar otra sesión.')
            was_enabled=self.ai.enabled
            self.ai.set_enabled(False)
            self.store.new_session()
            if was_enabled:self.ai.set_enabled(True)
        elif path == '/api/shutdown':
            self.monitor.stop()
            self.ai.close()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            raise ValueError('Acción desconocida.')
        return dict(ok=True)


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, status=200, mime='application/json; charset=utf-8'):
            raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False).encode('utf-8')
                  if mime.startswith('application/json') else data.encode('utf-8'))
            try:
                self.send_response(status)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(raw)
            except ConnectionError:
                # Closing/reloading a tab may abort delivery after an action succeeded.
                # Do not report a failed action or attempt another response on this socket.
                self.close_connection=True

        def valid_host(self):
            return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

        def do_GET(self):
            if not self.valid_host():
                return self.send(dict(error='Host no permitido'), 403)
            path = urlsplit(self.path).path
            if path == '/api/state':
                return self.send(app.state())
            if path == '/api/overlay':
                return self.send(app.state(True))
            if path == '/api/config':
                return self.send(dict(token=app.token, catalog=app.catalog_path.read_text(encoding='utf-8')))
            if path == '/api/export':
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow(['Título', 'Artista', 'Pedidos únicos', 'Tocada', 'Descartada'])
                for r in app.state()['requests']:
                    # Spreadsheet-safe text when exporting viewer-supplied song names.
                    safe = lambda x: "'"+x if x.startswith(('=', '+', '-', '@', '\t', '\r')) else x
                    writer.writerow([safe(r['title']), safe(r['artist']), r['count'], 'Sí' if r['played'] else 'No', 'Sí' if r['discarded'] else 'No'])
                return self.send(('\ufeff'+output.getvalue()).encode('utf-8'), mime='text/csv; charset=utf-8')
            files = {'/': ('index.html', 'text/html'), '/overlay': ('overlay.html', 'text/html'),
                     '/style.css': ('style.css', 'text/css'), '/app.js': ('app.js', 'text/javascript'),
                     '/overlay.js': ('overlay.js', 'text/javascript')}
            if path in files:
                filename, mime = files[path]
                return self.send((ROOT/'web'/filename).read_bytes(), mime=mime+'; charset=utf-8')
            self.send(dict(error='No encontrado'), 404)

        def do_POST(self):
            expected = (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}')
            if (not self.valid_host() or self.headers.get('X-App-Token') != app.token
                    or self.headers.get('Origin', expected[0]) not in expected):
                return self.send(dict(error='Acceso no permitido'), 403)
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= 300000:
                    raise ValueError('Solicitud vacía o demasiado grande.')
                body = json.loads(self.rfile.read(length))
                self.send(app.action(urlsplit(self.path).path, body))
            except (ValueError, KeyError, TypeError) as exc:
                self.send(dict(error=str(exc)), 400)
            except Exception:
                logging.exception('Local action failed')
                self.send(dict(error='No se pudo completar la acción. Revisá datos/app.log.'), 500)
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--data-dir', type=Path, default=ROOT/'datos')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--tray', action='store_true', help='Ejecutar en la bandeja de Windows, sin consola')
    args = parser.parse_args()
    if args.tray:
        from tray_app import existing_app
        url=f'http://127.0.0.1:{args.port}'
        if existing_app(url):
            if args.open:webbrowser.open(url)
            return 0
    if args.tray:
        args.data_dir.mkdir(parents=True,exist_ok=True)
        log_handler=RotatingFileHandler(args.data_dir/'app.log',maxBytes=500000,backupCount=1,encoding='utf-8')
        formatter=logging.Formatter('%(asctime)sZ %(levelname)s %(message)s',datefmt='%Y-%m-%dT%H:%M:%S')
        formatter.converter=time.gmtime
        log_handler.setFormatter(formatter)
        logging.basicConfig(level=logging.WARNING,handlers=[log_handler])
    else:
        logging.basicConfig(level=logging.WARNING)
    app = Application(args.data_dir)
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(app),bind_and_activate=False)
        server.allow_reuse_address=False
        if os.name=='nt':server.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try:
            server.server_bind()
            server.server_activate()
        except OSError:
            server.server_close()
            raise
    except OSError:
        app.ai.close()
        app.store.db.close()
        if args.tray:
            from tray_app import existing_app
            url=f'http://127.0.0.1:{args.port}'
            if existing_app(url):
                if args.open:webbrowser.open(url)
                return 0
            raise RuntimeError('Puerto ocupado por otro programa.') from None
        print(f'No se pudo usar el puerto {args.port}. Si la app ya está abierta, usá http://127.0.0.1:{args.port}')
        return 1
    app.server = server
    app.start_default_ai()
    url = f'http://127.0.0.1:{server.server_port}'
    if not args.tray:
        print(f'Pedidos LIVE: {url}\nOverlay: {url}/overlay\nDejá esta ventana abierta. Ctrl+C para cerrar.', flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        if args.tray:
            from tray_app import run
            run(server,url)
        else:
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.monitor.stop()
        app.ai.close()
        server.server_close()
        app.store.db.close()
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        logging.exception('No se pudo iniciar Pedidos LIVE')
        import sys
        if '--tray' in sys.argv:
            from tray_app import show_error
            show_error()
        raise SystemExit(1)
