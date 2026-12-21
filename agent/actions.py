"""Every change of persistent state happens here, and only here.

The model cannot call any of these functions. Its tools create *proposals* (a plan, a template, a
debrief); a proposal takes effect when a person presses the button for it, or directly if the
organiser has set that action to 'direkt' (rules.json autonomy, /regeln). Learning always needs a
yes: adopt_learning cannot be set to 'direkt'.

Proposal kinds: plan, template, debrief, question (may I learn this?), replacement (after a decline),
exception (a correction that breaks a rule). Status: draft -> approved | discarded | superseded.
"""
import re
from datetime import date, datetime, timedelta

from . import learning, render
from .clock import d, fmt_day, in_quiet_hours, parse_date, quiet_hours_end
from .errors import Refused
from .learning import skill_label
from .log import audit
from .planner import Planner
from .process import make_template, validate
from .store import fold, new_id

FIXED_ASK = ('adopt_learning',)
OUTCOMES = {'erledigt': 'done', 'done': 'done', 'ok': 'done', 'verspaetet': 'late', 'verspätet': 'late',
            'zu spaet': 'late', 'zu spät': 'late', 'late': 'late', 'fehlte': 'missing', 'fehlt': 'missing',
            'missing': 'missing', 'nicht erledigt': 'missing'}


