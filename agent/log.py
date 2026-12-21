"""Logs, as JSON lines in logs/.

logs/audit.jsonl          every change of state and every decision of a person, one line each:
                          proposal, approval_request, approval_granted, approval_denied, correction,
                          exception, learning_question, learning_decision, forget, notify, response,
                          debrief, template_saved, autonomy, reset
logs/<time>_<run>.jsonl   one file per model run (as in the exercise repository): user_task, tool_call,
                          tool_result, guard_block, guard, final, error
"""
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / 'logs'
_lock = threading.Lock()


def _append(path: Path, entry: dict) -> None:
    with _lock:
        path.parent.mkdir(exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + '\n')


def audit(action: str, by: str | None = None, /, **fields) -> None:
    """One line in logs/audit.jsonl: what happened (action), who did it (staff id; None = the agent)."""
    _append(LOG_DIR / 'audit.jsonl', {'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                      'action': action, 'by': by, **fields})


class RunLog:
    """Events of one model run, in logs/<YYYYMMDD-HHMMSS>_<run_id>.jsonl."""

    def __init__(self, model: str | None, user: str | None, origin: str = 'telegram', log_dir: Path = LOG_DIR):
        self.model, self.user, self.origin = model, user, origin
        self.run_id = uuid.uuid4().hex[:8]
        self.path = log_dir / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{self.run_id}.jsonl"
        self.notes: list[str] = []
        self.token_summary: str | None = None

    def note(self, text: str) -> None:
        self.notes.append(text)

    def write(self, event: str, **fields) -> None:
        _append(self.path, {'ts': datetime.now(timezone.utc).isoformat(), 'run_id': self.run_id, 'event': event,
                            'model': self.model, 'user': self.user, 'origin': self.origin, **fields})
