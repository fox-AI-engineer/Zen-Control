"""Exercise thermal decisions without writing to hardware."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "usr_local_bin"))
import zenhd


class QuietModeTests(unittest.TestCase):
    def governor(self, cpu, gpu):
        gov = zenhd.Governor({"quiet": zenhd.QUIET_CURVE}, None)
        gov.cpu_temp = lambda: cpu
        gov.gpu_temp = lambda: gpu
        return gov

    def test_quiet_is_quieter_at_idle_and_full_at_high_temperature(self):
        gov = self.governor(45, 40)
        with patch.object(gov, "_set_pwm_both") as write:
            for _ in range(30):
                gov._set_pwm_quiet(45, 40)
            self.assertEqual(write.call_args.args[0], 51)
            gov._set_pwm_quiet(90, 40)
            self.assertEqual(write.call_args.args[0], 255)

    def test_missing_cpu_sensor_forces_full_cooling(self):
        gov = self.governor(None, None)
        with patch.object(gov, "_set_pwm_both") as write:
            gov._set_pwm_quiet(None, None)
            write.assert_called_once_with(255)

    def test_quiet_cannot_bypass_watchdog(self):
        gov = self.governor(96, 60)
        with patch.object(zenhd.os.path, "exists", side_effect=lambda p: p == zenhd.QUIETF), \
             patch.object(zenhd, "profile", return_value="quiet"), \
             patch.object(zenhd, "set_profile"), \
             patch.object(gov, "_set_pwm_both") as write:
            gov.step(100)
            self.assertTrue(gov.forced)
            write.assert_called_once_with(255)

    def test_quiet_is_selected_and_cooling_increases_with_temperature(self):
        gov = self.governor(65, 55)
        with patch.object(zenhd.os.path, "exists", side_effect=lambda p: p == zenhd.QUIETF), \
             patch.object(zenhd, "profile", return_value=None), \
             patch.object(zenhd, "set_profile") as profile, \
             patch.object(gov, "_set_pwm_quiet") as write:
            gov.step(100)
            profile.assert_called_with("quiet")
            write.assert_called_once_with(65, 55)


if __name__ == "__main__":
    unittest.main()
