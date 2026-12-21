"""Event radar: what the surroundings of a new event mean for its plan. Computed in code, explained by
the model.

  load          helpers who are in other planned events within `window_days`; history says how much
                more often they decline the second event (shown with the base rate, so it can be judged)
  resources     rooms (overlapping time) and materials (same day) already used by another event
  dependency    the event this one draws its participants from (template: feeds_from)
  pattern       weekday whose acceptance rate is clearly lower than the average
  alternative   a week later, if that clearly lowers the load
The planner turns the radar into decisions (fewer tasks for loaded helpers, another beamer) and writes
those decisions into the plan lines; the radar notes say why.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .clock import WEEKDAY_NAMES, d, fmt_date, fmt_day, parse_hhmm
from .learning import attendance, overload_statistics, weekday_acceptance


@dataclass
class Radar:
    overloaded: dict[str, list[dict]] = field(default_factory=dict)  # person -> events they are in
    blocked: dict[str, dict] = field(default_factory=dict)            # resource id -> event using it
    notes: list[dict] = field(default_factory=list)                    # {kind, text, action}
    stats: dict | None = None


def join_names(names: list[str]) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' und ' + names[-1]


def _window(day: date, start: str, end: str) -> tuple[datetime, datetime]:
    return datetime.combine(day, parse_hhmm(start)), datetime.combine(day, parse_hhmm(end))


def radar(store, event_type: str, day: date, start: str, end: str, exclude_event: str | None = None,
          with_alternative: bool = True) -> Radar:
    rules = store.rules()['radar']
    window = rules['window_days']
    staff = {p['id']: p for p in store.staff()}
    events = store.events()
    result = Radar()
    nearby = [e for e in events if e['status'] == 'planned' and e['id'] != exclude_event
              and abs((d(e['date']) - day).days) <= window]

    # load across events
    by_event = {}
    for e in sorted(nearby, key=lambda e: e['date']):
        people = []
        for t in e['tasks']:
            p = t.get('person')
            if p and staff.get(p, {}).get('role') != 'organisatorin' and p not in people:
                last = (t.get('responses') or [{}])[-1]
                if last.get('response') != 'declined':
                    people.append(p)
                    result.overloaded.setdefault(p, []).append({'id': e['id'], 'title': e['title'], 'date': e['date']})
        if people:
            by_event[e['id']] = (e, people)
    if result.overloaded:
        parts = [f"{join_names([staff[p]['name'] for p in people])} {'ist' if len(people) == 1 else 'sind'} "
                 f"am {fmt_day(e['date'])} beim {e['title']} eingeteilt" for e, people in by_event.values()]
        text = '; '.join(parts) + '.'
        stats = overload_statistics(events, staff, window)
        result.stats = stats
        if stats['meaningful']:
            text += (f" Wer 2 Events in {window} Tagen hat, sagt beim zweiten öfter ab: {stats['declines']} von "
                     f"{stats['cases']} Fällen (sonst {stats['base_declines']} von {stats['base_cases']}).")
        limit = rules['overload_max_tasks']
        action = f"Für sie höchstens {limit} Aufgabe{'' if limit == 1 else 'n'}"
        action += ' und keine ganztägige.' if rules.get('overload_no_large_tasks') else '.'
        result.notes.append({'kind': 'belastung', 'text': text, 'action': action})

    # resources already in use
    mine = _window(day, start, end)
    for e in events:
        if e['status'] != 'planned' or e['id'] == exclude_event or d(e['date']) != day:
            continue
        theirs = _window(day, e['start'], e['end'])
        overlaps = mine[0] < theirs[1] + timedelta(hours=1) and theirs[0] < mine[1] + timedelta(hours=1)
        if e.get('room') and overlaps:
            result.blocked[e['room']] = e
        for m in e.get('materials') or []:
            result.blocked[m] = e

    # dependency: where the participants come from
    tpl = store.template(event_type) or {}
    source = tpl.get('feeds_from')
    if source:
        before = [e for e in events if e['type'] == source and e['status'] in ('planned', 'done')
                  and 0 < (day - d(e['date'])).days <= 60]
        if before:
            e = max(before, key=lambda e: e['date'])
            regs = e.get('registrations')
            text = f"Teilnehmer kommen aus dem {e['title']} am {fmt_day(e['date'])}"
            text += f", dort haben sich {regs} angemeldet." if regs else '.'
            result.notes.append({'kind': 'abhaengigkeit', 'text': text, 'action': ''})

    # weekday pattern
    table = weekday_acceptance(events)
    wd = day.weekday()
    if wd in table and table[wd][1] >= 5:
        accepted = sum(a for a, _ in table.values())
        answered = sum(n for _, n in table.values())
        mine_rate, overall = table[wd][0] / table[wd][1], accepted / answered
        if overall - mine_rate >= 0.10:
            result.notes.append({'kind': 'muster', 'action': 'Plane etwas Puffer bei den Helfern ein.',
                                 'text': f"{WEEKDAY_NAMES[wd]}s sagen Helfer seltener zu: {round(mine_rate * 100)} % "
                                         f"statt {round(overall * 100)} % ({table[wd][1]} Antworten)."})

    # alternative date
    if with_alternative and len(result.overloaded) >= 3:
        later = day + timedelta(days=7)
        other = radar(store, event_type, later, start, end, exclude_event, with_alternative=False)
        if len(other.overloaded) <= len(result.overloaded) - 2:
            result.notes.append({'kind': 'alternative', 'action': '',
                                 'text': f"Eine Woche später ({fmt_date(later)}) wären nur {len(other.overloaded)} "
                                         f"statt {len(result.overloaded)} Helfer vorbelastet."})
    return result


def summary_for_model(store, r: Radar) -> list[str]:
    lines = [f"{n['text']} {n.get('action') or ''}".strip() for n in r.notes]
    for rid, e in r.blocked.items():
        lines.append(f"{store.resource_name(rid)} ist am {fmt_day(e['date'])} beim {e['title']} verplant.")
    return lines


def attendance_note(events) -> str | None:
    stats = attendance(events)
    if not stats:
        return None
    return f"im Schnitt kommen {round(stats['rate'] * 100)} % der Angemeldeten ({stats['n']} Events)"
