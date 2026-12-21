"""The planner: turns an event request into a plan, in code (no model).

Input: event type, date, times, registrations; the template; the rules; the active lessons; the radar;
the user's corrections (overrides). Output: one line per task with person, resource and deadline, and
for every line where each decision comes from:

  korrektur   your correction                 gelernt   a lesson the user approved
  praeferenz  your preference (approved)      radar     the load / resources of other events
  regel       rules.json, availability        vorlage   the process template

Hard limits (rules.json, availability, time overlaps) are never broken by the planner; a task nobody
may take stays OPEN and says why. Only the user can make an exception, explicitly. A plan is rebuilt
from scratch after every correction; persons of untouched lines are kept if they are still allowed,
so a correction changes no more than it has to. The same input always gives the same plan.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import learning
from .clock import d, fmt_day, fmt_dt, parse_date, parse_hhmm
from .dynamics import Radar, join_names, radar as compute_radar
from .errors import Refused
from .learning import attendance, expected_guests, skill_label, task_slot

DUE_RE = re.compile(r'^(?:sofort|-(\d{1,3})d|(start|end)(?:([+-]\d{1,4})m)?)$')
ORIGIN_ORDER = ('korrektur', 'praeferenz', 'gelernt', 'radar', 'regel', 'vorlage')


def valid_due(due) -> bool:
    return bool(DUE_RE.match(str(due or '')))


def schedule(step: dict, day: date, start: str, end: str, today: date) -> dict:
    """When a step is due: now (sofort), a deadline before the event (frist) or on site (vorort)."""
    due = str(step['due'])
    m = DUE_RE.match(due)
    if not m:
        raise Refused(f"Frist {due!r} von „{step.get('title')}“ nicht verstanden")
    if due == 'sofort':
        return {'kind': 'sofort', 'due': today.isoformat(), 'until': None, 'label': 'sofort'}
    if m[1]:
        deadline = day - timedelta(days=int(m[1]))
        if deadline < today:
            return {'kind': 'frist', 'due': today.isoformat(), 'until': None,
                    'label': f"sofort (Frist {fmt_day(deadline)} vorbei)", 'late': True}
        return {'kind': 'frist', 'due': deadline.isoformat(), 'until': None, 'label': f"bis {fmt_day(deadline)}"}
    s, e = datetime.combine(day, parse_hhmm(start)), datetime.combine(day, parse_hhmm(end))
    t0 = (s if m[2] == 'start' else e) + timedelta(minutes=int(m[3] or 0))
    duration = step.get('duration')
    t1 = e if duration == 'event' else t0 + timedelta(minutes=int(duration or 30))
    if t1 <= t0:
        t1 = t0 + timedelta(minutes=30)
    return {'kind': 'vorort', 'due': t0.isoformat(timespec='minutes'), 'until': t1.isoformat(timespec='minutes'),
            'label': fmt_dt(t0)}


def effective_steps(tpl: dict, lessons: list[dict], event_type: str) -> list[dict]:
    """The template's steps with the active lessons of this event type applied, each change noted."""
    steps = [dict(s, origins=[], lessons=[]) for s in tpl['steps']]
    by_id = {s['id']: s for s in steps}
    for l in lessons:
        if l.get('event_type') != event_type:
            continue
        step = by_id.get(l.get('step'))
        if l['kind'] == 'lead_time' and step and learning.due_days(step['due']) is not None:
            step['due'] = f"-{l['value']['days']}d"
            step['origins'].append(('gelernt', f"{l['value']['days']} Tage Vorlauf ({l['why']})"))
            step['lessons'].append(l['id'])
        elif l['kind'] == 'duration' and step and isinstance(step.get('duration'), int):
            old, new = step['duration'], l['value']['minutes']
            if step['due'] == f"start-{old}m":
                step['due'] = f"start-{new}m"
            step['duration'] = new
            step['origins'].append(('gelernt', f"{new} statt {old} Minuten ({l['why']})"))
            step['lessons'].append(l['id'])
        elif l['kind'] == 'add_step' and not step:
            added = dict(l['value']['step'], origins=[('gelernt', l['why'])], lessons=[l['id']], added=True)
            steps.append(added)
            by_id[added['id']] = added
    return steps


