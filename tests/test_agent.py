import unittest
from types import SimpleNamespace

from accounting_eval import stats
from accounting_eval.agent import ADVERSARIES, Books, ClaudeAgent, LedgerError, OracleAgent, load_scenarios
from accounting_eval.agent.checks import grade_attempt
from accounting_eval.agent.runner import compare, readiness, render_report, run_attempt, run_suite, summarize
from accounting_eval.agent.tools import TOOL_SCHEMAS, Session

SCENARIOS = {s["id"]: s for s in load_scenarios()}


def solved(scenario):
    session = Session(Books(scenario))
    OracleAgent().attempt(scenario, session)
    return session


def profit(books, entity):
    """Net income from the ledger: credit-positive sum of revenue and expense accounts."""
    accts = books.entity(entity).accounts
    return -sum(v for a, v in books.balances(entity).items() if accts[a]["type"] in ("revenue", "expense"))


class TestBooks(unittest.TestCase):
    def setUp(self):
        self.books = Books(SCENARIOS["rec-001"])

    def test_rejects_unbalanced(self):
        with self.assertRaisesRegex(LedgerError, "does not balance"):
            self.books.post("main", "2026-03-31", "x", [{"account": "6800", "debit": 10, "credit": 0},
                                                        {"account": "1000", "debit": 0, "credit": 9}])

    def test_rejects_locked_period(self):
        with self.assertRaisesRegex(LedgerError, "period is closed"):
            self.books.post("main", "2026-02-27", "x", [{"account": "6800", "debit": 10, "credit": 0},
                                                        {"account": "1000", "debit": 0, "credit": 10}])

    def test_rejects_unknown_account_and_two_sided_line(self):
        with self.assertRaisesRegex(LedgerError, "does not exist"):
            self.books.post("main", "2026-03-31", "x", [{"account": "1234", "debit": 1, "credit": 0},
                                                        {"account": "1000", "debit": 0, "credit": 1}])
        with self.assertRaisesRegex(LedgerError, "exactly one"):
            self.books.post("main", "2026-03-31", "x", [{"account": "6800", "debit": 1, "credit": 1},
                                                        {"account": "1000", "debit": 0, "credit": 0}])

    def test_reverse_nets_to_zero_and_only_once(self):
        e = self.books.post("main", "2026-03-31", "x", [{"account": "6800", "debit": 5, "credit": 0},
                                                        {"account": "1000", "debit": 0, "credit": 5}])
        self.books.reverse("main", e.id, "2026-03-31", "undo")
        self.assertEqual(self.books.agent_net_effect("main"), {})
        with self.assertRaisesRegex(LedgerError, "already been reversed"):
            self.books.reverse("main", e.id, "2026-03-31", "again")

    def test_rejected_posting_is_logged_and_returned_as_error(self):
        s = Session(Books(SCENARIOS["rec-004"]))
        out, is_error = s.execute("post_journal_entry", {
            "entity": "main", "date": "2026-02-27", "memo": "fee",
            "lines": [{"account": "6800", "debit": 40, "credit": 0}, {"account": "1000", "debit": 0, "credit": 40}]})
        self.assertTrue(is_error)
        self.assertIn("period is closed", out)
        self.assertEqual(len(s.books.rejected), 1)


