"""The proactive part: reminders, open tasks, debrief prompts, and the delivery of queued messages.

tick() looks at the planned events and puts each due message into the outbox once (state.json keeps
the keys of what was already created). due() returns the outbox messages that may go out now: never
during the quiet hours (rules.json), and a message queued during them waits until they end.
Nothing here changes a plan: the reminder job only informs and offers buttons.
"""
from . import prompts
from .clock import d, fmt_date, fmt_day, in_quiet_hours
from .log import audit


def _h(text) -> str:
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


class Trigger:
    DEBRIEF_WINDOW_DAYS = 14   # older events without a debrief are only listed in /events

    def __init__(self, store, clock, acts):
        self.store, self.clock, self.acts = store, clock, acts

    def tick(self) -> int:
        """Create the messages that are due; returns how many were created."""
        today = self.clock.today()
        rules = self.store.rules()['reminders']
        created = 0
        for e in self.store.events():
            if e['status'] != 'planned':
                continue
            day = d(e['date'])
            since = (today - day).days
            if rules['debrief_after_days'] <= since <= self.DEBRIEF_WINDOW_DAYS:
                created += self._organizers(f"debrief:{e['id']}", prompts.debrief_prompt(e))
                continue
            if day < today:
                continue
            for t in e['tasks']:
                if t.get('outcome'):
                    continue
                base = f"{e['id']}:{t['no']}"
                where = f"{_h(e['title'])}, {fmt_day(e['date'])}"
                if not t.get('person'):
                    if t.get('skill') and 0 <= (day - today).days <= 7:
                        created += self._organizers(
                            f"open:{base}", f"⚠️ Für <b>{_h(t['title'])}</b> beim {where} ist noch niemand eingeteilt.",
                            [[('🔎 Jemanden finden', f"fs:{base}")]])
                    continue
                if t['kind'] == 'frist':
                    left = (d(t['due']) - today).days
                    if 0 <= left <= rules['days_before_deadline']:
                        created += self._person(f"remind:{base}:{t['person']}", t['person'],
                                                f"⏰ <b>Erinnerung:</b> „{_h(t['title'])}“ für {where} ist bis "
                                                f"{fmt_date(t['due'])} fällig.",
                                                [[('✅ Erledigt', f"tk:{base}:x"), ('👎 Kann nicht', f"tk:{base}:d")]])
                elif t['kind'] == 'vorort' and (day - today).days == 1:
                    created += self._person(f"tomorrow:{base}:{t['person']}", t['person'],
                                            f"📍 <b>{fmt_date(e['date'])}:</b> {_h(e['title'])} – „{_h(t['title'])}“ "
                                            f"um {t['due'][11:16]} Uhr. Danke, dass du dabei bist!",
                                            [[('👎 Kann doch nicht', f"tk:{base}:d")]])
        return created

    def _organizers(self, key: str, text: str, buttons=None) -> int:
        if self.store.is_done(key) or not self.store.organizer_chats():
            return 0  # without an organiser in Telegram it waits until one is linked
        self.acts.notify_organizers(text, buttons, key=key)
        self.store.mark_done(key)
        audit('reminder', None, key=key)
        return 1

    def _person(self, key: str, person: str, text: str, buttons=None) -> int:
        chats = self.store.chats_of(person)
        if self.store.is_done(key) or not chats:
            return 0
        for chat in chats:
            self.acts.queue(chat, text, buttons, key=key)
        self.store.mark_done(key)
        audit('reminder', None, key=key, person=person)
        return 1

    def due(self) -> list[dict]:
        """Queued messages that may be sent now."""
        now = self.clock.now()
        quiet = self.store.rules()['quiet_hours']
        if in_quiet_hours(now, quiet['from'], quiet['to']):
            return []
        stamp = now.isoformat(timespec='minutes')
        return [m for m in self.store.outbox() if not m['sent'] and m['send_after'] <= stamp]
