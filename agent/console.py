"""The agent in the terminal, without Telegram: for trying it out and for testing.

Every person of the team gets a simulated chat, so messages to helpers (new task, reminder) appear
here too. Buttons are numbered: type #3 to press button 3, as the person whose chat it is in.
/als Name switches who you are. The console keeps its own state in var/console/, apart from the bot.
"""
import html
import re
import sys
from dataclasses import replace

from .chat import Engine
from .config import Config
from .messages import Msg
from .store import ROOT, Store

BASE_UID = 1000


def plain(text: str) -> str:
    text = re.sub(r'</?b>', '*', text)
    text = re.sub(r'</?(?:i|s|code)>', '', text)
    return html.unescape(re.sub(r'<[^>]+>', '', text))


class Console:
    def __init__(self, config: Config, as_name: str | None = None, store: Store | None = None,
                 client_factory=None, out=None):
        self.store = store or Store(var_dir=ROOT / 'var' / 'console')
        self.out = out or sys.stdout
        staff = self.store.staff()
        self.uids = {p['id']: BASE_UID + i for i, p in enumerate(staff)}
        self.names = {uid: p['name'] for p, uid in zip(staff, self.uids.values())}
        for p in staff:  # every person has a (simulated) chat
            uid = self.uids[p['id']]
            rec = self.store.user(uid)
            if not rec or rec.get('staff') != p['id']:
                self.store.save_user(uid, {'staff': p['id'], 'role': 'organisator' if p.get('role') == 'organisatorin'
                                           else 'helfer', 'chat': uid, 'linked': 'console'})
        organizer = next((p for p in staff if p.get('role') == 'organisatorin'), staff[0])
        config = replace(config, organizer_ids=frozenset({self.uids[organizer['id']]}))
        self.engine = Engine(config, self.store, client_factory=client_factory, origin='console')
        person = self.store.find_person(as_name) if as_name else organizer
        self.uid = self.uids[(person or organizer)['id']]
        self.messages: dict[int, dict] = {}     # message id -> {chat, text, buttons}
        self.buttons: dict[int, tuple] = {}     # number -> (chat, message id, callback data)
        self._next_mid = 1
        self._next_button = 1

    @property
    def name(self) -> str:
        return self.names[self.uid]

    # ------------------------------------------------------------------ input

    def say(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        if re.fullmatch(r'#\d+', line):
            return self.press(int(line[1:]))
        if line.lower().startswith('/als'):
            return self.switch(line[4:].strip())
        msgs = self.engine.handle_text(self.uid, self.uid, line, self.name,
                                       on_wait=lambda s: self.print(f"⏳ warte {round(s)} s auf das Sprachmodell …"))
        self.show(self.uid, msgs)
        self.deliver()

    def press(self, number: int) -> None:
        if number not in self.buttons:
            self.print('(Diesen Button gibt es nicht oder nicht mehr.)')
            return
        chat, mid, data = self.buttons[number]
        toast, msgs = self.engine.handle_button(chat, chat, mid, data)
        if toast:
            self.print(f"  [{toast}]")
        self.show(chat, msgs)
        self.deliver()

    def switch(self, name: str) -> None:
        person = self.store.find_person(name) if name else None
        if not person:
            self.print(f"Als wer? {', '.join(self.names.values())}")
            return
        self.uid = self.uids[person['id']]
        self.print(f"🎭 Du bist jetzt {person['name']}.")

    # ------------------------------------------------------------------ output

    def print(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def show(self, chat: int, msgs: list[Msg]) -> None:
        for msg in msgs:
            target = msg.chat or chat
            if msg.edit and msg.edit in self.messages:
                stored = self.messages[msg.edit]
                self._drop_buttons(msg.edit)
                stored['buttons'] = msg.buttons
                if not msg.markup_only:
                    stored['text'] = msg.text
                if msg.markup_only and not msg.buttons:
                    self.engine.sent(target, msg.edit, msg)
                    continue  # buttons removed: nothing to show
                mid, header = msg.edit, '(aktualisiert)'
            else:
                mid, header = self._next_mid, ''
                self._next_mid += 1
                self.messages[mid] = {'chat': target, 'text': msg.text, 'buttons': msg.buttons}
            self.engine.sent(target, mid, msg)
            self._render(mid, header)

    def _render(self, mid: int, header: str = '') -> None:
        stored = self.messages[mid]
        who = '' if stored['chat'] == self.uid else f"📨 an {self.names.get(stored['chat'], stored['chat'])}: "
        lines = [f"{who}{header}".strip()] if who or header else []
        lines.append(plain(stored['text']))
        for row in stored['buttons'] or []:
            labels = []
            for label, data in row:
                n = self._next_button
                self._next_button += 1
                self.buttons[n] = (stored['chat'], mid, data)
                labels.append(f"[#{n} {label}]")
            lines.append('  ' + ' '.join(labels))
        self.print('\n' + '\n'.join(x for x in lines if x))

    def _drop_buttons(self, mid: int) -> None:
        for n in [n for n, (_, m, _) in self.buttons.items() if m == mid]:
            del self.buttons[n]

    def deliver(self) -> None:
        """Messages to other people (and reminders) that the bot would send now."""
        for m in self.engine.pending():
            self.show(m['chat'], [Msg(m['text'], m['buttons'], chat=m['chat'])])
            self.engine.mark_sent(m['id'])

    def run(self) -> None:
        if hasattr(self.out, 'reconfigure'):
            try:
                self.out.reconfigure(encoding='utf-8')
            except (AttributeError, ValueError):
                pass
        self.print(f"Planungsassistent in der Konsole – du bist {self.name}. Agent-Zeit: "
                   f"{self.engine.clock.now():%d.%m.%Y %H:%M}. Buttons: #Nummer · /als Name · /hilfe · exit")
        if not self.engine.has_model:
            self.print('(Kein Sprachmodell konfiguriert: nur Befehle, Korrekturen und Buttons.)')
        self.deliver()
        while True:
            try:
                line = input(f"\n{self.name}> ")
            except (EOFError, KeyboardInterrupt):
                break
            if line.strip().lower() in ('exit', 'quit', '/exit'):
                break
            try:
                self.say(line)
            except Exception as e:  # keep the session alive while trying things out
                import traceback
                traceback.print_exc()
                self.print(f"⚠️ {type(e).__name__}: {e}")
