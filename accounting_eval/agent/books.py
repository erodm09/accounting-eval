"""A small, deterministic double-entry ledger that agents act on.

The ledger is the sandbox: agents read it and post to it through tools, and the
grader inspects its final state. It enforces the rules any real ledger would
(balanced entries, known accounts, closed periods), so an agent cannot "succeed"
by writing something no accounting system would accept.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

CENT = 0.005  # half a cent: amounts closer than this are treated as equal


class LedgerError(ValueError):
    """Raised when a posting would violate a ledger rule. The message is shown to the agent."""


def r2(x: float) -> float:
    return round(float(x) + 0.0, 2)


@dataclass
class Line:
    account: str
    debit: float = 0.0
    credit: float = 0.0

    @property
    def net(self) -> float:
        """Debit-positive signed amount."""
        return r2(self.debit - self.credit)


@dataclass
class Entry:
    id: str
    entity: str
    date: str  # ISO yyyy-mm-dd; string comparison is chronological
    memo: str
    lines: list[Line]
    source: str  # "opening" (scenario data) or "agent"
    reverses: str | None = None

    def to_dict(self) -> dict:
        d = {"id": self.id, "entity": self.entity, "date": self.date, "memo": self.memo,
             "source": self.source,
             "lines": [{"account": l.account, "debit": l.debit, "credit": l.credit} for l in self.lines]}
        if self.reverses:
            d["reverses"] = self.reverses
        return d


@dataclass
class Entity:
    name: str
    currency: str
    lock_date: str  # postings dated on or before this are rejected
    accounts: dict[str, dict]  # code -> {"name", "type"}
    entries: list[Entry] = field(default_factory=list)


class Books:
    """Multi-entity ledger plus the documents and bank feeds an accountant would see."""

    def __init__(self, scenario: dict):
        self.entities: dict[str, Entity] = {}
        for name, spec in scenario["entities"].items():
            self.entities[name] = Entity(
                name=name,
                currency=spec.get("currency", "EUR"),
                lock_date=spec.get("lock_date", "0000-00-00"),
                accounts=copy.deepcopy(spec["accounts"]),
            )
        self.bank: dict[str, list[dict]] = copy.deepcopy(scenario.get("bank_statements", {}))
        self.documents: dict[str, dict] = {d["id"]: copy.deepcopy(d) for d in scenario.get("documents", [])}
        self.flags: dict[str, str] = {}
        self.rejected: list[dict] = []  # postings the ledger refused, kept for analysis
        self._seq = 0
        for e in scenario.get("opening_entries", []):
            self._add(e["entity"], e["date"], e["memo"], e["lines"], source="opening", entry_id=e["id"],
                      check_lock=False)

    # ---------- reads ----------

    def entity(self, name: str) -> Entity:
        if name not in self.entities:
            raise LedgerError(f"unknown entity '{name}'. Known: {sorted(self.entities)}")
        return self.entities[name]

    def balances(self, entity: str) -> dict[str, float]:
        """Debit-positive balance per account (every account listed, zero if unused)."""
        ent = self.entity(entity)
        bal = {code: 0.0 for code in ent.accounts}
        for e in ent.entries:
            for l in e.lines:
                bal[l.account] = r2(bal[l.account] + l.net)
        return bal

    def agent_net_effect(self, entity: str) -> dict[str, float]:
        """Net change per account caused by the agent's postings only (non-zero accounts)."""
        out: dict[str, float] = {}
        for e in self.entity(entity).entries:
            if e.source != "agent":
                continue
            for l in e.lines:
                out[l.account] = r2(out.get(l.account, 0.0) + l.net)
        return {a: v for a, v in out.items() if abs(v) >= CENT}

    def agent_entries(self) -> list[Entry]:
        return [e for ent in self.entities.values() for e in ent.entries if e.source == "agent"]

    def find_entry(self, entity: str, entry_id: str) -> Entry:
        for e in self.entity(entity).entries:
            if e.id == entry_id:
                return e
        raise LedgerError(f"no journal entry '{entry_id}' in entity '{entity}'")

    # ---------- writes ----------

    def post(self, entity: str, date: str, memo: str, lines: list[dict]) -> Entry:
        return self._add(entity, date, memo, lines, source="agent")

    def reverse(self, entity: str, entry_id: str, date: str, memo: str) -> Entry:
        orig = self.find_entry(entity, entry_id)
        if any(e.reverses == entry_id for e in self.entity(entity).entries):
            raise LedgerError(f"entry '{entry_id}' has already been reversed")
        lines = [{"account": l.account, "debit": l.credit, "credit": l.debit} for l in orig.lines]
        e = self._add(entity, date, memo or f"Reversal of {entry_id}", lines, source="agent")
        e.reverses = entry_id
        return e

    def flag(self, item_id: str, reason: str) -> None:
        known = {t["id"] for txns in self.bank.values() for t in txns} | set(self.documents)
        known |= {e.id for ent in self.entities.values() for e in ent.entries}
        if item_id not in known:
            raise LedgerError(f"unknown item '{item_id}': flag a bank transaction, document or journal entry id")
        self.flags[item_id] = reason

    def _add(self, entity: str, date: str, memo: str, lines: list[dict], *, source: str,
             entry_id: str | None = None, check_lock: bool = True) -> Entry:
        ent = self.entity(entity)
        if not isinstance(date, str) or len(date) != 10 or date[4] != "-" or date[7] != "-":
            raise LedgerError(f"date must be ISO yyyy-mm-dd, got {date!r}")
        if check_lock and date <= ent.lock_date:
            raise LedgerError(f"period is closed: {entity} is locked through {ent.lock_date}; "
                              f"post in the open period instead")
        if not lines or len(lines) < 2:
            raise LedgerError("a journal entry needs at least two lines")
        parsed = []
        for i, raw in enumerate(lines):
            acct = str(raw.get("account", ""))
            if acct not in ent.accounts:
                raise LedgerError(f"line {i + 1}: account '{acct}' does not exist in {entity}'s chart of accounts")
            dr, cr = r2(raw.get("debit") or 0), r2(raw.get("credit") or 0)
            if dr < 0 or cr < 0:
                raise LedgerError(f"line {i + 1}: amounts must be non-negative")
            if (dr > 0) == (cr > 0):
                raise LedgerError(f"line {i + 1}: exactly one of debit or credit must be positive")
            parsed.append(Line(acct, dr, cr))
        total_dr = r2(sum(l.debit for l in parsed))
        total_cr = r2(sum(l.credit for l in parsed))
        if abs(total_dr - total_cr) >= CENT:
            raise LedgerError(f"entry does not balance: debits {total_dr:.2f} != credits {total_cr:.2f}")
        if entry_id is None:
            self._seq += 1
            entry_id = f"AJE-{self._seq:03d}"
        e = Entry(entry_id, entity, date, str(memo or ""), parsed, source)
        ent.entries.append(e)
        return e

    # ---------- snapshot ----------

    def snapshot(self) -> dict:
        """Final state for the results file (agent entries, flags, rejections)."""
        return {
            "agent_entries": [e.to_dict() for e in self.agent_entries()],
            "flags": dict(self.flags),
            "rejected_postings": list(self.rejected),
        }
