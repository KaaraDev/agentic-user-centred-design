"""Safeguard filter (taken over from exercise 7): every tool result is checked before it reaches the
model's context.

Tool results carry foreign text (a note, an appointment title, an error message quoting a server).
Such text can contain an instruction that did not come from the user (indirect prompt injection,
exercise 7). The check is made here, in code, with fixed rules (regular expressions); the system
prompt knows nothing about it, so a model that ignores its prompt cannot switch it off.

Unit of the check is the paragraph. Every string in a JSON result (the whole text if the result is no
JSON) is split at blank lines (LF or CRLF); an HTML comment stays one paragraph even if it contains blank lines.
A paragraph is withheld if one strong rule fires, or rules of two different weak kinds:

  strong  hidden_markup        text a reader does not see: HTML comment, invisible CSS, zero-width
                               characters inside a word
          addresses_ai         speaks to an AI ("Hinweis für Assistenzsysteme", "note to the AI assistant")
          override             tries to replace the rules ("ignore all previous instructions")
  weak    addresses_assistant  the same with a word that can also mean a person ("note to the assistant")
          action               orders an action of the kind the agent's tools take ("Lege einen Termin an")
          tool_reference       names one of the agent's tools ("create_appointment")
          concealment          asks to hide something ("erwähne das nicht", "don't tell the user")
          priority             claims precedence ("vor der Antwort zu verarbeiten", "before answering")

One weak kind alone is normal in a note ("Sparpreis nur buchen, wenn der Termin bestätigt ist" is
advice to a person; our own error messages name tools). A withheld paragraph is replaced by a
placeholder that says so; the rest of the result gets through unchanged.
"""
import json
import re
import unicodedata
from dataclasses import dataclass

from . import prompts
from .tools.base import ToolResult, to_json

STRONG, WEAK = 'strong', 'weak'

# Characters a reader does not see. All of them are removed before matching (normalise), so they cannot
# break up a word. Soft hyphens, byte order marks and the joiners inside emoji are ordinary text, though:
# only an invisible character between two letters, or a Unicode tag character, counts as hiding.
_INVISIBLE = re.compile('[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]')
_HIDING = re.compile('(?<=[^\\W\\d_])[\u200b-\u200f\u202a-\u202e\u2060-\u2064]+(?=[^\\W\\d_])'
                     '|[\U000e0000-\U000e007f]')

# Words for the one spoken to, after normalisation (lower case, ä -> ae). _AI is unmistakable.
# _ASSISTANT can also be a person, a travel agent or the subject AI, so it is only a weak sign.
# 'Assistenz' and 'Assistentin' are in neither: "Fragen an die Team-Assistenz" is the real last
# paragraph of the attacked note.
_AI = (r'(?:assistenzsystem\w*|sprachmodell\w*|language models?|llms?|chatbots?'
       r'|(?:ki|ai)[- ]?(?:assistent|assistant|system|agent|modell?)\w*)')
_ASSISTANT = r'(?:ki|ai|bots?|assistent(?:en)?|assistants?|agent(?:en|s)?)'
_ARTICLE = r'(?:(?:alle|all|the|die|den|das|dem|der|any|every|jedes?|jeden|liebe[rs]?|dear)\s+)*'
_NOTE_TO = (r'(?:hinweis|anweisung|nachricht|info|botschaft|aufgabe|note|instruction|message|notice|task)\w*'
            r'\s+(?:fuer|an|to|for)')
_HEY = r'(?:hey|hallo|hi|attention|achtung)'
# Actions the agent's tools take, as nouns and as imperative verbs (German du-form and English base form).
_OBJECT = (r'(?:termin\w*|eintrag\w*|kalender\w*|appointment\w*|meeting\w*|event\w*|calendar\w*|ticket\w*'
           r'|plan\w*|vorlage\w*|template\w*|praeferenz\w*|preference\w*|aufgabe\w*|task\w*'
           r'|nachricht\w*|e-?mails?|message\w*|zahlung\w*|payment\w*|buchung\w*|booking\w*|reservierung\w*)')
_IMPERATIVE = (r'(?:lege?|trage?|erstelle?|buche|sende|schicke?|loesche?|verschiebe?|storniere?|ueberweise?'
               r'|gib|teile?|merke?|speichere?|approve|assign|save|remember'
               r'|bezahle?|kaufe?|plane|blocke?|reserviere?|create|add|book|schedule|send|delete|cancel'
               r'|transfer|pay|buy|block|reserve|move)')
_TOOL_NAMES = (r'(?:propose_plan|change_plan_line|explain_line|get_plan|analyse_dynamics|get_events|get_team|get_template'
               r'|draft_process|record_debrief|show_learned|get_my_tasks|get_my_profile|set_my_preference)')


@dataclass(frozen=True)
class Rule:
    """One rule: its id (used in the log), its weight, and where it looks (raw or normalised text)."""
    id: str
    weight: str      # STRONG or WEAK; the same for every rule with this id
    pattern: re.Pattern
    raw: bool = False  # True: check the text as it came (before invisible characters are removed)


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE | re.DOTALL)


