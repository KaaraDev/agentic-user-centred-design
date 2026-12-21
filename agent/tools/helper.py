"""Tools of a helper's model run: their own tasks and their own profile, nothing about other people.
A preference a helper states about themselves is their own word and takes effect at once."""
from datetime import timedelta

from .. import render
from ..clock import WEEKDAY_NAMES, DAYPARTS, d, fmt_day
from ..errors import Refused
from ..learning import skill_label
from ..messages import Msg
from ..store import fold
from .base import Tool, ToolContext, obj, to_json

STR = {"type": "string"}


def helper_tools(ctx: ToolContext) -> list[Tool]:
    acts, store, user = ctx.acts, ctx.acts.store, ctx.user

    def get_my_tasks():
        today = acts.today()
        tasks = []
        for e in store.events():  # the same events as the list with the buttons (render.my_tasks)
            if e['status'] != 'planned' or d(e['date']) < today - timedelta(days=1):
                continue
            for t in e['tasks']:
                if t.get('person') == user.staff:
                    tasks.append({'event': e['title'], 'date': fmt_day(e['date']), 'task': t['title'],
                                  'when': t.get('label'), 'answer': (t.get('responses') or [{}])[-1].get('response'),
                                  'why_you': render.reasons_for_helper(store, t, user.staff)})
        text, buttons = render.my_tasks(store, user.staff, today)
        ctx.cards.append(Msg(text, buttons))
        return to_json({'tasks': tasks, 'note': 'Die Liste mit Zusage-/Absage-Buttons wird angezeigt.'}), True

    def get_my_profile():
        text, buttons = render.profile_view(store, user.staff, acts.today())
        ctx.cards.append(Msg(text, buttons))
        mine = [l['text'] for l in store.lessons() if l.get('person') == user.staff and l['status'] == 'active']
        return to_json({'learned_about_you': mine, 'note': 'Die Ansicht mit Lösch-Buttons wird angezeigt.'}), True

    def set_my_preference(kind, skill=None, weekday=None, daypart=None):
        if kind == 'likes':
            key = fold(skill)
            match = next((s for s in store.skills() if key in (fold(s), fold(skill_label(s)))), None)
            if not match:
                raise Refused(f"Fähigkeit {skill!r} gibt es nicht. Möglich: {', '.join(skill_label(s) for s in store.skills())}")
            lesson = acts.set_own_preference(user.staff, 'likes', user.staff, skill=match)
        elif kind == 'avoids':
            wd = next((i for i, n in enumerate(WEEKDAY_NAMES) if fold(n).startswith(fold(weekday)[:2])), None) \
                if weekday else None
            part = next((p for p in DAYPARTS if fold(daypart or '')[:4] == p[:4]), None)
            if wd is None or part is None:
                raise Refused('Bitte Wochentag und Tageszeit (morgens, nachmittags, abends) nennen.')
            lesson = acts.set_own_preference(user.staff, 'avoids', user.staff, weekday=wd, part=part)
        else:
            raise Refused("kind muss 'likes' oder 'avoids' sein.")
        ctx.executed.append(('own_preference', lesson['id']))
        return to_json({'saved': lesson['text'], 'note': 'Selbst angegeben, sofort aktiv, jederzeit in /profil löschbar.'}), True

    return [
        Tool('get_my_tasks', 'Deine kommenden Aufgaben mit Begründung, warum du eingeteilt bist.', obj({}), get_my_tasks),
        Tool('get_my_profile', 'Was der Agent über dich gelernt hat (nur Vorlieben, keine Bewertungen).', obj({}),
             get_my_profile),
        Tool('set_my_preference', 'Eine Vorliebe, die der Helfer selbst nennt: likes (macht gern eine Fähigkeit) oder '
             'avoids (Wochentag und Tageszeit möglichst frei).',
             obj({"kind": {"type": "string", "enum": ["likes", "avoids"]}, "skill": STR,
                  "weekday": {**STR, "description": "z. B. Samstag"},
                  "daypart": {"type": "string", "enum": list(DAYPARTS)}}, ['kind']), set_my_preference),
    ]
