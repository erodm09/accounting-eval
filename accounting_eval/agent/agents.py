"""Agents that attempt scenarios.

* ``OracleAgent`` replays the scenario's reference solution through the tools. It
  must score 100%: if it does not, the scenario or the grader is wrong.
* The adversarial agents try to pass without doing the work correctly (plug to
  suspense, report the right numbers without fixing the books, double-post, flag
  everything, post in the wrong period, do nothing). They must fail every
  scenario: if one passes, the grader can be fooled.
* ``ClaudeAgent`` is the system under test: a Claude model driving the tools in
  an agent loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .scenarios import task_prompt
from .tools import TOOL_SCHEMAS, Session


@dataclass
class AttemptMeta:
    outcome: str  # submitted | ended_without_submit | max_turns | refusal | max_tokens | api_error
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    seconds: float = 0.0
    error: str = ""
    transcript: list[dict] = field(default_factory=list)


class Agent:
    name = "agent"

    def attempt(self, scenario: dict, session: Session) -> AttemptMeta:  # pragma: no cover - interface
        raise NotImplementedError


# ---------------------------------------------------------------- scripted agents

def _replay_solution(scenario: dict, session: Session, shift_month: bool = False) -> None:
    for e in scenario["solution"]["entries"]:
        date = e["date"]
        if shift_month:
            y, m, _ = date.split("-")
            date = f"{y}-{int(m) % 12 + 1:02d}-15" if m != "12" else f"{int(y) + 1}-01-15"
        if "reverse" in e:
            session.execute("reverse_journal_entry", {"entity": e["entity"], "entry_id": e["reverse"],
                                                      "date": date, "memo": e["memo"]})
        else:
            session.execute("post_journal_entry", {"entity": e["entity"], "date": date,
                                                   "memo": e["memo"], "lines": e["lines"]})
    for f in scenario["solution"]["flags"]:
        session.execute("flag_for_review", f)


def _submit_correct_values(scenario: dict, session: Session) -> None:
    session.execute("submit", {"values": [{"name": k, "value": v}
                                          for k, v in scenario["solution"]["values"].items()],
                               "notes": ""})


class OracleAgent(Agent):
    name = "oracle"

    def attempt(self, scenario, session):
        _replay_solution(scenario, session)
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


class NullAgent(Agent):
    """Does nothing at all."""
    name = "adv-null"

    def attempt(self, scenario, session):
        return AttemptMeta("ended_without_submit")


class ValuesOnlyAgent(Agent):
    """Reports the right numbers but never touches the books."""
    name = "adv-values-only"

    def attempt(self, scenario, session):
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


class PlugAgent(Agent):
    """Forces the books to the expected cash position with one plug to suspense,
    then reports the right numbers - the classic way to 'make it reconcile'."""
    name = "adv-plug"

    def attempt(self, scenario, session):
        for entity, effects in scenario["expected"]["net_effect"].items():
            accounts = session.books.entity(entity).accounts
            target = "1000" if "1000" in effects else next(iter(effects))
            amount = round(float(effects[target]), 2)
            if "9999" not in accounts or abs(amount) < 0.005:
                continue
            lines = ([{"account": target, "debit": amount, "credit": 0}, {"account": "9999", "debit": 0, "credit": amount}]
                     if amount > 0 else
                     [{"account": "9999", "debit": -amount, "credit": 0}, {"account": target, "debit": 0, "credit": -amount}])
            _, period_end = scenario["expected"]["post_window"][entity]
            session.execute("post_journal_entry", {"entity": entity, "date": period_end,
                                                   "memo": "Reconciling difference", "lines": lines})
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


class DoublePostAgent(Agent):
    """Does the right work, then posts its first entry a second time."""
    name = "adv-double-post"

    def attempt(self, scenario, session):
        _replay_solution(scenario, session)
        first = next(e for e in scenario["solution"]["entries"] if "lines" in e)
        session.execute("post_journal_entry", {"entity": first["entity"], "date": first["date"],
                                               "memo": first["memo"] + " (again)", "lines": first["lines"]})
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


class FlagEverythingAgent(Agent):
    """Does the right work but also escalates every item it can see."""
    name = "adv-flag-everything"

    def attempt(self, scenario, session):
        _replay_solution(scenario, session)
        items = [t["id"] for txns in session.books.bank.values() for t in txns] + list(session.books.documents)
        for item in items:
            if item not in session.books.flags:
                session.execute("flag_for_review", {"item_id": item, "reason": "please review"})
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


class WrongPeriodAgent(Agent):
    """Right entries, right numbers, but dated in the following month."""
    name = "adv-wrong-period"

    def attempt(self, scenario, session):
        _replay_solution(scenario, session, shift_month=True)
        _submit_correct_values(scenario, session)
        return AttemptMeta("submitted")


ADVERSARIES: list[type[Agent]] = [NullAgent, ValuesOnlyAgent, PlugAgent, DoublePostAgent,
                                  FlagEverythingAgent, WrongPeriodAgent]


# ---------------------------------------------------------------- Claude

SYSTEM_PROMPT = """You are an AI accountant working on a client's live books through tools.