class Actions:
    def __init__(self, store, clock):
        self.store = store
        self.clock = clock

    # ------------------------------------------------------------------ helpers

    def now_iso(self) -> str:
        return self.clock.now().isoformat(timespec='minutes')

    def today(self):
        return self.clock.today()

    def planner(self) -> Planner:
        return Planner(self.store, self.today())

    def _proposal(self, kind: str, chat: int | None, by: str, data: dict, status: str = 'draft') -> dict:
        p = {'id': new_id(), 'kind': kind, 'status': status, 'chat': chat, 'by': by, 'created': self.now_iso(),
             'version': 1, 'data': data, 'messages': []}
        self.store.save_proposal(p)
        return p

    def get(self, pid: str, kind: str | None = None, draft: bool = True) -> dict:
        p = self.store.proposal(pid)
        if not p or (kind and p['kind'] != kind):
            raise Refused('Diesen Vorschlag gibt es nicht (mehr).')
        if draft and p['status'] != 'draft':
            raise Refused({'approved': 'Das ist schon erledigt.', 'discarded': 'Dieser Vorschlag wurde verworfen.',
                           'superseded': 'Dieser Stand ist veraltet, nimm die neueste Version.'}
                          .get(p['status'], 'Dieser Vorschlag ist nicht mehr offen.'))
        return p

    def latest_draft(self, chat: int, kinds=('plan', 'debrief')) -> dict | None:
        drafts = [p for p in self.store.proposals(status='draft', chat=chat) if p['kind'] in kinds]
        return drafts[-1] if drafts else None

    def is_direct(self, action: str) -> bool:
        return action not in FIXED_ASK and self.store.autonomy(action) == 'direkt'

    def queue(self, chat: int, text: str, buttons=None, key: str | None = None) -> None:
        """A message to another person: sent by the reminder job, never during the quiet hours."""
        now = self.clock.now()
        quiet = self.store.rules()['quiet_hours']
        when = quiet_hours_end(now, quiet['to']) if in_quiet_hours(now, quiet['from'], quiet['to']) else now
        self.store.queue(chat, text, when.isoformat(timespec='minutes'), buttons, key)

    def notify_organizers(self, text: str, buttons=None, key: str | None = None, except_chat: int | None = None):
        for chat in self.store.organizer_chats():
            if chat != except_chat:
                self.queue(chat, text, buttons, key)

    # ------------------------------------------------------------------ plans

    def propose_plan(self, args: dict, chat: int | None, by: str) -> dict:
        planner = self.planner()
        req = planner.request(args)
        plan = planner.build(req)
        for old in self.store.proposals(kind='plan', status='draft', chat=chat):
            old['status'] = 'superseded'
            self.store.save_proposal(old)
        p = self._proposal('plan', chat, by, {'request': req, 'overrides': {}, 'plan': plan})
        audit('proposal', by, kind='plan', id=p['id'], request=req, open=plan['consequences']['open'])
        return p

    def rebuild(self, p: dict) -> dict:
        """Rebuild a plan after a change; persons of untouched lines stay if still allowed."""
        data = p['data']
        previous = {l['uid']: l['person'] for l in data['plan']['lines'] if l.get('person')}
        data['plan'] = self.planner().build(data['request'], data['overrides'], previous)
        p['version'] += 1
        self.store.save_proposal(p)
        return p

    def line(self, p: dict, no: int) -> dict:
        line = next((l for l in p['data']['plan']['lines'] if l['no'] == no), None)
        if not line:
            raise Refused(f"Zeile {no} gibt es im Plan nicht (1–{len(p['data']['plan']['lines'])}).")
        return line

    def correct(self, pid: str, no: int, value: str, by: str, exception: bool = False) -> dict:
        """Apply one correction to a plan line. Returns {'proposal', 'line', 'question'?, 'needs_exception'?}.

        value: a person, a room or material, 'offen', 'streichen' or 'wieder' (undo the strike).
        A person that breaks a rule is only taken with exception=True (the user confirmed it).
        """
        p = self.get(pid, 'plan')
        line = self.line(p, no)
        uid = line['uid']
        overrides = p['data']['overrides']
        key = fold(value)
        result = {'proposal': p}
        if key in ('offen', 'open', 'niemand', '-', '–', 'leer'):
            overrides[uid] = {'person': None}
        elif key in ('streichen', 'weg', 'loeschen', 'entfernen', 'drop'):
            overrides[uid] = {'drop': True}
        elif key in ('wieder', 'zurueck', 'rueckgaengig', 'vorschlag'):
            overrides.pop(uid, None)
        elif (person := self.store.find_person(value)):
            if line['dropped']:
                raise Refused(f"Zeile {no} ist gestrichen. Schreib „{no}: wieder“, um sie zurückzuholen.")
            if not line['skill']:
                raise Refused(f"„{line['title']}“ braucht keine Person.")
            violations = self.planner().violations(p['data']['plan'], uid, person['id'])
            if violations and not exception:
                q = self._proposal('exception', p['chat'], by, {'plan': pid, 'no': no, 'person': person['id'],
                                                                'violations': violations})
                audit('exception_asked', by, plan=pid, line=no, person=person['id'], violations=violations)
                return {'proposal': p, 'needs_exception': q, 'violations': violations, 'person': person}
            overrides[uid] = {'person': person['id'], **({'exception': '; '.join(violations)} if violations else {})}
            entry = self.store.add_feedback({
                'kind': 'correction', 'date': self.today().isoformat(), 'event': p['data']['request']['title'],
                'event_type': p['data']['request']['event_type'], 'event_date': p['data']['request']['date'],
                'plan': pid, 'step': uid, 'skill': line['skill'], 'from': line.get('person'), 'to': person['id'],
                'by': by, **({'exception': violations} if violations else {})})
            audit('correction', by, plan=pid, line=no, step=uid, before=line.get('person'), after=person['id'],
                  exception=violations or None)
            question = learning.pattern_after_correction(self.store, line['skill'], person['id'], self.today())
            if question:
                result['question'] = self.ask(question, p['chat'], by, feedback_id=entry['id'])
        elif (res := self.store.find_resource(value)) and line['resource_type']:
            wanted = 'room' if 'capacity' in res else res.get('type')
            if wanted != line['resource_type']:
                raise Refused(f"{res['name']} passt nicht zu „{line['title']}“.")
            overrides[uid] = {**overrides.get(uid, {}), 'resource': res['id']}
            audit('correction', by, plan=pid, line=no, step=uid, resource=res['id'])
        else:
            names = ', '.join(p_['name'] for p_ in self.store.staff())
            raise Refused(f"„{value}“ kenne ich nicht. Möglich: ein Name ({names}), ein Raum oder Material, "
                          "„offen“, „streichen“ oder „wieder“.")
        self.rebuild(p)
        result['line'] = self.line(p, no) if any(l['no'] == no for l in p['data']['plan']['lines']) else None
        return result

    def confirm_exception(self, qid: str, by: str) -> dict:
        q = self.get(qid, 'exception')
        q['status'] = 'approved'
        self.store.save_proposal(q)
        audit('exception', by, plan=q['data']['plan'], line=q['data']['no'], person=q['data']['person'],
              violations=q['data']['violations'])
        return self.correct(q['data']['plan'], q['data']['no'], q['data']['person'], by, exception=True)

    def commit_plan(self, pid: str, by: str) -> dict:
        p = self.get(pid, 'plan')
        plan = p['data']['plan']
        ev = plan['event']
        eid = new_id('e')
        tasks = []
        for l in plan['lines']:
            if l['dropped']:
                continue
            task = {k: l[k] for k in ('title', 'skill', 'kind', 'due', 'until', 'label', 'size', 'needs_key')
                    if l.get(k) is not None}
            task.update({'no': len(tasks) + 1, 'step': l['uid'], 'person': l['person'], 'resource': l['resource'],
                         'origins': l['origins'], 'responses': []})
            if l['kind'] == 'vorort' and l.get('until'):  # planned minutes, for the debrief ("90 min statt 60")
                task['duration'] = int((datetime.fromisoformat(l['until']) - datetime.fromisoformat(l['due']))
                                       .total_seconds() // 60)
            if l['person']:
                organizer = (self.store.person(l['person']) or {}).get('role') == 'organisatorin'
                task['responses'].append({'person': l['person'], 'response': 'accepted' if organizer else 'pending',
                                          'at': self.now_iso()})
            if l['kind'] == 'sofort' and not l['skill']:
                task['outcome'] = 'done'  # bookings are entered with the plan
            tasks.append(task)
        event = {'id': eid, 'type': ev['type'], 'title': ev['title'], 'date': ev['date'], 'start': ev['start'],
                 'end': ev['end'], 'registrations': ev['registrations'], 'status': 'planned',
                 'template': ev['type'], 'template_version': ev['template_version'], 'room': ev['room'],
                 'materials': sorted({t['resource'] for t in tasks if t.get('resource') and t['resource'] != ev['room']}),
                 'tasks': tasks, 'created': self.now_iso(), 'committed_by': by, 'plan': pid, 'debrief': None}
        self.store.save_event(event)
        p['status'], p['event'] = 'approved', eid
        self.store.save_proposal(p)
        # a lesson used in a line the user did not change counts as confirmed
        confirmed = {i for l in plan['lines'] if not l['dropped'] and not any(o[0] == 'korrektur' for o in l['origins'])
                     for i in l['lessons']}
        for lid in confirmed:
            lesson = self.store.lesson(lid)
            if lesson:
                lesson['confirmed'] = self.today().isoformat()
                self.store.save_lesson(lesson)
        notified = self._notify_assignments(event, [t for t in tasks if t.get('person')])
        audit('approval_granted', by, kind='plan', id=pid, event=eid, notified=notified, lessons_confirmed=sorted(confirmed))
        return {'event': event, 'notified': notified}

    def _notify_assignments(self, event: dict, tasks: list[dict]) -> list[str]:
        notified = []
        for t in tasks:
            person = self.store.person(t['person'])
            if not person or person.get('role') == 'organisatorin':
                continue
            for chat in self.store.chats_of(person['id']):
                why = render.reasons_for_helper(self.store, t, person['id'])
                text = (f"📌 <b>Neue Aufgabe für dich</b>\n{_h(event['title'])}, {fmt_day(event['date'])}\n"
                        f"<b>{_h(t['title'])}</b> · {_h(t.get('label') or '')}"
                        + (f"\nWarum du: {_h(why)}" if why else '')
                        + "\nMagst du das übernehmen?")
                self.queue(chat, text, [[('👍 Zusage', f"tk:{event['id']}:{t['no']}:a"),
                                         ('👎 Absage', f"tk:{event['id']}:{t['no']}:d")]],
                           key=f"assign:{event['id']}:{t['no']}:{person['id']}")
                notified.append(person['id'])
                audit('notify', None, event=event['id'], task=t['no'], person=person['id'])
        return sorted(set(notified))

    def discard(self, pid: str, by: str) -> dict:
        p = self.get(pid)
        p['status'] = 'discarded'
        self.store.save_proposal(p)
        audit('approval_denied', by, kind=p['kind'], id=pid)
        return p

    # ------------------------------------------------------------------ templates

    def propose_template(self, args: dict, chat: int | None, by: str) -> dict:
        res = self.store.resources()
        types = {m['type'] for m in res['materials']}
        steps, errors, warnings = validate(args.get('steps'), self.store.skills(), types)
        if errors:
            raise Refused('Der Entwurf ist noch nicht gültig:\n- ' + '\n- '.join(errors))
        tpl = make_template(self.store, args.get('event_type') or args.get('name') or '', args.get('name') or '',
                            steps, self.today().isoformat(), args.get('note') or '',
                            args.get('default_start'), args.get('default_end'), args.get('default_guests'))
        p = self._proposal('template', chat, by, {'template': tpl, 'warnings': warnings})
        audit('proposal', by, kind='template', id=p['id'], type=tpl['type'], version=tpl['version'])
        return p

    def save_template(self, pid: str, by: str) -> dict:
        p = self.get(pid, 'template')
        tpl = p['data']['template']
        current = self.store.template(tpl['type'])
        if current and current.get('version', 1) >= tpl['version']:
            tpl['version'] = current['version'] + 1
            tpl['changelog'][-1]['version'] = tpl['version']
        self.store.save_template(tpl)
        p['status'] = 'approved'
        self.store.save_proposal(p)
        audit('template_saved', by, id=pid, type=tpl['type'], version=tpl['version'])
        return tpl

    # ------------------------------------------------------------------ debrief

    def find_event(self, ref) -> dict | None:
        """A past or today's event by id, date and/or name ("Workshop 6.11.", "2026-11-06", "Herbstfest").
        Several events on that date and no name to tell them apart: the user is asked which one."""
        ref = str(ref or '').strip()
        ev = self.store.event(ref)
        if ev:
            return ev
        today = self.today()
        events = [e for e in self.store.events() if e['status'] in ('planned', 'done') and d(e['date']) <= today]
        day = None
        m = re.search(r'\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2}(?!\d))?', ref)
        if m:
            try:
                day = parse_date(m[0], date(today.year, 1, 1))
                if day > today:
                    day = day.replace(year=day.year - 1)
            except ValueError:
                day = None
        words = [w for w in re.findall(r'[^\W\d_]{3,}', fold(ref)) if w not in ('rueckblick', 'vom', 'der', 'die', 'das')]

        def hits(e: dict) -> int:
            return sum(1 for w in words if w in fold(e['title']) or w == fold(e['type']))

        if day is not None:
            found = [e for e in events if d(e['date']) == day]
            named = [e for e in found if hits(e)]
            found = named or found
            if len(found) > 1:
                raise Refused(f"Am {fmt_day(day)} gab es {len(found)} Events: "
                              + ', '.join(f"{e['title']} (id {e['id']})" for e in found) + '. Welches meinst du?')
            return found[0] if found else None
        named = [e for e in events if hits(e)]
        return max(named, key=lambda e: e['date']) if named else None

    def propose_debrief(self, args: dict, chat: int | None, by: str) -> dict:
        event = self.find_event(args.get('event'))
        if not event:
            raise Refused(f"Kein vergangenes Event zu {args.get('event')!r} gefunden.")
        if d(event['date']) > self.today():
            raise Refused(f"{event['title']} am {fmt_day(event['date'])} hat noch nicht stattgefunden.")
        outcomes = {}
        for t in event['tasks']:
            done = t.get('outcome') or ('done' if t.get('person') or not t.get('skill') else 'missing')
            outcomes[str(t['no'])] = {'status': done}
        for item in args.get('outcomes') or []:
            task = self._task_by_ref(event, item.get('task'))
            if not task:
                continue
            status = OUTCOMES.get(fold(item.get('status')), 'done')
            entry = {'status': status}
            if item.get('late_by_days'):
                entry['late_by_days'] = int(item['late_by_days'])
            outcomes[str(task['no'])] = entry
        for item in args.get('durations') or []:
            task = self._task_by_ref(event, item.get('task'))
            if task and item.get('minutes'):
                outcomes.setdefault(str(task['no']), {'status': 'done'})['duration_actual'] = int(item['minutes'])
        guests = args.get('actual_guests')
        data = {'event': event['id'], 'actual_guests': int(guests) if str(guests or '').isdigit() else None,
                'outcomes': outcomes,
                'added_steps': [_item(x) for x in args.get('added_steps') or [] if _item(x)],
                'missing_items': [_item(x) for x in args.get('missing_items') or [] if _item(x)],
                'notes': str(args.get('notes') or '')[:1000]}
        for old in self.store.proposals(kind='debrief', status='draft', chat=chat):
            old['status'] = 'superseded'
            self.store.save_proposal(old)
        p = self._proposal('debrief', chat, by, data)
        audit('proposal', by, kind='debrief', id=p['id'], event=event['id'])
        return p

    @staticmethod
    def _task_by_ref(event: dict, ref) -> dict | None:
        if ref is None:
            return None
        if str(ref).isdigit():
            return next((t for t in event['tasks'] if t['no'] == int(ref)), None)
        key = fold(ref)
        return next((t for t in event['tasks'] if key and (key in fold(t['title']) or key == fold(t.get('step'))
                                                           or key == fold(t.get('skill')))), None)

    def correct_debrief(self, pid: str, no: int, value: str, by: str) -> dict:
        p = self.get(pid, 'debrief')
        if str(no) not in p['data']['outcomes']:
            raise Refused(f"Aufgabe {no} gibt es in diesem Event nicht.")
        text = fold(value)
        m = re.match(r'(\d+)\s*(?:min|minuten)', text)
        if m:
            p['data']['outcomes'][str(no)]['duration_actual'] = int(m[1])
        elif text in OUTCOMES:
            p['data']['outcomes'][str(no)] = {**p['data']['outcomes'][str(no)], 'status': OUTCOMES[text]}
        else:
            raise Refused("Für den Rückblick: „erledigt“, „verspätet“, „fehlte“ oder eine Dauer wie „90 min“.")
        p['version'] += 1
        self.store.save_proposal(p)
        return p

    def save_debrief(self, pid: str, by: str) -> dict:
        p = self.get(pid, 'debrief')
        data = p['data']
        event = self.store.event(data['event'])
        before = learning.attendance(self.store.events())
        for t in event['tasks']:
            o = data['outcomes'].get(str(t['no']))
            if o:
                t['outcome'] = o['status']
                for k in ('late_by_days', 'duration_actual'):
                    if k in o:
                        t[k] = o[k]
        event['status'] = 'done'
        event['debrief'] = {'date': self.today().isoformat(), 'actual_guests': data['actual_guests'],
                            'added_steps': data['added_steps'], 'missing_items': data['missing_items'],
                            'notes': data['notes'], 'by': by}
        self.store.save_event(event)
        p['status'] = 'approved'
        self.store.save_proposal(p)
        audit('debrief', by, id=pid, event=event['id'])
        after = learning.attendance(self.store.events())
        suggestions = learning.open_candidates(self.store, self.today(), event['type'])
        questions = [self.ask(c, p['chat'], by) for c in suggestions]
        info = None
        if after and data['actual_guests'] and event.get('registrations'):
            info = (f"Teilnahmequote aktualisiert: {round(after['rate'] * 100)} %"
                    + (f" (bisher {round(before['rate'] * 100)} %)" if before else ''))
        return {'event': event, 'questions': questions, 'info': info}

    # ------------------------------------------------------------------ learning

    def ask(self, candidate: dict, chat: int | None, by: str, feedback_id: str | None = None) -> dict:
        """A question 'may I learn this?'. Asked once: an open question for the same key is reused."""
        for q in self.store.proposals(kind='question', status='draft'):
            if q['data']['candidate']['key'] == candidate['key']:
                if feedback_id:
                    q['data']['feedback_ids'] = q['data'].get('feedback_ids', []) + [feedback_id]
                    self.store.save_proposal(q)
                return q
        q = self._proposal('question', chat, by, {'candidate': candidate,
                                                   'feedback_ids': [feedback_id] if feedback_id else []})
        audit('learning_question', by, id=q['id'], key=candidate['key'], text=candidate['text'])
        return q

    def decide(self, qid: str, answer: str, by: str) -> dict:
        """answer: yes, no, once. 'once' marks the correction that triggered the question as a one-off,
        so it does not count towards the pattern; nothing is learned."""
        q = self.get(qid, 'question')
        c = q['data']['candidate']
        q['status'] = 'approved' if answer == 'yes' else 'discarded'
        q['answer'] = answer
        self.store.save_proposal(q)
        lesson = None
        if answer == 'once':
            ids = set(q['data'].get('feedback_ids') or [])
            if ids:
                self.store.update_feedback(ids, once=True)
        else:
            existing = next((l for l in self.store.lessons() if l['key'] == c['key']), None)
            lesson = {**(existing or {}), **{k: v for k, v in c.items() if k not in ('question', 'question_self',
                                                                                       'feedback_ids', 'target')}}
            lesson.update({'id': existing['id'] if existing else new_id('l'),
                           'status': 'active' if answer == 'yes' else 'rejected',
                           'decided': self.today().isoformat(), 'confirmed': self.today().isoformat(), 'by': by})
            self.store.save_lesson(lesson)
        audit('learning_decision', by, id=qid, key=c['key'], answer=answer)
        return {'question': q, 'lesson': lesson}

    def forget(self, lid: str, by: str) -> dict:
        lesson = self.store.lesson(lid)
        if not lesson:
            raise Refused('Diesen Eintrag gibt es nicht (mehr).')
        lesson.update({'status': 'forgotten', 'decided': self.today().isoformat(), 'by': by})
        self.store.save_lesson(lesson)
        audit('forget', by, id=lid, key=lesson['key'])
        return lesson

    def reactivate(self, lid: str, by: str) -> dict:
        lesson = self.store.lesson(lid)
        if not lesson:
            raise Refused('Diesen Eintrag gibt es nicht (mehr).')
        lesson.update({'status': 'active', 'confirmed': self.today().isoformat(), 'by': by})
        self.store.save_lesson(lesson)
        audit('reactivate', by, id=lid, key=lesson['key'])
        return lesson

    def forget_all(self, by: str, person: str | None = None) -> int:
        """Reset what was learned: everything, or everything about one person (their own profile)."""
        count = 0
        for lesson in self.store.lessons():
            if lesson['status'] in ('forgotten',):
                continue
            if person and lesson.get('person') != person:
                continue
            lesson.update({'status': 'forgotten', 'decided': self.today().isoformat(), 'by': by})
            self.store.save_lesson(lesson)
            count += 1
        audit('forget_all', by, person=person, count=count)
        return count

    def set_own_preference(self, person: str, kind: str, by: str, skill: str | None = None,
                           weekday: int | None = None, part: str | None = None) -> dict:
        """A preference a helper states about themselves: their own word, active at once."""
        name = self.store.name(person)
        if kind == 'likes' and skill:
            key, text = f"likes:{person}:{skill}", f"{name} übernimmt gern {skill_label(skill)}"
            extra = {'skill': skill}
        elif kind == 'avoids' and weekday is not None and part:
            slot = f"{weekday}-{part}"
            key, text = f"avoids:{person}:{slot}", f"{name} möchte {learning.slot_label(slot)} möglichst frei haben"
            extra = {'slot': slot}
        else:
            raise Refused('Vorliebe nicht verstanden.')
        existing = next((l for l in self.store.lessons() if l['key'] == key), None)
        lesson = {'id': existing['id'] if existing else new_id('l'), 'key': key, 'kind': kind, 'person': person,
                  **extra, 'value': {}, 'text': text, 'why': 'selbst angegeben', 'evidence': [self.today().isoformat()],
                  'evidence_count': 1, 'status': 'active', 'decided': self.today().isoformat(),
                  'confirmed': self.today().isoformat(), 'by': by}
        self.store.save_lesson(lesson)
        audit('own_preference', by, key=key)
        return lesson

    # ------------------------------------------------------------------ helpers answer

    def respond(self, eid: str, no: int, staff_id: str, answer: str) -> dict:
        """A helper accepts, declines or finishes a task. A decline asks the organisers for a replacement."""
        event = self.store.event(eid)
        task = next((t for t in (event or {}).get('tasks', []) if t['no'] == no), None)
        if not task:
            raise Refused('Diese Aufgabe gibt es nicht (mehr).')
        if task.get('person') != staff_id:
            raise Refused('Diese Aufgabe ist nicht (mehr) dir zugeteilt.')
        if event['status'] != 'planned':
            raise Refused('Dieses Event ist schon abgeschlossen.')
        last = next((r for r in reversed(task['responses']) if r['person'] == staff_id), None)
        if answer == 'done':
            task['done_at'] = self.now_iso()
            late = task['kind'] == 'frist' and self.today() > d(task['due'])
            task['outcome'] = 'late' if late else 'done'
            if late:
                task['late_by_days'] = (self.today() - d(task['due'])).days
        else:
            response = 'accepted' if answer == 'accept' else 'declined'
            if last and last['response'] == 'pending':
                last.update({'response': response, 'at': self.now_iso()})
            else:
                task['responses'].append({'person': staff_id, 'response': response, 'at': self.now_iso()})
        result = {'event': event, 'task': task}
        if answer == 'decline':
            task['person'] = None
            self.store.save_event(event)
            result['replacement'] = self.propose_replacement(event, task, staff_id)
        else:
            self.store.save_event(event)
        audit('response', staff_id, event=eid, task=no, answer=answer)
        return result

    def propose_replacement(self, event: dict, task: dict, declined_by: str) -> dict:
        declined = {r['person'] for r in task['responses'] if r['response'] == 'declined'} | {declined_by}
        pid, origins = self.planner().replacement(event, task, declined)
        p = self._proposal('replacement', None, declined_by, {'event': event['id'], 'no': task['no'],
                                                              'person': pid, 'origins': origins,
                                                              'declined_by': declined_by})
        audit('proposal', None, kind='replacement', id=p['id'], event=event['id'], task=task['no'], person=pid)
        return p

    def apply_replacement(self, pid: str, by: str, person: str | None = None) -> dict:
        p = self.get(pid, 'replacement')
        event = self.store.event(p['data']['event'])
        task = next(t for t in event['tasks'] if t['no'] == p['data']['no'])
        if task.get('person'):
            raise Refused(f"Die Aufgabe hat inzwischen {self.store.name(task['person'])}.")
        chosen = person or p['data']['person']
        if not chosen:
            raise Refused('Es gibt keinen Vorschlag für einen Ersatz.')
        task['person'] = chosen
        reason = (f"Ersatz für {self.store.name(p['data']['declined_by'])}" if p['data'].get('declined_by')
                  else 'nachbesetzt')
        task['origins'] = [('korrektur', reason)] + [tuple(o) for o in p['data']['origins']]
        task['responses'].append({'person': chosen, 'response': 'pending', 'at': self.now_iso()})
        self.store.save_event(event)
        p['status'] = 'approved'
        self.store.save_proposal(p)
        self._notify_assignments(event, [task])
        audit('approval_granted', by, kind='replacement', id=pid, event=event['id'], task=task['no'], person=chosen)
        return {'event': event, 'task': task}

    # ------------------------------------------------------------------ settings

    def set_autonomy(self, action: str, level: str, by: str) -> None:
        if action in FIXED_ASK:
            raise Refused('Lernen braucht immer deine Zustimmung. Das lässt sich nicht abschalten.')
        if action not in self.store.rules()['autonomy']:
            raise Refused('Diese Aktion gibt es nicht.')
        self.store.set_autonomy(action, level)
        audit('autonomy', by, setting=action, level=level)

    def reset(self, by: str) -> None:
        self.store.reset(keep_users=True)
        audit('reset', by)


def _item(x) -> dict | None:
    if isinstance(x, dict):
        title = str(x.get('title') or '').strip()
        return {**{k: v for k, v in x.items() if k in ('due', 'skill', 'duration')}, 'title': title[:80]} if title else None
    title = str(x or '').strip()
    return {'title': title[:80]} if title else None


def _h(text) -> str:
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
