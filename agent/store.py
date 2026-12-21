"""All persistent state: seed data in data/ (versioned) and live state in var/ (git-ignored).

data/   staff.json, resources.json, rules.json, templates/*.json   read only
        history.json, learned.json, feedback.jsonl                  seeds of the live files
var/    history.json, learned.json, feedback.jsonl                  grow while the agent is used
        templates/<type>.v<N>.json                                  template versions saved by the user
        proposals.json  users.json  outbox.json  settings.json  state.json

On first use every live file is created from its seed. `reset()` restores the seeds (demo, usability
test) and keeps the Telegram links. One process with several threads: every access holds `lock`, and
every file is written atomically (temporary file + rename), so a crash never leaves half a file.
"""
import json
import os
import secrets
import shutil
import threading
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
VAR_DIR = ROOT / 'var'

SEEDED = ('history.json', 'learned.json', 'feedback.jsonl')
EMPTY = {
    'proposals.json': {'proposals': {}},
    'users.json': {'users': {}, 'invites': {}},
    'outbox.json': {'messages': []},
    'settings.json': {'autonomy': {}},
    'state.json': {'done': []},
}
AUTONOMY_LEVELS = ('fragen', 'direkt')


def new_id(prefix: str = '') -> str:
    return prefix + secrets.token_hex(3)


def fold(text) -> str:
    """For matching names: lower case, umlauts as ae/oe/ue, no accents, single spaces."""
    text = str(text or '').strip().casefold().translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'}))
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    return ' '.join(text.split())