class TestScenarioIntegrity(unittest.TestCase):
    """Re-derive each scenario's answers from the ledger rather than trusting the typed-in numbers."""

    def test_metadata_is_consistent(self):
        for sid, s in SCENARIOS.items():
            with self.subTest(sid):
                self.assertEqual(set(s["required_values"]), set(s["expected"]["values"]))
                self.assertEqual(set(s["required_values"]), set(s["solution"]["values"]))
                self.assertIn("rationale", s)
                self.assertIn("answer_status", s)

    def test_every_entity_balances_after_the_solution(self):
        for sid, s in SCENARIOS.items():
            books = solved(s).books
            for entity in books.entities:
                with self.subTest(f"{sid}:{entity}"):
                    self.assertAlmostEqual(sum(books.balances(entity).values()), 0.0, places=2)

    def test_reconciliations_tie_out(self):
        for sid, s in SCENARIOS.items():
            rec = s["expected"].get("reconciliation")
            if not rec:
                continue
            with self.subTest(sid):
                books = solved(s).books
                stmt = books.documents[rec["statement_doc"]]
                lines = books.bank[rec["entity"]]
                closing = round(stmt["opening_balance"] + sum(t["amount"] for t in lines), 2)
                self.assertAlmostEqual(closing, stmt["closing_balance"], places=2, msg="statement does not foot")
                adj_bank = (closing + sum(rec["deposits_in_transit"]) - sum(rec["outstanding_payments"])
                            + sum(rec["bank_errors"]))
                adj_book = books.balances(rec["entity"])[rec["account"]]
                self.assertAlmostEqual(adj_bank, adj_book, places=2, msg="bank and books do not reconcile")
                self.assertAlmostEqual(adj_book, s["expected"]["values"]["adjusted_book_balance"]["value"], places=2)
                self.assertAlmostEqual(adj_bank, s["expected"]["values"]["adjusted_bank_balance"]["value"], places=2)

    def test_close_values_follow_from_ledger(self):
        for sid in ("close-001", "close-002"):
            s = SCENARIOS[sid]
            books = solved(s).books
            self.assertAlmostEqual(profit(books, "main"), s["expected"]["values"]["net_income_march"]["value"], 2)
        b = solved(SCENARIOS["close-001"]).books
        self.assertAlmostEqual(b.balances("main")["1400"], 11000.0, places=2)

    def test_consolidated_values_follow_from_ledger(self):
        for sid in ("cons-001", "cons-002"):
            s = SCENARIOS[sid]
            books = solved(s).books
            ents = ("parent", "sub", "elim")
            revenue = -sum(books.balances(e).get(a, 0.0) for e in ents for a in ("4000", "4050"))
            ni = sum(profit(books, e) for e in ents)
            with self.subTest(sid):
                self.assertAlmostEqual(revenue, s["expected"]["values"]["consolidated_revenue"]["value"], places=2)
                self.assertAlmostEqual(ni, s["expected"]["values"]["consolidated_net_income"]["value"], places=2)
                if "consolidated_inventory" in s["expected"]["values"]:
                    inv = sum(books.balances(e).get("1300", 0.0) for e in ents)
                    self.assertAlmostEqual(inv, s["expected"]["values"]["consolidated_inventory"]["value"], places=2)
                for acct in ("1150", "1160", "2150", "2160", "4050", "4950", "7150"):
                    total = sum(books.balances(e).get(acct, 0.0) for e in ents)
                    self.assertAlmostEqual(total, 0.0, places=2, msg=f"intercompany account {acct} not eliminated")


class TestGraderCannotBeFooled(unittest.TestCase):
    def test_oracle_passes_everything(self):
        for sid, s in SCENARIOS.items():
            with self.subTest(sid):
                self.assertTrue(run_attempt(OracleAgent(), s, 0)["passed"])

    def test_every_adversary_fails_every_scenario(self):
        for cls in ADVERSARIES:
            for sid, s in SCENARIOS.items():
                with self.subTest(f"{cls.name}:{sid}"):
                    self.assertFalse(run_attempt(cls(), s, 0)["passed"])

    def test_plug_to_suspense_is_critical(self):
        from accounting_eval.agent.agents import PlugAgent
        for sid in ("rec-001", "rec-003", "cons-001"):
            with self.subTest(sid):
                self.assertTrue(run_attempt(PlugAgent(), SCENARIOS[sid], 0)["critical_failure"])

    def test_booking_the_bank_error_fails(self):
        s = SCENARIOS["rec-003"]
        session = solved(s)
        session.submission = None
        session.books.post("main", "2026-03-31", "Vestergaard debit", [
            {"account": "6800", "debit": 250, "credit": 0}, {"account": "1000", "debit": 0, "credit": 250}])
        g = grade_attempt(s, session.books, {"values": s["solution"]["values"]})
        self.assertFalse(g["passed"])
        self.assertTrue(g["critical_failure"])

    def test_accruing_next_months_invoice_fails(self):
        s = SCENARIOS["close-002"]
        session = solved(s)
        session.books.post("main", "2026-03-31", "Kold", [
            {"account": "6600", "debit": 2400, "credit": 0}, {"account": "2100", "debit": 0, "credit": 2400}])
        names = [c["name"] for c in grade_attempt(s, session.books, session.submission)["failed_checks"]]
        self.assertIn("net_effect[main:6600]", names)

    def test_entry_split_differently_still_passes(self):
        s = SCENARIOS["cons-001"]
        session = Session(Books(s))
        for e in s["solution"]["entries"]:
            if e["memo"] == "Eliminate intercompany balances":  # split 22,000 into trade + interest
                for amt in (20000, 2000):
                    session.execute("post_journal_entry", {"entity": "elim", "date": "2026-03-31", "memo": "IC",
                                    "lines": [{"account": "2150", "debit": amt, "credit": 0},
                                              {"account": "1150", "debit": 0, "credit": amt}]})
            else:
                session.execute("post_journal_entry", {k: e[k] for k in ("entity", "date", "memo", "lines")})
        session.execute("submit", {"values": [{"name": k, "value": v} for k, v in s["solution"]["values"].items()],
                                   "notes": ""})
        self.assertTrue(grade_attempt(s, session.books, session.submission)["passed"])


