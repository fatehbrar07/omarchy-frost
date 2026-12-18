import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import appearance


class AppearanceTest(unittest.TestCase):
    def render(self, kind="lua", **opts):
        return appearance.customize(
            (ROOT / f"glass.{kind}.in").read_text(),
            kind,
            (0.8, 0.74, 5),
            appearance.validate(opts),
        )

    def test_reject_invalid(self):
        for opts in [
            {"apps": {'a"': 100}},
            {"apps": {"firefox": 120}},
            {"accent": "xyz"},
            {"speed": 0},
            {"blur": True},
        ]:
            with self.assertRaises(ValueError):
                self.render(**opts)

    def test_power(self):
        for fmt in ("lua", "conf"):
            self.assertIn("passes = 1", self.render(fmt, power="performance"))
            battery = self.render(fmt, power="battery")
            self.assertNotIn("enabled = true", battery)
            self.assertNotIn("blur = true", battery)
            self.assertIn("shadow", self.render(fmt, shadow=0))
            self.assertIn("enabled = false", self.render(fmt, shadow=0))

    def test_apps(self):
        for fmt in ("lua", "conf"):
            result = self.render(
                fmt, radius=25, accent="334455", apps={"org.example": 92}
            )
            self.assertIn("rounding = 25", result)
            self.assertIn("334455cc", result)
            self.assertIn("^org[.]example$", result)
            self.assertIn("0.92 override", result)
            self.assertIn("^frost-foot$", result)

    def test_motion(self):
        self.assertIn("frostSpring", self.render(spring=True))
        self.assertNotIn("frostSpring", self.render("conf", spring=True))


if __name__ == "__main__":
    unittest.main()
