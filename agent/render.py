"""Texts and buttons the user sees (Telegram HTML). Built in code from the data, never by the model.

Buttons are (label, callback data) pairs, at most 64 bytes of data each. Callback data:
  pl:<plan>:<version>:ok|no|ed|bk|ln:<no>|as:<no>:<person or ->|dr:<no>|un:<no>   plan card
  ex:<id>:y|n            exception for a rule        ls:<id>:y|n|o     may I learn this?
  pr:<id>:ok|no          template / debrief          rp:<id>:ok|no     replacement after a decline
  lf:<lesson> lr:<lesson> la:ask|yes|no              forget / reactivate / reset what was learned
  pf:<lesson> pa:ask|yes|no                          a helper's own profile
  tk:<event>:<no>:a|d|x[:l]  a helper answers (l: from the list)     fs:<event>:<no>   find someone for an open task
  au:<action>            autonomy level              rs:ask|yes|no     demo reset
  ev:<event>             event details
"""
import re
from datetime import timedelta

from . import learning
from .clock import d, fmt_date, fmt_day
from .learning import skill_label

ICONS = {'korrektur': '✏️', 'praeferenz': '⭐', 'gelernt': '🧠', 'radar': '📡', 'regel': '⚖️', 'vorlage': '📄'}
RADAR_ORDER = ('belastung', 'ressource', 'abhaengigkeit', 'muster', 'lektion', 'alternative')
STATUS = {'done': '✅ erledigt', 'late': '⏰ verspätet', 'missing': '❌ fehlte'}
RESPONSE = {'accepted': '👍', 'declined': '👎', 'pending': '⏳'}
AUTONOMY_LABELS = {'commit_plan': 'Plan eintragen', 'save_template': 'Vorlage speichern',
                   'record_debrief': 'Rückblick speichern', 'adopt_learning': 'Etwas lernen'}
LESSON_GROUPS = (('Über Abläufe', ('lead_time', 'duration', 'add_step', 'attendance')),
                 ('Deine Präferenzen', ('preference',)),
                 ('Vorlieben der Helfer', ('likes', 'avoids')))


def h(text) -> str:
    return str(text if text is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def markdown(text: str) -> str:
    """The model's answer (Markdown) as Telegram HTML: bold, italics, code, bullets; headings bold;
    table rows as plain lines. Everything else is escaped."""
    text = h(text.strip())
    text = re.sub(r'(?m)^\s*\|?\s*:?-{3,}.*$\n?', '', text)              # table separators
    text = re.sub(r'(?m)^\s*\|(.*)\|\s*$', lambda m: ' · '.join(c.strip() for c in m[1].split('|')), text)
    text = re.sub(r'(?m)^#{1,6}\s*(.+)$', r'<b>\1</b>', text)
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'__(.+?)__', r'<b>\1</b>', text)
    text = re.sub(r'(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])', r'<i>\1</i>', text)
    text = re.sub(r'`([^`\n]+)`', r'<code>\1</code>', text)
    text = re.sub(r'(?m)^(\s*)[-*]\s+', r'\1• ', text)
    return re.sub(r'\n{3,}', '\n\n', text)


def chips(origins, limit: int = 3) -> str:
    return ' · '.join(f"{ICONS.get(k, '•')} {h(t)}" for k, t in list(origins)[:limit])


def reasons_for_helper(store, task: dict, person: str) -> str:
    """Why this person has the task, as the helper may read it: nothing about other people (their load,
    their absences, who declined), and the organiser's choice in the helper's own perspective."""
    others = [p['name'] for p in store.staff() if p['id'] != person]
    reasons = []
    for kind, text in task.get('origins') or []:
        if kind == 'vorlage':
            continue
        if kind == 'praeferenz':
            text = f"die Organisation fragt dich gern für {skill_label(task.get('skill'))}"
        elif kind == 'korrektur':
            text = 'von der Organisation ausgewählt'
        elif any(re.search(rf'\b{re.escape(name)}\b', text) for name in others):
            continue
        if text not in reasons:
            reasons.append(text)
    if not reasons and task.get('skill'):
        reasons.append(f"du kannst {skill_label(task['skill'])}")
    return ' · '.join(reasons)[:200]


