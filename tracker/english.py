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
    for i, (old, new, note) in enumerate(parse(content(m))):
        at = stamp(ts)
        key = json.dumps([agent, m.get('message_id') or m.get('id') or ts, i, old, new])
        uid = hashlib.sha256(key.encode()).hexdigest()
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
                marker = f'{stat.st_size}:{stat.st_mtime_ns}'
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
        cursor = int(markers.get('Devin', 0))
        end = src.execute('SELECT max(row_id) FROM message_nodes').fetchone()[0] or 0
        if end == cursor:
            return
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
            db.execute("REPLACE INTO scans VALUES('Devin',?)", (str(end),))


if __name__ == '__main__':
    with closing(connect()) as conn:
        scan(conn)
        print([tuple(r) for r in conn.execute('SELECT agent,count(*) FROM checks GROUP BY agent')])