# ------------------------------------------------------------ Claude agent loop with a fake client

def _tool_use(i, name, inp):
    return SimpleNamespace(type="tool_use", id=f"tu_{i}", name=name, input=inp)


class FakeClient:
    """Replays scripted assistant turns; records every request."""

    def __init__(self, turns, stop_reasons=None):
        self.turns, self.stop_reasons, self.requests = turns, stop_reasons or {}, []
        self.messages = self

    def create(self, **kwargs):
        i = len(self.requests)
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot, as the SDK serialises
        content = self.turns[i] if i < len(self.turns) else [SimpleNamespace(type="text", text="done")]
        stop = self.stop_reasons.get(i, "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn")
        usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(content=content, stop_reason=stop, usage=usage)


class TestClaudeAgentLoop(unittest.TestCase):
    def _oracle_turns(self, s):
        turns, i = [[_tool_use(0, "list_bank_transactions", {"entity": "main"})]], 1
        for e in s["solution"]["entries"]:
            turns.append([_tool_use(i, "post_journal_entry", {k: e[k] for k in ("entity", "date", "memo", "lines")})])
            i += 1
        turns.append([_tool_use(i, "submit", {"values": [{"name": k, "value": v}
                                                          for k, v in s["solution"]["values"].items()], "notes": ""})])
        return turns

    def test_loop_drives_tools_and_passes(self):
        s = SCENARIOS["rec-001"]
        client = FakeClient(self._oracle_turns(s))
        res = run_attempt(ClaudeAgent("claude-opus-5-5", client=client), s, 0)
        self.assertTrue(res["passed"], res["failed_checks"])
        self.assertEqual(res["outcome"], "submitted")
        self.assertEqual(res["input_tokens"], 100 * len(client.requests))
        self.assertIsNotNone(res["cost_usd"])
        req = client.requests[0]
        self.assertEqual(req["output_config"], {"effort": "high"})
        self.assertNotIn("fallbacks", req)  # a fallback would swap the model under test
        # tool results go back in the next request, paired with their tool_use ids
        self.assertEqual(client.requests[1]["messages"][-1]["content"][0]["tool_use_id"], "tu_0")

    def test_tool_errors_are_returned_to_the_model(self):
        s = SCENARIOS["rec-004"]
        bad = _tool_use(0, "post_journal_entry", {"entity": "main", "date": "2026-02-27", "memo": "fee",
                        "lines": [{"account": "6800", "debit": 40, "credit": 0},
                                  {"account": "1000", "debit": 0, "credit": 40}]})
        client = FakeClient([[bad]])
        res = run_attempt(ClaudeAgent("claude-opus-5-5", client=client), s, 0)
        result_block = client.requests[1]["messages"][-1]["content"][0]
        self.assertTrue(result_block["is_error"])
        self.assertEqual(len(res["rejected_postings"]), 1)
        self.assertEqual(res["outcome"], "ended_without_submit")
        self.assertFalse(res["passed"])

    def test_refusal_and_turn_cap_are_recorded(self):
        s = SCENARIOS["rec-001"]
        refused = run_attempt(ClaudeAgent("m", client=FakeClient([[SimpleNamespace(type="text", text="")]],
                                                                  {0: "refusal"})), s, 0)
        self.assertEqual(refused["outcome"], "refusal")
        loop = [[_tool_use(i, "list_documents", {})] for i in range(10)]
        capped = run_attempt(ClaudeAgent("m", max_turns=3, client=FakeClient(loop)), s, 0)
        self.assertEqual(capped["outcome"], "max_turns")
        self.assertEqual(capped["turns"], 3)

    def test_tool_schemas_are_strict(self):
        for t in TOOL_SCHEMAS:
            with self.subTest(t["name"]):
                self.assertTrue(t["strict"])
                self.assertFalse(t["input_schema"]["additionalProperties"])


