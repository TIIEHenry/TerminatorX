"""Exercise the real TerminatorX map without opening a display.

Lookup coverage for TX-01, TX-02, TX-05, TX-06, TX-13 and TX-14. Product behaviour
is verified separately by the tests linked from each capability.
"""

import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


def lookup(option, value):
    result = subprocess.run(
        [sys.executable, "scripts/wiki/wiki.py", "map", "--root", ".", "--json",
         f"{option}={value}"],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    if result.returncode:
        raise AssertionError(result.stderr or result.stdout)
    return {item["id"]: item for item in json.loads(result.stdout)["matches"]}


class CapabilityQueries(unittest.TestCase):
    def test_task_finds_reuse_points(self):
        cases = [
            ("上次布局", "restore-on-launch", {
                "session.py": {"launch_is_plain", "launch_wants_restore"},
            }),
            ("--config-json", "exclude-explicit-windows", {
                "session.py": {"is_explicit_launch", "SessionManager.exclude_windows"},
            }),
            ("空会话", "retain-locked-tabs", {
                "session.py": {"plain_launch_action", "layout_after_exit_policy", "retain_locked_tabs"},
            }),
            ("重复弹窗", "confirm-close", {
                "container.py": {"Container.construct_confirm_close"},
                "close_confirm.py": {"request_close_terminal", "construct_confirm_close_with_processes"},
            }),
            ("内存泄漏", "release-closed-resources", {
                "terminal.py": {"Terminal.close"},
                "plugin.py": {"PluginRegistry.detach_terminal", "PluginRegistry.detach_window"},
                "scrollback.py": {"ScrollbackCache.on_terminal_close"},
            }),
            ("遍历", "logical-layout-parent", {
                "util.py": {"logical_parent", "enumerate_descendants"},
            }),
            ("误缩字", "select-font-tier", {
                "autofont.py": {"keeps_full_size", "select_font_tier"},
                "terminal.py": {"_auto_font_before_allocate"},
            }),
            ("自动分割", "guard-auto-split", {
                "container.py": {"split_auto", "_auto_split_too_small", "_auto_split_child_cells"},
            }),
        ]
        for term, capability, expected in cases:
            with self.subTest(search=term):
                matches = lookup("--search", term)
                self.assertIn(capability, matches)
                refs = matches[capability]["implementations"]
                for filename, required in expected.items():
                    labels = {ref["label"] for ref in refs if ref["path"] == "terminatorlib/" + filename}
                    missing = required - labels
                    self.assertFalse(missing, f"Missing in {filename}: {sorted(missing)}")

    def test_container_changes_affect_both_close_and_split(self):
        matches = lookup("--file", "terminatorlib/container.py")
        self.assertIn("confirm-close", matches)
        self.assertIn("guard-auto-split", matches)

    def test_close_acceptance_ids(self):
        for number in ("TX-02.1", "TX-02.2", "TX-02.3"):
            with self.subTest(requirement=number):
                matches = lookup("--search", number)
                self.assertIn("confirm-close", matches)
                self.assertIn(number, {ref["id"] for ref in matches["confirm-close"]["requirements"]})


if __name__ == "__main__":
    unittest.main()