class Store:
    def __init__(self, data_dir: Path = DATA_DIR, var_dir: Path = VAR_DIR):
        self.data_dir, self.var_dir = Path(data_dir), Path(var_dir)
        self.lock = threading.RLock()
        self._ensure()

    # ------------------------------------------------------------------ files

    def _ensure(self) -> None:
        with self.lock:
            (self.var_dir / 'templates').mkdir(parents=True, exist_ok=True)
            for name in SEEDED:
                if not (self.var_dir / name).exists():
                    shutil.copyfile(self.data_dir / name, self.var_dir / name)
            for name, default in EMPTY.items():
                if not (self.var_dir / name).exists():
                    self._write(self.var_dir / name, default)

    def reset(self, keep_users: bool = True) -> None:
        """Back to the seed state. Telegram links stay unless keep_users is False."""
        with self.lock:
            for name in SEEDED:
                shutil.copyfile(self.data_dir / name, self.var_dir / name)
            for name, default in EMPTY.items():
                if name == 'users.json' and keep_users:
                    continue
                self._write(self.var_dir / name, default)
            for path in (self.var_dir / 'templates').glob('*.json'):
                path.unlink()

    @staticmethod
    def _read(path: Path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)

    @staticmethod
    def _write(path: Path, data) -> None:
        tmp = path.with_suffix(path.suffix + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def _var(self, name: str):
        with self.lock:
            return self._read(self.var_dir / name)

    def _save_var(self, name: str, data) -> None:
        with self.lock:
            self._write(self.var_dir / name, data)

    # ------------------------------------------------------------------ static data

    def staff(self) -> list[dict]:
        return self._read(self.data_dir / 'staff.json')['people']

    def person(self, pid: str | None) -> dict | None:
        return next((p for p in self.staff() if p['id'] == pid), None)

    def name(self, pid: str | None) -> str:
        person = self.person(pid)
        return person['name'] if person else (pid or '–')

    def find_person(self, text) -> dict | None:
        """By id or name, case and umlauts ignored; a unique prefix of at least 3 letters is enough."""
        key = fold(text)
        if not key:
            return None
        people = self.staff()
        exact = [p for p in people if key in (fold(p['id']), fold(p['name']))]
        if exact:
            return exact[0]
        prefix = [p for p in people if len(key) >= 3 and fold(p['name']).startswith(key)]
        return prefix[0] if len(prefix) == 1 else None

    def organizers(self) -> list[dict]:
        return [p for p in self.staff() if p.get('role') == 'organisatorin']

    def skills(self) -> list[str]:
        return sorted({s for p in self.staff() for s in p.get('skills', [])})

    def resources(self) -> dict:
        return self._read(self.data_dir / 'resources.json')

    def resource(self, rid: str | None) -> dict | None:
        res = self.resources()
        return next((r for r in res['rooms'] + res['materials'] if r['id'] == rid), None)

    def resource_name(self, rid: str | None) -> str:
        r = self.resource(rid)
        return r['name'] if r else (rid or '–')

    def find_resource(self, text) -> dict | None:
        key = fold(text).replace('raum ', '')
        res = self.resources()
        for r in res['rooms'] + res['materials']:
            if key in (fold(r['id']), fold(r['name']), fold(r['name']).replace('raum ', '')):
                return r
        return None

    def rules(self) -> dict:
        rules = self._read(self.data_dir / 'rules.json')
        rules['autonomy'] = {**rules.get('autonomy', {}), **self._var('settings.json').get('autonomy', {})}
        return rules

    def autonomy(self, action: str) -> str:
        level = self.rules()['autonomy'].get(action, 'fragen')
        return level if level in AUTONOMY_LEVELS else 'fragen'

    def set_autonomy(self, action: str, level: str) -> None:
        with self.lock:
            settings = self._var('settings.json')
            settings.setdefault('autonomy', {})[action] = level
            self._save_var('settings.json', settings)

    def clock_offset(self) -> float | None:
        """Seconds the demo clock runs ahead of (or behind) real time, kept across restarts."""
        return self._var('settings.json').get('clock_offset_s')

    def set_clock_offset(self, seconds: float) -> None:
        with self.lock:
            settings = self._var('settings.json')
            settings['clock_offset_s'] = round(seconds)
            self._save_var('settings.json', settings)

    # ------------------------------------------------------------------ templates

    def _template_files(self):
        yield from sorted((self.data_dir / 'templates').glob('*.json'))
        yield from sorted((self.var_dir / 'templates').glob('*.json'))

    def template_versions(self, event_type: str) -> list[dict]:
        found = {}
        for path in self._template_files():
            tpl = self._read(path)
            if tpl.get('type') == event_type:
                found[tpl.get('version', 1)] = tpl
        return [found[v] for v in sorted(found)]

    def templates(self) -> dict[str, dict]:
        latest = {}
        for path in self._template_files():
            tpl = self._read(path)
            if tpl['type'] not in latest or tpl.get('version', 1) >= latest[tpl['type']].get('version', 1):
                latest[tpl['type']] = tpl
        return latest

    def template(self, event_type: str | None) -> dict | None:
        if not event_type:
            return None
        templates = self.templates()
        key = fold(event_type)
        return templates.get(key) or next((t for t in templates.values() if fold(t.get('name')) == key), None)

    def save_template(self, tpl: dict) -> None:
        with self.lock:
            self._write(self.var_dir / 'templates' / f"{tpl['type']}.v{tpl['version']}.json", tpl)

    # ------------------------------------------------------------------ events (history)

    def events(self) -> list[dict]:
        return self._var('history.json')['events']

    def event(self, eid: str | None) -> dict | None:
        return next((e for e in self.events() if e['id'] == eid), None)

    def save_event(self, event: dict) -> None:
        with self.lock:
            data = self._var('history.json')
            events = [e for e in data['events'] if e['id'] != event['id']]
            events.append(event)
            data['events'] = sorted(events, key=lambda e: (e['date'], e.get('start') or ''))
            self._save_var('history.json', data)

    # ------------------------------------------------------------------ feedback (corrections)

    def feedback(self) -> list[dict]:
        with self.lock:
            path = self.var_dir / 'feedback.jsonl'
            with open(path, encoding='utf-8') as f:
                return [json.loads(line) for line in f if line.strip()]

    def add_feedback(self, entry: dict) -> dict:
        with self.lock:
            entry = {'id': new_id('f'), **entry}
            with open(self.var_dir / 'feedback.jsonl', 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
            return entry

    def update_feedback(self, ids: set[str], **changes) -> None:
        with self.lock:
            entries = [({**e, **changes} if e.get('id') in ids else e) for e in self.feedback()]
            tmp = self.var_dir / 'feedback.jsonl.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                f.writelines(json.dumps(e, ensure_ascii=False) + '\n' for e in entries)
            os.replace(tmp, self.var_dir / 'feedback.jsonl')

    # ------------------------------------------------------------------ lessons (what the agent learned)

    def lessons(self) -> list[dict]:
        return self._var('learned.json')['lessons']

    def lesson(self, lid: str) -> dict | None:
        return next((l for l in self.lessons() if l['id'] == lid), None)

    def save_lesson(self, lesson: dict) -> None:
        with self.lock:
            data = self._var('learned.json')
            data['lessons'] = [l for l in data['lessons'] if l['id'] != lesson['id']] + [lesson]
            self._save_var('learned.json', data)

    def delete_lessons(self, ids: set[str]) -> None:
        with self.lock:
            data = self._var('learned.json')
            data['lessons'] = [l for l in data['lessons'] if l['id'] not in ids]
            self._save_var('learned.json', data)

    # ------------------------------------------------------------------ proposals (wait for a button)

    def proposal(self, pid: str) -> dict | None:
        return self._var('proposals.json')['proposals'].get(pid)

    def proposals(self, kind: str | None = None, status: str | None = None, chat: int | None = None) -> list[dict]:
        found = self._var('proposals.json')['proposals'].values()
        return sorted((p for p in found if (kind is None or p['kind'] == kind)
                       and (status is None or p['status'] == status)
                       and (chat is None or p.get('chat') == chat)), key=lambda p: p['created'])

    def save_proposal(self, proposal: dict) -> None:
        with self.lock:
            data = self._var('proposals.json')
            data['proposals'][proposal['id']] = proposal
            self._save_var('proposals.json', data)

    # ------------------------------------------------------------------ telegram users

    def users(self) -> dict:
        return self._var('users.json')['users']

    def user(self, uid: int) -> dict | None:
        return self.users().get(str(uid))

    def save_user(self, uid: int, user: dict) -> None:
        with self.lock:
            data = self._var('users.json')
            data['users'][str(uid)] = user
            self._save_var('users.json', data)

    def chats_of(self, staff_id: str) -> list[int]:
        return [u['chat'] for u in self.users().values() if u.get('staff') == staff_id and u.get('chat')]

    def organizer_chats(self) -> list[int]:
        return [u['chat'] for u in self.users().values() if u.get('role') == 'organisator' and u.get('chat')]

    def create_invite(self, staff_id: str, role: str, by: str, created: str) -> str:
        with self.lock:
            data = self._var('users.json')
            code = secrets.token_urlsafe(9)
            data['invites'][code] = {'staff': staff_id, 'role': role, 'by': by, 'created': created}
            self._save_var('users.json', data)
            return code

    def use_invite(self, code: str) -> dict | None:
        with self.lock:
            data = self._var('users.json')
            invite = data['invites'].pop(code, None)
            if invite:
                self._save_var('users.json', data)
            return invite

    # ------------------------------------------------------------------ outbox (messages to other people)

    def queue(self, chat: int, text: str, send_after: str, buttons=None, key: str | None = None) -> None:
        with self.lock:
            data = self._var('outbox.json')
            data['messages'].append({'id': new_id('m'), 'chat': chat, 'text': text, 'buttons': buttons,
                                     'send_after': send_after, 'key': key, 'sent': None})
            self._save_var('outbox.json', data)

    def outbox(self) -> list[dict]:
        return self._var('outbox.json')['messages']

    def mark_sent(self, mid: str, when: str) -> None:
        with self.lock:
            data = self._var('outbox.json')
            for m in data['messages']:
                if m['id'] == mid:
                    m['sent'] = when
            # keep the last 500 sent messages, all unsent ones
            sent = [m for m in data['messages'] if m['sent']]
            data['messages'] = [m for m in data['messages'] if not m['sent']] + sent[-500:]
            self._save_var('outbox.json', data)

    # ------------------------------------------------------------------ one-time jobs (reminders sent)

    def is_done(self, key: str) -> bool:
        return key in self._var('state.json')['done']

    def mark_done(self, key: str) -> None:
        with self.lock:
            data = self._var('state.json')
            if key not in data['done']:
                data['done'].append(key)
                self._save_var('state.json', data)