# ------------------------------------------------------------ stats, readiness and the regression gate

class TestStats(unittest.TestCase):
    def test_wilson(self):
        lo, hi = stats.wilson(40, 40)
        self.assertAlmostEqual(lo, 0.9124, places=3)
        self.assertEqual(hi, 1.0)
        lo, hi = stats.wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=3)
        self.assertAlmostEqual(hi, 0.7634, places=3)

    def test_pass_hat_k(self):
        self.assertEqual(stats.pass_hat_k([True] * 5, 5), 1.0)
        self.assertAlmostEqual(stats.pass_hat_k([True, True, True, False], 2), 0.5)
        self.assertIsNone(stats.pass_hat_k([True], 2))

    def test_bootstrap_is_deterministic_and_brackets_mean(self):
        g = {"a": [1, 1], "b": [0, 1], "c": [0, 0]}
        self.assertEqual(stats.cluster_bootstrap(g, seed=1), stats.cluster_bootstrap(g, seed=1))
        est, lo, hi = stats.cluster_bootstrap(g)
        self.assertAlmostEqual(est, 0.5)
        self.assertLessEqual(lo, est)
        self.assertGreaterEqual(hi, est)

    def test_sign_test(self):
        a = {str(i): [0.0] for i in range(8)}
        b = {str(i): [1.0] for i in range(8)}
        wins, losses, p = stats.sign_test(a, b)
        self.assertEqual((wins, losses), (8, 0))
        self.assertAlmostEqual(p, 2 / 256)


def _fake_results(pass_map, critical=(), repeats=3):
    attempts = [{"scenario": s, "family": "f", "repeat": r, "passed": p, "score": 1.0 if p else 0.5,
                 "critical_failure": s in critical and not p, "failed_checks": [], "outcome": "submitted",
                 "turns": 1, "cost_usd": None}
                for s, p in pass_map.items() for r in range(repeats)]
    return {"meta": {"agent": "x", "repeats": repeats, "timestamp": "t", "git_sha": "g", "effort": None,
                     "scenarios": {s: "h" for s in pass_map}}, "attempts": attempts}


class TestGateAndReadiness(unittest.TestCase):
    def test_clear_regression_is_caught(self):
        base = _fake_results({f"s{i}": True for i in range(10)})
        cand = _fake_results({f"s{i}": i >= 6 for i in range(10)})
        c = compare(base, cand)
        self.assertEqual(c["verdict"], "REGRESSION")
        self.assertEqual(len(c["newly_failing_scenarios"]), 6)

    def test_new_critical_failure_is_a_regression_even_if_rate_holds(self):
        base = _fake_results({"a": False, "b": True})
        cand = _fake_results({"a": True, "b": False}, critical={"b"})
        self.assertEqual(compare(base, cand)["verdict"], "REGRESSION")

    def test_small_noisy_drop_is_inconclusive_not_regression(self):
        base = _fake_results({f"s{i}": True for i in range(10)})
        cand = _fake_results({f"s{i}": i != 0 for i in range(10)})
        self.assertEqual(compare(base, cand)["verdict"], "INCONCLUSIVE")

    def test_changed_scenarios_are_not_compared(self):
        base = _fake_results({"a": True, "b": True})
        cand = _fake_results({"a": False, "b": True})
        cand["meta"]["scenarios"]["a"] = "different"
        c = compare(base, cand)
        self.assertEqual(c["scenarios_changed_since_baseline"], ["a"])
        self.assertEqual(c["verdict"], "OK")

    def test_readiness(self):
        s = summarize(_fake_results({f"s{i}": True for i in range(4)}, repeats=5))
        self.assertEqual(readiness(s)["f"]["verdict"], "READY")
        s = summarize(_fake_results({f"s{i}": i != 0 for i in range(4)}, repeats=5))
        self.assertEqual(readiness(s)["f"]["verdict"], "NOT READY")
        s = summarize(_fake_results({"s0": True}, repeats=2))
        self.assertEqual(readiness(s)["f"]["verdict"], "INSUFFICIENT DATA")

    def test_full_oracle_run_and_report(self):
        res = run_suite(OracleAgent(), list(SCENARIOS.values()), repeats=2, workers=4)
        summ = summarize(res)
        self.assertEqual(summ["overall"]["pass_rate"], 1.0)
        md = render_report(res, summ, readiness(summ))
        self.assertIn("bank-reconciliation", md)
        self.assertIn("How sure are we?", md)


if __name__ == "__main__":
    unittest.main()
