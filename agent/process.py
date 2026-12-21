"""Process templates: the model writes a draft, this code checks its structure.

Every step needs a role (a skill of the team; only a booking step may have none) and a deadline
relative to the event; dependencies must exist and must not form a cycle. A valid draft becomes a
proposal; only the user's approval saves it as a template, with the next version number.
"""
import re

from .clock import parse_hhmm
from .learning import SKILL_LABELS, slug
from .planner import valid_due
from .store import fold

MAX_STEPS = 25
SIZES = ('klein', 'normal', 'gross')


def _due(value) -> str:
    """Accept a few spellings of the deadline format: '7 Tage vorher', 'start-1h', 'Beginn'."""
    text = str(value or '').strip().lower().replace(' ', '')
    text = text.replace('beginn', 'start').replace('ende', 'end').replace('jetzt', 'sofort')
    m = re.fullmatch(r'-?(\d+)(?:d|tag|tage|tagevorher|tagvorher)', text)
    if m:
        return f"-{m[1]}d"
    m = re.fullmatch(r'(start|end)([+-])(\d+)(h|std|m|min)', text)
    if m:
        minutes = int(m[3]) * (60 if m[4] in ('h', 'std') else 1)
        return f"{m[1]}{m[2]}{minutes}m"
    return text


def _skill(value, skills: list[str]) -> str | None:
    if value in (None, '', 'null', 'none', '-', '–'):
        return None
    key = fold(value)
    for s in skills:
        if key in (fold(s), fold(SKILL_LABELS.get(s, s))):
            return s
    return f"?{value}"


def validate(raw_steps, skills: list[str], material_types: set[str]) -> tuple[list[dict], list[str], list[str]]:
    """(steps, errors, warnings). Steps are normalised; with errors the draft cannot be proposed."""
    errors, warnings, steps = [], [], []
    if not isinstance(raw_steps, list) or not raw_steps:
        return [], ['Der Entwurf hat keine Schritte.'], []
    if len(raw_steps) > MAX_STEPS:
        errors.append(f"Zu viele Schritte ({len(raw_steps)}), höchstens {MAX_STEPS}.")
    ids = {}
    for i, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            errors.append(f"Schritt {i} ist kein Objekt.")
            continue
        title = str(raw.get('title') or '').strip()[:80]
        if not title:
            errors.append(f"Schritt {i} hat keinen Titel.")
            continue
        sid = slug(raw.get('id') or title)
        while sid in ids:
            sid += '-2'
        ids[sid] = title
        step = {'id': sid, 'title': title}
        resource = str(raw.get('resource') or '').strip().lower() or None
        if resource and resource not in ('room', 'raum') and resource not in material_types:
            warnings.append(f"„{title}“: Ressource „{resource}“ gibt es nicht, weggelassen.")
            resource = None
        if resource:
            step['resource'] = 'room' if resource in ('room', 'raum') else resource
        skill = _skill(raw.get('skill', raw.get('role')), skills)
        if skill is None and step.get('resource') != 'room':
            errors.append(f"„{title}“ braucht eine Rolle (eine Fähigkeit aus: {', '.join(skills)}).")
        elif skill and skill.startswith('?'):
            errors.append(f"„{title}“: Rolle „{skill[1:]}“ gibt es im Team nicht (möglich: {', '.join(skills)}).")
        step['skill'] = skill if skill and not skill.startswith('?') else None
        due = _due(raw.get('due'))
        if not valid_due(due):
            errors.append(f"„{title}“ braucht eine Frist relativ zum Event (z. B. -7d, sofort, start-60m, start, end), "
                          f"nicht {raw.get('due')!r}.")
        step['due'] = due
        duration = raw.get('duration')
        if due.startswith(('start', 'end')):
            if duration in ('event', 'ganz', 'bis ende'):
                step['duration'] = 'event'
            else:
                try:
                    step['duration'] = max(5, min(720, int(duration or 30)))
                except (TypeError, ValueError):
                    step['duration'] = 30
                    warnings.append(f"„{title}“: Dauer {duration!r} nicht verstanden, 30 Minuten angenommen.")
        if raw.get('size') in SIZES:
            step['size'] = raw['size']
        if raw.get('needs_key'):
            step['needs_key'] = True
        step['depends_on'] = raw.get('depends_on') or []
        steps.append(step)
    by_title = {fold(t): sid for sid, t in ids.items()}
    for step in steps:
        resolved = []
        for dep in step['depends_on'] if isinstance(step['depends_on'], list) else [step['depends_on']]:
            key = slug(dep) if slug(dep) in ids else by_title.get(fold(dep))
            if not key:
                errors.append(f"„{step['title']}“ hängt von „{dep}“ ab, den Schritt gibt es nicht.")
            elif key == step['id']:
                errors.append(f"„{step['title']}“ hängt von sich selbst ab.")
            else:
                resolved.append(key)
        step['depends_on'] = resolved
        if not resolved:
            del step['depends_on']
    cycle = find_cycle(steps)
    if cycle:
        errors.append('Die Abhängigkeiten bilden einen Kreis: ' + ' → '.join(ids[s] for s in cycle))
    else:
        warnings += _order_warnings(steps)
    return steps, errors, warnings


