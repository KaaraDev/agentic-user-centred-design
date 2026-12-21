"""What the agent learns, computed from the history and the corrections. Pure statistics, no model.

Candidates are computed fresh every time from var/history.json and var/feedback.jsonl. The decisions
about them (yes, no, forgotten) are stored in var/learned.json. A candidate becomes active only after
a yes (actions.decide); a rejected or forgotten one is suggested again only once the evidence has grown
by `reask_after_more_evidence`. An active lesson fades after `decay_months` without confirmation; it
is confirmed when a plan that used it is approved, or when the user reactivates it.

Kinds:
  lead_time   a step of an event type was late repeatedly        -> plan more lead time
  duration    an on-site step took longer repeatedly             -> plan the real duration
  add_step    a step was added on the spot repeatedly, or reported missing -> add it to the event type
  attendance  share of the registrations that really came        -> room size (a measurement, always current)
  preference  the organiser gave one skill to the same person repeatedly -> suggest that person
  likes       a helper volunteered for a skill repeatedly        -> suggest them a bit more often
  avoids      a helper declined one time slot repeatedly         -> suggest them less often there
Only preferences, never ratings: nothing here scores how reliable a person is.
"""
import math
import re
from collections import defaultdict
from datetime import date, datetime

from .clock import WEEKDAY_NAMES, d, daypart, fmt_day, months_between

SKILL_LABELS = {
    'technik': 'Technik', 'catering': 'Catering', 'protokoll': 'Protokoll', 'abbau': 'Abbau',
    'aufbau': 'Aufbau', 'empfang': 'Empfang', 'moderation': 'Moderation', 'organisation': 'Organisation',
    'kasse': 'Kasse', 'deko': 'Deko',
}
TEMPLATE_KINDS = ('lead_time', 'duration', 'add_step')


def skill_label(skill: str | None) -> str:
    return SKILL_LABELS.get(skill or '', (skill or '–').capitalize())


def slug(text: str) -> str:
    text = str(text).lower().translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'}))
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')[:40] or 'schritt'


def slot_label(slot: str) -> str:
    """'5-abends' -> 'Samstagabend'"""
    wd, part = slot.split('-', 1)
    return WEEKDAY_NAMES[int(wd)] + {'morgens': 'morgen', 'nachmittags': 'nachmittag', 'abends': 'abend'}[part]


def task_slot(task: dict) -> str | None:
    """Weekday and daypart of an on-site task ('5-abends'); None for deadlines."""
    if task.get('kind') != 'vorort':
        return None
    moment = datetime.fromisoformat(task['due'])
    return f"{moment.weekday()}-{daypart(moment.time())}"


def due_days(due: str | None) -> int | None:
    m = re.fullmatch(r'-(\d+)d', str(due or ''))
    return int(m[1]) if m else None


def first_responses(task: dict) -> dict | None:
    return (task.get('responses') or [None])[0]


# ---------------------------------------------------------------------- statistics

def attendance(events: list[dict]) -> dict | None:
    """Share of registrations that came, over all finished events with both numbers."""
    rows = [(e['date'], e['registrations'], e['debrief']['actual_guests']) for e in events
            if e.get('status') == 'done' and e.get('registrations') and (e.get('debrief') or {}).get('actual_guests')]
    if len(rows) < 2:
        return None
    rates = [actual / regs for _, regs, actual in rows]
    return {'rate': sum(rates) / len(rates), 'low': min(rates), 'high': max(rates), 'n': len(rows),
            'dates': [day for day, _, _ in rows]}


def expected_guests(registrations: int, stats: dict | None) -> tuple[int, int]:
    """(expected, room size to plan for). With stats: mean share, room for the best share seen + 10 points."""
    if not stats:
        return registrations, registrations
    low = round(registrations * stats['rate'])
    high = min(registrations, math.ceil(round(registrations * min(1.0, stats['high'] + 0.10), 6)))
    return low, max(low, high)