def person_or_open(store, line) -> str:
    if not line.get('skill'):
        return '–'
    return f"👤 {h(store.name(line['person']))}" if line.get('person') else '⚠️ <b>OFFEN</b>'


def rows(buttons: list, width: int) -> list[list]:
    return [buttons[i:i + width] for i in range(0, len(buttons), width)]


# ---------------------------------------------------------------------- plan

def plan_card(store, p: dict, status: str | None = None) -> str:
    plan = p['data']['plan']
    ev = plan['event']
    out = [f"<b>📋 Planentwurf: {h(ev['title'])}</b>",
           f"{fmt_date(ev['date'])}, {ev['start']}–{ev['end']} · Vorlage „{h(ev['type'])}“ v{ev['template_version']}"]
    if ev.get('registrations'):
        if ev.get('expected') and ev['expected'][0] != ev['registrations']:
            out.append(f"{ev['registrations']} Anmeldungen → erwartet {ev['expected'][0]}–{ev['expected'][1]}"
                       + (f" (🧠 ~{ev['attendance_rate']} % kommen)" if ev.get('attendance_rate') else ''))
        else:
            out.append(f"{ev['registrations']} Anmeldungen")
    notes = sorted(plan['radar'], key=lambda n: RADAR_ORDER.index(n['kind']) if n['kind'] in RADAR_ORDER else 99)
    if notes:
        out += ['', '<b>📡 Radar</b>']
        for n in notes:
            out.append(f"• {h(n['text'])}" + (f"\n   <i>{h(n['action'])}</i>" if n.get('action') else ''))
    out += ['', '<b>Aufgaben</b>']
    for l in plan['lines']:
        head = f"<b>{l['no']}</b> {h(l['title'])} · {h(l['label'])} · {person_or_open(store, l)}"
        if l.get('resource'):
            head += f" · {h(store.resource_name(l['resource']))}"
        if l['dropped']:
            out.append(f"<s>{l['no']} {h(l['title'])}</s> <i>(gestrichen)</i>")
            continue
        out.append(head)
        if l['origins']:
            out.append(f"   {chips(l['origins'])}")
        for w in l.get('warnings', []):
            out.append(f"   ⚠️ <i>{h(w)}</i>")
    c = plan['consequences']
    out.append('')
    if c['open']:
        out.append(f"⚠️ {len(c['open'])} offene Aufgabe{'n' if len(c['open']) > 1 else ''} "
                   f"({', '.join(map(str, c['open']))}).")
    linked = [pid for pid in c['notify'] if store.chats_of(pid)]
    notify = f"{len(c['notify'])} Person{'en' if len(c['notify']) != 1 else ''} benachrichtigen"
    if c['notify']:
        notify += f" ({len(linked)} per Telegram)"
    out.append(f"<b>Bei Freigabe:</b> 1 Event, {c['tasks']} Aufgaben, {c['bookings']} Buchung"
               f"{'en' if c['bookings'] != 1 else ''} eintragen, {notify}.")
    if status:
        out += ['', status]
    else:
        out.append('<i>Ändern: schreib z. B. „6: Mia“, „3: Ben“, „1: Saal“, „6: offen“ oder „4: streichen“ – '
                   'oder tippe auf ✏️.</i>')
    return '\n'.join(out)


def plan_buttons(p: dict) -> list:
    base = f"pl:{p['id']}:{p['version']}"
    return [[('✅ Freigeben', f"{base}:ok"), ('✏️ Ändern', f"{base}:ed"), ('🗑 Verwerfen', f"{base}:no")]]


def line_menu(p: dict) -> list:
    base = f"pl:{p['id']}:{p['version']}"
    buttons = [(f"{l['no']} {l['title'][:14]}", f"{base}:ln:{l['no']}") for l in p['data']['plan']['lines']]
    return rows(buttons, 2) + [[('↩️ Zurück', f"{base}:bk")]]


