# -*- coding: utf-8 -*-
import unittest
from unittest import mock

from d2pt import autoupdate


class AutoUpdateTests(unittest.TestCase):
    def test_valid_time(self):
        self.assertEqual(autoupdate.valid_time("9:05"), "09:05")
        self.assertEqual(autoupdate.valid_time("23:59"), "23:59")
        self.assertIsNone(autoupdate.valid_time("24:00"))
        self.assertIsNone(autoupdate.valid_time("noon"))

    def test_schtasks_command_is_quoted(self):
        with mock.patch.object(autoupdate, "launch_command",
                               return_value=[r"C:\Program Files\Python\pythonw.exe", r"D:\My Grids\script.py", "--auto"]):
            args = autoupdate.schtasks_create_args("12:00")
        self.assertEqual(args[:4], ["schtasks", "/Create", "/TN", autoupdate.TASK_NAME])
        tr = args[args.index("/TR") + 1]
        self.assertIn('"C:\\Program Files\\Python\\pythonw.exe"', tr)
        self.assertIn('"D:\\My Grids\\script.py"', tr)
        self.assertTrue(tr.endswith("--auto"))
        self.assertEqual(args[args.index("/ST") + 1], "12:00")

    def test_startup_script_escapes_quotes(self):
        with mock.patch.object(autoupdate, "launch_command", return_value=[r"C:\a b\pythonw.exe", "--auto"]):
            text = autoupdate.startup_script_text()
        self.assertIn('""C:\\a b\\pythonw.exe""', text)
        self.assertIn(", 0, False", text)

    def test_not_supported_outside_windows(self):
        with mock.patch.object(autoupdate, "is_supported", return_value=False):
            with self.assertRaises(RuntimeError):
                autoupdate.apply("daily", "12:00")


if __name__ == "__main__":
    unittest.main()