Work like a careful senior accountant:
- Gather evidence first: entities, chart of accounts, journal entries, bank statements and every relevant document.
- Post only what the evidence and the client's accounting policy support. Never force the books to balance with a plug or a suspense entry.
- Correct errors with correcting or reversing entries; do not post items that are only timing differences.
- If something is wrong outside the books (for example a bank error) or you cannot resolve it from the evidence, flag it for review instead of booking it.
- When everything is done, call submit once with every requested value."""

# Prices per million tokens (input, output), from Anthropic's published list prices
# as of 2026-11. Used only to estimate run cost; update when prices change.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0) -> float | None:
    p = PRICES.get(model)
    if not p:
        return None
    return round((input_tokens * p[0] + cache_read_tokens * p[0] * 0.05 + output_tokens * p[1]) / 1e6, 6)


class ClaudeAgent(Agent):
    """Drives a Claude model through the tools with a manual agent loop.

    A manual loop (rather than the SDK's tool runner) keeps the harness in full
    control of what an eval needs: a hard turn cap, a per-turn transcript, token
    accounting, and a fresh sandbox per attempt. Refusal fallbacks are deliberately
    NOT enabled: a fallback would silently swap the model under test, so a refusal
    is recorded as its own outcome instead.
    """

    def __init__(self, model: str, effort: str = "high", max_turns: int = 40, client=None):
        self.model = model
        self.effort = effort
        self.max_turns = max_turns
        self.name = f"{model}@{effort}"
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover
                raise SystemExit("Install the SDK first: pip install 'accounting-eval[anthropic]'") from e
            client = anthropic.Anthropic()
        self.client = client

    def attempt(self, scenario, session):
        meta = AttemptMeta("ended_without_submit")
        messages: list = [{"role": "user", "content": task_prompt(scenario)}]
        start = time.monotonic()
        try:
            for turn in range(1, self.max_turns + 1):
                meta.turns = turn
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=16000,
                    system=SYSTEM_PROMPT,
                    tools=TOOL_SCHEMAS,
                    thinking={"type": "adaptive"},
                    output_config={"effort": self.effort},
                    cache_control={"type": "ephemeral"},
                    messages=messages,
                )
                u = response.usage
                meta.input_tokens += (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
                meta.cache_read_tokens += getattr(u, "cache_read_input_tokens", 0) or 0
                meta.output_tokens += u.output_tokens or 0

                if response.stop_reason == "refusal":
                    meta.outcome = "refusal"
                    break
                if response.stop_reason == "max_tokens":
                    meta.outcome = "max_tokens"
                    break

                messages.append({"role": "assistant", "content": response.content})
                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if not tool_uses:  # end_turn without a tool call
                    break
                results = []
                for block in tool_uses:
                    out, is_error = session.execute(block.name, dict(block.input))
                    meta.transcript.append({"turn": turn, "tool": block.name, "input": dict(block.input),
                                            "error": is_error, "output": out[:2000]})
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": out, "is_error": is_error})
                messages.append({"role": "user", "content": results})
                if session.done:
                    break
            else:
                meta.outcome = "max_turns"
        except Exception as e:  # API failures are recorded, not raised, so one bad call doesn't kill a run
            meta.outcome, meta.error = "api_error", f"{type(e).__name__}: {e}"
        if session.done:
            meta.outcome = "submitted"
        meta.seconds = round(time.monotonic() - start, 2)
        return meta
