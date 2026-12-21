"""The conversation engine, independent of the transport (Telegram or the console).

handle_text    a message: command, short correction ("6: Mia"), answer to a question ("ja"),
               "freigeben" / "verwerfen", or else a request for the model
handle_button  a button press (callback data, see render.py)
pending        reminders and queued messages for other people that may go out now

Who may do what: a Telegram user is linked to a person of the team (data/staff.json), either as
organiser (TELEGRAM_ORGANIZER_IDS or an invitation with role 'orga') or as helper (invitation).
Helpers see only their own tasks and profile. Unknown users get their ID and nothing else.

Everything that changes state goes through agent/actions.py and holds the store lock; the model
runs without the lock (it takes seconds), its tool calls take it one at a time.
"""
import re
import threading
from collections import defaultdict, deque
from dataclasses import dataclass

from . import learning, prompts, render, safeguards
from .actions import Actions
from .clock import Clock, fmt_date, parse_moment
from .config import Config
from .errors import Refused, RunAborted
from .llm import ChatClient, RetryingClient
from .log import RunLog, audit
from .loop import Agent
from .messages import Msg
from .render import h
from .store import Store, fold
from .tools import ToolContext, build_registry
from .trigger import Trigger

HISTORY = 8   # messages (user + assistant) the model sees from earlier in the chat
CORRECTION = re.compile(r'^\s*(?:zeile\s*)?(\d{1,2})\s*(?::|\)|=|->|→|\.(?=\s*[^\W\d_]))\s*(.+?)\s*$', re.I)
SPLIT = re.compile(r'[;\n]|,(?=\s*(?:zeile\s*)?\d{1,2}\s*(?::|\)|=|->|→|\.\s*[^\W\d_]))', re.I)
APPROVE = {'freigeben', 'freigabe', 'ok freigeben', 'ja freigeben', 'passt freigeben', 'plan freigeben',
           'speichern', 'rueckblick speichern', 'vorlage speichern'}
DISCARD = {'verwerfen', 'plan verwerfen', 'entwurf verwerfen'}
ANSWERS = {'ja': 'yes', 'ja gerne': 'yes', 'ja bitte': 'yes', 'ja merk dir das': 'yes', 'nein': 'no',
           'nein danke': 'no', 'nur dieses mal': 'once', 'nur einmal': 'once', 'einmalig': 'once'}
ORGANIZER_ONLY = {'pl', 'ex', 'ls', 'pr', 'rp', 'lf', 'lr', 'la', 'fs', 'au', 'rs', 'ev'}
STATUS_TOAST = {'approved': 'Das ist schon erledigt.', 'discarded': 'Dieser Vorschlag wurde verworfen.',
                'superseded': 'Veraltet – es gibt einen neueren Entwurf.'}


@dataclass(frozen=True)
class User:
    uid: int
    chat: int
    staff: str
    role: str          # 'organisator' | 'helfer'
    name: str
    admin: bool = False  # in TELEGRAM_ORGANIZER_IDS: may use /als and /zeit (demo)


def strip(mid: int) -> Msg:
    """Remove the buttons of a message that is no longer valid."""
    return Msg('', None, edit=mid, markup_only=True)