def overload_statistics(events: list[dict], staff: dict[str, dict], window_days: int) -> dict:
    """How often helpers decline the second of two events within `window_days` (first answer per task),
    compared with all other first answers."""
    done = sorted((e for e in events if e.get('status') == 'done'), key=lambda e: e['date'])
    cases = declines = base_cases = base_declines = 0
    for i, second in enumerate(done):
        before = [e for e in done[:i] if 0 < (d(second['date']) - d(e['date'])).days <= window_days]
        present = {t['person'] for e in before for t in e['tasks'] if t.get('person')}
        for task in second['tasks']:
            first = first_responses(task)
            if not first or staff.get(first['person'], {}).get('role') == 'organisatorin':
                continue
            declined = first['response'] == 'declined'
            if first['person'] in present:
                cases += 1
                declines += declined
            else:
                base_cases += 1
                base_declines += declined
    return {'cases': cases, 'declines': declines, 'base_cases': base_cases, 'base_declines': base_declines,
            'meaningful': cases >= 3 and declines / cases >= max(0.3, 2 * (base_declines / base_cases if base_cases else 0))}


def weekday_acceptance(events: list[dict]) -> dict[int, tuple[int, int]]:
    """weekday -> (accepted, answered), first answers of finished events."""
    table = defaultdict(lambda: [0, 0])
    for e in events:
        if e.get('status') != 'done':
            continue
        wd = d(e['date']).weekday()
        for task in e['tasks']:
            first = first_responses(task)
            if first and first['response'] in ('accepted', 'declined'):
                table[wd][1] += 1
                table[wd][0] += first['response'] == 'accepted'
    return {wd: tuple(v) for wd, v in table.items()}


# ---------------------------------------------------------------------- candidates

def candidates(store, today: date) -> list[dict]:
    """Everything the history and the corrections suggest, whether decided or not."""
    rules = store.rules()['learning']
    events = store.events()
    templates = store.templates()
    found = []
    found += _template_candidates(events, templates, rules)
    stats = attendance(events)
    if stats:
        found.append({'key': 'attendance:*', 'kind': 'attendance', 'value': {}, 'target': 'organizer',
                      'text': 'Raumgröße nach echter Teilnahme statt nach Anmeldungen',
                      'why': f"im Schnitt kommen {round(stats['rate'] * 100)} % der Angemeldeten",
                      'evidence': stats['dates'], 'evidence_count': stats['n']})
    found += _preference_candidates(store, rules)
    found += _helper_candidates(store, events, rules)
    return found


