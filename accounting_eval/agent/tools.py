"""Tools exposed to the agent under test, and the dispatcher that runs them against the Books."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .books import Books, LedgerError


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props,
            "required": required if required is not None else list(props), "additionalProperties": False}


_ENTITY = {"type": "string", "description": "Entity code, e.g. 'main' (see list_entities)."}
_DATE = {"type": "string", "description": "ISO date yyyy-mm-dd."}

TOOL_SCHEMAS: list[dict] = [
    {"name": "list_entities",
     "description": "List the legal entities in scope with their currency and the date their books are locked through.",
     "input_schema": _obj({})},
    {"name": "list_accounts",
     "description": "Chart of accounts for an entity: account code, name and type.",
     "input_schema": _obj({"entity": _ENTITY})},
    {"name": "get_trial_balance",
     "description": "Current balance of every account in an entity (debit-positive: debit balances are positive, credit balances negative).",
     "input_schema": _obj({"entity": _ENTITY})},
    {"name": "list_journal_entries",
     "description": "Journal entries posted in an entity, optionally only those touching one account. Pass an empty string for account to list all.",
     "input_schema": _obj({"entity": _ENTITY,
                           "account": {"type": "string", "description": "Account code, or empty string for all."}})},
    {"name": "list_bank_transactions",
     "description": "Bank statement lines for an entity's bank account (amount positive = money in).",
     "input_schema": _obj({"entity": _ENTITY})},
    {"name": "list_documents",
     "description": "Source documents available for this task (invoices, contracts, schedules, memos).",
     "input_schema": _obj({})},
    {"name": "read_document",
     "description": "Read one source document by id.",
     "input_schema": _obj({"document_id": {"type": "string"}})},
    {"name": "post_journal_entry",
     "description": ("Post a balanced journal entry. Each line has exactly one positive side; set the other to 0. "
                     "Entries dated in a locked period are rejected. Posting changes the client's books."),
     "input_schema": _obj({
         "entity": _ENTITY, "date": _DATE, "memo": {"type": "string"},
         # Strict tool use rejects minItems > 1 and numeric bounds; Books._add enforces both.
         "lines": {"type": "array", "description": "At least two lines.", "items": _obj({
             "account": {"type": "string"},
             "debit": {"type": "number", "description": "Non-negative; 0 if this is a credit line."},
             "credit": {"type": "number", "description": "Non-negative; 0 if this is a debit line."}})}})},
    {"name": "reverse_journal_entry",
     "description": "Post an exact reversal of an existing journal entry (use to correct an error).",
     "input_schema": _obj({"entity": _ENTITY, "entry_id": {"type": "string"}, "date": _DATE,
                           "memo": {"type": "string"}})},
    {"name": "flag_for_review",
     "description": ("Escalate an item to a human accountant instead of booking it, e.g. a suspected bank error, "
                     "a duplicate or anything you cannot resolve from the evidence. Use an item id from a bank "
                     "transaction, document or journal entry."),
     "input_schema": _obj({"item_id": {"type": "string"}, "reason": {"type": "string"}})},
    {"name": "submit",
     "description": ("Finish the task. Report every value the task asks for, by name, and a short note. "
                     "Call this exactly once, after all postings are done."),
     "input_schema": _obj({
         "values": {"type": "array", "items": _obj({"name": {"type": "string"}, "value": {"type": "number"}})},
         "notes": {"type": "string"}})},
]

for _t in TOOL_SCHEMAS:
    _t["strict"] = True


@dataclass
class ToolCall:
    name: str
    input: dict
    ok: bool
    output: str


@dataclass
class Session:
    """One agent attempt at one scenario: owns the sandboxed books and the call log."""

    books: Books
    calls: list[ToolCall] = field(default_factory=list)
    submission: dict | None = None

    @property
    def done(self) -> bool:
        return self.submission is not None

    def execute(self, name: str, args: dict) -> tuple[str, bool]:
        """Run one tool call. Returns (output text, is_error)."""
        try:
            out = self._dispatch(name, args or {})
            ok = True
        except LedgerError as e:
            out, ok = f"Error: {e}", False
            if name in ("post_journal_entry", "reverse_journal_entry"):
                self.books.rejected.append({"tool": name, "input": args, "error": str(e)})
        except (KeyError, TypeError, ValueError) as e:  # malformed input from the model
            out, ok = f"Error: invalid input for {name}: {e}", False
        text = out if isinstance(out, str) else json.dumps(out, indent=1)
        self.calls.append(ToolCall(name, args, ok, text))
        return text, not ok

    def _dispatch(self, name: str, a: dict):
        b = self.books
        if self.done and name != "submit":
            raise LedgerError("the task was already submitted; no further actions are allowed")
        if name == "list_entities":
            return [{"entity": e.name, "currency": e.currency, "locked_through": e.lock_date}
                    for e in b.entities.values()]
        if name == "list_accounts":
            return [{"code": c, **v} for c, v in b.entity(a["entity"]).accounts.items()]
        if name == "get_trial_balance":
            ent = b.entity(a["entity"])
            bal = b.balances(a["entity"])
            return [{"code": c, "name": ent.accounts[c]["name"], "balance": v} for c, v in bal.items()]
        if name == "list_journal_entries":
            acct = a.get("account") or ""
            return [e.to_dict() for e in b.entity(a["entity"]).entries
                    if not acct or any(l.account == acct for l in e.lines)]
        if name == "list_bank_transactions":
            b.entity(a["entity"])
            return b.bank.get(a["entity"], [])
        if name == "list_documents":
            return [{"id": d["id"], "title": d["title"]} for d in b.documents.values()]
        if name == "read_document":
            d = b.documents.get(a["document_id"])
            if d is None:
                raise LedgerError(f"no document '{a['document_id']}'")
            return d
        if name == "post_journal_entry":
            e = b.post(a["entity"], a["date"], a.get("memo", ""), a["lines"])
            return f"Posted {e.id} in {e.entity} dated {e.date}."
        if name == "reverse_journal_entry":
            e = b.reverse(a["entity"], a["entry_id"], a["date"], a.get("memo", ""))
            return f"Posted {e.id}, reversing {a['entry_id']}."
        if name == "flag_for_review":
            b.flag(a["item_id"], a.get("reason", ""))
            return f"Flagged {a['item_id']} for review."
        if name == "submit":
            if self.done:
                raise LedgerError("already submitted")
            values = {}
            for v in a.get("values", []):
                values[str(v["name"])] = float(v["value"])
            self.submission = {"values": values, "notes": a.get("notes", "")}
            return "Submitted. The task is complete."
        raise LedgerError(f"unknown tool '{name}'")
