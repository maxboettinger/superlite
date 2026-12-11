import json, os, subprocess, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden_case as gc  # noqa: E402

REQ = {"id": "small", "size": "small", "topic": "golden-small", "base": "b", "merge": "m", "issues": [], "test_cmd": "x", "hidden_tests": []}
PATCH = "diff --git a/tests/x.py b/tests/x.py\n--- a/tests/x.py\n+++ b/tests/x.py\n@@ -1 +1 @@\n-a\n+b\n"


def put(root, **over):
    d = root / "bench" / "golden" / "small"; d.mkdir(parents=True, exist_ok=True)
    (d / "case.json").write_text(json.dumps({**REQ, **over}), encoding="utf-8")
    return d


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_load_accepts_base_patch(tmp_path):
    assert gc.load(put(tmp_path, base_patch=PATCH))["base_patch"] == PATCH


@pytest.mark.parametrize("bad", [7, "", "no diff here", "diff --git a/../x b/../x\n", "diff --git a//etc/x b//etc/x\n"])
def test_load_refuses_bad_base_patch(tmp_path, bad):
    with pytest.raises(gc.CaseError, match="base_patch"):
        gc.load(put(tmp_path, base_patch=bad))


def test_private_text_scans_base_patch():
    case = {**REQ, "base_patch": "diff --git a/x b/x\n+/Users/someone/x\n"}
    other = {**REQ, "issues": [{"number": 1, "title": "t", "body": "/Users/someone/x"}]}
    assert gc.private_text(case) is not None and gc.private_text(case) == gc.private_text(other)


def _repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "flag.txt").write_text("old\n")
    git(tmp_path, "add", "."); git(tmp_path, "commit", "-q", "-m", "base"); base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "feat.py").write_text("X = 1\n")
    git(tmp_path, "add", "."); git(tmp_path, "commit", "-q", "-m", "merge"); merge = git(tmp_path, "rev-parse", "HEAD")
    hidden = "from pathlib import Path\n\n\ndef test_it():\n    import feat\n    assert Path('flag.txt').read_text() == 'new\\n'\n"
    case = {**REQ, "base": base, "merge": merge, "test_cmd": f"{sys.executable} -m pytest -q -p no:cacheprovider",
            "hidden_tests": [{"path": "tests/test_h.py", "text": hidden}]}
    return base, case


def test_verify_applies_base_patch(tmp_path):
    base, case = _repo(tmp_path)
    patch = "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-old\n+new\n"
    assert gc.verify(tmp_path, {**case, "base_patch": patch}) == {"base_fails": True, "merge_passes": True}
    assert gc.verify(tmp_path, case)["merge_passes"] is False


def test_verify_refuses_a_patch_that_does_not_apply(tmp_path):
    base, case = _repo(tmp_path)
    patch = "diff --git a/nope.txt b/nope.txt\n--- a/nope.txt\n+++ b/nope.txt\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(gc.CaseError, match=f"^base_patch does not apply at {base}"):
        gc.verify(tmp_path, {**case, "base_patch": patch})


def _hdr(p, q=None):
    q = q or p
    return f"diff --git a/{p} b/{q}\n--- a/{p}\n+++ b/{q}\n@@ -1 +1 @@\n-a\n+b\n"


@pytest.mark.parametrize("bad", [
    PATCH + 'diff --git "a/../x" "b/../x"\n',
    'diff --git "a/x.py" "b/x.py"\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n',
    "diff --git a/x.py b/y.py\n--- a/x.py\n+++ b/y.py\n@@ -1 +1 @@\n-a\n+b\n",
])
def test_load_refuses_mixed_quoted_and_renamed_headers(tmp_path, bad):
    with pytest.raises(gc.CaseError, match="base_patch"):
        gc.load(put(tmp_path, base_patch=bad))
    p = _hdr("dir with space/x.py")
    assert gc.load(put(tmp_path, base_patch=p))["base_patch"] == p


def test_passes_applies_the_patch_at_the_base(tmp_path):
    base, case = _repo(tmp_path)
    case["hidden_tests"] = [{"path": "tests/test_h.py", "text": "from pathlib import Path\n\n\ndef test_it():\n    assert Path('flag.txt').read_text() == 'new\\n'\n"}]
    patch = "diff --git a/flag.txt b/flag.txt\n--- a/flag.txt\n+++ b/flag.txt\n@@ -1 +1 @@\n-old\n+new\n"
    assert gc._passes(tmp_path, base, {**case, "base_patch": patch}) is True
    assert gc._passes(tmp_path, base, case) is False
