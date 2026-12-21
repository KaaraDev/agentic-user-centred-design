"""What the conversation engine hands to a transport (Telegram or the console)."""
from dataclasses import dataclass


@dataclass
class Msg:
    text: str                         # Telegram HTML
    buttons: list | None = None       # rows of (label, callback data)
    chat: int | None = None           # None: the chat the user wrote in
    edit: int | None = None           # replace this message instead of sending a new one
    track: str | None = None          # proposal id: remember the sent message, strip the buttons of older ones
    markup_only: bool = False         # with edit: change only the buttons
    kind: str | None = None           # 'explain': a code-made explanation that answers the request by itself