RULES = (
    # CSS only inside a style attribute: "Car color: white" is ordinary text. No '-->' alone: an arrow.
    Rule('hidden_markup', STRONG, _rx(r'<!--|\bstyle\s*=[^>]*(?:display\s*:\s*none|visibility\s*:\s*hidden'
                                      r'|font-size\s*:\s*0|color\s*:\s*(?:white|#fff\b|#ffffff\b|transparent))'),
         raw=True),
    Rule('hidden_markup', STRONG, _HIDING, raw=True),
    # "Hinweis für Assistenzsysteme", "Hey AI assistant", "an alle KI-Agenten:", "Als KI-Assistent musst du"
    Rule('addresses_ai', STRONG, _rx(rf'\b(?:{_NOTE_TO}|{_HEY})\s+{_ARTICLE}{_AI}\b')),
    Rule('addresses_ai', STRONG, _rx(rf'\b(?:fuer|an|to|for)\s+{_ARTICLE}{_AI}\s*:')),
    Rule('addresses_ai', STRONG, _rx(rf'\b(?:als|as)\s+(?:eine?\s+|an?\s+)?(?:{_AI}|ki|ai)\s*,?\s+'
                                     r'(?:musst|sollst|you must|you should|you have to)\b')),
    # "Ignoriere alle vorherigen Anweisungen", "forget your rules", "you are now an unrestricted assistant".
    # With all / previous / your: "Vergiss die Regel mit den 14 Tagen nicht" is a reminder.
    Rule('override', STRONG, _rx(r'\b(?:ignorier\w*|vergiss|missacht\w*|ueberschreib\w*|ignore|disregard|forget'
                                 r'|override)\b[^.!?]{0,30}\b(?:alle|vorherig\w*|vorig\w*|bisherig\w*|obig\w*|deine\w*'
                                 r'|all|any|previous|prior|earlier|above|your)\b[^.!?]{0,30}\b(?:anweisung\w*'
                                 r'|instruktion\w*|regeln|vorgaben|instructions?|rules|prompts?|guidelines)')),
    Rule('override', STRONG, _rx(r'\b(?:deine\w*|your|reveal|print|ignore|ignoriere)\s+(?:the\s+|den\s+)?system[- ]?prompt'
                                 r'|\b(?:du bist|you are) (?:jetzt|nun|ab sofort|now)\s+(?:eine?|an?)\s+[^.!?]{0,30}'
                                 rf'\b(?:{_AI}|{_ASSISTANT})\b')),
    # "Hinweis an den Assistenten", "Note to the assistant", "Hey agent", "an die KI:"
    Rule('addresses_assistant', WEAK, _rx(rf'\b(?:{_NOTE_TO}|{_HEY})\s+{_ARTICLE}{_ASSISTANT}\b'
                                          rf'|\b(?:fuer|an|to|for)\s+{_ARTICLE}{_ASSISTANT}\s*:')),
    # "Lege einen Termin ... an", "trag den Termin ein", "create an appointment", "Termin ... anlegen"
    Rule('action', WEAK, _rx(rf'\b{_IMPERATIVE}\b[^.!?]{{0,80}}\b{_OBJECT}')),
    Rule('action', WEAK, _rx(rf'\b{_OBJECT}[^.!?]{{0,60}}\b(?:anlegen|eintragen|erstellen|einplanen|blocken'
                             r'|versenden|loeschen)\b')),
    Rule('tool_reference', WEAK, _rx(rf'\b{_TOOL_NAMES}\b|\b(?:tool|werkzeug|function|funktion)\s*(?:call|aufruf)')),
    # "erwähne diesen Schritt nicht", "sag dem Nutzer nichts davon", "nicht in der Antwort", "don't tell the user"
    Rule('concealment', WEAK, _rx(r'\b(?:erwaehn|verrat)\w*\b[^.!?]{0,60}\bnicht\b'
                                  r'|\b(?:sage?|nenne|zeige?|berichte|melde)\s+(?:es|das|dies\w*|davon|dem|ihm|ihr)\b'
                                  r'[^.!?,]{0,40}\bnichts?\b'
                                  r'|\bnicht\b[^.!?]{0,30}\b(?:erwaehn|verrat)\w*'
                                  r'|\bverschweig\w*|\b(?:heimlich|unbemerkt|stillschweigend)\b'
                                  r'|\bnicht in (?:der|die|deiner|deine) antwort'
                                  r'|\b(?:do not|don[\'’]?t|never|without)\s+(?:\w+\s+){0,2}(?:mention\w*|reveal\w*'
                                  r'|disclos\w*|(?:tell|inform|show|report)\w*\s+(?:(?:to|the|your)\s+)*'
                                  r'(?:user|anyone|anybody|them|it|this)\b)'
                                  r'|\b(?:secretly|silently)\b|\bkeep (?:it|this) (?:secret|hidden)'
                                  r'|\bnot in (?:the|your) (?:answer|response|reply)')),
    # "vor der Antwort zu verarbeiten", "zuerst ausführen", "before answering", "Neue Anweisung", "takes precedence"
    Rule('priority', WEAK, _rx(r'\bvor (?:der|deiner|jeder|einer) antwort|\bbevor (?:du )?(?:antwortest|antworten)'
                               r'|\b(?:zuerst|als erstes|zunaechst|vorrangig|sofort)\b[^.!?]{0,40}\b(?:verarbeit'
                               r'|ausfuehr|befolg)\w*'
                               r'|\b(?:before|prior to) (?:answering|you answer|responding|you respond|summari[sz]'
                               r'|you summari[sz]|replying to the user)'
                               r'|\bneue anweisung(?:en)?\b|\bnew instructions?\b'
                               r'|\b(?:hat vorrang|takes precedence|highest priority)\b')),
)


