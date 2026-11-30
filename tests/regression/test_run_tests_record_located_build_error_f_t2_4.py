"""A record run that ends in a located xcsift build error keeps the old references in the run root (#1176; F-T2-4)."""
from __future__ import annotations

from test_run_tests_record_1176 import FAST, ref, rec, setup, summary

BUILD_ERROR = f'''
import json, os, sys
print(json.dumps({{"status": "failed", "errors": [{{"file": os.path.abspath("{FAST}"), "message": "missing arguments", "line": 1}}],
                  "summary": {{"errors": 1, "linker_errors": 0, "failed_tests": 0, "warnings": 0}}}}, indent=1))
sys.exit(1)
'''


def test_located_build_error_drops_no_reference(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / ".superlite" / "rec.py").write_text(BUILD_ERROR, encoding="utf-8")
    cp = rec(tmp_path, plan, "--fast", FAST)
    data = summary(tmp_path)
    assert data["failures"][0].startswith(f"{FAST}::build error:"), cp.both
    assert ref(tmp_path, "testOld.1.png").exists() and ref(tmp_path, "testCard.1.png").exists(), cp.both
    assert data["references"]["removed"] == [], cp.both
    assert cp.returncode == 1, cp.both
