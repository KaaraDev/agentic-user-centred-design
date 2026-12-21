"""Tools of the organiser's model run: read, analyse, propose. None of them changes anything for good:
a plan, template or debrief becomes a proposal card, and only the user's button makes it take effect
(or the autonomy level 'direkt', which the organiser sets herself in /regeln).
"""
from datetime import timedelta

from .. import learning, render
from ..clock import d, fmt_date, fmt_day
from ..dynamics import radar, summary_for_model
from ..errors import Refused
from ..learning import skill_label
from ..messages import Msg
from ..planner import Planner
from ..store import fold as store_fold
from .base import Tool, ToolContext, obj, to_json

STR, INT = {"type": "string"}, {"type": "integer"}
ORIGIN = {'vorlage': 'Vorlage', 'regel': 'Regel/Verfügbarkeit', 'gelernt': 'gelernt aus früheren Events',
          'praeferenz': 'Präferenz der Organisatorin (aus ihren Korrekturen gelernt, mit ihrem Ja)',
          'radar': 'Event-Radar', 'korrektur': 'Änderung der Organisatorin'}


def line_text(store, l: dict) -> str:
    who = '–' if not l['skill'] else (store.name(l['person']) if l['person'] else 'OFFEN')
    text = f"Zeile {l['no']} „{l['title']}“ ({skill_label(l['skill']) if l['skill'] else 'ohne Person'}) | {l['label']} | {who}"
    if l.get('resource'):
        text += f" | {store.resource_name(l['resource'])}"
    if l['dropped']:
        text += ' | gestrichen'
    text += ' | Herkunft: ' + '; '.join(f"{ORIGIN.get(k, k)}: {t}" for k, t in l['origins'])
    lessons = [store.lesson(i) for i in l.get('lessons') or []]
    if lessons:
        text += ' | dahinter: ' + '; '.join(f"{x['text']} ({x['why']})" for x in lessons if x)
    if l.get('warnings'):
        text += ' | Warnung: ' + '; '.join(l['warnings'])
    return text


def explain(store, l: dict) -> str:
    """Why a line looks as it does, in sentences made by code from the line's origins."""
    who = store.name(l['person']) if l.get('person') else ('niemand (offen)' if l.get('skill') else '')
    head = f"Zeile {l['no']} „{l['title']}“ ({l['label']})" + (f": {who}" if who else '')
    if l.get('resource'):
        head += f", {store.resource_name(l['resource'])}"
    lessons = [x for x in (store.lesson(i) for i in l.get('lessons') or []) if x]
    reasons = []
    for kind, text in l['origins']:
        if kind == 'praeferenz':
            lesson = next((x for x in lessons if x['kind'] == 'preference'), None)
            reasons.append(f"{text} – gelernt aus {render.lesson_origin(lesson)}, von dir mit Ja bestätigt"
                           if lesson else text)
        elif kind == 'gelernt':
            reasons.append(f"aus früheren Events gelernt: {text}")
        elif kind == 'radar':
            reasons.append(f"Event-Radar: {text}")
        elif kind == 'regel':
            reasons.append(f"Regel/Verfügbarkeit: {text}")
        elif kind == 'korrektur':
            reasons.append(f"deine Änderung ({text})")
        else:
            reasons.append(f"Vorlage: {text}")
    out = head + '. Gründe: ' + '; '.join(reasons) + '.'
    if l.get('warnings'):
        out += ' Achtung: ' + '; '.join(l['warnings']) + '.'
    return out


def plan_summary(store, p: dict, compact: bool = False) -> dict:
    plan = p['data']['plan']
    ev = plan['event']
    if compact:
        lines = [f"{l['no']} {l['title']}: " + ('gestrichen' if l['dropped'] else
                                                 store.name(l['person']) if l.get('person') else
                                                 'OFFEN' if l['skill'] else '–') for l in plan['lines']]
    else:
        lines = [line_text(store, l) for l in plan['lines']]
    c = plan['consequences']
    return {'plan_id': p['id'], 'version': p['version'],
            'event': f"{ev['title']}, {fmt_date(ev['date'])}, {ev['start']}–{ev['end']}, Vorlage {ev['type']} v{ev['template_version']}",
            'guests': (f"{ev['registrations']} Anmeldungen, erwartet {ev['expected'][0]}–{ev['expected'][1]}"
                       if ev.get('expected') else ev.get('registrations')),
            'radar': [f"{n['text']} {n.get('action') or ''}".strip() for n in plan['radar']],
            'lines': lines, 'open_lines': c['open'],
            'on_approval': f"1 Event, {c['tasks']} Aufgaben, {c['bookings']} Buchungen, "
                           f"{len(c['notify'])} Personen benachrichtigen"}


