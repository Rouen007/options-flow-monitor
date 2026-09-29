import unittest
from unittest.mock import patch, MagicMock
from model_providers import (
    BaseVisionProvider,
    AgyVisionProvider,
    CodexVisionProvider,
    VisionModelDispatcher,
    analyze_option_image
)

class TestModelProviders(unittest.TestCase):
    def test_provider_registration(self):
        dispatcher = VisionModelDispatcher(default_provider="agy")
        agy_p = dispatcher.get_provider("agy")
        self.assertIsInstance(agy_p, AgyVisionProvider)
        self.assertEqual(agy_p.name, "agy")

        codex_p = dispatcher.get_provider("codex")
        self.assertIsInstance(codex_p, CodexVisionProvider)
        self.assertEqual(codex_p.name, "codex")

    def test_fallback_behavior(self):
        dispatcher = VisionModelDispatcher(default_provider="unknown")
        p = dispatcher.get_provider()
        self.assertIsNotNone(p)

    @patch("subprocess.run")
    def test_agy_provider_success(self, mock_run):
        agy = AgyVisionProvider()
        self.assertTrue(agy.is_available())

    def test_analyze_option_image_interface(self):
        # Quick check that analyze_option_image handles nonexistent image gracefully
        res = analyze_option_image("/non/existent/image.jpg", tweet_text="test")
        self.assertIn("error", res)

if __name__ == "__main__":
    unittest.main()
