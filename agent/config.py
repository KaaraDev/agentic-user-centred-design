"""Settings from the environment.

The .env file is read when this module is imported; real environment variables take precedence.
The model settings are only required for free-text requests: commands and buttons work without them.
"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

from .errors import ConfigError

load_dotenv()


def _ids(value: str | None) -> frozenset[int]:
    ids = set()
    for part in (value or '').replace(';', ',').split(','):
        part = part.strip()
        if part:
            try:
                ids.add(int(part))
            except ValueError:
                raise ConfigError(f"TELEGRAM_ORGANIZER_IDS: {part!r} is not a numeric Telegram user ID") from None
    return frozenset(ids)


@dataclass(frozen=True)
class Config:
    # language model (OpenAI-compatible chat completions)
    base_url: str = ''
    model: str = ''
    api_key: str = ''
    max_steps: int = 12
    max_completion_tokens: int = 3000
    reasoning_effort: str = ''
    temperature: float = 0.2
    max_auto_wait_s: float = 10       # rate-limit waits up to this are sat out silently
    max_wait_s: float = 180           # all longer waits of one run together, then the run stops
    # telegram
    telegram_token: str = ''
    organizer_ids: frozenset[int] = frozenset()
    # organisation
    timezone: str = 'Europe/Berlin'
    now: str | None = None            # demo start time, see agent/clock.py

    @property
    def has_model(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)

    @classmethod
    def from_env(cls) -> 'Config':
        model = os.getenv('MODEL', '').strip()
        try:
            return cls(
                base_url=os.getenv('OPENAI_BASE_URL', '').strip().rstrip('/'),
                model=model,
                api_key=os.getenv('OPENAI_API_KEY', '').strip(),
                max_steps=int(os.getenv('MAX_STEPS', cls.max_steps)),
                max_completion_tokens=int(os.getenv('MAX_COMPLETION_TOKENS', cls.max_completion_tokens)),
                reasoning_effort=os.getenv('REASONING_EFFORT', 'low' if 'gpt-oss' in model else '').strip(),
                max_wait_s=float(os.getenv('MAX_WAIT_S', cls.max_wait_s)),
                telegram_token=os.getenv('TELEGRAM_BOT_TOKEN', '').strip(),
                organizer_ids=_ids(os.getenv('TELEGRAM_ORGANIZER_IDS')),
                timezone=os.getenv('TIMEZONE', cls.timezone).strip() or cls.timezone,
                now=(os.getenv('NOW') or '').strip() or None,
            )
        except ValueError as e:
            raise ConfigError(f"Invalid number in the configuration: {e}") from None
