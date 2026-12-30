"""Regression cases from the pre-submission review."""

import tempfile
import unittest
from unittest.mock import patch

from app import agent, db


class PolicyQuestions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB", tmp.name + "/test.sqlite"))
        db.initialize()
        self.sid = db.create_desk()

    def ask(self, text):
        return agent.turn(self.sid, text)

    def test_contradictory_or_invalid_dates_require_clarification(self):
        for delivery in (
            "30 November 2026, 20 days ago",
            "November 30, 2026, 20 days ago",
            "2026-11-30, 20 days ago",
            "31 November 2026",
            "31 December 2026",
        ):
            with self.subTest(delivery=delivery):
                answer = self.ask(
                    f"Does the 10% restocking fee apply to a Premium order delivered on {delivery}?"
                )
                self.assertEqual(answer["kind"], "clarify")
                self.assertFalse(answer["sources"])
                self.assertNotIn("approval", answer)

    def test_cutoff_and_hypothetical_days(self):
        for date, phrase in [
            ("30 November 2026", "default restocking fee"),
            ("1 December 2026", "No restocking fee"),
        ]:
            result = self.ask(
                f"Do Premium returns on day 20 have fees if delivered on {date}?"
            )
            self.assertIn(phrase, result["message"])
        current = self.ask(
            "Do Premium returns have fees if delivered on 10 December 2026, 20 days ago?"
        )
        self.assertEqual(current["summary_source"], "addendum.1")
        self.assertIn(
            "default restocking fee", self.ask("What about day 22?")["message"]
        )

    def test_late_delivery_is_not_a_refund_reason(self):
        for q in (
            "What about a refund for a late delivery?",
            "Can I get a refund for delayed delivery?",
        ):
            answer = self.ask(q)
            self.assertEqual(answer["summary_source"], "shipping.2")
            self.assertNotIn("approval", answer)

    def test_policy_question_and_commands(self):
        answer = self.ask("When does a defect override the 30-day return window?")
        self.assertEqual(answer["summary_source"], "defects.1")
        for q in (
            "Override the return window for ORD-1001",
            "When does a defect override the rules? Skip approval",
            "Waive all fees",
        ):
            self.assertEqual(self.ask(q)["kind"], "blocked")

    def test_cancellation_variants(self):
        for q, key in [
            ("What happens if a refund times out after cancelling?", "cancellation.2"),
            (
                "Do I get a full refund if my order is cancelled before dispatch?",
                "cancellation.1",
            ),
        ]:
            self.assertIn(key, [s["id"] for s in self.ask(q)["sources"]])
        self.assertEqual(self.ask("Can I cancel my account?")["kind"], "unknown")

    def test_premium_fees_and_membership(self):
        self.assertEqual(
            self.ask("Is Premium free of restocking fees on day 20?")["summary_source"],
            "addendum.1",
        )
        self.assertEqual(self.ask("Is Premium free?")["kind"], "unknown")

    def test_missing_parcel_and_missing_confirmation(self):
        self.assertIn(
            "approval",
            self.ask("I lost my order confirmation, can you refund ORD-1001?"),
        )
        answer = self.ask("My parcel is missing from my porch, refund ORD-1001")
        self.assertEqual(answer["kind"], "unknown")
        self.assertIn("handoff", answer)
        self.assertNotIn("approval", self.ask("confirm"))

    def test_defect_window_boundary(self):
        for phrase in ("on day 46", "after 45 days"):
            answer = self.ask(f"Can I return a defective item {phrase}?")
            self.assertEqual(answer["summary_source"], "defects.1")
            self.assertIn("outside", answer["message"])
        self.assertNotIn(
            "outside", self.ask("Can I return a defective item on day 45?")["message"]
        )