def person_menu(store, planner, p: dict, line: dict) -> list:
    base = f"pl:{p['id']}:{p['version']}"
    buttons = []
    if line.get('skill'):
        people = sorted(store.staff(), key=lambda x: line['skill'] not in x.get('skills', []))
        for person in people:
            mark = ''
            if person['id'] == line.get('person'):
                mark = '• '
            elif planner.violations(p['data']['plan'], line['uid'], person['id']):
                mark = '⚠️ '
            elif line['skill'] in person.get('skills', []):
                mark = '✓ '
            buttons.append((f"{mark}{person['name']}", f"{base}:as:{line['no']}:{person['id']}"))
    out = rows(buttons, 4)
    extra = []
    if line.get('skill'):
        extra.append(('Offen lassen', f"{base}:as:{line['no']}:-"))
    extra.append(('Wieder aufnehmen', f"{base}:un:{line['no']}") if line['dropped']
                 else ('Streichen', f"{base}:dr:{line['no']}"))
    extra.append(('↩️ Zurück', f"{base}:ed"))
    return out + [extra]


def line_menu_text(store, p: dict, line: dict) -> str:
    return (plan_card(store, p) + f"\n\n<b>Zeile {line['no']}: {h(line['title'])}</b> – wer soll das machen?\n"
            "<i>✓ kann das · ⚠️ verletzt eine Regel (ich frage dann nach) · • aktuell eingeteilt</i>")


# ---------------------------------------------------------------------- other proposals

def question_card(store, q: dict, self_view: bool = False, answer: str | None = None) -> str:
    c = q['data']['candidate']
    text = c.get('question_self') if self_view and c.get('question_self') else c.get('question')
    if not text:
        text = f"Soll ich mir merken: <b>{h(c['text'])}</b>?"
    else:
        text = h(text)
    out = [f"💡 {text}", f"<i>Herkunft: {h(c['why'])}" +
           (f" ({', '.join(fmt_day(x) for x in c.get('evidence', [])[:5])})" if c.get('evidence') else '') + '</i>']
    if answer:
        out.append({'yes': '→ <b>Gemerkt.</b> Du findest es unter /gelernt und kannst es dort jederzeit löschen.',
                    'no': '→ Okay, das merke ich mir nicht.',
                    'once': '→ Okay, nur dieses Mal. Diese Änderung zählt nicht als Muster.'}[answer])
    return '\n'.join(out)


def question_buttons(q: dict) -> list:
    buttons = [('Ja', f"ls:{q['id']}:y"), ('Nein', f"ls:{q['id']}:n")]
    if q['data'].get('feedback_ids'):
        buttons.append(('Nur dieses Mal', f"ls:{q['id']}:o"))
    return [buttons]


def exception_card(store, q: dict) -> str:
    data = q['data']
    name = store.name(data['person'])
    return (f"⚖️ <b>{h(name)} für Zeile {data['no']} verletzt eine Regel:</b>\n"
            + '\n'.join(f"• {h(v)}" for v in data['violations'])
            + "\n\nIch breche Regeln nicht selbst. Willst du hier eine Ausnahme machen?")


def exception_buttons(q: dict) -> list:
    return [[('Ausnahme zulassen', f"ex:{q['id']}:y"), ('Abbrechen', f"ex:{q['id']}:n")]]


