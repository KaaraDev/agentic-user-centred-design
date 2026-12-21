"""Telegram transport: long polling, a small worker pool, one lock per chat (so the messages of one
chat are handled in order while other chats go on), a ticker for reminders and queued messages.
Only private chats are served.
"""
import sys
import threading
import time
import traceback
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from ..chat import Engine
from ..config import Config
from ..messages import Msg
from .api import TelegramAPI, TelegramError

TICK_S = 30
COMMANDS = [('plan', 'Aktueller Planentwurf'), ('events', 'Kommende und vergangene Events'),
            ('gelernt', 'Was ich gelernt habe'), ('vorlagen', 'Prozessvorlagen'), ('team', 'Team und Belastung'),
            ('regeln', 'Regelwerk und was ich allein darf'), ('meine', 'Meine Aufgaben'),
            ('profil', 'Was der Agent über mich weiß'), ('einladen', 'Helfer einladen: /einladen Name'),
            ('neu', 'Gespräch neu beginnen'), ('hilfe', 'Hilfe')]


def log(text: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {text}", file=sys.stderr, flush=True)


class TelegramBot:
    def __init__(self, config: Config, engine: Engine | None = None):
        self.api = TelegramAPI(config.telegram_token)
        me = self.api.get_me()
        self.username = me.get('username', '')
        self.engine = engine or Engine(config, bot_name=self.username)
        self.engine.bot_name = self.username
        self.pool = ThreadPoolExecutor(max_workers=8)
        self._chat_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
        self._locks_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._stop = threading.Event()

    def _lock_for(self, chat: int) -> threading.Lock:
        with self._locks_lock:
            return self._chat_locks[chat]

    def run(self) -> None:
        try:
            self.api.set_commands(COMMANDS)
        except TelegramError as e:
            log(f"Befehlsliste nicht gesetzt: {e}")
        threading.Thread(target=self._ticker, name='ticker', daemon=True).start()
        log(f"Bot @{self.username} läuft (Agent-Zeit {self.engine.clock.now():%d.%m.%Y %H:%M}"
            f"{', Demo-Uhr' if self.engine.clock.is_shifted else ''}). Strg+C beendet.")
        if not self.engine.has_model:
            log('Kein Sprachmodell konfiguriert: nur Befehle, Korrekturen und Buttons.')
        offset = None
        try:
            while not self._stop.is_set():
                try:
                    updates = self.api.get_updates(offset)
                except TelegramError as e:
                    if e.code == 401:
                        raise SystemExit('Telegram lehnt den Token ab (401). TELEGRAM_BOT_TOKEN prüfen.') from None
                    if e.code == 409:
                        log('Ein anderer Prozess holt schon Updates für diesen Bot (409). Läuft er doppelt?')
                    time.sleep(5)
                    continue
                for update in updates:
                    offset = update['update_id'] + 1
                    self.pool.submit(self._safe, self._handle, update)
        except KeyboardInterrupt:
            log('Beende …')
        finally:
            self._stop.set()
            self.pool.shutdown(wait=True, cancel_futures=True)

    # ------------------------------------------------------------------ updates

    @staticmethod
    def _safe(fn, *args) -> None:
        try:
            fn(*args)
        except Exception:  # one broken update must not stop the bot
            traceback.print_exc()

    def _handle(self, update: dict) -> None:
        if 'callback_query' in update:
            self._button(update['callback_query'])
        elif 'message' in update:
            self._message(update['message'])
        self._flush()

    def _message(self, m: dict) -> None:
        chat = m.get('chat') or {}
        if chat.get('type') != 'private' or 'from' not in m:
            return
        cid = chat['id']
        text = m.get('text')
        with self._lock_for(cid):
            if not text:
                self.api.send(cid, 'Ich verstehe nur Textnachrichten.')
                return
            typing = threading.Event()
            threading.Thread(target=self._typing, args=(cid, typing), daemon=True).start()
            try:
                msgs = self.engine.handle_text(
                    m['from']['id'], cid, text, m['from'].get('first_name', ''),
                    on_wait=lambda s: self.api.send(cid, f"⏳ Das Sprachmodell ist gerade ausgelastet, ich warte "
                                                         f"etwa {round(s)} Sekunden …"))
            except Exception:
                traceback.print_exc()
                msgs = [Msg('⚠️ Da ist bei mir etwas schiefgegangen. Versuch es bitte noch einmal.')]
            finally:
                typing.set()
            self._deliver(cid, msgs)

    def _button(self, cq: dict) -> None:
        message = cq.get('message') or {}
        chat = message.get('chat') or {}
        if chat.get('type') != 'private':
            self.api.answer_button(cq['id'], 'Nur im privaten Chat.')
            return
        cid = chat['id']
        with self._lock_for(cid):
            try:
                toast, msgs = self.engine.handle_button(cq['from']['id'], cid, message.get('message_id'),
                                                        cq.get('data', ''))
            except Exception:
                traceback.print_exc()
                toast, msgs = 'Fehler – bitte noch einmal versuchen.', []
            self.api.answer_button(cq['id'], toast)
            self._deliver(cid, msgs)

    def _typing(self, chat: int, done: threading.Event) -> None:
        while not done.is_set():
            self.api.typing(chat)
            done.wait(4.5)

    def _deliver(self, chat: int, msgs: list[Msg]) -> None:
        for msg in msgs:
            target = msg.chat or chat
            try:
                if msg.edit and msg.markup_only:
                    self.api.edit_buttons(target, msg.edit, msg.buttons)
                    mid = msg.edit
                elif msg.edit:
                    try:
                        self.api.edit(target, msg.edit, msg.text, msg.buttons)
                        mid = msg.edit
                    except TelegramError:  # too old or deleted: send it new
                        mid = self.api.send(target, msg.text, msg.buttons)
                else:
                    mid = self.api.send(target, msg.text, msg.buttons)
                self.engine.sent(target, mid, msg)
            except TelegramError as e:
                log(f"Senden an {target} fehlgeschlagen: {e}")

    # ------------------------------------------------------------------ reminders and queued messages

    def _ticker(self) -> None:
        while not self._stop.is_set():
            self._safe(self._flush)
            self._stop.wait(TICK_S)

    def _flush(self) -> None:
        with self._send_lock:
            for m in self.engine.pending():
                try:
                    self.api.send(m['chat'], m['text'], m['buttons'])
                except TelegramError as e:
                    if e.code in (400, 403):  # chat gone or bot blocked: drop it, do not retry forever
                        log(f"Nachricht an {m['chat']} verworfen: {e}")
                    else:
                        log(f"Nachricht an {m['chat']} später erneut: {e}")
                        return
                self.engine.mark_sent(m['id'])