def _template_candidates(events, templates, rules) -> list[dict]:
    found = []
    repeat = rules['repeat_threshold']
    tolerance = rules['duration_tolerance_min']
    by_type = defaultdict(list)
    for e in events:
        if e.get('status') == 'done':
            by_type[e['type']].append(e)
    for etype, done in by_type.items():
        tpl = templates.get(etype)
        if not tpl:
            continue
        name = tpl.get('name', etype).split(' (')[0]
        done.sort(key=lambda e: e['date'])
        steps = {s['id']: s for s in tpl['steps']}
        for step in tpl['steps']:
            with_step = [(e, t) for e in done for t in e['tasks'] if t.get('step') == step['id'] and t.get('outcome')]
            # lead time: late in at least `repeat` of the last three
            days = due_days(step.get('due'))
            recent = with_step[-3:]
            late = [(e, t) for e, t in recent if t['outcome'] == 'late']
            if days is not None and len(late) >= repeat:
                new = days + max(t.get('late_by_days') or 2 for _, t in late)
                found.append({'key': f"lead_time:{etype}:{step['id']}", 'kind': 'lead_time', 'event_type': etype,
                              'step': step['id'], 'value': {'days': new, 'template_days': days}, 'target': 'organizer',
                              'text': f"{name}: {step['title']} {new} statt {days} Tage vorher",
                              'why': f"{len(late)} von {len(recent)} Mal zu spät",
                              'evidence': [e['date'] for e, _ in late], 'evidence_count': len(late)})
            # duration: took longer at least `repeat` times
            planned = step.get('duration')
            if isinstance(planned, int):
                longer = [(e, t) for e, t in with_step if (t.get('duration_actual') or 0) >= planned + tolerance]
                if len(longer) >= repeat:
                    new = int(math.ceil(max(t['duration_actual'] for _, t in longer) / 15) * 15)
                    found.append({'key': f"duration:{etype}:{step['id']}", 'kind': 'duration', 'event_type': etype,
                                  'step': step['id'], 'value': {'minutes': new, 'template_minutes': planned},
                                  'target': 'organizer',
                                  'text': f"{name}: „{step['title']}“ {new} statt {planned} Minuten einplanen",
                                  'why': f"{len(longer)}× länger gedauert",
                                  'evidence': [e['date'] for e, _ in longer], 'evidence_count': len(longer)})
        # steps added on the spot (repeatedly) or reported missing (once is enough)
        added, missing = defaultdict(list), defaultdict(list)
        for e in done:
            debrief = e.get('debrief') or {}
            for item in debrief.get('added_steps') or []:
                added[slug(_title(item))].append((e, item))
            for item in debrief.get('missing_items') or []:
                missing[slug(_title(item))].append((e, item))
        # a thing both added on the spot and reported missing counts once, as missing (the stronger signal)
        for key, hits in list(added.items()) + list(missing.items()):
            is_missing = key in missing and hits is missing[key]
            if key in steps or (not is_missing and (len(hits) < repeat or key in missing)):
                continue
            item = hits[-1][1]
            step = _step_from_item(item, key, missing=is_missing)
            why = (f"fehlte beim {name} am {fmt_day(hits[-1][0]['date'])}" if is_missing
                   else f"{len(hits)}× spontan ergänzt")
            found.append({'key': f"add_step:{etype}:{key}", 'kind': 'add_step', 'event_type': etype, 'step': key,
                          'value': {'step': step}, 'target': 'organizer',
                          'text': f"{name}: neuer Schritt „{step['title']}“", 'why': why,
                          'evidence': [e['date'] for e, _ in hits], 'evidence_count': len(hits)})
    return found


def _title(item) -> str:
    return item.get('title', '') if isinstance(item, dict) else str(item)


def _step_from_item(item, key: str, missing: bool) -> dict:
    item = item if isinstance(item, dict) else {'title': str(item)}
    step = {'id': key, 'title': item.get('title') or key,
            'due': item.get('due') or ('-2d' if missing else 'start-30m'),
            'skill': item.get('skill') or ('organisation' if missing else 'aufbau'), 'size': 'klein'}
    if not str(step['due']).startswith('-') and step['due'] != 'sofort':
        step['duration'] = item.get('duration') or 30
    return step


def _preference_candidates(store, rules) -> list[dict]:
    groups = defaultdict(list)
    for entry in store.feedback():
        if entry.get('kind') == 'correction' and entry.get('to') and not entry.get('once') and entry.get('skill'):
            groups[(entry['skill'], entry['to'])].append(entry)
    found = []
    for (skill, person), entries in groups.items():
        if len(entries) < rules['correction_threshold']:
            continue
        name, label = store.name(person), skill_label(skill)
        found.append({'key': f"preference:{skill}:{person}", 'kind': 'preference', 'skill': skill, 'person': person,
                      'value': {}, 'target': 'organizer',
                      'text': f"{name} für {label} vorschlagen", 'why': f"{len(entries)} Korrekturen von dir",
                      'question': (f"Du hast „{label}“ jetzt {len(entries)}× an {name} gegeben. "
                                   f"Soll ich {name} künftig für {label} vorschlagen?"),
                      'evidence': [e['date'] for e in entries], 'evidence_count': len(entries),
                      'feedback_ids': [e['id'] for e in entries]})
    return found


