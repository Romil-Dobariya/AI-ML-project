"""Unit tests for the intelligent prompt engineering engine."""

from pathlib import Path
import sys
import unittest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from prompt_engine import build_prompt_package, classify_intent


class PromptEngineTests(unittest.TestCase):
    def test_preserves_simple_greeting_without_unnecessary_rewrite(self) -> None:
        pkg = build_prompt_package("Hello!")
        self.assertFalse(pkg["wasEnhanced"])
        self.assertEqual(pkg["enhancedPrompt"], "Hello!")
        self.assertEqual(pkg["contents"][-1]["role"], "user")

    def test_detects_code_generation_and_python(self) -> None:
        intent = classify_intent("Write a Python function to merge two sorted linked lists")
        self.assertEqual(intent["primaryIntent"], "code_generation")
        self.assertIn("python", intent["detectedLanguages"])

        pkg = build_prompt_package("Write a Python function to merge lists")
        self.assertTrue(pkg["wasEnhanced"])
        self.assertIn("python", pkg["systemInstruction"].lower())

    def test_detects_explanation_and_preserves_multi_turn_history(self) -> None:
        history = [
            {"role": "user", "content": "What is REST?"},
            {"role": "assistant", "content": "REST is an architectural style using HTTP."},
        ]
        pkg = build_prompt_package(
            "Explain how REST differs from GraphQL in simple terms",
            history_messages=history,
            voice_mode=True,
        )
        self.assertIn("explanation", pkg["categories"])
        self.assertEqual(len(pkg["contents"]), 3)
        self.assertEqual(pkg["contents"][1]["role"], "model")
        self.assertIn("read aloud", pkg["systemInstruction"].lower())

    def test_empty_query_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            build_prompt_package("   ")


if __name__ == "__main__":
    unittest.main()