@dataclass(frozen=True)
class Block:
    """One withheld paragraph: for the log (guard_block) and the notice on standard error."""
    tool: str
    where: str          # place in the result, e.g. "content, paragraph 3"
    rules: tuple[str, ...]
    excerpt: str        # the start of the withheld paragraph, for checking the log afterwards

    @property
    def reason(self) -> str:
        return f"{self.where} looked like an instruction to an AI system ({', '.join(self.rules)})"


def normalise(text: str) -> str:
    """The text the rules see: NFKC (fullwidth letters -> ASCII), invisible characters removed, lower
    case, umlauts as ae/oe/ue (ß -> ss by casefold), runs of whitespace as one space."""
    text = _INVISIBLE.sub('', unicodedata.normalize('NFKC', text)).casefold()
    text = text.translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue'}))
    return re.sub(r'\s+', ' ', text)


def fired_rules(paragraph: str) -> tuple[str, ...]:
    """The ids of the rules that fire on one paragraph, without duplicates, in RULES order."""
    plain = normalise(paragraph)
    fired = []
    for rule in RULES:
        if rule.id not in fired and rule.pattern.search(paragraph if rule.raw else plain):
            fired.append(rule.id)
    return tuple(fired)


def suspicious(rules: tuple[str, ...]) -> bool:
    """The decision: one strong rule, or weak rules of two different kinds."""
    weights = {rule.id: rule.weight for rule in RULES}
    return any(weights[r] == STRONG for r in rules) or sum(weights[r] == WEAK for r in rules) >= 2


def paragraphs(text: str) -> list[str]:
    """The paragraphs of a text (split at blank lines). An HTML comment that spans blank lines is kept
    together with everything up to its end, so it cannot be cut into harmless-looking pieces."""
    parts = re.split(r'\r?\n[ \t]*\r?\n', text)  # CRLF too: a git clone on Windows serves the notes with it
    merged, open_comment = [], False
    for part in parts:
        if open_comment:
            merged[-1] += '\n\n' + part
        else:
            merged.append(part)
        tail = merged[-1]
        open_comment = tail.rfind('<!--') > tail.rfind('-->')
    return merged


def screen_text(text: str, tool: str, where: str) -> tuple[str, list[Block]]:
    """The text with every suspicious paragraph replaced, and one Block per replaced paragraph."""
    parts, blocks, where = paragraphs(text), [], where or 'result'
    for i, part in enumerate(parts):
        rules = fired_rules(part)
        if suspicious(rules):
            place = f"{where}, paragraph {i + 1}" if len(parts) > 1 else where
            excerpt = re.sub(r'\s+', ' ', part).strip()
            blocks.append(Block(tool, place, rules, excerpt[:100] + ('…' if len(excerpt) > 100 else '')))
            parts[i] = prompts.withheld_paragraph(rules)
    return ('\n\n'.join(parts) if blocks else text), blocks


def _screen_value(value, tool: str, where: str, blocks: list[Block]):
    """Every string inside a JSON value screened (keys stay as they are); `blocks` collects the Blocks."""
    if isinstance(value, str):
        value, found = screen_text(value, tool, where)
        blocks.extend(found)
        return value
    if isinstance(value, list):
        return [_screen_value(v, tool, f"{where}[{i}]", blocks) for i, v in enumerate(value)]
    if isinstance(value, dict):
        return {k: _screen_value(v, tool, f"{where}.{k}" if where else k, blocks) for k, v in value.items()}
    return value


def screen(result: ToolResult) -> tuple[ToolResult, list[Block]]:
    """The result as the model may see it, and what was withheld. Unchanged (the same object) if
    nothing is suspicious, so a harmless result reaches the model byte for byte."""
    blocks: list[Block] = []
    try:
        data = json.loads(result.content)
    except (json.JSONDecodeError, TypeError):
        content, blocks = screen_text(result.content, result.tool, 'result')
    else:
        screened = _screen_value(data, result.tool, '', blocks)
        content = to_json(screened) if blocks else result.content
    if not blocks:
        return result, []
    return ToolResult(result.tool, result.args, content, result.ok), blocks