def template_card(store, p: dict, status: str | None = None) -> str:
    tpl = p['data']['template']
    new = tpl['version'] == 1
    out = [f"<b>🧩 {'Neuer Prozess' if new else 'Überarbeiteter Prozess'}: {h(tpl['name'])}</b> "
           f"(Entwurf v{tpl['version']}, Typ „{h(tpl['type'])}“)",
           f"Standardzeit {tpl['default_start']}–{tpl['default_end']}, etwa {tpl['default_guests']} Gäste", '']
    titles = {s['id']: s['title'] for s in tpl['steps']}
    for i, s in enumerate(tpl['steps'], 1):
        extra = []
        if s.get('resource'):
            extra.append('Raum' if s['resource'] == 'room' else f"braucht {s['resource'].capitalize()}")
        if s.get('depends_on'):
            extra.append('nach „' + '“, „'.join(titles.get(x, x) for x in s['depends_on']) + '“')
        if s.get('needs_key'):
            extra.append('🔑')
        out.append(f"<b>{i}</b> {h(s['title'])} · {h(due_label(s['due']))} · "
                   f"{h(skill_label(s.get('skill')) if s.get('skill') else '–')}"
                   + (f" · <i>{h(', '.join(extra))}</i>" if extra else ''))
    for w in p['data'].get('warnings') or []:
        out.append(f"⚠️ <i>{h(w)}</i>")
    out += ['', '<i>Struktur geprüft: jeder Schritt hat Rolle und Frist, keine Abhängigkeit im Kreis.</i>']
    if status:
        out += ['', status]
    return '\n'.join(out)


def due_label(due: str) -> str:
    if due == 'sofort':
        return 'sofort'
    if due.startswith('-'):
        return f"{due[1:-1]} Tage vorher"
    if due == 'start':
        return 'zu Beginn'
    if due == 'end':
        return 'zum Ende'
    base, minutes = ('Beginn', due[5:-1]) if due.startswith('start') else ('Ende', due[3:-1])
    return f"{base} {minutes} min"


def proposal_buttons(p: dict, ok: str, no: str = '🗑 Verwerfen') -> list:
    return [[(ok, f"pr:{p['id']}:ok"), (no, f"pr:{p['id']}:no")]]


def debrief_card(store, p: dict, status: str | None = None) -> str:
    data = p['data']
    event = store.event(data['event'])
    out = [f"<b>📝 Rückblick: {h(event['title'])}</b> ({fmt_date(event['date'])})"]
    if data.get('actual_guests') is not None:
        regs = event.get('registrations')
        out.append(f"Gäste: {data['actual_guests']}" + (f" von {regs} Angemeldeten "
                                                        f"({round(data['actual_guests'] / regs * 100)} %)" if regs else ''))
    out.append('')
    for t in event['tasks']:
        o = data['outcomes'].get(str(t['no']), {})
        extra = []
        if o.get('late_by_days'):
            extra.append(f"{o['late_by_days']} Tage zu spät")
        if o.get('duration_actual'):
            extra.append(f"{o['duration_actual']} min" + (f" statt {t['duration']}" if t.get('duration') else ''))
        out.append(f"<b>{t['no']}</b> {h(t['title'])} · {STATUS.get(o.get('status'), '?')}"
                   + (f" · {h(', '.join(extra))}" if extra else ''))
    if data['added_steps']:
        out.append('➕ Spontan ergänzt: ' + h(', '.join(x['title'] for x in data['added_steps'])))
    if data['missing_items']:
        out.append('❗ Hat gefehlt: ' + h(', '.join(x['title'] for x in data['missing_items'])))
    if data.get('notes'):
        out.append(f"💬 {h(data['notes'])}")
    if status:
        out += ['', status]
    else:
        out.append('<i>Ändern: z. B. „2: verspätet“, „3: 90 min“, „5: fehlte“.</i>')
    return '\n'.join(out)


def replacement_card(store, p: dict, status: str | None = None) -> str:
    data = p['data']
    event = store.event(data['event'])
    task = next(t for t in event['tasks'] if t['no'] == data['no'])
    who = store.name(data['declined_by']) if data.get('declined_by') else None
    out = [(f"👎 <b>{h(who)} hat abgesagt:</b> " if who else '⚠️ <b>Offene Aufgabe:</b> ')
           + f"„{h(task['title'])}“ ({h(task.get('label', ''))}) beim {h(event['title'])}, {fmt_day(event['date'])}"]
    if data.get('person'):
        out.append(f"Vorschlag: <b>{h(store.name(data['person']))}</b> · {chips(data['origins'])}")
    else:
        out.append(f"Ich finde niemanden: {chips(data['origins'])}")
    if status:
        out += ['', status]
    return '\n'.join(out)


