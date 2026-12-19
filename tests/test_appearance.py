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

    def test_crisp_default_and_legacy(self):
        for fmt in ("lua", "conf"):
            crisp = self.render(fmt)
            self.assertIn("1 override 1 override 1 override", crisp)
            self.assertNotIn("0.8 override", crisp)
            legacy = self.render(fmt, whole_window=True)
            self.assertIn("0.8 override 0.74 override 1 override", legacy)
        self.assertIn("glass_opacity = 1,", self.render("lua"))
        self.assertIn("glass_opacity = 0.8,", self.render("lua", whole_window=True))
        self.assertEqual(
            appearance.bg_alpha("mist", appearance.validate({})), 0.64
        )
        self.assertEqual(
            appearance.bg_alpha("frost", appearance.validate({"opacity": 72})), 0.72
        )
        self.assertIsNone(
            appearance.bg_alpha("frost", appearance.validate({"whole_window": True}))
        )
        self.assertIsNone(
            appearance.bg_alpha("frost", appearance.validate({"power": "battery"}))
        )

    def test_hyprglass(self):
        balanced = self.render("lua", accent="aabbcc")
        self.assertIn("if hl.plugin and hl.plugin.hyprglass then", balanced)
        self.assertIn("bevel_color = 0xaabbccff", balanced)
        self.assertIn("focus_light_color = 0xaabbcccc", balanced)
        self.assertIn("blur_iterations = 3", balanced)
        self.assertIn('hg.layer("frost-dock"', balanced)
        self.assertIn('hg.layer("omarchy-dock"', balanced)
        self.assertIn('hg.layer("pixelperch"', balanced)
        self.assertIn('hg.layer("omarchy-notifications"', balanced)
        self.assertNotIn("@", balanced)

        perf = self.render("lua", power="performance")
        self.assertIn("blur_iterations = 1", perf)
        self.assertIn("chromatic_aberration = 0.0", perf)
        self.assertIn("enabled = true", perf)

        battery = self.render("lua", power="battery")
        self.assertIn("layers = { enabled = false }", battery)
        self.assertNotIn("enabled = true", battery)


if __name__ == "__main__":
    unittest.main()
