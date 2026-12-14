"""PC publishing and incremental two-way sync. Only explicit card fields leave this machine."""
import hashlib
import logging
import secrets
from contextlib import closing
from urllib.parse import urlsplit

import requests
from flask import jsonify, request

from tracker.english import DATA, connect, scan

KEY = DATA / 'english-pair.txt'
SETUP = DATA / 'english-setup.sql'
FIELDS = 'id,agent,at,original,correction,note'
FLAGS = {'favorite': 1, 'learned': 2}
status = 'Local only'


def prepare():
    DATA.mkdir(exist_ok=True)
    if not KEY.exists():
        KEY.write_text(secrets.token_urlsafe(32), encoding='ascii')
    key = KEY.read_text(encoding='ascii').strip()
    if len(key) < 40:
        raise ValueError('Invalid journal key')
    sql = (DATA.parent / 'english.sql').read_text(encoding='utf8')
    SETUP.write_text(sql.replace('PAIR_HASH', hashlib.sha256(key.encode()).hexdigest()), encoding='utf8')
    return key


def sync(db, config, key):
    url = config.supabase['url'].rstrip('/')
    if urlsplit(url).scheme != 'https':
        raise ValueError('HTTPS required')
    # Verify the paired RPC exists before transmitting any corrections.
    probe = requests.post(url + '/rest/v1/rpc/english_journal',
                          headers={'apikey': config.supabase['anon_key']},
                          json=dict(pair_key=key, since=9223372036854775807),
                          timeout=15, allow_redirects=False)
    probe.raise_for_status()
    if probe.json() != []:
        raise RuntimeError('Invalid journal endpoint')
    while True:
        batch = db.execute(f'SELECT {FIELDS},dirty,favorite,learned,version FROM checks '
                           'WHERE version=0 OR dirty!=0 LIMIT 100').fetchall()
        items = [{k: r[k] for k in FIELDS.split(',')} for r in batch if not r['version']]
        edits = [dict(id=r['id'], **{k: r[k] for k, bit in FLAGS.items() if r['dirty'] & bit})
                 for r in batch if r['dirty']]
        since = db.execute('SELECT coalesce(max(version),0) FROM checks').fetchone()[0]
        response = requests.post(url + '/rest/v1/rpc/english_journal',
                                 headers={'apikey': config.supabase['anon_key']},
                                 json=dict(pair_key=key, since=since, items=items, edits=edits),
                                 timeout=20, allow_redirects=False)
        response.raise_for_status()
        rows = response.json()
        with db:
            for r in batch:
                db.execute('UPDATE checks SET dirty=0 WHERE id=? AND dirty=? AND favorite=? AND learned=?',
                           (r['id'], r['dirty'], r['favorite'], r['learned']))
            for card in rows:
                db.execute(f"""INSERT INTO checks({FIELDS},favorite,learned,version)
                    VALUES(:id,:agent,:at,:original,:correction,:note,:favorite,:learned,:version)
                    ON CONFLICT(id) DO UPDATE SET version=:version,
                    favorite=CASE WHEN dirty&1 THEN favorite ELSE :favorite END,
                    learned=CASE WHEN dirty&2 THEN learned ELSE :learned END""", card)
        if not rows and not batch:
            return
        if not rows and items:
            raise RuntimeError('Cloud did not acknowledge new cards')


def worker(config, stop):
    global status
    while not stop.is_set():
        try:
            with closing(connect()) as db:
                scan(db)
                if config.supabase_enabled and KEY.exists():
                    try:
                        sync(db, config, KEY.read_text(encoding='ascii').strip())
                        status = 'Synced'
                    except Exception:
                        status = 'Local · check cloud setup'
        except Exception:
            logging.exception('English journal update failed')
        stop.wait(90)


def register(app):
    @app.route('/api/english', methods=['GET','POST'])
    def journal():
        if request.host.split(':')[0] not in ('127.0.0.1','localhost'):
            return '', 403
        if request.headers.get('Sec-Fetch-Site') == 'cross-site':
            return '', 403
        with closing(connect()) as db:
            if request.method == 'POST':
                edit = request.get_json()
                flag = edit.get('field')
                if flag not in FLAGS or type(edit.get('value')) is not bool:
                    return '', 400
                with db:
                    result = db.execute(f'UPDATE checks SET {flag}=?,dirty=dirty|? WHERE id=?',
                                        (edit['value'], FLAGS[flag], edit.get('id')))
                return ('', 204 if result.rowcount else 404)
            rows = db.execute(f'SELECT {FIELDS},favorite,learned,prompt FROM checks ORDER BY at DESC')
            return jsonify(cards=[dict(r) for r in rows], status=status), {'Cache-Control':'no-store'}


if __name__ == '__main__':
    prepare()
    print('Public mobile setup and PC-only upload credentials prepared in data/.')