def replacement_buttons(store, p: dict) -> list:
    if p['data'].get('person'):
        return [[(f"👤 {store.name(p['data']['person'])} einteilen", f"rp:{p['id']}:ok"),
                 ('Offen lassen', f"rp:{p['id']}:no")]]
    return [[('Offen lassen', f"rp:{p['id']}:no")]]


# ---------------------------------------------------------------------- views

def learned_view(store, today, questions: list[dict]) -> tuple[str, list]:
    months = store.rules()['learning']['decay_months']
    lessons = store.lessons()
    shown = [l for l in lessons if learning.state(l, today, months) in ('active', 'faded')]
    out = ['<b>🧠 Was ich gelernt habe</b>']
    buttons, n = [], 0
    if not shown and not questions:
        out += ['', 'Ich habe noch nichts gelernt. Ich plane nur mit Vorlage und Regeln.']
        return '\n'.join(out), []
    stats = learning.attendance(store.events())
    for title, kinds in LESSON_GROUPS:
        group = [l for l in shown if l['kind'] in kinds and learning.state(l, today, months) == 'active']
        if not group:
            continue
        out += ['', f"<b>{title}</b>"]
        for l in group:
            n += 1
            text = l['text']
            if l['kind'] == 'attendance' and stats:
                text += f" (aktuell {round(stats['rate'] * 100)} %, aus {stats['n']} Events)"
            out.append(f"<b>{n}.</b> {h(text)}\n   <i>Herkunft: {h(lesson_origin(l))}</i>")
            buttons.append((f"🗑 {n}", f"lf:{l['id']}"))
    faded = [l for l in shown if learning.state(l, today, months) == 'faded']
    if faded:
        out += ['', f"<b>Verblasst</b> <i>(seit {months} Monaten nicht bestätigt, wird nicht mehr genutzt)</i>"]
        for l in faded:
            n += 1
            out.append(f"<b>{n}.</b> {h(l['text'])}\n   <i>Herkunft: {h(lesson_origin(l))}</i>")
            buttons.append((f"♻️ {n}", f"lr:{l['id']}"))
            buttons.append((f"🗑 {n}", f"lf:{l['id']}"))
    if questions:
        out += ['', f"<b>Wartet auf deine Antwort</b> ({len(questions)}) – siehe Fragen unten."]
    out += ['', '<i>🗑 = vergessen (wird nicht mehr genutzt) · ♻️ = wieder aktivieren. Gelerntes wird nur nach '
                'deinem Ja genutzt und verblasst ohne Bestätigung.</i>']
    keyboard = rows(buttons, 4)
    if shown:
        keyboard.append([('🧹 Alles Gelernte zurücksetzen', 'la:ask')])
    return '\n'.join(out), keyboard


def lesson_origin(l: dict, helper: bool = False) -> str:
    dates = ', '.join(fmt_day(x) for x in (l.get('evidence') or [])[:5])
    who = 'selbst angegeben' if l.get('why') == 'selbst angegeben' else l.get('why', '')
    if helper:  # the helper reads it: "von dir" meant the organiser
        who = who.replace('von dir', 'der Organisation').replace('deine', 'ihre')
    origin = who + (f" ({dates})" if dates and who != 'selbst angegeben' else '')
    if l.get('decided'):
        origin += f" · aktiv seit {fmt_day(l['decided'])}{d(l['decided']).year}"
    return origin


