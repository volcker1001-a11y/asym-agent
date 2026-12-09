from __future__ import annotations

import tempfile
from pathlib import Path

from asym_agent.verification.post_write_check import run_post_write_verification


def _make_ws(with_suite: str | None) -> tempfile.TemporaryDirectory:
    td = tempfile.TemporaryDirectory()
    ws = Path(td.name)
    if with_suite is not None:
        tests = ws / "tests"
        tests.mkdir()
        body = "def test_ok():\n    assert True\n" if with_suite == "pass" else "def test_bad():\n    assert False\n"
        (tests / "test_sample.py").write_text(body, encoding="utf-8")
    return td


def test_verification_passing_suite():
    with _make_ws("pass") as ws:
        res = run_post_write_verification(Path(ws))
        assert res["status"] == "success"
        assert res["returncode"] == 0
        assert res["validation_type"] == "test_suite"


def test_verification_failing_suite():
    with _make_ws("fail") as ws:
        res = run_post_write_verification(Path(ws))
        assert res["status"] == "failure"
        assert res["returncode"] != 0


def test_verification_skipped_without_suite():
    with _make_ws(None) as ws:
        res = run_post_write_verification(Path(ws))
        assert res["status"] == "skipped"
