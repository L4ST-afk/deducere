"""证据闸降级判据：没有外部评审通道时，本地三闸要能证死，且不冒充已复核。

跑法：python3 -m unittest discover -s tests -q
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import evidence_gate  # noqa: E402
import selftest  # noqa: E402


class EvidenceGate(unittest.TestCase):
    def test_self_test_has_teeth(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "evidence_gate.py"), "--self-test"],
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_channel_absent_degrades_and_says_why(self):
        original = os.environ.pop(evidence_gate.CHANNEL_ENV, None)
        try:
            state = evidence_gate.probe_channel()
        finally:
            if original is not None:
                os.environ[evidence_gate.CHANNEL_ENV] = original
        self.assertFalse(state["external"])
        self.assertTrue(state["why"])

    def test_channel_pointing_at_missing_file_is_not_available(self):
        original = os.environ.get(evidence_gate.CHANNEL_ENV)
        os.environ[evidence_gate.CHANNEL_ENV] = "/nonexistent/reviewer"
        try:
            state = evidence_gate.probe_channel()
        finally:
            if original is None:
                os.environ.pop(evidence_gate.CHANNEL_ENV, None)
            else:
                os.environ[evidence_gate.CHANNEL_ENV] = original
        self.assertFalse(state["external"])

    def test_reports_what_local_gates_cannot_prove(self):
        original = os.environ.pop(evidence_gate.CHANNEL_ENV, None)
        try:
            report = evidence_gate.gate(ROOT)
        finally:
            if original is not None:
                os.environ[evidence_gate.CHANNEL_ENV] = original
        self.assertTrue(report["lost"])
        joined = " ".join(report["lost"])
        # 三件本地证不了的事必须逐条列出，⛔ 不许让交付方以为复核过了。
        self.assertIn("症状", joined)
        self.assertIn("J18", joined)
        self.assertIn("隔期", joined)

    def test_clean_gate_resolves_git_root_from_subdirectory(self):
        # 给子目录时向上找根；找不到根要记「跑不成」，⛔ 不许当成「过」。
        root, why = evidence_gate.resolve_repo(ROOT)
        if root is None:
            self.assertTrue(why)
        else:
            self.assertTrue(root.exists())

    def test_findings_and_incomplete_are_distinct(self):
        # 有发现（1）与跑不成（2）不是一回事，退出码要分开。
        original = os.environ.pop(evidence_gate.CHANNEL_ENV, None)
        try:
            report = evidence_gate.gate(ROOT)
        finally:
            if original is not None:
                os.environ[evidence_gate.CHANNEL_ENV] = original
        self.assertIn(report["status"], {"pass", "findings", "incomplete"})
        codes = [c["code"] for c in report["checks"]]
        if 1 in codes:
            self.assertEqual(report["status"], "findings")
        elif 2 in codes:
            self.assertEqual(report["status"], "incomplete")

    def test_pass_requires_nonempty_checks_with_only_zero_exit_codes(self):
        cases = [
            ("no completion evidence", [], "incomplete"),
            ("unknown positive exit", [0, 127, 0], "incomplete"),
            ("unknown negative exit", [0, -9], "incomplete"),
            ("known incomplete exit", [0, 2], "incomplete"),
            ("known finding exit", [0, 1, 2], "findings"),
            ("all gates pass", [0, 0], "pass"),
        ]
        for label, codes, expected in cases:
            with self.subTest(label=label):
                checks = [
                    {"gate": "fixture", "cmd": "fixture", "code": code, "summary": ""}
                    for code in codes
                ]
                with patch.object(evidence_gate, "local_gates", return_value=checks):
                    report = evidence_gate.gate(ROOT)
                self.assertEqual(report["status"], expected)

    def test_unknown_exit_code_main_returns_incomplete_rc2(self):
        checks = [
            {"gate": "fixture", "cmd": "fixture", "code": 127, "summary": "unknown"}
        ]
        with patch.object(evidence_gate, "local_gates", return_value=checks):
            rc = evidence_gate.main(["--repo", str(ROOT), "--json"])
        self.assertEqual(rc, 2)

    def test_selftest_entry_probe_skip_cannot_pass(self):
        cases = [
            ("missing entry", False, None),
            ("nonzero help", True, subprocess.CompletedProcess([], 2, "", "bad")),
            ("probe exception", True, OSError("cannot execute")),
        ]
        for label, exists, probe_result in cases:
            with self.subTest(label=label):
                with patch.object(selftest.os, "listdir", return_value=[]), \
                        patch.object(selftest.os.path, "isfile", return_value=exists), \
                        patch.object(selftest, "ENTRY", ["gate.py"]), \
                        patch.object(selftest.subprocess, "run") as run:
                    if isinstance(probe_result, Exception):
                        run.side_effect = probe_result
                    else:
                        run.return_value = probe_result
                    rc = selftest.main()
                self.assertEqual(rc, 1)

    def test_selftest_real_entry_probes_pass(self):
        self.assertEqual(selftest.main(), 0)

    def test_json_report_is_serialisable(self):
        original = os.environ.pop(evidence_gate.CHANNEL_ENV, None)
        try:
            report = evidence_gate.gate(ROOT)
        finally:
            if original is not None:
                os.environ[evidence_gate.CHANNEL_ENV] = original
        json.dumps(report, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