def plan_card_msgs(ctx: ToolContext, p: dict) -> None:
    store = ctx.acts.store
    ctx.cards.append(Msg(render.plan_card(store, p), render.plan_buttons(p), track=p['id']))


def organizer_tools(ctx: ToolContext) -> list[Tool]:
    acts, store, user = ctx.acts, ctx.acts.store, ctx.user

    def current_plan(plan_id=None) -> dict:
        p = store.proposal(plan_id) if plan_id else None
        if not p or p['kind'] != 'plan' or p['status'] != 'draft':
            p = acts.latest_draft(user.chat, ('plan',))
        if not p:
            raise Refused('Es gibt keinen offenen Planentwurf in diesem Chat.')
        return p

    def propose_plan(event_type, date, registrations=None, title=None, start=None, end=None):
        p = acts.propose_plan({'event_type': event_type, 'date': date, 'registrations': registrations,
                               'title': title, 'start': start, 'end': end}, user.chat, user.staff)
        summary = plan_summary(store, p, compact=True)
        if acts.is_direct('commit_plan'):
            result = acts.commit_plan(p['id'], user.staff)
            ctx.executed.append(('commit_plan', p['id']))
            ctx.cards.append(Msg(render.plan_card(store, store.proposal(p['id']),
                                                  status='✅ <b>Direkt eingetragen</b> (Autonomie „direkt“, änderbar in /regeln). '
                                                         f"Benachrichtigt: {', '.join(store.name(x) for x in result['notified']) or 'niemand per Telegram'}.")))
            summary['status'] = 'Direkt eingetragen, weil die Organisatorin das so eingestellt hat.'
        else:
            plan_card_msgs(ctx, p)
            summary['status'] = ('Entwurf. Der Nutzer sieht ihn als Karte mit allen Zeilen und gibt ihn per Button frei. '
                                 'Noch ist nichts eingetragen.')
        return to_json(summary), True

    def get_plan(plan_id=None):
        return to_json(plan_summary(store, current_plan(plan_id)))

    def find_line(p: dict, line) -> int:
        if str(line).strip().isdigit():
            return int(line)
        key = store_fold(line)
        found = [l for l in p['data']['plan']['lines'] if key and (key in store_fold(l['title']) or
                                                                   key in (store_fold(l['skill']), store_fold(skill_label(l['skill']))))]
        if len(found) != 1:
            raise Refused(f"Welche Zeile ist „{line}“? " + '; '.join(f"{l['no']} {l['title']}" for l in p['data']['plan']['lines']))
        return found[0]['no']

    def change_plan_line(line, person=None, resource=None, open=None, drop=None, restore=None, instead_of=None,
                         ignore_skill=None, plan_id=None):
        p = current_plan(plan_id)
        no = find_line(p, line)
        target = acts.line(p, no)
        before = line_text(store, target)
        if person and target.get('skill') and not ignore_skill:
            chosen = store.find_person(person)
            if chosen and target['skill'] not in chosen.get('skills', []):
                raise Refused(f"{chosen['name']} hat „{skill_label(target['skill'])}“ nicht als Fähigkeit, Zeile {no} ist "
                              f"„{target['title']}“. Meintest du eine andere Zeile? "
                              + '; '.join(f"{l['no']} {l['title']}" for l in p['data']['plan']['lines'])
                              + ". Nur wenn der Nutzer genau diese Zeile meint: noch einmal mit ignore_skill=true.")
        if instead_of and not person:
            target = acts.line(p, no)
            excluded = store.find_person(instead_of)
            if excluded and target.get('person') != excluded['id']:
                own = [f"{l['no']} {l['title']}" for l in p['data']['plan']['lines'] if l.get('person') == excluded['id']]
                raise Refused(f"{excluded['name']} ist in Zeile {no} „{target['title']}“ gar nicht eingeteilt "
                              f"(dort: {store.name(target['person']) if target.get('person') else 'offen'}). "
                              + (f"{excluded['name']} hat im Plan: {', '.join(own)}." if own else
                                 f"{excluded['name']} hat in diesem Plan keine Aufgabe, es ist nichts zu ändern."))
            exclude = {excluded['id']} if excluded else set()
            if target.get('person'):
                exclude.add(target['person'])
            planner = Planner(store, acts.today())
            pid = planner.alternative(p['data']['plan'], target['uid'], exclude)
            if not pid:
                blocked = planner.blockers(p['data']['plan'], target['uid'], exclude)
                raise Refused(f"Für Zeile {no} „{target['title']}“ ist niemand ohne Konflikt frei. "
                              + ('Wer es könnte: ' + '; '.join(blocked) + '. ' if blocked else '')
                              + f"Die Organisatorin kann trotzdem jemanden eintragen, z. B. „{no}: Name“ – "
                                "ich zeige dann den Konflikt an. Sonst bleibt die Zeile offen.")
            person = store.name(pid)
        value = person or resource or ('offen' if open else 'streichen' if drop else 'wieder' if restore else None)
        if not value:
            raise Refused('Sag, was in die Zeile soll: eine Person, ein Raum/Material, offen, streichen oder wieder.')
        result = acts.correct(p['id'], no, str(value), user.staff)
        if result.get('needs_exception'):
            q = result['needs_exception']
            ctx.cards.append(Msg(render.exception_card(store, q), render.exception_buttons(q)))
            return to_json({'status': 'nicht geändert', 'rule_violations': result['violations'],
                            'note': 'Der Nutzer wurde gefragt, ob er eine Ausnahme machen will.'}), True
        p = result['proposal']
        plan_card_msgs(ctx, p)
        after = acts.line(p, no)
        out = {'status': 'Entwurf geändert, noch nicht eingetragen (Freigabe per Button)',
               'vorher': before, 'jetzt': line_text(store, after),
               'open_lines': p['data']['plan']['consequences']['open']}
        if result.get('question'):
            q = result['question']
            ctx.cards.append(Msg(render.question_card(store, q), render.question_buttons(q)))
            out['learning_question'] = q['data']['candidate'].get('question')
        return to_json(out), True

    def explain_line(line, plan_id=None):
        p = store.proposal(plan_id) if plan_id else None
        if not p or p['kind'] != 'plan':
            drafts = acts.latest_draft(user.chat, ('plan',))
            done = [x for x in store.proposals(kind='plan', status='approved', chat=user.chat)]
            p = drafts or (done[-1] if done else None)
        if not p:
            raise Refused('In diesem Chat gibt es noch keinen Plan.')
        key = store_fold(line)
        by_person = [l for l in p['data']['plan']['lines'] if l.get('person') and key == store_fold(store.name(l['person']))]
        nos = [l['no'] for l in by_person] or [find_line(p, line)]
        texts = [explain(store, acts.line(p, no)) for no in nos]
        ctx.cards.append(Msg('ℹ️ ' + '\n\nℹ️ '.join(render.h(t) for t in texts), kind='explain'))
        return to_json({'erklaerung': texts, 'note': 'Die Erklärung wird dem Nutzer so angezeigt.'}), True

    def analyse_dynamics(event_type, date, start=None, end=None):
        req = Planner(store, acts.today()).request({'event_type': event_type, 'date': date, 'start': start, 'end': end})
        r = radar(store, req['event_type'], d(req['date']), req['start'], req['end'])
        return to_json({'event': f"{req['event_type']} am {fmt_date(req['date'])}",
                        'radar': summary_for_model(store, r) or ['Keine Auffälligkeiten.'],
                        'loaded_helpers': {store.name(p): [f"{e['title']} {fmt_day(e['date'])}" for e in evs]
                                           for p, evs in r.overloaded.items()}})

    def get_events(scope='upcoming'):
        today = acts.today()
        rows = []
        for e in store.events():
            past = d(e['date']) < today
            if (scope == 'upcoming' and past) or (scope == 'past' and not past):
                continue
            tasks = [f"{t['no']} {t['title']}: {store.name(t['person']) if t.get('person') else ('OFFEN' if t.get('skill') else '–')}"
                     + (f" ({t['outcome']})" if t.get('outcome') else '') for t in e['tasks']]
            row = {'id': e['id'], 'title': e['title'], 'type': e['type'], 'date': fmt_date(e['date']),
                   'time': f"{e['start']}–{e['end']}", 'status': e['status'], 'registrations': e.get('registrations'),
                   'tasks': tasks}
            if e.get('debrief'):
                row['debrief'] = {k: v for k, v in e['debrief'].items() if k in ('actual_guests', 'added_steps',
                                                                                  'missing_items', 'notes')}
            rows.append(row)
        return to_json(rows[-12:])

    def get_team():
        today = acts.today()
        horizon = today + timedelta(days=30)
        events = [e for e in store.events() if e['status'] == 'planned' and today <= d(e['date']) <= horizon]
        return to_json([{'name': p['name'], 'role': p.get('role'), 'skills': [skill_label(s) for s in p.get('skills', [])],
                         'key': bool(p.get('key')),
                         'unavailable': [f"{fmt_day(u['from'])}–{fmt_day(u['to'])} ({u.get('note', '')})"
                                         for u in p.get('unavailable') or [] if d(u['to']) >= today],
                         'tasks_next_30_days': sum(1 for e in events for t in e['tasks'] if t.get('person') == p['id']),
                         'telegram': bool(store.chats_of(p['id']))} for p in store.staff()])

    def get_template(event_type=None):
        if not event_type:
            return to_json([{'type': t['type'], 'name': t['name'], 'version': t.get('version', 1),
                             'steps': [s['title'] for s in t['steps']]} for t in store.templates().values()])
        tpl = store.template(event_type)
        if not tpl:
            raise Refused(f"Keine Vorlage {event_type!r}. Vorhanden: {', '.join(store.templates())}")
        lessons = [l['text'] + f" ({l['why']})" for l in learning.active(store, acts.today())
                   if l.get('event_type') == tpl['type']]
        return to_json({'type': tpl['type'], 'name': tpl['name'], 'version': tpl.get('version', 1),
                        'default_time': f"{tpl['default_start']}–{tpl['default_end']}",
                        'steps': [{k: s[k] for k in ('id', 'title', 'due', 'skill', 'duration', 'resource', 'depends_on',
                                                     'needs_key', 'size') if s.get(k) is not None} for s in tpl['steps']],
                        'active_lessons': lessons})

    def draft_process(event_type, name, steps, default_start=None, default_end=None, default_guests=None, note=None):
        p = acts.propose_template({'event_type': event_type, 'name': name, 'steps': steps,
                                   'default_start': default_start, 'default_end': default_end,
                                   'default_guests': default_guests, 'note': note}, user.chat, user.staff)
        tpl = p['data']['template']
        if acts.is_direct('save_template'):
            acts.save_template(p['id'], user.staff)
            ctx.executed.append(('save_template', p['id']))
            ctx.cards.append(Msg(render.template_card(store, p, status=f"💾 <b>Direkt gespeichert</b> als Vorlage v{tpl['version']} "
                                                                     '(Autonomie „direkt“).')))
            status = 'Direkt als Vorlage gespeichert (Autonomie).'
        else:
            ctx.cards.append(Msg(render.template_card(store, p), render.proposal_buttons(p, '💾 Als Vorlage speichern'),
                                 track=p['id']))
            status = 'Entwurf, wartet auf Freigabe per Button. Noch nicht gespeichert.'
        return to_json({'status': status, 'type': tpl['type'], 'version': tpl['version'],
                        'steps': len(tpl['steps']), 'warnings': p['data']['warnings']}), True

    def record_debrief(event, actual_guests=None, outcomes=None, durations=None, added_steps=None,
                       missing_items=None, notes=None):
        p = acts.propose_debrief({'event': event, 'actual_guests': actual_guests, 'outcomes': outcomes,
                                  'durations': durations, 'added_steps': added_steps,
                                  'missing_items': missing_items, 'notes': notes}, user.chat, user.staff)
        if acts.is_direct('record_debrief'):
            saved = acts.save_debrief(p['id'], user.staff)
            ctx.executed.append(('record_debrief', p['id']))
            ctx.cards.append(Msg(render.debrief_card(store, store.proposal(p['id']),
                                                     status='💾 <b>Direkt gespeichert</b> (Autonomie „direkt“).')))
            for q in saved['questions']:
                ctx.cards.append(Msg(render.question_card(store, q), render.question_buttons(q)))
            status = 'Direkt gespeichert (Autonomie).'
        else:
            ctx.cards.append(Msg(render.debrief_card(store, p), render.proposal_buttons(p, '💾 Rückblick speichern'),
                                 track=p['id']))
            status = ('Entwurf, der Nutzer prüft ihn auf der Karte und speichert per Button. Danach zeige ich, '
                      'was ich daraus lernen würde.')
        event_ = store.event(p['data']['event'])
        return to_json({'status': status, 'event': f"{event_['title']} {fmt_date(event_['date'])}",
                        'tasks': [f"{t['no']} {t['title']}: {p['data']['outcomes'].get(str(t['no']), {})}"
                                  for t in event_['tasks']]}), True

    def show_learned():
        today = acts.today()
        months = store.rules()['learning']['decay_months']
        lessons = store.lessons()
        open_ = learning.open_candidates(store, today)
        ctx.cards.append(('learned_view', None))
        return to_json({'active': [f"{l['text']} ({l['why']})" for l in lessons if learning.state(l, today, months) == 'active'],
                        'faded': [l['text'] for l in lessons if learning.state(l, today, months) == 'faded'],
                        'waiting_for_decision': [c['text'] for c in open_],
                        'note': 'Die Ansicht mit Lösch-Buttons wird dem Nutzer angezeigt.'}), True

    line_args = {"line": {"type": ["integer", "string"],
                          "description": "Zeilennummer oder Titel der Aufgabe (z. B. 6 oder 'Protokoll')"},
                 "ignore_skill": {"type": "boolean", "description": "nur nach Rückfrage: Person ohne passende Fähigkeit"},
                 "person": {**STR, "description": "Name der Person, die die Zeile übernehmen soll"},
                 "instead_of": {**STR, "description": "Diese Person soll es NICHT machen (z. B. krank); "
                                                      "ich suche dann jemand anderen"},
                 "resource": {**STR, "description": "Raum oder Material, z. B. Saal, Beamer 2"},
                 "open": {"type": "boolean", "description": "Zeile offen lassen"},
                 "drop": {"type": "boolean", "description": "Zeile streichen"},
                 "restore": {"type": "boolean", "description": "gestrichene oder geänderte Zeile zurück auf den Vorschlag"},
                 "plan_id": STR}
    step_schema = {"type": "object", "properties": {
        "title": STR, "skill": {**STR, "description": "Rolle = Fähigkeit aus dem Team"},
        "due": {**STR, "description": "Frist relativ zum Event: sofort, -7d (7 Tage vorher), start-60m, start, end"},
        "duration": {"description": "Minuten (Zahl) oder 'event' (bis zum Ende)"},
        "depends_on": {"type": "array", "items": STR, "description": "Titel der Schritte, die vorher fertig sein müssen"},
        "resource": {**STR, "description": "room oder Materialtyp (beamer, mikrofon, pavillon, kasse)"},
        "needs_key": {"type": "boolean"}, "size": {"type": "string", "enum": ["klein", "normal", "gross"]}},
        "required": ["title", "skill", "due"]}
    task_ref = {**STR, "description": "Nummer oder Titel der Aufgabe im Event"}
    return [
        Tool('propose_plan', 'Plant ein Event in Code (Zuweisung, Regeln, Gelerntes, Radar) und zeigt den Entwurf '
             'als Karte zur Freigabe. Ein Aufruf pro Event.',
             obj({"event_type": {**STR, "description": "Eventtyp aus den Vorlagen, z. B. workshop"},
                  "date": {**STR, "description": "YYYY-MM-DD"}, "registrations": {**INT, "description": "Anmeldungen"},
                  "title": STR, "start": {**STR, "description": "HH:MM, nur wenn genannt"},
                  "end": {**STR, "description": "HH:MM, nur wenn genannt"}}, ['event_type', 'date']), propose_plan),
        Tool('get_plan', 'Der aktuelle Planentwurf mit Person, Ressource und Herkunft jeder Zeile (für Warum-Fragen).',
             obj({"plan_id": STR}), get_plan),
        Tool('explain_line', 'Warum eine Zeile so aussieht (Person, Zeit, Ressource), als fertige Sätze aus den '
             'Herkunftsangaben. Für jede Warum-Frage zum Plan.',
             obj({"line": {"type": ["integer", "string"], "description": "Zeilennummer, Titel oder Name der Person"},
                  "plan_id": STR}, ['line']), explain_line),
        Tool('change_plan_line', 'Ändert eine Zeile des Planentwurfs, wie es der Nutzer sagt. Regelverstöße fragt der Code nach.',
             obj(line_args, ['line']), change_plan_line),
        Tool('analyse_dynamics', 'Event-Radar für ein mögliches Datum: Belastung, Ressourcen, Abhängigkeiten, Muster.',
             obj({"event_type": STR, "date": STR, "start": STR, "end": STR}, ['event_type', 'date']), analyse_dynamics),
        Tool('get_events', 'Events mit Aufgaben, Personen, Status und Rückblick.',
             obj({"scope": {"type": "string", "enum": ["upcoming", "past", "all"]}}), get_events),
        Tool('get_team', 'Team: Fähigkeiten, Schlüssel, Abwesenheiten, Aufgaben in 30 Tagen. Keine Bewertungen.',
             obj({}), get_team),
        Tool('get_template', 'Eine Prozessvorlage mit aktiven Lektionen; ohne event_type die Liste aller Vorlagen.',
             obj({"event_type": STR}), get_template),
        Tool('draft_process', 'Entwurf eines Prozesses für einen neuen oder geänderten Eventtyp. Der Code prüft die '
             'Struktur; der Nutzer speichert per Button als neue Version.',
             obj({"event_type": {**STR, "description": "kurzer Typname, z. B. flohmarkt"}, "name": STR,
                  "steps": {"type": "array", "items": step_schema}, "default_start": STR, "default_end": STR,
                  "default_guests": INT, "note": {**STR, "description": "was sich gegenüber der alten Version ändert"}},
                 ['event_type', 'name', 'steps']), draft_process),
        Tool('record_debrief', 'Rückblick nach einem Event als Entwurf: Gäste, Aufgaben (erledigt/verspätet/fehlte), '
             'Dauer, spontan ergänzte und fehlende Dinge. Der Nutzer speichert per Button.',
             obj({"event": {**STR, "description": "Event-ID, Datum oder Titel"}, "actual_guests": INT,
                  "outcomes": {"type": "array", "items": obj({"task": task_ref, "status": {
                      "type": "string", "enum": ["erledigt", "verspaetet", "fehlte"]}, "late_by_days": INT})},
                  "durations": {"type": "array", "items": obj({"task": task_ref, "minutes": INT})},
                  "added_steps": {"type": "array", "items": STR, "description": "spontan ergänzte Schritte"},
                  "missing_items": {"type": "array", "items": obj({"title": STR, "due": STR, "skill": STR}),
                                    "description": "was gefehlt hat, als künftiger Schritt formuliert, z. B. "
                                                   "Namensschilder drucken, due -2d"},
                  "notes": STR}, ['event']), record_debrief),
        Tool('show_learned', 'Zeigt, was der Agent gelernt hat (mit Herkunft); der Nutzer kann dort vergessen.',
             obj({}), show_learned),
    ]
