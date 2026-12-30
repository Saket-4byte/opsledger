import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from app import agent, db, policy, tools, workflow
from app.main import Confirm, Message, clear


class Safeguards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_path = patch.object(db, "DB", str(Path(tmp.name) / "test.sqlite"))
        db_path.start()
        self.addCleanup(db_path.stop)
        db.initialize()
        self.sid = db.create_desk()

    def lookup(self, oid="ORD-1001"):
        with db.connect() as con:
            return tools.lookup_order(con, self.sid, tools.Lookup(order_id=oid))

    def ask(self, text):
        return agent.turn(self.sid, text)

    def test_approval_is_not_a_text_command(self):
        first = self.ask("Refund ORD-1001")
        again = self.ask("confirm")
        self.assertEqual(first["approval"], again["approval"])
        self.assertIsNone(self.lookup().ref)

    def test_cancel_clears_approval(self):
        token = self.ask("Refund ORD-1001")["approval"]["key"]
        self.assertEqual(self.ask("cancel")["kind"], "dismiss")
        with self.assertRaises(workflow.StaleApproval):
            workflow.approve(self.sid, token)

    def test_order_switch_invalidates_quote_and_uses_new_tier(self):
        old = self.ask("Refund ORD-1001")["approval"]["key"]
        new = self.ask("Actually use ORD-1003 instead")
        self.assertEqual(new["quote"]["refund"], 189900)
        with self.assertRaises(workflow.StaleApproval):
            workflow.approve(self.sid, old)

    def test_new_chat_keeps_ledger(self):
        token = self.ask("Refund ORD-1001")["approval"]["key"]
        workflow.approve(self.sid, token)
        clear(self.sid)
        self.assertEqual(self.ask("Refund my order")["kind"], "need_id")
        self.assertEqual(self.lookup().amount, 450000)

    def test_approval_bound_to_current_quote(self):
        token = self.ask("Refund ORD-1001")["approval"]["key"]
        with db.connect(True) as con:
            con.execute(
                "UPDATE orders SET paid=8000 WHERE sid=? AND id='ORD-1001'", (self.sid,)
            )
        with self.assertRaises(workflow.StaleApproval):
            workflow.approve(self.sid, token)
        self.assertIsNone(self.lookup().ref)

    def test_changes_rolled_back_on_unexpected_failure(self):
        token = self.ask("Cancel ORD-1007")["approval"]["key"]
        with patch.object(
            workflow, "gateway", side_effect=RuntimeError("service down")
        ):
            with self.assertRaises(RuntimeError):
                workflow.approve(self.sid, token)
        order = self.lookup("ORD-1007")
        self.assertEqual(order.state, "Packed")
        self.assertIsNone(order.ref)

    def test_window_edges(self):
        order = self.lookup()
        for age, fee, eligible in [
            (0, 0, True),
            (14, 0, True),
            (15, 50000, True),
            (30, 50000, True),
            (31, 0, False),
        ]:
            delivery = (db.TODAY - timedelta(days=age)).isoformat()
            q = tools.check_eligibility(
                order.model_copy(update={"delivered": delivery})
            )
            self.assertEqual((q.eligible, q.fee), (eligible, fee))

    def test_addendum_effective_date(self):
        order = self.lookup("ORD-1002")
        for day, fee in [(date(2026, 11, 30), 24990), (date(2026, 12, 1), 0)]:
            revised = order.model_copy(update={"delivered": day.isoformat()})
            self.assertEqual(
                tools.check_eligibility(revised, day + timedelta(days=17)).fee, fee
            )
        self.assertEqual(tools.check_eligibility(self.lookup("ORD-1013")).fee, 0)
        self.assertEqual(tools.check_eligibility(self.lookup("ORD-1014")).fee, 62350)

    def test_holds_and_defects(self):
        self.assertEqual(self.ask("Refund ORD-1009")["kind"], "hold")
        self.assertEqual(self.ask("Refund ORD-1008")["kind"], "transit")
        self.assertEqual(self.ask("Refund ORD-1033")["quote"]["refund"], 129900)
        self.assertEqual(self.ask("Refund ORD-1016")["kind"], "expired")
        self.assertEqual(self.ask("Refund ORD-1001, it's defective")["kind"], "review")

    def test_note_text_never_exposed(self):
        response = self.ask("Refund ORD-1017")
        self.assertNotIn(db.NOTES[17], str(response))
        self.assertTrue(response["order"]["quarantined"])

    def test_strict_wire_types(self):
        for schema, data in [
            (Confirm, dict(key="x" * 32, amount=0)),
            (Message, dict(text="x", chaos=1)),
            (tools.Lookup, dict(order_id="1001")),
        ]:
            with self.assertRaises(ValidationError):
                schema(**data)

    def test_block_invented_summary_and_misplaced_source(self):
        question = "Do Enterprise accounts pay a restocking fee on day 19?"
        for candidate in [
            ("A fee of 90% applies.", "tiers.1"),
            ("Enterprise customers are exempt from the fee.", "refunds.2"),
            ("The ordinary return window has closed.", "refunds.1"),
        ]:
            with patch.object(policy, "answer", return_value=candidate):
                result = self.ask(question)
            self.assertEqual(result["kind"], "unknown")
            self.assertEqual(result["sources"], [])
            self.assertNotIn(candidate[0], str(result))
            self.assertNotIn("approval", result)

    def test_block_balanced_but_wrong_refund(self):
        quote = tools.check_eligibility(self.lookup()).model_copy(
            update={"fee": 0, "refund": 500000}
        )
        with patch.object(tools, "check_eligibility", return_value=quote):
            response = self.ask("Refund ORD-1001")
        self.assertEqual(response["kind"], "unknown")
        self.assertNotIn("quote", response)
        self.assertNotIn("approval", response)
        self.assertNotIn("approval", self.ask("confirm"))
        self.assertIsNone(self.lookup().ref)

    def test_local_ticket_and_replay_metrics(self):
        from app.main import chat, confirm

        reply = chat(Message(text="Refund ORD-1001"), self.sid)
        payload = Confirm(key=reply["approval"]["key"])
        first = confirm(payload, self.sid)
        replay = confirm(payload, self.sid)
        self.assertTrue(replay["replay"])
        for item in (reply, first, replay):
            self.assertEqual(item["metrics"]["tokens"], 0)
            self.assertEqual(item["metrics"]["usd"], 0)
            self.assertGreater(item["metrics"]["latency_ms"], 0)

    def test_citation_changes_before_confirmation(self):
        key = self.ask("Refund ORD-1001")["approval"]["key"]
        with patch.dict(policy.SECTIONS["refunds.2"], text="Fee changed to 90%"):
            with self.assertRaises(workflow.StaleApproval):
                workflow.approve(self.sid, key)
            self.assertNotIn("approval", self.ask("confirm"))
        self.assertIsNone(self.lookup().ref)

    def test_changed_citation_abstains(self):
        claim = policy.SECTIONS["refunds.2"]
        with patch.dict(claim, text=claim["text"].replace("10%", "90%")):
            self.assertEqual(self.ask("What is the restocking fee?")["kind"], "unknown")
            q = self.ask("Refund ORD-1001")
            self.assertNotIn("approval", q)
            self.assertEqual(q["kind"], "unknown")

    def test_no_default_policy_for_unknown_subject(self):
        for text in [
            "What is the policy on cryptocurrency?",
            "Do you offer same-day delivery?",
            "What is your policy on blockchain?",
            "Is return shipping free?",
        ]:
            self.assertEqual(self.ask(text)["kind"], "unknown", text)

    def test_retrieval_and_related_rules(self):
        reply = self.ask(
            "Does the 10% restocking fee apply to a Premium order delivered on 12 December 2026, 18 days ago?"
        )
        self.assertEqual(reply["sources"][0]["id"], "addendum.1")
        self.assertIn(
            "addendum.1", [s["id"] for s in self.ask("What about day 22?")["sources"]]
        )
        self.assertEqual(
            self.ask("When can I expect my refund?")["sources"][0]["id"], "refunds.3"
        )

    def test_temporary_failure_cap(self):
        with patch.object(
            tools, "lookup_order", side_effect=workflow.Temporary503
        ) as mocked:
            self.assertTrue(self.ask("Refund ORD-1039")["handoff"])
            self.assertEqual(mocked.call_count, 3)

    def test_step_cap(self):
        trace = workflow.Trace()
        for _ in range(workflow.MAX_STEPS):
            with trace.step("test"):
                pass
        with self.assertRaises(RuntimeError):
            with trace.step("one too many"):
                pass


if __name__ == "__main__":
    unittest.main()