def profile_view(store, staff_id: str, today) -> tuple[str, list]:
    months = store.rules()['learning']['decay_months']
    mine = [l for l in store.lessons() if l.get('person') == staff_id
            and learning.state(l, today, months) in ('active', 'faded')]
    person = store.person(staff_id) or {}
    out = [f"<b>🙋 Was ich über dich weiß, {h(person.get('name', ''))}</b>", '',
           f"Fähigkeiten: {h(', '.join(skill_label(s) for s in person.get('skills', [])))}"
           + (' · 🔑 Schlüssel' if person.get('key') else '')]
    for period in person.get('unavailable') or []:
        out.append(f"Nicht verfügbar: {fmt_day(period['from'])}–{fmt_day(period['to'])} ({h(period.get('note', ''))})")
    out += ['', '<b>Gelernt</b>']
    buttons = []
    if not mine:
        out.append('Noch nichts.')
    for i, l in enumerate(mine, 1):
        text = l['text'] if l['kind'] != 'preference' else f"Die Organisatorin schlägt dich bevorzugt für " \
                                                           f"{skill_label(l.get('skill'))} vor"
        faded = learning.state(l, today, months) == 'faded'
        out.append(f"<b>{i}.</b> {h(text)}{' <i>(verblasst)</i>' if faded else ''}\n   "
                   f"<i>Herkunft: {h(lesson_origin(l, helper=True))}</i>")
        buttons.append((f"🗑 {i}", f"pf:{l['id']}"))
    out += ['', '<i>Nur Vorlieben, keine Bewertungen: Es gibt kein Ranking und keine Noten. '
                'Du kannst alles löschen. Sag mir auch gern selbst, was du magst oder wann du nicht kannst.</i>']
    keyboard = rows(buttons, 4)
    if mine:
        keyboard.append([('🧹 Alles über mich löschen', 'pa:ask')])
    return '\n'.join(out), keyboard


def template_view(store, tpl: dict, lessons: list[dict]) -> str:
    out = [f"<b>🧩 Vorlage „{h(tpl['type'])}“ v{tpl.get('version', 1)}</b> – {h(tpl['name'])}",
           f"Standardzeit {tpl['default_start']}–{tpl['default_end']}", '']
    applied = {(l.get('step'), l['kind']): l for l in lessons if l.get('event_type') == tpl['type']}
    for i, s in enumerate(tpl['steps'], 1):
        line = f"<b>{i}</b> {h(s['title'])} · {h(due_label(s['due']))} · {h(skill_label(s.get('skill')) if s.get('skill') else '–')}"
        for kind in ('lead_time', 'duration'):
            l = applied.get((s['id'], kind))
            if l:
                line += f"\n   🧠 <i>{h(l['text'])} ({h(l['why'])})</i>"
        out.append(line)
    for l in lessons:
        if l.get('event_type') == tpl['type'] and l['kind'] == 'add_step':
            out.append(f"+ {h(l['value']['step']['title'])}\n   🧠 <i>gelernt: {h(l['why'])}</i>")
    out += ['', '<b>Versionen</b>'] + [f"v{c['version']} ({fmt_day(c['date'])}{d(c['date']).year}): {h(c['note'])}"
                                       for c in tpl.get('changelog', [])]
    return '\n'.join(out)


def templates_list(store) -> str:
    out = ['<b>🧩 Prozessvorlagen</b>', '']
    for t in sorted(store.templates().values(), key=lambda t: t['type']):
        out.append(f"• <b>{h(t['type'])}</b> v{t.get('version', 1)} – {h(t['name'])} ({len(t['steps'])} Schritte)")
    out += ['', '<i>Details: /vorlage workshop · Neuer Eventtyp: beschreib ihn mir einfach, '
                'z. B. „Entwirf einen Prozess für einen Flohmarkt“.</i>']
    return '\n'.join(out)