def _helper_candidates(store, events, rules) -> list[dict]:
    volunteered = defaultdict(list)
    slots = defaultdict(lambda: [0, 0, []])  # (person, slot) -> [declined, answered, dates]
    for e in events:
        for task in e['tasks']:
            for r in task.get('responses') or []:
                if r.get('volunteered'):
                    volunteered[(r['person'], task.get('skill'))].append(e['date'])
                slot = task_slot(task)
                if slot and r['response'] in ('accepted', 'declined'):
                    s = slots[(r['person'], slot)]
                    s[1] += 1
                    if r['response'] == 'declined':
                        s[0] += 1
                        s[2].append(e['date'])
    found = []
    for (person, skill), dates in volunteered.items():
        if len(dates) >= rules['volunteer_threshold'] and skill:
            name, label = store.name(person), skill_label(skill)
            found.append({'key': f"likes:{person}:{skill}", 'kind': 'likes', 'person': person, 'skill': skill,
                          'value': {}, 'target': 'person',
                          'text': f"{name} übernimmt gern {label}", 'why': f"hat sich {len(dates)}× selbst gemeldet",
                          'question': f"{name} hat sich {len(dates)}× selbst für {label} gemeldet. "
                                      f"Soll ich {name} öfter dafür vorschlagen?",
                          'question_self': f"Du hast dich {len(dates)}× selbst für {label} gemeldet. "
                                           f"Soll ich dich öfter dafür vorschlagen?",
                          'evidence': dates, 'evidence_count': len(dates)})
    for (person, slot), (declined, answered, dates) in slots.items():
        if declined >= rules['decline_threshold'] and declined / answered >= 0.75:
            name, when = store.name(person), slot_label(slot)
            found.append({'key': f"avoids:{person}:{slot}", 'kind': 'avoids', 'person': person, 'slot': slot,
                          'value': {}, 'target': 'person',
                          'text': f"{name} sagt {when} fast immer ab", 'why': f"{declined} von {answered} Mal abgesagt",
                          'question': f"{name} hat {when} {declined} von {answered} Mal abgesagt. "
                                      f"Soll ich {name} dafür seltener vorschlagen?",
                          'question_self': f"Mir ist aufgefallen, dass du {when} meist absagst "
                                           f"({declined} von {answered} Mal). Soll ich dich dafür seltener vorschlagen?",
                          'evidence': dates, 'evidence_count': declined})
    return found


# ---------------------------------------------------------------------- decisions

def state(lesson: dict, today: date, decay_months: float) -> str:
    """active, faded (no confirmation for decay_months), rejected or forgotten."""
    if lesson['status'] != 'active':
        return lesson['status']
    confirmed = lesson.get('confirmed') or lesson.get('decided')
    if confirmed and months_between(d(confirmed), today) > decay_months:
        return 'faded'
    return 'active'


def active(store, today: date) -> list[dict]:
    months = store.rules()['learning']['decay_months']
    return [l for l in store.lessons() if state(l, today, months) == 'active']


def open_candidates(store, today: date, event_type: str | None = None) -> list[dict]:
    """Candidates waiting for a decision (never decided, or rejected/forgotten with clearly more evidence)."""
    rules = store.rules()['learning']
    decided = {l['key']: l for l in store.lessons()}
    result = []
    for c in candidates(store, today):
        if event_type and c.get('event_type') != event_type:
            continue
        lesson = decided.get(c['key'])
        if lesson is None:
            result.append(c)
        elif lesson['status'] in ('rejected', 'forgotten') and \
                c['evidence_count'] >= (lesson.get('evidence_count') or 0) + rules['reask_after_more_evidence']:
            result.append(c)
    return result


def candidate(store, key: str, today: date) -> dict | None:
    return next((c for c in candidates(store, today) if c['key'] == key), None)


def pattern_after_correction(store, skill: str, person: str, today: date) -> dict | None:
    """The preference candidate a correction just completed, if it waits for a decision."""
    key = f"preference:{skill}:{person}"
    return next((c for c in open_candidates(store, today) if c['key'] == key), None)
