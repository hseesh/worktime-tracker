"""Local English journal. Never send prompts or transcript paths to the cloud."""
import hashlib
import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from tracker import ai_token_reader as logs

DATA = Path(__file__).resolve().parents[1] / 'data'
DB = DATA / 'english.db'
HEADER = re.compile(r'(?im)^[ \t#>*_`📝✅📚✍️🔤🇬🇧-]*english\s+checks?\b[ \t:*_：]*')
PAIR = re.compile(r'^\s*(?:[-+*•]|\d+[.)])?\s*(.+?)\s*(?:→|->|=>|⇒|⟶)\s*(.+)$')


def parse(text):
    headings = list(HEADER.finditer(text))
    if not headings:
        return
    block = text[headings[-1].end():].strip()
    if len(block) > 6000:
        return
    for line in block.splitlines():
        if re.match(r'^\s*(?:#{1,5} |---|```)', line) and '→' not in line:
            break
        match = PAIR.match(line)
        if not match:
            continue
        before, after = [x.strip(" *_`~“”\"") for x in match.groups()]
        if not before or not after or before.lower() == 'original' or len(line) > 1200:
            continue
        after, *note = re.split(r'\s+[—–]\s+|[（(](?=[\u4e00-\u9fff])', after, 1)
        yield before, after.strip(" *_`"), note[0].rstrip('）)') if note else ''


# Explicit agent suggestions only. Never use the private prompt as public text.
NATURAL = re.compile(
    r'^(?:(?:a |even |slightly )?more[ -]natural(?: (?:phrasing|version|alternative|expression|way to say it|suggestion))?'
    r'|natural (?:phrasing|alternative|version)|更自然(?:的)?(?:表达|说法|版本|表述)?)[ \t*_]*[:：][ \t*_]*(.*)$', re.I)
LABEL = re.compile(r'^(original|correction|corrected|explanation|why|原句|解释|说明)[ *_]*[:：][ *_]*(.*)$', re.I)
NATURAL_TAG = 'natural:v1:'


def clean(value):
    return value.strip(' *_~“”"`')


INLINE_NATURAL = re.compile(
    r'^(.*?)\s*([（(;；/]|,\s*but|—|–)\s*(?:more natural(?: phrasing)?|更自然(?:的表达)?)'
    r'\s*[:：]\s*(.+)$', re.I)


def split_inline(correction, note):
    """Normalize embedded alternatives without changing the original record ID."""
    match = INLINE_NATURAL.match(correction)
    if not match:
        return correction, note
    fixed, delimiter, phrase = match.groups()
    if delimiter in '(（' and phrase.endswith((')', '）')):
        phrase = phrase[:-1]
    if not clean(phrase) or not clean(fixed):
        return correction, note
    return clean(phrase), NATURAL_TAG + json.dumps([clean(fixed), note], ensure_ascii=False)


def suggestions(text):
    headers = list(HEADER.finditer(text))
    if not headers:
        return
    block = text[headers[-1].end():].strip()
    if len(block) > 6000:
        return
    original = corrected = pending = ''
    found = []
    for raw in block.splitlines():
        if re.match(r'^\s*(?:---|~{3}|#{1,5} |`{3})', raw):
            break
        line = re.sub(r'^(?:\d+[.)]\s*|[-+•>*_⭐🌟💡✅✍️\s])+', '', raw)
        if not line:
            continue
        match = NATURAL.match(line)
        label = LABEL.match(line)
        if match:
            pending, value = 'natural', match[1]
        elif label:
            pending, value = label[1].lower(), label[2]
        elif pending:
            value = line
        else:
            continue
        if not value:
            continue
        kind, pending = pending, ''
        if len(value) > 1200:
            continue
        if kind in ('original','原句'):
            original, corrected = clean(value), ''
        elif kind in ('corrected','correction'):
            corrected = clean(value)
        elif kind == 'natural':
            pair = PAIR.match(value)
            if pair:
                original, value = clean(pair[1]), pair[2]
            parts = re.split(r'\s+[—–]\s+(?=[\u4e00-\u9fff])|[（(](?=[\u4e00-\u9fff])', value, 1)
            natural = clean(parts[0])
            if re.search('[a-zA-Z]', natural):
                found.append([original, natural, corrected, parts[1].rstrip('）)') if len(parts)>1 else ''])
            original = corrected = ''
        elif found:
            found[-1][3] = clean(value)
    yield from found


def save_natural(db, agent, m, ts, prompt):
    text = content(m)
    variants = list(suggestions(text))
    if not variants:
        return
    pairs = list(parse(text))
    mid = m.get('message_id') or m.get('id') or ts
    for old, natural, correction, explanation in variants:
        if not old and len(pairs) == 1 and len(variants) == 1:
            source, fixed, _ = pairs[0]
            if not NATURAL.match(source.lstrip('⭐ *')):
                old, correction = source, fixed
        key = json.dumps([agent, mid, 'natural', old, natural])
        uid = hashlib.sha256(key.encode()).hexdigest()
        note = NATURAL_TAG + json.dumps([correction, explanation], ensure_ascii=False)
        db.execute('INSERT OR IGNORE INTO checks(id,agent,at,original,correction,note,prompt) VALUES(?,?,?,?,?,?,?)',
                   (uid, agent, stamp(ts), old, natural, note, prompt))



