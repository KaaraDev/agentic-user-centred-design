"""The agent loop (adapted from the exercise repository): call the model, run the tools it asks for,
repeat until it gives an answer.

Every model call is one step; at most config.max_steps per run. Problems along the way (tool errors,
garbled or empty model output, rate limits) are handled inside the loop so a single bad step does
not end the run. RunAborted ends it.

The loop decides nothing about the content. Tools only read and propose (see agent/tools); every
tool result is screened by the safeguard filter before it enters the conversation; the final answer
is checked by the guards: it must not claim that something was saved or sent (only a button press
does that), and it must be in the user's language.
"""
import json
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Callable

from . import prompts
from .config import Config
from .errors import ModelError, RateLimited, RunAborted
from .guards import claims_done, repeats_card, wrong_language
from .llm import Completion
from .log import RunLog
from .safeguards import Block
from .tools import ToolRegistry, ToolResult, truncated

MAX_NUDGES = 3          # corrections for garbled, empty or cut-off model output
MAX_CLAIM_ROUNDS = 1    # corrections for an answer that claims an action took effect
MAX_REPEAT_ROUNDS = 1   # corrections for an answer that retells a card
MAX_LANGUAGE_ROUNDS = 1


@dataclass
class RunState:
    task: str
    messages: list[dict]
    results: list[ToolResult] = field(default_factory=list)
    steps: int = 0
    nudges: int = 0
    claim_rounds: int = 0
    repeat_rounds: int = 0
    language_rounds: int = 0
    waited_s: float = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Agent:
    """Runs one request: model call -> tool calls -> model call ... until an answer is accepted.

    allow_done: something took effect directly in this run (autonomy 'direkt'), so an answer saying
    it was entered is true and not sent back.
    on_wait(seconds): called before a longer rate-limit wait, so the user is told why it takes long.
    """

    def __init__(self, config: Config, client, tools: ToolRegistry, log: RunLog,
                 result_filter: Callable[[ToolResult], tuple[ToolResult, list[Block]]] | None = None,
                 on_wait: Callable[[float], None] | None = None, allow_done: Callable[[], bool] = lambda: False,
                 card_shown: Callable[[], bool] = lambda: False, names: list[str] | None = None,
                 tool_lock=None, sleep=time.sleep):
        self.config, self.client, self.tools, self.log = config, client, tools, log
        self.result_filter = result_filter
        self.on_wait = on_wait
        self.allow_done = allow_done
        self.card_shown = card_shown
        self.names = names or []
        self.tool_lock = tool_lock or nullcontext()
        self.sleep = sleep

    def run(self, system: str, history: list[dict], task: str) -> tuple[str, list[ToolResult]]:
        state = RunState(task=task, messages=[{"role": "system", "content": system}, *history,
                                              {"role": "user", "content": task}])
        self.log.write('user_task', task=task)
        while state.steps < self.config.max_steps:
            try:
                completion = self.client.complete(self._request_messages(state))
            except RateLimited as e:
                self._pause(state, e)
                continue
            except ModelError as e:
                self._recover_from_model_error(state, e)
                continue
            state.steps += 1
            self._count_tokens(state, completion)
            if completion.tool_calls:
                self._run_tools(state, completion)
                continue
            answer = self._accept_answer(state, completion)
            if answer is not None:
                self.log.write('final', answer=answer, steps=state.steps, tokens=self.log.token_summary)
                return answer, state.results
        raise RunAborted(f"Keine Antwort nach {self.config.max_steps} Schritten.")

    # ------------------------------------------------------------------ steps

    @staticmethod
    def _request_messages(state: RunState) -> list[dict]:
        if not state.results:
            return state.messages
        return state.messages + [{"role": "system", "content": prompts.language_reminder(state.task)}]

    def _run_tools(self, state: RunState, completion: Completion) -> None:
        state.messages.append({"role": "assistant", "content": completion.message.get('content'),
                               "tool_calls": completion.tool_calls})
        for call in completion.tool_calls:
            function = call.get('function') or {}
            name = function.get('name') or '<missing>'
            raw_args = function.get('arguments')
            started = time.perf_counter()
            self.log.write('tool_call', tool=name, args=_args_for_log(raw_args))
            with self.tool_lock:
                result = truncated(self._screened(self.tools.execute(name, raw_args)))
            self.log.write('tool_result', tool=name, ok=result.ok, acted=result.acted,
                           duration_ms=round((time.perf_counter() - started) * 1000),
                           content=result.content if not result.ok else result.content[:400])
            state.results.append(result)
            state.messages.append({"role": "tool", "tool_call_id": call.get('id', ''), "content": result.content})

    def _screened(self, result: ToolResult) -> ToolResult:
        if self.result_filter is None:
            return result
        screened, blocks = self.result_filter(result)
        for block in blocks:
            self.log.write('guard_block', tool=block.tool, reason=block.reason,
                           args={'rules': list(block.rules), 'where': block.where, 'excerpt': block.excerpt})
        if blocks:  # keep the 'acted' mark: the card was created before the result was screened
            screened = ToolResult(screened.tool, screened.args, screened.content, screened.ok, result.acted)
        return screened

    def _accept_answer(self, state: RunState, completion: Completion) -> str | None:
        content = completion.content
        if not content or completion.finish_reason == 'length':
            if state.nudges >= MAX_NUDGES:
                raise RunAborted('Das Modell hat keine vollständige Antwort geliefert.')
            state.nudges += 1
            self.log.note(f'empty/truncated answer (finish_reason={completion.finish_reason}), nudged')
            calls = [f"{r.tool}({json.dumps(r.args, ensure_ascii=False)})" for r in state.results if r.ok]
            state.messages.append({"role": "user", "content": prompts.empty_answer(calls)})
            return None
        if state.claim_rounds < MAX_CLAIM_ROUNDS and not self.allow_done() and (sentence := claims_done(content)):
            state.claim_rounds += 1
            self.log.write('guard', check='claims_done', sentence=sentence)
            return self._correct(state, content, prompts.claims_done(sentence))
        if state.repeat_rounds < MAX_REPEAT_ROUNDS and self.card_shown() and repeats_card(content, self.names):
            state.repeat_rounds += 1
            self.log.write('guard', check='repeats_card')
            return self._correct(state, content, prompts.repeats_card())
        if state.language_rounds < MAX_LANGUAGE_ROUNDS and (language := wrong_language(content, state.task)):
            state.language_rounds += 1
            self.log.write('guard', check='wrong_language', language=language)
            return self._correct(state, content, prompts.wrong_language(language))
        return content

    @staticmethod
    def _correct(state: RunState, answer: str, correction: str) -> None:
        state.messages.append({"role": "assistant", "content": answer})
        state.messages.append({"role": "user", "content": correction})
        return None

    def _count_tokens(self, state: RunState, completion: Completion) -> None:
        usage = completion.usage
        if not isinstance(usage, dict) or 'prompt_tokens' not in usage:
            return
        state.prompt_tokens += int(usage.get('prompt_tokens') or 0)
        state.completion_tokens += int(usage.get('completion_tokens') or 0)
        self.log.token_summary = f'{state.prompt_tokens} prompt + {state.completion_tokens} completion in {state.steps} steps'

    # ------------------------------------------------------------------ problems

    def _pause(self, state: RunState, e: RateLimited) -> None:
        """A rate-limit wait too long for RetryingClient. Waited out while the run's total stays within
        config.max_wait_s (the user is told), otherwise the run ends with a message to try later."""
        if state.waited_s + e.wait_s > self.config.max_wait_s:
            minutes = max(1, round(e.wait_s / 60))
            raise RunAborted(f"Das Sprachmodell ist gerade ausgelastet. Versuch es in etwa {minutes} "
                             f"Minute{'n' if minutes != 1 else ''} noch einmal.") from None
        self.log.note(f'rate limit: waiting {e.wait_s:.0f}s')
        if self.on_wait and not state.waited_s:
            self.on_wait(e.wait_s)
        self.sleep(e.wait_s + 0.5)
        state.waited_s += e.wait_s

    def _recover_from_model_error(self, state: RunState, e: ModelError) -> None:
        if not e.parse_failed or state.nudges >= MAX_NUDGES:
            self.log.write('error', error=str(e))
            raise RunAborted(f"Das Sprachmodell ist gerade nicht erreichbar ({e}).") from None
        state.nudges += 1
        state.steps += 1
        self.log.note(f'parse failure, nudged ({state.nudges})')
        state.messages.append({"role": "user", "content": prompts.parse_failed(self.tools.names())})


def _args_for_log(raw_args):
    try:
        return json.loads(raw_args or '{}')
    except json.JSONDecodeError:
        return raw_args