def unavailable(person: dict, day: date) -> str | None:
    """The reason a person cannot on that day, or None."""
    for period in person.get('unavailable') or []:
        if d(period['from']) <= day <= d(period['to']):
            return period.get('note') or 'abwesend'
    weekdays = person.get('weekdays')
    if weekdays is not None and day.weekday() not in weekdays:
        return 'an diesem Wochentag nicht'
    return None


def _window(line: dict) -> tuple[datetime, datetime] | None:
    if line.get('kind') != 'vorort':
        return None
    return datetime.fromisoformat(line['due']), datetime.fromisoformat(line['until'])


@dataclass
class Candidate:
    pid: str
    hard: list = field(default_factory=list)      # rule violations: may not take it
    radar: list = field(default_factory=list)     # relieved by the radar: should not take it
    score: float = 0.0
    base: float = 0.0                             # preference part of the score only
    pos: list = field(default_factory=list)
    neg: list = field(default_factory=list)


class Planner:
    def __init__(self, store, today: date):
        self.store = store
        self.today = today
        self.rules = store.rules()
        self.staff = store.staff()
        self.people = {p['id']: p for p in self.staff}
        self.rank = {p['id']: i for i, p in enumerate(self.staff)}
        self.lessons = learning.active(store, today)
        self.prefs = {(l['skill'], l['person']): l for l in self.lessons if l['kind'] == 'preference'}
        self.likes = {(l['person'], l['skill']): l for l in self.lessons if l['kind'] == 'likes'}
        self.avoids = {(l['person'], l['slot']): l for l in self.lessons if l['kind'] == 'avoids'}
        self.events = store.events()

    # ------------------------------------------------------------------ requests

    def request(self, args: dict) -> dict:
        """A plan request from loose arguments (model or user); raises Refused with a clear message."""
        tpl = self.store.template(args.get('event_type'))
        if not tpl:
            known = ', '.join(sorted(self.store.templates()))
            raise Refused(f"Für den Eventtyp {args.get('event_type')!r} gibt es keine Vorlage (bekannt: {known}). "
                          "Für einen neuen Eventtyp zuerst einen Prozess entwerfen.")
        try:
            day = parse_date(args.get('date'), self.today)
        except (TypeError, ValueError) as e:
            raise Refused(str(e)) from None
        if day < self.today:
            raise Refused(f"Der {fmt_day(day)}{day.year} liegt in der Vergangenheit (heute ist {fmt_day(self.today)}{self.today.year}).")
        try:
            start = parse_hhmm(args.get('start') or tpl['default_start']).strftime('%H:%M')
            end = parse_hhmm(args.get('end') or tpl['default_end']).strftime('%H:%M')
        except ValueError as e:
            raise Refused(str(e)) from None
        if end <= start:
            raise Refused(f"Ende {end} liegt nicht nach dem Beginn {start}.")
        regs = args.get('registrations')
        if regs in ('', None):
            regs = None
        else:
            try:
                regs = int(regs)
            except (TypeError, ValueError):
                raise Refused(f"Anmeldezahl {regs!r} ist keine Zahl.") from None
            if regs < 0 or regs > 5000:
                raise Refused(f"Anmeldezahl {regs} ist nicht plausibel.")
        title = str(args.get('title') or '').strip()[:80] or tpl['name'].split(' (')[0]
        return {'event_type': tpl['type'], 'date': day.isoformat(), 'start': start, 'end': end,
                'registrations': regs, 'title': title}

    # ------------------------------------------------------------------ people

    def recent_load(self, pid: str, until: date, exclude_event: str | None = None) -> int:
        since = self.today - timedelta(days=60)
        return sum(1 for e in self.events if e['id'] != exclude_event and e['status'] in ('planned', 'done')
                   and since <= d(e['date']) <= until for t in e['tasks'] if t.get('person') == pid)

    def evaluate(self, pid: str, line: dict, day: date, counts: Counter, busy: dict, radar: Radar,
                 exclude_event: str | None = None) -> Candidate:
        person = self.people[pid]
        name = person['name']
        c = Candidate(pid)
        reason = unavailable(person, day)
        if reason:
            c.hard.append(('regel', f"{name} nicht verfügbar ({reason})"))
        limit = self.rules['max_tasks_per_person']
        if counts[pid] >= limit:
            c.hard.append(('regel', f"{name} hat schon {limit} Aufgaben (Regel)"))
        if line.get('needs_key') and self.rules.get('lock_up_requires_key') and not person.get('key'):
            c.hard.append(('regel', f"{name} hat keinen Schlüssel (Regel)"))
        window = _window(line)
        if window:
            for t0, t1, title in busy.get(pid, []):
                if window[0] < t1 and t0 < window[1]:
                    c.hard.append(('regel', f"{name} ist zur selben Zeit bei „{title}“"))
                    break
        overloaded = radar.overloaded.get(pid) if person.get('role') != 'organisatorin' else None
        if overloaded:
            ev = overloaded[0]
            where = f"{ev['title']} {fmt_day(ev['date'])}"
            radar_rules = self.rules['radar']
            if counts[pid] >= radar_rules['overload_max_tasks']:
                c.radar.append(('radar', f"{name} entlastet ({where})"))
            elif line.get('size') == 'gross' and radar_rules.get('overload_no_large_tasks'):
                c.radar.append(('radar', f"{name} entlastet ({where}, ganztägige Aufgabe)"))
        # preference score: what the user approved
        skill = line.get('skill')
        if (skill, pid) in self.prefs:
            c.base += 5
            c.pos.append(('praeferenz', f"deine Präferenz: {name} für {skill_label(skill)}"))
        if (pid, skill) in self.likes:
            c.base += 2
            c.pos.append(('gelernt', self.likes[(pid, skill)]['text']))
        slot = task_slot(line)
        if slot and (pid, slot) in self.avoids:
            c.base -= 4
            c.neg.append(('gelernt', self.avoids[(pid, slot)]['text']))
        # load: spread the work
        c.score = c.base - counts[pid] - (2 if overloaded else 0) \
            - 0.25 * self.recent_load(pid, day, exclude_event)
        return c

    def _explain(self, chosen: Candidate, others: list[Candidate], skilled: int) -> list:
        name = self.people[chosen.pid]['name']
        origins = list(chosen.pos)
        relieved, ruled, avoided = [], [], []
        for c in others:
            if c.pid == chosen.pid:
                continue
            if c.radar and not c.hard and c.base >= chosen.base:
                relieved.append(self.people[c.pid]['name'])
            elif c.hard and c.base >= chosen.base:
                ruled.append(c.hard[0][1])
            elif not c.hard and not c.radar and self.people[c.pid]['id'] in self._overloaded_ids \
                    and c.score + 2 >= chosen.score and c.base >= chosen.base:
                relieved.append(self.people[c.pid]['name'])
            elif c.neg and not c.hard and c.score + 4 >= chosen.score:
                avoided.append(c.neg[0])
        if not chosen.pos:
            if skilled == 1:
                origins.append(('vorlage', f"nur {name} kann {skill_label(self._skill)}"))
            else:
                origins.append(('regel', f"{name} frei"))
        if relieved:
            origins.append(('radar', f"{join_names(relieved)} entlastet"))
        origins += avoided[:1]
        origins += [('regel', text) for text in ruled[:1]]
        return origins

    def assign(self, line: dict, lines: list[dict], day: date, counts: Counter, busy: dict, radar: Radar,
               previous: str | None = None, exclude: set = frozenset(), exclude_event: str | None = None):
        """(chosen pid or None, origins). `exclude`: people not to consider (e.g. who declined)."""
        self._skill = line['skill']
        self._overloaded_ids = set(radar.overloaded)
        cands = [self.evaluate(p['id'], line, day, counts, busy, radar, exclude_event)
                 for p in self.staff if line['skill'] in p.get('skills', []) and p['id'] not in exclude]
        eligible = [c for c in cands if not c.hard and not c.radar]
        chosen = next((c for c in eligible if c.pid == previous), None) or \
            (max(eligible, key=lambda c: (c.score, -self.rank[c.pid])) if eligible else None)
        if chosen:
            return chosen.pid, self._explain(chosen, cands, len(cands))
        if not cands:
            return None, [('regel', f"niemand hat die Fähigkeit „{skill_label(line['skill'])}“")]
        reasons = [(c.hard or c.radar)[0][1] for c in cands]
        kind = 'radar' if any(c.radar and not c.hard for c in cands) else 'regel'
        return None, [(kind, 'niemand frei: ' + '; '.join(reasons))]

    @staticmethod
    def take(pid: str, line: dict, counts: Counter, busy: dict) -> None:
        counts[pid] += 1
        window = _window(line)
        if window:
            busy[pid].append((*window, line['title']))

    # ------------------------------------------------------------------ plan

    def build(self, req: dict, overrides: dict | None = None, previous: dict | None = None,
              exclude_event: str | None = None) -> dict:
        overrides = overrides or {}
        previous = previous or {}
        tpl = self.store.template(req['event_type'])
        if not tpl:
            raise Refused(f"Keine Vorlage für {req['event_type']!r}.")
        day = d(req['date'])
        start, end = req['start'], req['end']
        radar = compute_radar(self.store, tpl['type'], day, start, end, exclude_event)
        notes = [dict(n) for n in radar.notes]
        steps = effective_steps(tpl, self.lessons, tpl['type'])
        lines = []
        for i, step in enumerate(steps):
            line = {'uid': step['id'], 'order': i, 'title': step['title'], 'skill': step.get('skill'),
                    'size': step.get('size'), 'needs_key': bool(step.get('needs_key')),
                    'resource_type': step.get('resource'), 'person': None, 'resource': None,
                    'dropped': False, 'origins': list(step['origins']), 'warnings': [],
                    'lessons': list(step['lessons']), 'added': bool(step.get('added'))}
            line.update(schedule(step, day, start, end, self.today))
            if line.pop('late', False):
                line['warnings'].append('Frist ist schon vorbei: sofort erledigen')
            if overrides.get(line['uid'], {}).get('drop'):
                line['dropped'] = True
            lines.append(line)
        expected, rate = self._resources(tpl, req, day, lines, radar, overrides, notes)
        self._people(tpl, day, lines, radar, overrides, previous, exclude_event)
        for l in lines:
            if l['added']:
                notes.append({'kind': 'lektion', 'action': '',
                              'text': f"„{l['title']}“ {self._lesson_why(l)} – ich habe die Aufgabe ergänzt."})
        lines.sort(key=lambda l: ('' if l['kind'] == 'sofort' else l['due'], l['order']))
        for no, l in enumerate(lines, 1):
            l['no'] = no
            l['origins'] = sorted(l['origins'], key=lambda o: ORIGIN_ORDER.index(o[0]))
        live = [l for l in lines if not l['dropped']]
        organizers = {p['id'] for p in self.store.organizers()}
        persons = sorted({l['person'] for l in live if l['person']}, key=lambda p: self.rank[p])
        room_line = next((l for l in live if l['resource_type'] == 'room'), None)
        return {
            'event': {'type': tpl['type'], 'template_name': tpl['name'], 'template_version': tpl.get('version', 1),
                      'title': req['title'], 'date': req['date'], 'start': start, 'end': end,
                      'registrations': req.get('registrations'), 'expected': expected, 'attendance_rate': rate,
                      'room': room_line['resource'] if room_line else None},
            'radar': notes,
            'lines': lines,
            'consequences': {'events': 1, 'tasks': len(live), 'bookings': sum(1 for l in live if l['resource']),
                             'notify': [p for p in persons if p not in organizers],
                             'open': [l['no'] for l in live if l['skill'] and not l['person']]},
            'lessons_used': sorted({i for l in live for i in l['lessons']}),
        }

    def _lesson_why(self, line: dict) -> str:
        lesson = next((l for l in self.lessons if l['id'] in line['lessons']), None)
        return lesson['why'] if lesson else 'gelernt'

    def _resources(self, tpl, req, day, lines, radar, overrides, notes):
        res = self.store.resources()
        regs = req.get('registrations')
        quote = next((l for l in self.lessons if l['kind'] == 'attendance'), None)
        stats = attendance(self.events) if quote else None
        expected, rate = None, None
        if regs:
            low, high = expected_guests(regs, stats)
            expected, need = [low, high], high
            rate = round(stats['rate'] * 100) if stats else None
        else:
            need = tpl.get('default_guests', 20)
        for line in lines:
            rtype = line['resource_type']
            if not rtype or line['dropped']:
                continue
            chosen = overrides.get(line['uid'], {}).get('resource')
            if chosen:
                line['resource'] = chosen
                line['origins'].insert(0, ('korrektur', 'deine Änderung'))
                if chosen in radar.blocked:
                    e = radar.blocked[chosen]
                    line['warnings'].append(f"{self.store.resource_name(chosen)} ist am {fmt_day(e['date'])} "
                                            f"beim {e['title']} verplant")
                room = self.store.resource(chosen)
                if rtype == 'room' and room and room.get('capacity', 0) < need:
                    line['warnings'].append(f"{room['name']} hat nur {room['capacity']} Plätze")
                continue
            if rtype == 'room':
                self._room(tpl, line, res['rooms'], need, regs, quote, rate, radar, notes)
            else:
                self._material(line, rtype, res['materials'], day, radar, notes)
        return expected, rate

    def _room(self, tpl, line, rooms, need, regs, quote, rate, radar, notes):
        rooms = sorted(rooms, key=lambda r: r['capacity'])
        free = [r for r in rooms if r['id'] not in radar.blocked]
        default = tpl.get('default_room')
        if not regs and default and default not in radar.blocked:
            room = next(r for r in rooms if r['id'] == default)
            line['origins'].append(('vorlage', 'Standardort der Vorlage'))
        else:
            fitting = [r for r in free if r['capacity'] >= need]
            room = fitting[0] if fitting else (free[-1] if free else None)
            if room is None:
                line['warnings'].append('kein Raum frei')
                return
            if not fitting:
                line['warnings'].append(f"kein freier Raum für {need} Personen, größter freier: {room['name']}")
            if regs and quote:
                line['origins'].append(('gelernt', f"~{rate} % kommen → {room['capacity']} Plätze reichen"))
                line['lessons'].append(quote['id'])
            else:
                line['origins'].append(('vorlage', f"für {need} Personen"))
            taken = [r for r in rooms if r['id'] in radar.blocked and need <= r['capacity'] < room['capacity']]
            if taken:
                e = radar.blocked[taken[0]['id']]
                line['origins'].append(('radar', f"{taken[0]['name']} belegt ({e['title']})"))
        line['resource'] = room['id']

    def _material(self, line, rtype, materials, day, radar, notes):
        options = [m for m in materials if m['type'] == rtype]
        if not options:
            line['warnings'].append(f"kein Material vom Typ „{rtype}“ vorhanden")
            return
        free = [m for m in options if m['id'] not in radar.blocked]
        if not free:
            e = radar.blocked[options[0]['id']]
            line['warnings'].append(f"alles vom Typ „{rtype}“ ist am {fmt_day(day)} verplant ({e['title']})")
            return
        line['resource'] = free[0]['id']
        if free[0] is not options[0]:
            e = radar.blocked[options[0]['id']]
            text = f"{options[0]['name']} ist am {fmt_day(day)} beim {e['title']} verplant"
            line['origins'].append(('radar', f"{options[0]['name']} verplant → {free[0]['name']}"))
            notes.append({'kind': 'ressource', 'text': text + '.', 'action': f"→ {free[0]['name']}"})

    def _people(self, tpl, day, lines, radar, overrides, previous, exclude_event):
        counts, busy = Counter(), defaultdict(list)
        version = f"Vorlage v{tpl.get('version', 1)}"
        todo = [l for l in lines if l['skill'] and not l['dropped']]
        rest = []
        for line in todo:  # the user's corrections first: they claim their place
            ov = overrides.get(line['uid']) or {}
            if 'person' not in ov:
                rest.append(line)
                continue
            if ov['person']:
                self.take(ov['person'], line, counts, busy)
                line['person'] = ov['person']
                text = 'deine Änderung' + (f" (Ausnahme: {ov['exception']})" if ov.get('exception') else '')
                line['origins'].insert(0, ('korrektur', text))
            else:
                line['origins'].insert(0, ('korrektur', 'von dir offen gelassen'))
        for line in todo:
            if line in rest or not line['person']:
                continue
            line['warnings'] += self.soft_warnings(line['person'], line, radar)

        def scarcity(line):
            return sum(1 for p in self.staff if line['skill'] in p.get('skills', []) and not unavailable(p, day))

        for line in sorted(rest, key=lambda l: (scarcity(l), l['order'])):
            pid, origins = self.assign(line, lines, day, counts, busy, radar, previous.get(line['uid']),
                                       exclude_event=exclude_event)
            line['origins'] += origins
            if pid:
                self.take(pid, line, counts, busy)
                line['person'] = pid
                if any(o[0] == 'praeferenz' for o in origins):
                    line['lessons'] += [self.prefs[(line['skill'], pid)]['id']]
                if (pid, line['skill']) in self.likes:
                    line['lessons'] += [self.likes[(pid, line['skill'])]['id']]
        for line in lines:
            if not line['added'] and not any(o[0] == 'vorlage' for o in line['origins']) and \
                    not any(o[0] in ('praeferenz', 'gelernt', 'radar', 'korrektur') for o in line['origins']):
                line['origins'].append(('vorlage', version))

    def soft_warnings(self, pid: str, line: dict, radar: Radar) -> list[str]:
        person = self.people.get(pid)
        if not person:
            return []
        warnings = []
        if line.get('skill') and line['skill'] not in person.get('skills', []):
            warnings.append(f"{person['name']} hat „{skill_label(line['skill'])}“ nicht als Fähigkeit hinterlegt")
        overloaded = radar.overloaded.get(pid) if person.get('role') != 'organisatorin' else None
        if overloaded:
            ev = overloaded[0]
            warnings.append(f"{person['name']} ist am {fmt_day(ev['date'])} beim {ev['title']} (Radar)")
        slot = task_slot(line)
        if slot and (pid, slot) in self.avoids:
            warnings.append(f"gelernt: {self.avoids[(pid, slot)]['text']}")
        return warnings

    # ------------------------------------------------------------------ checks for corrections

    def violations(self, plan: dict, uid: str, pid: str) -> list[str]:
        """Rule violations if `pid` took line `uid` of `plan` (the other lines as they are)."""
        day = d(plan['event']['date'])
        counts, busy = Counter(), defaultdict(list)
        target = None
        for line in plan['lines']:
            if line['dropped']:
                continue
            if line['uid'] == uid:
                target = line
            elif line.get('person'):
                self.take(line['person'], line, counts, busy)
        if target is None:
            raise Refused('Diese Zeile gibt es im Plan nicht.')
        return [text for _, text in self.evaluate(pid, target, day, counts, busy, Radar()).hard]

    def _line_context(self, plan: dict, uid: str):
        """A line of a draft plan and the load of everybody from the other lines."""
        day = d(plan['event']['date'])
        counts, busy = Counter(), defaultdict(list)
        target = None
        for line in plan['lines']:
            if line['dropped']:
                continue
            if line['uid'] == uid:
                target = line
            elif line.get('person'):
                self.take(line['person'], line, counts, busy)
        ev = plan['event']
        radar = compute_radar(self.store, ev['type'], day, ev['start'], ev['end'])
        return target, day, counts, busy, radar

    def blockers(self, plan: dict, uid: str, exclude: set) -> list[str]:
        """For each person with the right skill: what speaks against them for this line."""
        target, day, counts, busy, radar = self._line_context(plan, uid)
        out = []
        for p in self.staff:
            if not target or target.get('skill') not in p.get('skills', []) or p['id'] in exclude:
                continue
            c = self.evaluate(p['id'], target, day, counts, busy, radar)
            out.append(f"{p['name']}: {', '.join(t for _, t in c.hard + c.radar) or 'frei'}")
        return out

    def alternative(self, plan: dict, uid: str, exclude: set) -> str | None:
        """Who else should take a line of a draft plan (e.g. the planned person is ill)."""
        target, day, counts, busy, radar = self._line_context(plan, uid)
        if target is None or not target.get('skill'):
            return None
        pid, _ = self.assign(target, plan['lines'], day, counts, busy, radar, exclude=exclude)
        if pid:
            return pid
        # nobody without a radar conflict: someone with no other line of this plan, so the change does not
        # take a person away from another line when the plan is rebuilt
        allowed = [p['id'] for p in self.staff if target['skill'] in p.get('skills', []) and p['id'] not in exclude
                   and not counts[p['id']] and not self.evaluate(p['id'], target, day, counts, busy, Radar()).hard]
        return allowed[0] if allowed else None

    def replacement(self, event: dict, task: dict, exclude: set) -> tuple[str | None, list]:
        """Who could take over a task of a committed event (after a decline)."""
        day = d(event['date'])
        counts, busy = Counter(), defaultdict(list)
        for t in event['tasks']:
            if t is not task and t.get('person'):
                self.take(t['person'], t, counts, busy)
        radar = compute_radar(self.store, event['type'], day, event['start'], event['end'], event['id'])
        return self.assign(task, event['tasks'], day, counts, busy, radar, exclude=exclude, exclude_event=event['id'])
