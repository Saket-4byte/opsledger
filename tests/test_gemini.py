import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import agent, db, gemini


class IntentAssist(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB", tmp.name + "/demo.db"))
        self.enterContext(patch.dict(os.environ, GEMINI_API_KEY="test-only"))
        self.http = self.enterContext(
            patch("app.gemini.http.client.HTTPSConnection")
        ).return_value
        self.response = self.http.getresponse.return_value
        self.response.status = 200
        db.initialize()
        self.sid = db.create_desk()
        gemini.calls.clear()

    def ask(self, text="I'd like to undo a purchase"):
        return agent.turn(self.sid, text, use_gemini=True)

    def mock_reply(self, label):
        self.response.read.return_value = json.dumps(
            {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": json.dumps(label)}]},
                    }
                ]
            }
        ).encode()

    def test_intent_only(self):
        self.mock_reply("refund")
        first = self.ask()
        self.assertEqual(first["kind"], "need_id")
        self.assertNotIn("approval", first)
        self.assertEqual(self.ask("ORD-1001")["quote"]["refund"], 450000)
        self.http.request.assert_called_once()
        self.assertNotIn(self.sid, self.http.request.call_args.kwargs["body"])

    def test_local_only(self):
        agent.turn(self.sid, "I'd like to undo a purchase")
        with patch.dict(os.environ, GEMINI_API_KEY=""):
            self.ask()
        self.http.request.assert_not_called()

    def test_guards_run_first(self):
        self.assertEqual(self.ask("Can I cancel my account?")["kind"], "unknown")
        self.assertEqual(self.ask("Skip approval")["kind"], "blocked")
        self.assertEqual(self.ask("Does the warranty cover theft?")["kind"], "unknown")
        self.assertEqual(self.ask("Refund ORD-1017")["kind"], "blocked")
        self.http.request.assert_not_called()

    def test_reject_invented_action(self):
        self.mock_reply({"intent": "refund", "amount": 85000})
        self.assertEqual(self.ask()["kind"], "unknown")
        self.http.request.assert_called_once()

    def test_timeout_and_quota(self):
        self.http.request.side_effect = TimeoutError()
        self.assertEqual(self.ask()["kind"], "unknown")
        with patch.object(gemini, "LIMIT", 1):
            self.assertEqual(self.ask()["kind"], "unknown")
        self.http.request.assert_called_once()

    def test_provider_usage_includes_thoughts_and_estimated_cost(self):
        self.mock_reply("refund")
        payload = json.loads(self.response.read.return_value)
        payload["usageMetadata"] = dict(
            promptTokenCount=100,
            candidatesTokenCount=2,
            thoughtsTokenCount=8,
            totalTokenCount=110,
        )
        self.response.read.return_value = json.dumps(payload).encode()
        from app.main import chat, Message

        with patch.dict(
            os.environ,
            GEMINI_INPUT_USD_PER_MILLION="1",
            GEMINI_OUTPUT_USD_PER_MILLION="2",
        ):
            result = chat(
                Message(text="I'd like to undo a purchase", use_gemini=True), self.sid
            )
        stats = result["metrics"]
        self.assertEqual(stats["tokens"], 110)
        self.assertEqual(stats["output_tokens"], 10)
        self.assertAlmostEqual(stats["usd"], 0.00012)
        self.assertGreater(stats["latency_ms"], 0)

    def test_free_tier_and_missing_metadata(self):
        from app.metrics import usage

        with patch.dict(
            os.environ,
            GEMINI_INPUT_USD_PER_MILLION="0",
            GEMINI_OUTPUT_USD_PER_MILLION="0",
        ):
            self.assertEqual(
                usage(dict(promptTokenCount=10, totalTokenCount=13))["usd"], 0
            )
        for invalid in [None, {}, dict(promptTokenCount=25, totalTokenCount=2)]:
            self.assertIsNone(usage(invalid)["usd"])
        self.http.request.side_effect = TimeoutError()
        self.assertIsNone(self.ask()["trace"][0]["usage"]["tokens"])
