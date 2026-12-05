"""linuwu_sense actuation: writes only on change, restore hands fans back to firmware."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "usr_local_bin"))
import zenhd


class LinuwuTests(unittest.TestCase):
    def setUp(self):
        zenhd._fan_last = None
        self.writes = []
        self.prof = "balanced"
        def wr(p, v):
            self.writes.append((p, v))
            if p == zenhd.PP:
                self.prof = v
            return True
        self.patches = [patch.object(zenhd, "wr", side_effect=wr),
                        patch.object(zenhd, "profile", side_effect=lambda: self.prof),
                        patch.object(zenhd, "choices", return_value=list(zenhd.PROFS))]
        for x in self.patches:
            x.start()

    def tearDown(self):
        for x in self.patches:
            x.stop()

    def test_fan_speed_format_and_written_once(self):
        zenhd.set_fans(60, 60)
        zenhd.set_fans(60, 60)
        self.assertEqual(self.writes, [(zenhd.FAN, "60,60")])

    def test_profile_written_only_on_change(self):
        zenhd.set_profile("balanced")
        self.assertEqual(self.writes, [])
        zenhd.set_profile("quiet")
        self.assertEqual(self.writes, [(zenhd.PP, "quiet")])

    def test_profile_change_forces_fan_rewrite(self):
        zenhd.set_fans(60, 60)
        zenhd.set_profile("quiet")          # linuwu_sense resets fans to auto here
        zenhd.set_fans(60, 60)
        self.assertEqual(self.writes[-1], (zenhd.FAN, "60,60"))
        self.assertEqual(len(self.writes), 3)

    def test_restore_balanced_and_firmware_auto(self):
        self.prof = "performance"
        zenhd.set_fans(100, 100)
        zenhd.restore()
        self.assertIn((zenhd.PP, "balanced"), self.writes)
        self.assertEqual(self.writes[-1], (zenhd.FAN, "0,0"))


if __name__ == "__main__":
    unittest.main()