class Engine:
    def __init__(self, config: Config, store: Store | None = None, clock: Clock | None = None,
                 client_factory=None, bot_name: str = '', origin: str = 'telegram'):
        self.config = config
        self.store = store or Store()
        self.clock = clock or self._clock(config, self.store)
        self.acts = Actions(self.store, self.clock)
        self.trigger = Trigger(self.store, self.clock, self.acts)
        self.client_factory = client_factory   # (tool schemas, run log) -> client; None: from the config
        self.bot_name = bot_name
        self.origin = origin
        self._histories: dict[int, deque] = defaultdict(lambda: deque(maxlen=HISTORY))
        self._cards: dict[tuple, int] = {}      # (chat, proposal kind) -> message with the live buttons
        self._lock = threading.Lock()

    @property
    def has_model(self) -> bool:
        return bool(self.client_factory) or self.config.has_model

    # ------------------------------------------------------------------ who is writing

    def identify(self, uid: int, chat: int, first_name: str = '') -> User | None:
        admin = uid in self.config.organizer_ids
        with self.store.lock:
            rec = self.store.user(uid)
            if not rec and admin and self.store.organizers():
                rec = {'staff': self.store.organizers()[0]['id'], 'role': 'organisator', 'chat': chat,
                       'linked': self.acts.now_iso(), 'tg_name': first_name}
                self.store.save_user(uid, rec)
                audit('linked', rec['staff'], via='TELEGRAM_ORGANIZER_IDS')
            if not rec:
                return None
            if rec.get('chat') != chat:
                rec['chat'] = chat
                self.store.save_user(uid, rec)
        person = self.store.person(rec['staff'])
        if not person:
            return None
        return User(uid, chat, rec['staff'], rec['role'], person['name'], admin)

    @staticmethod
    def _stranger(uid: int) -> Msg:
        return Msg("Hallo! Ich bin der Planungsassistent eines Vereins und nur für dessen Mitglieder da.\n\n"
                   f"Deine Telegram-ID: <code>{uid}</code>\n"
                   "• Organisator/in: trag die ID in <code>TELEGRAM_ORGANIZER_IDS</code> in der .env ein und "
                   "starte den Bot neu.\n"
                   "• Helfer/in: lass dir von der Organisation einen Einladungslink geben.")

    # ------------------------------------------------------------------ messages

    def handle_text(self, uid: int, chat: int, text: str, first_name: str = '', on_wait=None) -> list[Msg]:
        text = (text or '').strip()
        if not text:
            return []
        if text.startswith('/'):
            head, _, arg = text[1:].partition(' ')
            cmd, arg = head.split('@')[0].lower(), arg.strip()
            if cmd == 'start' and arg:
                with self.store.lock:
                    return self._finish(chat, self._start_with_code(uid, chat, arg, first_name))
            user = self.identify(uid, chat, first_name)
            if not user:
                return [self._stranger(uid)]
            with self.store.lock:
                return self._finish(chat, self._command(user, cmd, arg))
        user = self.identify(uid, chat, first_name)
        if not user:
            return [self._stranger(uid)]
        if user.role == 'organisator':
            with self.store.lock:
                try:
                    msgs = self._shortcut(user, text)
                except Refused as e:
                    msgs = [Msg(f"⚠️ {h(e)}")]
            if msgs is not None:
                return self._finish(chat, msgs)
        return self._finish(chat, self._ask_model(user, text, on_wait))

    def _finish(self, chat: int, msgs: list[Msg]) -> list[Msg]:
        """Before a new card of a proposal kind is sent, the buttons of the older card go."""
        out = []
        for m in msgs:
            if m.track and m.buttons:
                kind = (self.store.proposal(m.track) or {}).get('kind')
                with self._lock:
                    old = self._cards.get((chat, kind))
                    if old and old != m.edit:
                        out.append(strip(old))
                        self._cards.pop((chat, kind), None)
            out.append(m)
        return out

    def sent(self, chat: int, message_id: int, msg: Msg) -> None:
        """The transport reports the id of a sent or edited message."""
        if not msg.track:
            return
        kind = (self.store.proposal(msg.track) or {}).get('kind')
        with self._lock:
            if msg.buttons:
                self._cards[(chat, kind)] = message_id
            elif self._cards.get((chat, kind)) == message_id:
                self._cards.pop((chat, kind), None)

    def pending(self) -> list[dict]:
        """Create due reminders, then return the queued messages that may go out now."""
        with self.store.lock:
            self.trigger.tick()
            return self.trigger.due()

    def mark_sent(self, message_id: str) -> None:
        self.store.mark_sent(message_id, self.acts.now_iso())

    # ------------------------------------------------------------------ commands

    def _start_with_code(self, uid: int, chat: int, code: str, first_name: str) -> list[Msg]:
        invite = self.store.use_invite(code)
        if not invite:
            user = self.identify(uid, chat, first_name)
            if user:
                return [Msg(render.help_text(user.role, user.name))]
            return [Msg('Dieser Einladungslink ist ungültig oder wurde schon benutzt. Bitte die Organisation um einen neuen.')]
        self.store.save_user(uid, {'staff': invite['staff'], 'role': invite['role'], 'chat': chat,
                                   'linked': self.acts.now_iso(), 'tg_name': first_name})
        audit('linked', invite['staff'], via='invite', invited_by=invite['by'], role=invite['role'])
        name = self.store.name(invite['staff'])
        self.acts.notify_organizers(f"📱 {h(name)} ist jetzt per Telegram verbunden.", except_chat=chat)
        msgs = [Msg(render.help_text(invite['role'], name))]
        if invite['role'] == 'helfer':
            msgs.append(Msg(*render.my_tasks(self.store, invite['staff'], self.acts.today())))
        return msgs

    def _command(self, user: User, cmd: str, arg: str) -> list[Msg]:
        store, today = self.store, self.acts.today()
        if cmd in ('start', 'hilfe', 'help'):
            return [Msg(render.help_text(user.role, user.name) + self._demo_help(user))]
        if cmd == 'id':
            return [Msg(f"Deine Telegram-ID: <code>{user.uid}</code> · verknüpft mit {h(user.name)} ({user.role})")]
        if cmd == 'neu':
            self._histories.pop(user.chat, None)
            return [Msg('🧹 Gesprächsverlauf geleert. Entwürfe, Events und Gelerntes bleiben.')]
        if cmd == 'meine':
            return [Msg(*render.my_tasks(store, user.staff, today))]
        if cmd == 'profil':
            return [Msg(*render.profile_view(store, user.staff, today))]
        if cmd == 'als':
            return self._switch(user, arg)
        if cmd == 'zeit':
            return self._time(user, arg)
        if user.role != 'organisator':
            return [Msg(render.help_text(user.role, user.name))]
        if cmd == 'plan':
            p = self.acts.latest_draft(user.chat, ('plan',))
            if not p:
                return [Msg('Gerade gibt es keinen offenen Planentwurf. Schreib z. B. „Plane einen Workshop-Tag '
                            'am 6.11. für 30 Anmeldungen.“')]
            return [self._card(p)]
        if cmd == 'events':
            return [Msg(*render.events_view(store, today))]
        if cmd == 'gelernt':
            return self._learned(user)
        if cmd == 'vorlagen' or (cmd == 'vorlage' and not arg):
            return [Msg(render.templates_list(store))]
        if cmd == 'vorlage':
            tpl = store.template(arg.lower()) or store.template(arg)
            if not tpl:
                return [Msg(f"Keine Vorlage „{h(arg)}“. " + render.templates_list(store))]
            return [Msg(render.template_view(store, tpl, learning.active(store, today)))]
        if cmd == 'regeln':
            return [Msg(*render.rules_view(store))]
        if cmd == 'team':
            return [Msg(render.team_view(store, today))]
        if cmd == 'einladen':
            return self._invite(user, arg)
        if cmd == 'reset':
            return [Msg('🔄 <b>Demo-Daten zurücksetzen?</b>\nEvents, Gelerntes, Korrekturen und Entwürfe gehen auf den '
                        'Ausgangsstand. Telegram-Verknüpfungen bleiben.',
                        [[('Ja, zurücksetzen', 'rs:yes'), ('Abbrechen', 'rs:no')]])]
        return [Msg('Den Befehl kenne ich nicht.\n\n' + render.help_text(user.role, user.name))]

    def _demo_help(self, user: User) -> str:
        text = ''
        if self.clock.is_shifted:
            now = self.clock.now()
            text += f"\n\n🕘 Demo-Uhr: {fmt_date(now)} {now:%H:%M}"
        if user.admin:
            text += ('\n\n<b>Demo</b>\n/als Name – als andere Person auftreten (z. B. /als Jonas, zurück mit /als Lena)\n'
                     '/zeit – Agent-Uhr anzeigen oder stellen (z. B. /zeit 7.11.2026 10:00)')
        return text

    def _learned(self, user: User) -> list[Msg]:
        today = self.acts.today()
        questions = [self.acts.ask(c, user.chat, user.staff) for c in learning.open_candidates(self.store, today)]
        text, buttons = render.learned_view(self.store, today, questions)
        return [Msg(text, buttons)] + [Msg(render.question_card(self.store, q), render.question_buttons(q))
                                       for q in questions]

    def _learned_edit(self, mid: int) -> Msg:
        questions = self.store.proposals(kind='question', status='draft')
        return Msg(*render.learned_view(self.store, self.acts.today(), questions), edit=mid)

    def _invite(self, user: User, arg: str) -> list[Msg]:
        if not arg:
            return [Msg('Wen soll ich einladen? Z. B. <code>/einladen Jonas</code> (Helfer) oder '
                        '<code>/einladen Sara orga</code> (Organisation).')]
        name, *rest = arg.split()
        person = self.store.find_person(name)
        if not person:
            return [Msg(f"„{h(name)}“ finde ich nicht. Im Team: {h(', '.join(p['name'] for p in self.store.staff()))}.")]
        role = 'organisator' if rest and fold(rest[0]).startswith('orga') else 'helfer'
        code = self.store.create_invite(person['id'], role, user.staff, self.acts.now_iso())
        audit('invite', user.staff, staff=person['id'], role=role)
        link = f"https://t.me/{self.bot_name}?start={code}" if self.bot_name else f"/start {code}"
        return [Msg(f"✉️ Einladung für <b>{h(person['name'])}</b> ({role}):\n{h(link)}\n\n"
                    f"Der Link gilt einmal. {h(person['name'])} öffnet ihn in Telegram und tippt auf Start. Danach "
                    "kommen Aufgaben, Erinnerungen und Rückfragen direkt in den Chat.")]

    def _switch(self, user: User, arg: str) -> list[Msg]:
        if not user.admin:
            return [Msg('Den Rollenwechsel (Demo) dürfen nur Organisatoren aus TELEGRAM_ORGANIZER_IDS.')]
        person = self.store.find_person(arg) if arg else None
        if not person:
            return [Msg(f"Als wer? {h(', '.join(p['name'] for p in self.store.staff()))}. Z. B. <code>/als Jonas</code>")]
        role = 'organisator' if person.get('role') == 'organisatorin' else 'helfer'
        rec = self.store.user(user.uid)
        rec.update(staff=person['id'], role=role)
        self.store.save_user(user.uid, rec)
        self._histories.pop(user.chat, None)
        audit('switch', user.staff, to=person['id'], role=role)
        msgs = [Msg(f"🎭 Du bist jetzt <b>{h(person['name'])}</b> ({role}). Nachrichten an {h(person['name'])} kommen "
                    f"in diesen Chat.")]
        if role == 'helfer':
            msgs.append(Msg(*render.my_tasks(self.store, person['id'], self.acts.today())))
        else:
            msgs.append(Msg(render.help_text(role, person['name'])))
            for p in self.store.proposals(kind='replacement', status='draft'):
                msgs.append(self._card(p))
        return msgs

    @staticmethod
    def _clock(config: Config, store: Store) -> Clock:
        """The demo time goes on across restarts: NOW only sets it on the first start."""
        clock = Clock(config.timezone, config.now)
        saved = store.clock_offset()
        if saved is not None:
            clock.restore(saved)
        elif clock.is_shifted:
            store.set_clock_offset(clock.offset.total_seconds())
        return clock

    def _time(self, user: User, arg: str) -> list[Msg]:
        if arg:
            if not user.admin:
                return [Msg('Die Demo-Uhr dürfen nur Organisatoren aus TELEGRAM_ORGANIZER_IDS stellen.')]
            try:
                moment = parse_moment(arg, self.acts.today())
            except ValueError:
                return [Msg('Format: <code>/zeit 2026-11-07T10:00</code> oder <code>/zeit 7.11.2026 10:00</code>')]
            self.clock.set(moment)
            self.store.set_clock_offset(self.clock.offset.total_seconds())
            audit('clock', user.staff, now=moment.isoformat(timespec='minutes'))
        shifted = ' (Demo-Uhr, läuft ab hier weiter)' if self.clock.is_shifted else ' (echte Zeit)'
        now = self.clock.now()
        return [Msg(f"🕘 Agent-Zeit: {fmt_date(now)} {now:%H:%M}{shifted}")]

    # ------------------------------------------------------------------ short answers without the model

    def _shortcut(self, user: User, text: str) -> list[Msg] | None:
        key = re.sub(r'[^\w ]', '', fold(text)).strip()
        if key in ANSWERS:
            questions = self.store.proposals(kind='question', status='draft', chat=user.chat)
            if not questions:
                return None
            q = questions[-1]
            if ANSWERS[key] == 'once' and not q['data'].get('feedback_ids'):
                return None
            return self._decide(user, q, ANSWERS[key])
        if key in APPROVE or key in DISCARD:
            draft = self.acts.latest_draft(user.chat, ('plan', 'debrief', 'template'))
            if not draft:
                return [Msg('Es gibt gerade keinen offenen Entwurf.')]
            with self._lock:
                mid = self._cards.get((user.chat, draft['kind']))
            msgs = self._approve(user, draft, mid) if key in APPROVE else self._discard(user, draft, mid)
            return msgs
        parts = [x for x in SPLIT.split(text) if x and x.strip()]
        matches = [CORRECTION.match(x) for x in parts]
        if not matches or not all(matches):
            return None
        draft = self.acts.latest_draft(user.chat, ('plan', 'debrief'))
        if not draft:
            return None
        return self._corrections(user, draft, [(int(m[1]), m[2]) for m in matches])

    def _corrections(self, user: User, p: dict, items: list[tuple[int, str]]) -> list[Msg]:
        extra, changed, problem = [], False, None
        for no, value in items:
            try:
                if p['kind'] == 'plan':
                    result = self.acts.correct(p['id'], no, value, user.staff)
                    if result.get('needs_exception'):
                        q = result['needs_exception']
                        extra.append(Msg(render.exception_card(self.store, q), render.exception_buttons(q)))
                    else:
                        changed = True
                    if result.get('question'):
                        q = result['question']
                        extra.append(Msg(render.question_card(self.store, q), render.question_buttons(q)))
                else:
                    self.acts.correct_debrief(p['id'], no, value, user.staff)
                    changed = True
            except Refused as e:
                problem = f"⚠️ Zeile {no}: {h(e)}"
                break
        msgs = [self._card(self.store.proposal(p['id']))] if changed else []
        return msgs + extra + ([Msg(problem)] if problem else [])

    # ------------------------------------------------------------------ cards and decisions

    def _card(self, p: dict, status: str | None = None, edit: int | None = None) -> Msg:
        store, kind = self.store, p['kind']
        live = status is None and p['status'] == 'draft'
        if kind == 'plan':
            text, buttons = render.plan_card(store, p, status), render.plan_buttons(p)
        elif kind == 'debrief':
            text, buttons = render.debrief_card(store, p, status), render.proposal_buttons(p, '💾 Rückblick speichern')
        elif kind == 'template':
            text, buttons = render.template_card(store, p, status), render.proposal_buttons(p, '💾 Als Vorlage speichern')
        elif kind == 'replacement':
            text, buttons = render.replacement_card(store, p, status), render.replacement_buttons(store, p)
        else:
            raise Refused('Diesen Vorschlag kann ich nicht anzeigen.')
        return Msg(text, buttons if live else None, edit=edit, track=p['id'])

    def _approve(self, user: User, p: dict, edit: int | None = None) -> list[Msg]:
        store, kind = self.store, p['kind']
        if kind == 'plan':
            result = self.acts.commit_plan(p['id'], user.staff)
            p = store.proposal(p['id'])
            c = p['data']['plan']['consequences']
            status = (f"✅ <b>Freigegeben</b> von {h(user.name)}: Event eingetragen, {c['tasks']} Aufgaben, "
                      f"{c['bookings']} Buchung{'en' if c['bookings'] != 1 else ''}.")
            if result['notified']:
                status += f"\n📨 Benachrichtigt: {h(', '.join(store.name(x) for x in result['notified']))}."
            offline = [store.name(x) for x in c['notify'] if x not in result['notified']]
            if offline:
                status += (f"\n📵 Nicht per Telegram verbunden: {h(', '.join(offline))} – bitte selbst Bescheid geben "
                           "(oder /einladen).")
            if c['open']:
                status += (f"\n⚠️ Noch offen: Zeile {', '.join(map(str, c['open']))}. Ich erinnere dich eine Woche vorher.")
            return [self._card(p, status, edit)]
        if kind == 'template':
            tpl = self.acts.save_template(p['id'], user.staff)
            status = (f"💾 <b>Gespeichert</b> als Vorlage „{h(tpl['type'])}“ v{tpl['version']}. "
                      f"Ab jetzt kann ich {h(tpl['name'])} planen.")
            return [self._card(store.proposal(p['id']), status, edit)]
        if kind == 'debrief':
            saved = self.acts.save_debrief(p['id'], user.staff)
            status = '💾 <b>Rückblick gespeichert.</b>' + (f" {h(saved['info'])}." if saved['info'] else '')
            msgs = [self._card(store.proposal(p['id']), status, edit)]
            if saved['questions']:
                n = len(saved['questions'])
                msgs.append(Msg(f"🧠 Daraus könnte ich {n} Ding{'e' if n != 1 else ''} für künftige Planungen lernen. "
                                "Du entscheidest:"))
                msgs += [Msg(render.question_card(store, q), render.question_buttons(q)) for q in saved['questions']]
            else:
                msgs.append(Msg('🧠 Daraus ergibt sich gerade nichts Neues zum Lernen.'))
            return msgs
        raise Refused('Das kann ich nicht freigeben.')

    def _discard(self, user: User, p: dict, edit: int | None = None) -> list[Msg]:
        p = self.acts.discard(p['id'], user.staff)
        if p['kind'] in ('plan', 'debrief', 'template'):
            return [self._card(p, '🗑 <b>Verworfen.</b> Nichts wurde eingetragen.', edit)]
        return [Msg('🗑 Verworfen.', edit=edit)]

    def _decide(self, user: User, q: dict, answer: str, edit: int | None = None) -> list[Msg]:
        result = self.acts.decide(q['id'], answer, user.staff)
        return [Msg(render.question_card(self.store, result['question'], answer=answer), edit=edit)]

    # ------------------------------------------------------------------ buttons

    def handle_button(self, uid: int, chat: int, message_id: int, data: str) -> tuple[str | None, list[Msg]]:
        """Returns (short notice shown at the button, messages)."""
        user = self.identify(uid, chat)
        if not user:
            return 'Du bist nicht verknüpft. Schreib /start.', []
        prefix, *parts = (data or '').split(':')
        if prefix in ORGANIZER_ONLY and user.role != 'organisator':
            return 'Das darf nur die Organisation.', []
        handler = getattr(self, f'_btn_{prefix}', None)
        if not handler:
            return 'Dieser Button ist veraltet.', [strip(message_id)]
        try:
            with self.store.lock:
                toast, msgs = handler(user, message_id, parts)
        except Refused as e:
            text = str(e)
            return (None, [Msg(f"⚠️ {h(text)}")]) if len(text) > 180 else (text, [])
        except (ValueError, IndexError):
            return 'Dieser Button ist veraltet.', [strip(message_id)]
        return toast, self._finish(chat, msgs)

    def _open(self, pid: str, kind: str, mid: int) -> tuple[dict | None, tuple | None]:
        p = self.store.proposal(pid)
        if not p or p['kind'] != kind:
            return None, ('Diesen Vorschlag gibt es nicht mehr.', [strip(mid)])
        if p['status'] != 'draft':
            return None, (STATUS_TOAST.get(p['status'], 'Nicht mehr offen.'), [strip(mid)])
        return p, None

    def _btn_pl(self, user: User, mid: int, parts: list[str]):
        pid, version, op, *rest = parts
        p, stale = self._open(pid, 'plan', mid)
        if stale:
            return stale
        if int(version) != p['version']:
            return 'Diese Karte ist veraltet – nimm die neueste.', [strip(mid)]
        if op == 'ok':
            return 'Freigegeben ✅', self._approve(user, p, mid)
        if op == 'no':
            return 'Verworfen', self._discard(user, p, mid)
        if op == 'ed':
            return None, [Msg(render.plan_card(self.store, p), render.line_menu(p), edit=mid, track=pid)]
        if op == 'bk':
            return None, [self._card(p, edit=mid)]
        no = int(rest[0])
        line = self.acts.line(p, no)
        if op == 'ln':
            return None, [Msg(render.line_menu_text(self.store, p, line),
                              render.person_menu(self.store, self.acts.planner(), p, line), edit=mid, track=pid)]
        value = {'dr': 'streichen', 'un': 'wieder'}.get(op) or ('offen' if rest[1] == '-' else rest[1])
        result = self.acts.correct(pid, no, value, user.staff)
        p = self.store.proposal(pid)
        msgs = [self._card(p, edit=mid)]
        if result.get('needs_exception'):
            q = result['needs_exception']
            msgs.append(Msg(render.exception_card(self.store, q), render.exception_buttons(q)))
            return 'Das verletzt eine Regel – bitte bestätigen.', msgs
        if result.get('question'):
            q = result['question']
            msgs.append(Msg(render.question_card(self.store, q), render.question_buttons(q)))
        return f"Zeile {no} geändert", msgs

    def _btn_ex(self, user: User, mid: int, parts: list[str]):
        qid, answer = parts
        q, stale = self._open(qid, 'exception', mid)
        if stale:
            return stale
        if answer == 'y':
            result = self.acts.confirm_exception(qid, user.staff)
            msgs = [Msg(render.exception_card(self.store, q) + '\n\n→ <b>Ausnahme zugelassen.</b> Sie steht im Plan.',
                        edit=mid), self._card(self.store.proposal(q['data']['plan']))]
            if result.get('question'):
                nq = result['question']
                msgs.append(Msg(render.question_card(self.store, nq), render.question_buttons(nq)))
            return 'Ausnahme zugelassen', msgs
        self.acts.discard(qid, user.staff)
        return 'Abgebrochen', [Msg(render.exception_card(self.store, q) + '\n\n→ Abgebrochen, der Plan bleibt, wie er war.',
                                   edit=mid)]

    def _btn_ls(self, user: User, mid: int, parts: list[str]):
        qid, answer = parts
        q, stale = self._open(qid, 'question', mid)
        if stale:
            return stale
        answer = {'y': 'yes', 'n': 'no', 'o': 'once'}[answer]
        return {'yes': 'Gemerkt 🧠', 'no': 'Nicht gemerkt', 'once': 'Nur dieses Mal'}[answer], \
            self._decide(user, q, answer, mid)

    def _btn_pr(self, user: User, mid: int, parts: list[str]):
        pid, op = parts
        p = self.store.proposal(pid)
        if not p or p['kind'] not in ('template', 'debrief'):
            return 'Diesen Vorschlag gibt es nicht mehr.', [strip(mid)]
        p, stale = self._open(pid, p['kind'], mid)
        if stale:
            return stale
        if op == 'ok':
            return 'Gespeichert 💾', self._approve(user, p, mid)
        return 'Verworfen', self._discard(user, p, mid)

    def _btn_rp(self, user: User, mid: int, parts: list[str]):
        pid, op = parts
        p, stale = self._open(pid, 'replacement', mid)
        if stale:
            return stale
        if op == 'ok':
            result = self.acts.apply_replacement(pid, user.staff)
            name = self.store.name(result['task']['person'])
            reached = bool(self.store.chats_of(result['task']['person']))
            status = (f"✅ <b>{h(name)}</b> eingeteilt" + (' und per Telegram gefragt.' if reached else
                                                         ' – nicht per Telegram verbunden, bitte selbst Bescheid geben.'))
            return f"{name} eingeteilt", [self._card(self.store.proposal(pid), status, mid)]
        p = self.acts.discard(pid, user.staff)
        return 'Bleibt offen', [self._card(p, '→ Bleibt offen. Ich erinnere dich vor dem Event; /events zeigt alles Offene.',
                                           mid)]

    def _btn_lf(self, user: User, mid: int, parts: list[str]):
        lesson = self.acts.forget(parts[0], user.staff)
        return 'Vergessen 🗑', [self._learned_edit(mid)] if lesson else []

    def _btn_lr(self, user: User, mid: int, parts: list[str]):
        self.acts.reactivate(parts[0], user.staff)
        return 'Wieder aktiv ♻️', [self._learned_edit(mid)]

    def _btn_la(self, user: User, mid: int, parts: list[str]):
        if parts[0] == 'ask':
            return None, [Msg('', [[('🧹 Ja, alles vergessen', 'la:yes'), ('Abbrechen', 'la:no')]], edit=mid,
                              markup_only=True)]
        if parts[0] == 'yes':
            count = self.acts.forget_all(user.staff)
            return f"{count} Einträge vergessen", [self._learned_edit(mid)]
        return None, [self._learned_edit(mid)]

    def _profile_edit(self, user: User, mid: int) -> Msg:
        return Msg(*render.profile_view(self.store, user.staff, self.acts.today()), edit=mid)

    def _btn_pf(self, user: User, mid: int, parts: list[str]):
        lesson = self.store.lesson(parts[0])
        if not lesson or lesson.get('person') != user.staff:
            raise Refused('Das gehört nicht (mehr) zu deinem Profil.')
        self.acts.forget(lesson['id'], user.staff)
        return 'Gelöscht 🗑', [self._profile_edit(user, mid)]

    def _btn_pa(self, user: User, mid: int, parts: list[str]):
        if parts[0] == 'ask':
            return None, [Msg('', [[('🧹 Ja, alles über mich löschen', 'pa:yes'), ('Abbrechen', 'pa:no')]], edit=mid,
                              markup_only=True)]
        if parts[0] == 'yes':
            count = self.acts.forget_all(user.staff, person=user.staff)
            return f"{count} Einträge gelöscht", [self._profile_edit(user, mid)]
        return None, [self._profile_edit(user, mid)]

    def _btn_tk(self, user: User, mid: int, parts: list[str]):
        eid, no, answer, *flag = parts
        answer = {'a': 'accept', 'd': 'decline', 'x': 'done'}[answer]
        result = self.acts.respond(eid, int(no), user.staff, answer)
        task, event = result['task'], result['event']
        if answer == 'decline':
            p = result['replacement']
            self.acts.notify_organizers(render.replacement_card(self.store, p), render.replacement_buttons(self.store, p),
                                        key=f"declined:{p['id']}")
        toast = {'accept': 'Zugesagt 👍', 'decline': 'Abgesagt', 'done': 'Erledigt ✅'}[answer]
        if flag:
            return toast, [Msg(*render.my_tasks(self.store, user.staff, self.acts.today()), edit=mid)]
        text = {'accept': f"👍 Danke! Du bist eingetragen: „{h(task['title'])}“ beim {h(event['title'])} "
                          f"({h(task.get('label', ''))}). Ich erinnere dich vorher.",
                'decline': f"Okay, danke für die ehrliche Rückmeldung. Ich sage der Organisation Bescheid und schlage "
                           f"Ersatz für „{h(task['title'])}“ vor.",
                'done': f"✅ Danke! „{h(task['title'])}“ ist als erledigt markiert."}[answer]
        return toast, [strip(mid), Msg(text)]

    def _btn_fs(self, user: User, mid: int, parts: list[str]):
        eid, no = parts
        event = self.store.event(eid)
        task = next((t for t in (event or {}).get('tasks', []) if t['no'] == int(no)), None)
        if not task:
            raise Refused('Diese Aufgabe gibt es nicht (mehr).')
        if task.get('person'):
            raise Refused(f"Die Aufgabe hat inzwischen {self.store.name(task['person'])}.")
        p = self.acts.propose_replacement(event, task, None)
        return None, [self._card(p)]

    def _btn_au(self, user: User, mid: int, parts: list[str]):
        action = parts[0]
        level = 'fragen' if self.store.autonomy(action) == 'direkt' else 'direkt'
        self.acts.set_autonomy(action, level, user.staff)
        return f"{render.AUTONOMY_LABELS.get(action, action)}: {level}", [Msg(*render.rules_view(self.store), edit=mid)]

    def _btn_rs(self, user: User, mid: int, parts: list[str]):
        if parts[0] != 'yes':
            return None, [Msg('Abgebrochen, nichts zurückgesetzt.', edit=mid)]
        self.acts.reset(user.staff)
        if self.config.now:  # the demo starts again at NOW
            self.clock.set(parse_moment(self.config.now, self.acts.today()))
        self.store.set_clock_offset(self.clock.offset.total_seconds())
        with self._lock:
            self._histories.clear()
            self._cards.clear()
        now = self.clock.now()
        return 'Zurückgesetzt', [Msg('🔄 <b>Demo-Daten zurückgesetzt.</b> Events, Gelerntes und Entwürfe sind auf dem '
                                     'Ausgangsstand; Telegram-Verknüpfungen bleiben. '
                                     f"Agent-Zeit: {fmt_date(now)} {now:%H:%M}.", edit=mid)]

    def _btn_ev(self, user: User, mid: int, parts: list[str]):
        event = self.store.event(parts[0])
        if not event:
            raise Refused('Dieses Event gibt es nicht (mehr).')
        return None, [Msg(*render.event_detail(self.store, event))]

    # ------------------------------------------------------------------ the model

    def _client(self, schemas: list[dict], log: RunLog):
        if self.client_factory:
            return self.client_factory(schemas, log)
        return RetryingClient(ChatClient(self.config, schemas), log, self.config.max_auto_wait_s)

    def _ask_model(self, user: User, text: str, on_wait=None) -> list[Msg]:
        if not self.has_model:
            return [Msg('Für freie Anfragen fehlt mir gerade das Sprachmodell (OPENAI_BASE_URL, MODEL, OPENAI_API_KEY in '
                        'der .env). Befehle, Korrekturen wie „6: Mia“ und Buttons funktionieren trotzdem – /hilfe.')]
        ctx = ToolContext(self.acts, user)
        registry = build_registry(ctx)
        log = RunLog(self.config.model, user.staff, self.origin)
        now = self.clock.now()
        if user.role == 'organisator':
            draft = self.acts.latest_draft(user.chat, ('plan', 'debrief'))
            system = prompts.organizer_system(self.store, now, user.name, draft)
        else:
            system = prompts.helper_system(now, user.name)
        agent = Agent(self.config, self._client(registry.schemas(), log), registry, log,
                      result_filter=safeguards.screen, on_wait=on_wait, allow_done=lambda: bool(ctx.executed),
                      card_shown=lambda: bool(ctx.cards), names=[p['name'] for p in self.store.staff()],
                      tool_lock=self.store.lock)
        history = list(self._histories[user.chat])
        try:
            answer, _ = agent.run(system, history, text)
        except RunAborted as e:
            log.write('aborted', error=str(e))
            answer, error = None, str(e)
        cards = []
        for card in ctx.cards:
            if isinstance(card, tuple) and card[0] == 'learned_view':
                with self.store.lock:
                    cards += self._learned(user)
            else:
                cards.append(card)
        first = [m for m in cards if not _asks(m)]
        last = [m for m in cards if _asks(m)]
        if cards and all(m.kind == 'explain' for m in cards):
            # a why-question: the reasons made by code are the answer; the model's retelling tends to add
            # reasons of its own (seen in tests), so it is not shown
            answer = '\n'.join(re.sub(r'<[^>]+>', '', m.text) for m in cards)
            self._histories[user.chat].extend([{'role': 'user', 'content': text},
                                               {'role': 'assistant', 'content': answer}])
            return cards
        if answer:
            self._histories[user.chat].extend([{'role': 'user', 'content': text},
                                               {'role': 'assistant', 'content': answer}])
            return first + [Msg(render.markdown(answer))] + last
        note = '⚠️ ' + h(error) + ('\n(Den Entwurf oben habe ich trotzdem erstellt.)' if first else '')
        return first + [Msg(note)] + last


def _asks(m: Msg) -> bool:
    """A card that asks the user something (may I learn this? exception?) comes after the answer."""
    return bool(m.buttons) and any(str(b[1]).startswith(('ls:', 'ex:')) for row in m.buttons for b in row)
