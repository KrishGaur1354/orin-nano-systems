import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import analyze
from markers import Markers
from scope import Scope


class Analysis(unittest.TestCase):
    def test_boost_released_on_marker_error(self):
        m = Markers()
        transitions = []
        m._set_boost = transitions.append
        def fail(*args):
            raise OSError("disk full")
        m._mark = fail
        with self.assertRaises(OSError):
            with m.window():
                self.fail("marker failed before workload")
        self.assertEqual(transitions, [True, False])

    def test_board_recording(self):
        s = Scope(.05)
        path = ROOT / "test/wafer.csv"
        with path.open() as f:
            for row in csv.DictReader(f):
                s.feed(row)
        self.assertEqual(s.count, 213)
        self.assertEqual(s.gaps, 0)
        self.assertEqual(len(s.rails["VDD_IN"]), 66)
        self.assertAlmostEqual(s.energy["VDD_IN"], 121.3736, places=3)
        t, p = analyze.load_samples(path, "VDD_IN")
        self.assertAlmostEqual(analyze.energy_j(t, p, t[0], t[-1]), s.energy["VDD_IN"])
        self.assertIn("VDD_SOC", s.lines("REPLAY", 2)[8])

    def test_interpolation(self):
        self.assertAlmostEqual(analyze.energy_j([0, 1, 3], [0, 1000, 3000], .5, 2), 1.875)
        for a, b in [(-1, 1), (0, 4), (1, 1)]:
            with self.assertRaises(ValueError):
                analyze.energy_j([0, 3], [0, 3000], a, b)

    def test_gaps_and_invalid_samples(self):
        s = Scope(.05)
        for t in [0, .05, .3]:
            s.feed({"t_mono_s": t, "rail_mW": "5000"})
        self.assertEqual(s.gaps, 1)
        for t, mw in [(.3, "5"), (.2, "3"), (.4, ""), (.5, "nan"), (.6, "-1")]:
            with self.assertRaises(ValueError):
                s.feed({"t_mono_s": t, "rail_mW": mw})

    def test_marker_pairing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "markers"
            for text in ["1 end x", "1 begin x", "1 begin x\n2 begin x\n3 end x",
                         "2 begin x\n1 end x"]:
                path.write_text(text)
                with self.assertRaises(ValueError):
                    analyze.load_windows(path)


@unittest.skipUnless(sys.platform.startswith("linux"), "jpower uses Linux sysfs")
class Sampler(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hw = self.root / "sys/class/hwmon/hwmon1"
        self.hw.mkdir(parents=True)
        for name, value in {"name": "ina3221", "in1_input": "5000",
                            "curr1_input": "1000", "in1_label": "VDD_IN"}.items():
            (self.hw / name).write_text(value + "\n")

    def sample(self, *args):
        return subprocess.run([ROOT / "sampler/jpower", "-i", "5", *args],
                              env=dict(os.environ, JPOWER_SYSFS_ROOT=str(self.root)),
                              # LeakSanitizer can spend several seconds scanning aarch64 at exit.
                              capture_output=True, text=True, timeout=30)

    def test_energy_idle_and_child(self):
        p = self.sample("--idle", ".02", "-d", ".05", "-o", "/dev/stdout")
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stderr)
        rail = data["rails"]["VDD_IN"]
        self.assertAlmostEqual(rail["energy_j"], 5 * data["duration_s"], delta=.0004)
        self.assertEqual(rail["energy_above_idle_j"], 0)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(p.stdout)))), data["samples"])
        self.assertEqual(self.sample("--", "sh", "-c", "exit 7").returncode, 7)

    def test_bad_reads_do_not_become_zero(self):
        for value in ("", "garbage", "15x", "-1", "9"*90):
            (self.hw / "curr1_input").write_text(value)
            p = self.sample("-d", ".02")
            self.assertEqual(p.returncode, 1)
            rail = json.loads(p.stderr)["rails"]["VDD_IN"]
            self.assertIsNone(rail["energy_j"])
            self.assertGreater(rail["invalid_samples"], 0)

    def test_bad_arguments_and_write_errors(self):
        for arg in ("0", "-1", "nan", "1s", "inf"):
            self.assertEqual(self.sample("-d", arg).returncode, 2)
        self.assertEqual(self.sample("-d", ".02", "-s", "/dev/full").returncode, 1)
        self.assertEqual(self.sample("-d", ".02", "-o", "/dev/full").returncode, 1)


if __name__ == "__main__":
    unittest.main()
