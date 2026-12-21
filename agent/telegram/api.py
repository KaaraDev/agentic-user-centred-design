"""A small Telegram Bot API client over urllib (no extra library): long polling, messages with
inline buttons, edits, button answers. https://core.telegram.org/bots/api
"""
import html
import json
import re
import time
import urllib.error
import urllib.request

LIMIT = 4096  # characters per message


class TelegramError(Exception):
    def __init__(self, method: str, description: str, code: int | None = None):
        super().__init__(f"{method}: {description}")
        self.description = description
        self.code = code


def keyboard(buttons) -> dict | None:
    """Rows of (label, callback data) as an inline keyboard; None for no buttons."""
    if not buttons:
        return None
    return {'inline_keyboard': [[{'text': str(label)[:64], 'callback_data': str(data)[:64]} for label, data in row]
                                for row in buttons if row]}


def plain(text: str) -> str:
    return html.unescape(re.sub(r'<[^>]+>', '', text))


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Long texts in parts, cut at a line break where possible."""
    parts = []
    while len(text) > limit:
        cut = text.rfind('\n', 0, limit)
        cut = cut if cut > limit // 2 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip('\n')
    return parts + [text]


class TelegramAPI:
    def __init__(self, token: str, timeout: float = 70):
        self._base = f"https://api.telegram.org/bot{token}/"
        self.timeout = timeout

    def call(self, method: str, **params):
        """One API call. Waits and repeats once on HTTP 429 (retry_after); raises TelegramError."""
        body = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        for attempt in range(3):
            request = urllib.request.Request(self._base + method, data=body,
                                             headers={'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode())
            except urllib.error.HTTPError as e:
                try:
                    data = json.loads(e.read().decode())
                except (ValueError, OSError):
                    raise TelegramError(method, f"HTTP {e.code}", e.code) from None
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                # never show the URL: it contains the token
                raise TelegramError(method, f"network: {type(e).__name__}") from None
            if data.get('ok'):
                return data.get('result')
            retry = (data.get('parameters') or {}).get('retry_after')
            if data.get('error_code') == 429 and retry and attempt < 2:
                time.sleep(float(retry) + 0.5)
                continue
            raise TelegramError(method, data.get('description', 'unknown error'), data.get('error_code'))
        raise TelegramError(method, 'too many requests')

    # ------------------------------------------------------------------ the calls the bot uses

    def get_me(self) -> dict:
        return self.call('getMe')

    def get_updates(self, offset: int | None, timeout: int = 50) -> list[dict]:
        return self.call('getUpdates', offset=offset, timeout=timeout,
                         allowed_updates=['message', 'callback_query']) or []

    def send(self, chat: int, text: str, buttons=None) -> int | None:
        """Sends text (HTML); buttons go with the last part. Returns the id of the last message."""
        parts = split(text or '…')
        mid = None
        for i, part in enumerate(parts):
            markup = keyboard(buttons) if i == len(parts) - 1 else None
            try:
                result = self.call('sendMessage', chat_id=chat, text=part, parse_mode='HTML',
                                   disable_web_page_preview=True, reply_markup=markup)
            except TelegramError as e:
                if "can't parse" not in e.description:
                    raise
                # broken markup (e.g. from the model's answer): the same text without formatting
                result = self.call('sendMessage', chat_id=chat, text=plain(part), disable_web_page_preview=True,
                                   reply_markup=markup)
            mid = result.get('message_id') if result else None
        return mid

    def edit(self, chat: int, message_id: int, text: str, buttons=None) -> None:
        try:
            self.call('editMessageText', chat_id=chat, message_id=message_id, text=split(text or '…')[0],
                      parse_mode='HTML', disable_web_page_preview=True,
                      reply_markup=keyboard(buttons) or {'inline_keyboard': []})
        except TelegramError as e:
            if 'not modified' not in e.description:
                raise

    def edit_buttons(self, chat: int, message_id: int, buttons=None) -> None:
        try:
            self.call('editMessageReplyMarkup', chat_id=chat, message_id=message_id,
                      reply_markup=keyboard(buttons) or {'inline_keyboard': []})
        except TelegramError as e:
            if 'not modified' not in e.description and 'not found' not in e.description:
                raise

    def answer_button(self, callback_id: str, text: str | None = None) -> None:
        try:
            self.call('answerCallbackQuery', callback_query_id=callback_id, text=(text or '')[:200] or None)
        except TelegramError:
            pass  # too late (older than ~15 s): nothing to do

    def typing(self, chat: int) -> None:
        try:
            self.call('sendChatAction', chat_id=chat, action='typing')
        except TelegramError:
            pass

    def set_commands(self, commands: list[tuple[str, str]]) -> None:
        self.call('setMyCommands', commands=[{'command': c, 'description': d} for c, d in commands])
