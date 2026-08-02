import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "starter"))

from lib.kit.buttons import (
    AnalogNavigation,
    ButtonManager,
    ButtonState,
    PRESS,
    RELEASE,
    SHORT,
    LONG,
    REPEAT,
)
from lib.kit.report import Reporter, PASS, FAIL, SKIP


class FakeAdc:
    def __init__(self, value):
        self.value = value
        self.reads = 0

    def read_u16(self):
        self.reads += 1
        return self.value


class ButtonStateTests(unittest.TestCase):
    def test_short_press(self):
        state = ButtonState(debounce_ms=40, long_ms=800, repeat_delay_ms=600, repeat_ms=150)
        self.assertEqual(state.update(True, 0), [])
        self.assertEqual(state.update(True, 50), [PRESS])
        self.assertEqual(state.update(False, 100), [])
        self.assertEqual(state.update(False, 150), [RELEASE, SHORT])

    def test_long_and_repeat(self):
        state = ButtonState(debounce_ms=10, long_ms=100, repeat_delay_ms=120, repeat_ms=50)
        state.update(True, 0)
        self.assertEqual(state.update(True, 10), [PRESS])
        self.assertEqual(state.update(True, 120), [LONG])
        self.assertIn(REPEAT, state.update(True, 180))
        self.assertEqual(state.update(False, 200), [])
        self.assertEqual(state.update(False, 220), [RELEASE])

    def test_release_debounce_does_not_emit_long(self):
        state = ButtonState(debounce_ms=40, long_ms=100, repeat_delay_ms=150, repeat_ms=50)
        state.update(True, 0)
        self.assertEqual(state.update(True, 40), [PRESS])
        self.assertEqual(state.update(False, 120), [])
        self.assertEqual(state.update(False, 150), [])
        self.assertEqual(state.update(False, 160), [RELEASE, SHORT])


class NavigationTests(unittest.TestCase):
    def test_thresholds(self):
        nav = AnalogNavigation(FakeAdc(100), {"right": (0, 1000)}, 60000)
        self.assertEqual(nav.read_key(), "right")
        nav.adc.value = 65000
        self.assertIsNone(nav.read_key())

    def test_navigation_samples_once_per_poll(self):
        adc = FakeAdc(8000)
        nav = AnalogNavigation(
            adc,
            {"down": (7000, 16000), "center": (17000, 26000)},
            60000,
        )
        manager = ButtonManager(debounce_ms=0)
        manager.add_poll_hook(nav)
        manager.add("down", nav.source_for("down"))
        manager.add("center", nav.source_for("center"))

        events = manager.poll(0)

        self.assertEqual(adc.reads, 1)
        self.assertEqual(events, [("down", PRESS)])


class ReporterTests(unittest.TestCase):
    def test_counts(self):
        lines = []
        reporter = Reporter(printer=lines.append)
        reporter.passed("A")
        reporter.failed("B", "bad")
        reporter.skipped("C")
        self.assertEqual(reporter.counts(), {PASS: 1, FAIL: 1, SKIP: 1})
        reporter.summary()
        self.assertEqual(lines[-1], "[SUMMARY] PASS=1 FAIL=1 SKIP=1")


class EasyApiLocationTests(unittest.TestCase):
    def setUp(self):
        import easy_api

        self.api = easy_api
        self.original_quectel = sys.modules.get("quectel")
        self.original_features = dict(easy_api.config.FEATURES)
        self.original_gnss = easy_api._gnss
        self.original_lbs = easy_api._lbs

        class FakeGNSS:
            location = None

            def start(self):
                return True

            def get_location(self):
                return type(self).location

        class FakeLBS:
            location = None
            last_timeout = None

            def get_location(self, timeout):
                type(self).last_timeout = timeout
                return type(self).location

            def deinit(self):
                pass

        self.FakeGNSS = FakeGNSS
        self.FakeLBS = FakeLBS
        fake_quectel = types.ModuleType("quectel")
        fake_quectel.GNSS = FakeGNSS
        fake_quectel.LBS = FakeLBS
        sys.modules["quectel"] = fake_quectel

        easy_api._gnss = None
        easy_api._lbs = None
        easy_api._errors.clear()
        easy_api.config.FEATURES["gnss"] = True
        easy_api.config.FEATURES["lbs"] = True

    def tearDown(self):
        if self.original_quectel is None:
            sys.modules.pop("quectel", None)
        else:
            sys.modules["quectel"] = self.original_quectel
        self.api.config.FEATURES.clear()
        self.api.config.FEATURES.update(self.original_features)
        self.api._gnss = self.original_gnss
        self.api._lbs = self.original_lbs
        self.api._errors.clear()

    def test_readlocation_prefers_gnss(self):
        self.FakeGNSS.location = {"latitude": 31.230416, "longitude": 121.473701}
        self.FakeLBS.location = {"latitude": 30.0, "longitude": 120.0}

        data = self.api.readlocation()

        self.assertEqual(data["source"], "GNSS")
        self.assertEqual(data["latitude"], 31.230416)
        self.assertIsNone(self.FakeLBS.last_timeout)

    def test_readlocation_falls_back_to_lbs(self):
        self.FakeGNSS.location = None
        self.FakeLBS.location = {"latitude": 30.123456, "longitude": 120.654321}

        data = self.api.readlocation()

        self.assertEqual(data["source"], "LBS")
        self.assertEqual(data["longitude"], 120.654321)
        self.assertEqual(self.FakeLBS.last_timeout, self.api.config.LBS_TIMEOUT_MS)


if __name__ == "__main__":
    unittest.main()