def events_view(store, today) -> tuple[str, list]:
    events = store.events()
    upcoming = [e for e in events if e['status'] == 'planned' and d(e['date']) >= today]
    waiting = [e for e in events if e['status'] == 'planned' and d(e['date']) < today]
    past = [e for e in events if e['status'] == 'done'][-4:]
    out = ['<b>📅 Events</b>']
    buttons = []
    if upcoming:
        out += ['', '<b>Kommend</b>']
        for e in upcoming:
            open_ = [t for t in e['tasks'] if t.get('skill') and not t.get('person')]
            pending = [t for t in e['tasks'] if t.get('responses') and t['responses'][-1]['response'] == 'pending']
            extra = []
            if open_:
                extra.append(f"⚠️ {len(open_)} offen")
            if pending:
                extra.append(f"⏳ {len(pending)} ohne Antwort")
            out.append(f"• {fmt_date(e['date'])} {e['start']} – {h(e['title'])}" + (f" · {', '.join(extra)}" if extra else ''))
            buttons.append((f"{fmt_day(e['date'])} {e['title'][:16]}", f"ev:{e['id']}"))
    if waiting:
        out += ['', '<b>Rückblick fehlt</b>']
        for e in waiting:
            out.append(f"• {fmt_date(e['date'])} – {h(e['title'])}")
    if past:
        out += ['', '<b>Zuletzt</b>']
        for e in reversed(past):
            guests = (e.get('debrief') or {}).get('actual_guests')
            out.append(f"• {fmt_date(e['date'])} – {h(e['title'])}" + (f" · {guests} Gäste" if guests else ''))
    return '\n'.join(out), rows(buttons, 2)


def event_detail(store, e: dict) -> tuple[str, list]:
    out = [f"<b>{h(e['title'])}</b> – {fmt_date(e['date'])}, {e['start']}–{e['end']}",
           f"Ort: {h(store.resource_name(e.get('room')))}" + (f" · {e['registrations']} Anmeldungen" if e.get('registrations') else ''), '']
    buttons = []
    for t in e['tasks']:
        r = (t.get('responses') or [{}])[-1].get('response')
        who = store.name(t['person']) if t.get('person') else ('⚠️ OFFEN' if t.get('skill') else '–')
        status = STATUS.get(t.get('outcome'), RESPONSE.get(r, ''))
        out.append(f"<b>{t['no']}</b> {h(t['title'])} · {h(t.get('label', ''))} · {h(who)} {status}")
        if t.get('skill') and not t.get('person') and e['status'] == 'planned':
            buttons.append((f"🔎 Jemanden für {t['no']} finden", f"fs:{e['id']}:{t['no']}"))
    return '\n'.join(out), rows(buttons, 1)


def team_view(store, today) -> str:
    events = [e for e in store.events() if e['status'] == 'planned' and today <= d(e['date']) <= today + timedelta(days=30)]
    out = ['<b>👥 Team</b> <i>(nur Fähigkeiten und Belastung, keine Bewertungen)</i>', '']
    for p in store.staff():
        load = sum(1 for e in events for t in e['tasks'] if t.get('person') == p['id'])
        line = f"• <b>{h(p['name'])}</b> – {h(', '.join(skill_label(s) for s in p.get('skills', [])))}"
        if p.get('key'):
            line += ' · 🔑'
        line += f" · {load} Aufgabe{'n' if load != 1 else ''} in 30 Tagen"
        if store.chats_of(p['id']):
            line += ' · 📱'
        for period in p.get('unavailable') or []:
            if d(period['to']) >= today:
                line += f" · weg {fmt_day(period['from'])}–{fmt_day(period['to'])}"
        out.append(line)
    out += ['', '<i>📱 = per Telegram erreichbar. Einladen: /einladen Name</i>']
    return '\n'.join(out)


def rules_view(store) -> tuple[str, list]:
    r = store.rules()
    out = ['<b>⚖️ Regelwerk</b>', '',
           f"• Höchstens {r['max_tasks_per_person']} Aufgaben pro Person und Event",
           '• Abschließen nur durch Schlüsselträger' if r.get('lock_up_requires_key') else '',
           f"• Keine Nachrichten zwischen {r['quiet_hours']['from']} und {r['quiet_hours']['to']} Uhr",
           f"• Radar: Wer innerhalb von {r['radar']['window_days']} Tagen schon eingeteilt ist, bekommt höchstens "
           f"{r['radar']['overload_max_tasks']} Aufgabe" + (' und keine ganztägige' if r['radar'].get('overload_no_large_tasks') else ''),
           f"• Lernen: Präferenz ab {r['learning']['correction_threshold']} gleichen Korrekturen, Lektion ab "
           f"{r['learning']['repeat_threshold']} Wiederholungen; Gelerntes verblasst nach "
           f"{r['learning']['decay_months']} Monaten ohne Bestätigung",
           '', '<b>Was ich allein darf</b> (Autonomie)', '• Lesen, analysieren, erinnern: allein']
    buttons = []
    for action, label in AUTONOMY_LABELS.items():
        level = 'fragen' if action == 'adopt_learning' else store.autonomy(action)
        out.append(f"• {label}: <b>{'erst fragen' if level == 'fragen' else 'direkt, danach berichten'}</b>"
                   + (' <i>(immer)</i>' if action == 'adopt_learning' else ''))
        if action != 'adopt_learning':
            other = 'direkt' if level == 'fragen' else 'erst fragen'
            buttons.append((f"{label} → {other}", f"au:{action}"))
    return '\n'.join(x for x in out if x != ''), rows(buttons, 1)


