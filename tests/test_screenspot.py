"""ScreenSpot-v2 scoring on synthetic samples. No download."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import screenspot


class TestScreenSpot(unittest.TestCase):
    def test_hit_uses_xywh(self):
        self.assertTrue(screenspot.hit((2400, 150), [2321, 129, 208, 70]))
        self.assertFalse(screenspot.hit((2321 + 209, 150), [2321, 129, 208, 70]))

    def test_score_groups(self):
        samples = [
            {"split": "web", "data_type": "text", "bbox": [0, 0, 10, 10]},
            {"split": "web", "data_type": "icon", "bbox": [50, 50, 10, 10]},
            {"split": "mobile", "data_type": "icon", "bbox": [0, 0, 10, 10]},
        ]
        result = screenspot.score(samples, lambda s: (5, 5))
        self.assertEqual(result["all"], {"n": 3, "accuracy": 0.6667})
        self.assertEqual(result["web/icon"]["accuracy"], 0.0)
        self.assertEqual(result["mobile"]["accuracy"], 1.0)
        self.assertEqual(screenspot.score(samples[:1], lambda s: None)["all"]["accuracy"], 0.0)


if __name__ == "__main__":
    unittest.main()