def find_cycle(steps: list[dict]) -> list[str] | None:
    graph = {s['id']: s.get('depends_on', []) for s in steps}
    state, path = {}, []

    def visit(node):
        state[node] = 'open'
        path.append(node)
        for nxt in graph.get(node, []):
            if state.get(nxt) == 'open':
                return path[path.index(nxt):] + [nxt]
            if nxt not in state and (found := visit(nxt)):
                return found
        state[node] = 'done'
        path.pop()
        return None

    for node in graph:
        if node not in state and (found := visit(node)):
            return found
    return None


def _rank(due: str) -> float:
    """Rough position in time, to spot a step that is due before what it depends on."""
    if due == 'sofort':
        return -1e9
    m = re.fullmatch(r'-(\d+)d', due)
    if m:
        return -int(m[1]) * 1440
    m = re.fullmatch(r'(start|end)(?:([+-]\d+)m)?', due)
    if m:
        return (0 if m[1] == 'start' else 600) + int(m[2] or 0)
    return 0


def _order_warnings(steps: list[dict]) -> list[str]:
    by_id = {s['id']: s for s in steps}
    warnings = []
    for s in steps:
        for dep in s.get('depends_on', []):
            if _rank(by_id[dep]['due']) > _rank(s['due']):
                warnings.append(f"„{s['title']}“ ist vor „{by_id[dep]['title']}“ fällig, hängt aber davon ab.")
    return warnings


def make_template(store, event_type: str, name: str, steps: list[dict], today: str, note: str = '',
                  default_start: str | None = None, default_end: str | None = None,
                  default_guests: int | None = None) -> dict:
    """The template a draft becomes: next version of an existing type, or version 1 of a new one."""
    etype = slug(event_type).replace('-', '')[:30] or 'event'
    existing = store.template(etype)
    version = (existing.get('version', 1) + 1) if existing else 1
    base = existing or {}
    start = parse_hhmm(default_start or base.get('default_start') or '10:00').strftime('%H:%M')
    end = parse_hhmm(default_end or base.get('default_end') or '16:00').strftime('%H:%M')
    tpl = {'type': etype, 'name': (name or base.get('name') or event_type).strip()[:60], 'version': version,
           'default_start': start, 'default_end': end,
           'default_guests': int(default_guests or base.get('default_guests') or 20),
           'needs_room': any(s.get('resource') == 'room' for s in steps), 'steps': steps,
           'changelog': list(base.get('changelog', [])) + [{'version': version, 'date': today,
                                                             'note': note or ('Erste Vorlage' if version == 1
                                                                              else 'Überarbeitet')}]}
    for key in ('feeds_from', 'default_room'):
        if key in base:
            tpl[key] = base[key]
    return tpl