def my_tasks(store, staff_id: str, today) -> tuple[str, list]:
    out = ['<b>📌 Deine Aufgaben</b>', '']
    buttons = []
    found = False
    for e in store.events():
        if e['status'] != 'planned' or d(e['date']) < today - timedelta(days=1):
            continue
        for t in e['tasks']:
            if t.get('person') != staff_id:
                continue
            found = True
            r = (t.get('responses') or [{}])[-1].get('response')
            why = reasons_for_helper(store, t, staff_id)
            out.append(f"• <b>{h(t['title'])}</b> – {h(e['title'])}, {h(t.get('label') or fmt_day(e['date']))} "
                       f"{STATUS.get(t.get('outcome'), RESPONSE.get(r, ''))}" + (f"\n   <i>Warum du: {h(why)}</i>" if why else ''))
            base = f"tk:{e['id']}:{t['no']}"
            if r == 'pending':
                buttons.append([(f"👍 {t['title'][:18]}", f"{base}:a:l"), ('👎 Absage', f"{base}:d:l")])
            elif not t.get('outcome'):
                buttons.append([(f"✅ Erledigt: {t['title'][:18]}", f"{base}:x:l"), ('👎 Kann doch nicht', f"{base}:d:l")])
    if not found:
        out.append('Gerade hast du keine Aufgaben. 🎉')
    return '\n'.join(out), buttons


def help_text(role: str | None, name: str = '') -> str:
    if role == 'organisator':
        return (f"Hallo {h(name)}! Ich bin euer Planungsassistent. <b>Ich plane und lerne – du entscheidest</b>, "
                "auch darüber, was ich lernen darf.\n\n"
                "<b>Schreib mir einfach</b>, zum Beispiel:\n"
                "• „Plane einen Workshop-Tag am 6.11. für 30 Anmeldungen.“\n"
                "• „Warum schlägst du Jonas für die Technik vor?“\n"
                "• „Entwirf einen Prozess für einen Flohmarkt.“\n"
                "• „Rückblick Workshop 6.11.: 22 Gäste, Aufbau 90 Minuten, Namensschilder fehlten.“\n\n"
                "<b>Befehle</b>\n/plan – aktueller Planentwurf\n/events – kommende und vergangene Events\n"
                "/gelernt – was ich gelernt habe (vergessen, zurücksetzen)\n/vorlagen – Prozessvorlagen\n"
                "/team – Team und Belastung\n/regeln – Regelwerk und was ich allein darf\n"
                "/einladen Name – Helfer verknüpfen\n/neu – Gespräch neu beginnen\n/reset – Demo-Daten zurücksetzen\n\n"
                "Ich trage nichts ein, speichere nichts und lerne nichts ohne deinen Klick.")
    if role == 'helfer':
        return (f"Hallo {h(name)}! Ich bin der Planungsassistent des Vereins. Ich sage dir, was du wann tun "
                "sollst und warum gerade du.\n\n/meine – deine Aufgaben (zusagen, absagen, erledigt)\n"
                "/profil – was ich über dich gelernt habe (du kannst alles löschen)\n\n"
                "Du kannst mir auch schreiben, z. B. „Samstagabends kann ich nicht“ oder „Ich mache gern Technik“.")
    return 'Dieser Bot ist privat.'
