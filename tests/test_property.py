"""Property-style fuzz tests ensuring arbitrary inputs never crash or leak internals."""

from __future__ import annotations

import random
import unittest

from src.agent.orchestrator import AutonomousTriageOrchestrator
from src.services.llm_adapter import GeminiLLMAdapter
from src.services.validator import InputValidationError, validate_triage_request


class PropertyFuzzTests(unittest.TestCase):
    def test_random_garbage_inputs_never_crash_or_leak(self) -> None:
        rng = random.Random(42)
        orch = AutonomousTriageOrchestrator(llm_adapter=GeminiLLMAdapter(api_key=""))
        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789 \n\t<>{}[]();:/\\!@#$%^&*\x00\x07\x1b"

        for _ in range(50):
            length = rng.randint(0, 300)
            raw = "".join(rng.choice(alphabet) for _ in range(length))
            try:
                req = validate_triage_request(raw_input=raw, prefer_live_llm=False)
            except InputValidationError as exc:
                self.assertNotIn("Traceback", str(exc))
                continue

            res = orch.run(req)
            serialized = res.to_dict()
            self.assertIn("refiner", serialized)
            self.assertTrue(len(res.refiner.checklist) >= 1)


if __name__ == "__main__":
    unittest.main()