def content(m):
    body = m.get('content') or ''
    if isinstance(body, str):
        return body
    return '\n'.join(x.get('text') or '' for x in body if isinstance(x, dict)
                     and x.get('type') in ('text', 'input_text', 'output_text'))


def stamp(value):
    if isinstance(value, (float, int)):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value).isoformat(timespec='seconds')
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone().replace(tzinfo=None).isoformat(timespec='seconds')


def connect(path=DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS checks(id TEXT PRIMARY KEY, agent TEXT, at TEXT,
        original TEXT, correction TEXT, note TEXT, prompt TEXT, favorite INTEGER DEFAULT 0,
        learned INTEGER DEFAULT 0, dirty INTEGER DEFAULT 0, version INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS scans(source TEXT PRIMARY KEY, marker TEXT);
    """)
    return db


def save(db, agent, m, ts, prompt):
    if 'english' not in content(m).lower():
        return
    save_natural(db, agent, m, ts, prompt)
    for i, (old, new, note) in enumerate(parse(content(m))):
        if NATURAL.match(old.lstrip('⭐ *')):
            continue
        at = stamp(ts)
        key = json.dumps([agent, m.get('message_id') or m.get('id') or ts, i, old, new])
        uid = hashlib.sha256(key.encode()).hexdigest()
        new, note = split_inline(new, note)
        db.execute('INSERT OR IGNORE INTO checks(id,agent,at,original,correction,note,prompt) VALUES(?,?,?,?,?,?,?)',
                   (uid, agent, at, old, new, note, prompt))


def lines(file):
    if file.suffix == '.zst':
        import io
        import zstandard
        with file.open('rb') as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
            yield from io.TextIOWrapper(reader, encoding='utf8', errors='replace')
    else:
        yield from logs._iter_dsh_jsonl(file)


def read_file(db, agent, file):
    prompt = ''
    for line in lines(file):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        kind = o.get('type')
        ts = o.get('timestamp')
        if agent == 'Codex':
            m = o.get('payload') or {}
            if kind != 'response_item' or m.get('type') != 'message':
                continue
        elif agent == 'DSH':
            if kind not in ('assistant/message', 'user/message'):
                continue
            data = o.get('data') or {}
            m = data.get('message') or data
            ts = o.get('time')
        elif kind == 'message':
            m = o
        else:
            continue
        if m.get('role') == 'user':
            prompt = content(m)
        elif m.get('role') == 'assistant' and ts:
            save(db, agent, m, ts, prompt)


def scan(db):
    markers = dict(db.execute('SELECT * FROM scans'))
    roots = [('Codex', logs._CODEX_SESSIONS_DIR), ('Codex', logs._CODEX_ARCHIVED_DIR),
             ('WorkBuddy', logs._WORKBUDDY_PROJECTS_DIR),
             ('DSH', Path(os.getenv('DSH_HOME') or r'D:\DSH\home') / 'sessions')]
    for agent, folder in roots:
        for file in folder.rglob('*.jsonl*'):
            if file.suffix not in ('.jsonl', '.zstd', '.zst'):
                continue
            try:
                stat = file.stat()
                marker = f'v2:{stat.st_size}:{stat.st_mtime_ns}'
                if markers.get(str(file)) == marker:
                    continue
                with db:
                    read_file(db, agent, file)
                    db.execute('REPLACE INTO scans VALUES(?,?)', (str(file), marker))
            except Exception:
                logging.exception('Journal scan failed: %s', agent)
    if not logs._DEVIN_DB.exists():
        return
    with closing(sqlite3.connect(logs._DEVIN_DB.as_uri()+'?mode=ro', uri=True)) as src:
        cursor = int(markers.get('Devin:v2', 0))
        end = src.execute('SELECT max(row_id) FROM message_nodes').fetchone()[0] or 0
        # Recheck the tail: streamed replies can finish after a scan observed
        # the first version. Stable IDs make replay idempotent.
        cursor = max(0, min(cursor, end) - 32)
        rows = src.execute("""SELECT session_id,row_id,chat_message,created_at FROM message_nodes
            WHERE row_id>? AND row_id<=? AND chat_message LIKE '%english check%'
            ORDER BY row_id""", (cursor, end))
        with db:
            for sid, row, body, created in rows:
                m = json.loads(body)
                if m.get('role') != 'assistant' or not HEADER.search(content(m)):
                    continue
                prev = src.execute("""SELECT chat_message FROM message_nodes WHERE session_id=?
                    AND row_id<? AND json_extract(chat_message,'$.role')='user'
                    AND json_extract(chat_message,'$.metadata.is_user_input')=1
                    ORDER BY row_id DESC LIMIT 1""", (sid, row)).fetchone()
                save(db, 'Devin', m, (m.get('metadata') or {}).get('created_at') or created,
                     content(json.loads(prev[0])) if prev else '')
            db.execute("REPLACE INTO scans VALUES('Devin:v2',?)", (str(end),))


if __name__ == '__main__':
    with closing(connect()) as conn:
        scan(conn)
        print([tuple(r) for r in conn.execute('SELECT agent,count(*) FROM checks GROUP BY agent')])
