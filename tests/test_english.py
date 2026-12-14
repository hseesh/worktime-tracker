import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

from tracker import english, journal_sync


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'english.db'
        self.db = english.connect(self.path)
        self.addCleanup(self.db.close)

    def test_parse(self):
        self.assertEqual(list(english.parse('ordinary → text')), [])
        self.assertEqual(list(english.parse('**English check:** “i” → “I”')), [('i','I','')])
        self.assertEqual(list(english.parse('### English check\n- `i` → `I`（大写）\n---\na → b')),
                         [('i','I','大写')])

    def test_natural_without_error(self):
        m = dict(content='**English check**\n- ⭐ **More natural:** “Sounds good to me.”\n💡 Explanation: 口语里更常用。')
        for _ in range(2):
            english.save(self.db, 'Codex', m, 1700000000000, 'private')
        rows = self.db.execute('SELECT * FROM checks').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['original'], '')
        self.assertEqual(rows[0]['correction'], 'Sounds good to me.')
        self.assertEqual(json.loads(rows[0]['note'].removeprefix(english.NATURAL_TAG)), ['', '口语里更常用。'])
        self.assertEqual(list(english.suggestions('More natural: unrelated')), [])

    def test_natural_and_grammar(self):
        msg = 'English check\n- Why it slow → Why is it slow?\nMore natural:\nWhy is it taking so long?'
        english.save(self.db, 'Devin', dict(content=msg), 1700000000000, 'private')
        row = self.db.execute("SELECT * FROM checks WHERE note LIKE 'natural:%'").fetchone()
        self.assertEqual(row['original'], 'Why it slow')
        self.assertEqual(row['correction'], 'Why is it taking so long?')
        self.assertEqual(json.loads(row['note'].removeprefix(english.NATURAL_TAG))[0], 'Why is it slow?')
        self.assertEqual(self.db.execute('SELECT count(*) FROM checks').fetchone()[0], 2)

    def test_natural_arrow(self):
        msg = '### English check\n- 更自然的表达：I agree. → I’m with you.（更口语化）'
        english.save(self.db, 'DSH', dict(content=msg), 1700000000000, 'private')
        rows = self.db.execute('SELECT * FROM checks').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['original'], 'I agree.')
        self.assertEqual(rows[0]['correction'], 'I’m with you.')


    def test_devin_embedded_alternative(self):
        msg = '**English check**\n- “原句” → “Which agent is this?” (More natural: “Can you identify this agent?”)'
        for _ in range(2):
            english.save(self.db, 'Devin', dict(content=msg), 1700000000000, 'private')
        rows = self.db.execute('SELECT * FROM checks').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['correction'], 'Can you identify this agent?')
        self.assertEqual(json.loads(rows[0]['note'].removeprefix(english.NATURAL_TAG)), ['Which agent is this?', ''])
        self.assertEqual(english.split_inline('Keep it (optional)', ''), ('Keep it (optional)', ''))

    def test_transcripts(self):
        for agent in ['WorkBuddy', 'DSH', 'Codex']:
            events = []
            for role, text in [('user','private'), ('assistant','English check\n- abc -> ABC')]:
                m = dict(role=role, content=[dict(type='text',text=text)], id=role, type='message')
                if agent == 'DSH':
                    o = dict(type=role+'/message', time=1700000000000, data=m if role=='user' else dict(message=m))
                elif agent == 'Codex':
                    o = dict(type='response_item', timestamp='2026-12-01T00:00:00Z', payload=m)
                else:
                    o = dict(m, timestamp=1700000000000)
                events.append(json.dumps(o))
            p = self.path.with_suffix('.jsonl')
            p.write_text('\n'.join(events))
            for _ in range(2):
                english.read_file(self.db, agent, p)
        self.assertEqual(self.db.execute("SELECT count(*) FROM checks WHERE prompt='private'").fetchone()[0], 3)

    def test_sync_and_api(self):
        app = Flask(__name__)
        journal_sync.register(app)
        client = app.test_client()
        english.save(self.db,'Codex',dict(content='English check: foo → Foo'),1700000000000,'private')
        self.db.commit()
        with patch.object(journal_sync, 'connect', lambda: english.connect(self.path)):
            card = client.get('/api/english').json['cards'][0]
            self.assertEqual(client.get('/api/english',headers={'Host':'other.test'}).status_code,403)
            edit = dict(id=card['id'],field='favorite',value=True)
            self.assertEqual(client.post('/api/english',json=edit).status_code,204)
            self.assertEqual(client.post('/api/english',json=dict(edit,field='prompt')).status_code,400)
        config = SimpleNamespace(supabase=dict(url='https://example.test',anon_key='public'))
        seen = []
        def post(url, json, **kwargs):
            self.assertNotIn('private',str(json))
            self.assertNotIn('prompt',str(json))
            seen.extend(json.get('edits',[]))
            rows = [dict(card,version=3,learned=1,favorite=1)] if json.get('items') else []
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:rows)
        with patch.object(journal_sync.requests, 'post', post):
            journal_sync.sync(self.db,config,'test')
        self.assertEqual(seen,[dict(id=card['id'],favorite=1)])
        self.assertEqual(tuple(self.db.execute('SELECT learned,dirty,prompt FROM checks').fetchone()),(1,0,'private'))
