"""Checks on the model's answer before the user sees it.

wrong_language  the answer is in another language than the request (taken over from the exercise)
repeats_card    after a card, the answer retells it (names, times, lists) instead of a short note
claims_done     the answer says something was entered, saved, notified or memorised, although the
                model cannot do any of that: proposals take effect only by the user's button
"""
import re

_GERMAN = frozenset('der die das den dem des und ist sind nicht mit für fuer auf ein eine einen einem '
                    'keine kein ich du wir sie ihr ihre ihnen es gibt wird werden hat haben habe bei nach '
                    'zum zur wie was wann wo welche welcher brauche muss kann heute morgen uhr oder aber '
                    'auch noch nur sehr bitte um vom zu im steht stehen bin mein meine meinen meinem '
                    'plane warum wer soll mir dich dir'.split())
_ENGLISH = frozenset('the and is are not with for you your there will what which when where how do does '
                     'need take have has at from of to this that it on no a i my me can should '
                     'any be get plan why who please'.split())


def language_of(text: str, min_hits: int = 2) -> str | None:
    words = re.findall(r"[a-zäöüß]+", text.lower())
    german = sum(word in _GERMAN for word in words)
    english = sum(word in _ENGLISH for word in words)
    if german >= min_hits and german >= 2 * english:
        return 'German'
    if english >= min_hits and english >= 2 * german:
        return 'English'
    return None


def wrong_language(answer: str, question: str) -> str | None:
    wanted = language_of(question)
    written = language_of(answer, min_hits=5)
    return wanted if wanted and written and written != wanted else None


_DONE = (r'(?:eingetragen|gespeichert|freigegeben|benachrichtigt|gebucht|gemerkt|angelegt|zugewiesen|informiert'
         r'|verschickt|gesendet|abgespeichert|saved|committed|approved|notified|booked|assigned|scheduled|entered)')
_CLAIM = re.compile(rf'\b(?:habe|hab|haben|wurde|wurden|ist|sind|bereits|schon|have|has|was|were|already)\b'
                    rf'[^.!?\n]{{0,60}}\b{_DONE}\b', re.I)
_HEDGE = re.compile(r'\b(?:sobald|wenn|falls|erst|nicht|nichts|kein\w*|noch|würde|wuerde|werde|wird|werden|kann'
                    r'|kannst|können|soll|sollen|möchtest|willst|freigabe|freigibst|button|klick\w*|tipp\w*|entwurf'
                    r'|vorschlag|once|after|when|if|not|will|would|draft)\b', re.I)


def repeats_card(answer: str, names: list[str]) -> bool:
    """The answer retells a card (many names, times or bullet lines) instead of adding a short note.
    Retold cards are where a small model mixes up who does what, so it is sent back."""
    named = {n for n in names if re.search(rf'\b{re.escape(n)}\b', answer)}
    times = re.findall(r'\b\d{1,2}:\d{2}\b', answer)
    bullets = re.findall(r'(?m)^\s*(?:[-*•]|\d+\.)\s', answer)
    return len(named) >= 4 or len(times) >= 3 or len(bullets) >= 4


def claims_done(answer: str) -> str | None:
    """The first sentence that claims an action took effect, unless it is conditional or negated."""
    for sentence in re.split(r'(?<=[.!?])\s+|\n', answer):
        if _CLAIM.search(sentence) and not _HEDGE.search(sentence):
            return sentence.strip()[:200]
    return None
