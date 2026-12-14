"""Simulators come from Simlock: the checker leases one and releases it, the ledger holds lease ids."""
import json
import re
import sys
from pathlib import Path

import pytest

from superlite.backlog import brief as backlog_brief
from superlite.backlog import shipped as backlog_shipped
from superlite.fleet import lead as fleet_lead
from superlite.gitops import trees

ROOT = Path(__file__).resolve().parents[2]
NOTE = "~/github/max-core/environment/simlock.md"
PLATFORM_NAME = "sl-check-watchOS-"
RAW = re.compile(r"(?<!simlock )simctl`?\s+(?:or\s+)?`?(create|clone|boot|erase)\b")
LEASE_A, LEASE_B = "lse_7cf7c909-6212-4502-b68b-aed6bb03e7cd", "lse_00000000-0000-4000-8000-00000000000b"
UDID = "4F1A2B3C-0000-4000-8000-00000000000A"
TEXT_FILES = ("agents", "skills", "docs/simulator-limits.md", "docs/tools.md", "docs/fleet.md", "src")

STAND_IN = '''import json, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "simlock.log", "a") as f:
    f.write(" ".join(args) + "\\n")
held = here / "leases.json"
ids = json.loads(held.read_text())
if args == ["list", "--leases"]:
    if (here / "list_fail").exists():
        sys.stderr.write('{"error":{"code":"DAEMON_DOWN","message":"no daemon"}}\\n'); sys.exit(1)
    print(json.dumps([{"id": i} for i in ids])); sys.exit(0)
if args[0] == "release":
    if (here / "release_fail").exists():
        sys.stderr.write('{"error":{"code":"FORBIDDEN","message":"not your lease"}}\\n'); sys.exit(1)
    if args[1] not in ids:
        sys.stderr.write(json.dumps({"error": {"code": "UNKNOWN_LEASE", "message": "Unknown lease: " + args[1]}}) + "\\n"); sys.exit(1)
    ids.remove(args[1]); held.write_text(json.dumps(ids))
    print(json.dumps({"leaseId": args[1]})); sys.exit(0)
sys.exit(64)
'''


class Lock:
    def __init__(self, path: Path):
        self.path, self.worktree = path, path / "wt"

    def hold(self, *ids):
        (self.path / "leases.json").write_text(json.dumps(list(ids)))

    def held(self):
        return json.loads((self.path / "leases.json").read_text())

    def ledger(self, text):
        (self.worktree / ".superlite" / "simulators.txt").write_text(text)

    def log(self, name="simlock.log"):
        p = self.path / name
        return p.read_text().splitlines() if p.exists() else []


@pytest.fixture
def lock(tmp_path, monkeypatch):
    (tmp_path / "simlock.py").write_text(STAND_IN)
    (tmp_path / "simctl.py").write_text("import sys\nfrom pathlib import Path\n"
                                        "open(Path(__file__).parent / 'simctl.log', 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                                        "d = Path(__file__).parent / 'devices.json'\n"
                                        "print(d.read_text() if d.exists() else '{\"devices\": {}}')\n")
    monkeypatch.setenv("SUPERLITE_SIMLOCK", f"{sys.executable} {tmp_path / 'simlock.py'}")
    monkeypatch.setenv("SUPERLITE_SIMCTL", f"{sys.executable} {tmp_path / 'simctl.py'}")
    (tmp_path / "wt" / ".superlite").mkdir(parents=True)
    lk = Lock(tmp_path)
    lk.hold()
    return lk


def texts():
    for name in TEXT_FILES:
        p = ROOT / name
        for f in ([p] if p.is_file() else sorted(x for x in p.rglob("*") if x.suffix in (".md", ".py"))):
            yield f, f.read_text(encoding="utf-8")


def section(name):
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, name
    return m.group(1)


def sim_line(text):
    lines = [x for x in text.splitlines() if x.startswith("Simulators:")]
    assert len(lines) == 1, lines
    return lines[0]


# ---- no text tells an agent to create a device itself ----

def test_raw_pattern_knows_the_wrapped_form():
    assert RAW.search("run `xcrun simctl create <name>`") and RAW.search("(`xcrun simctl create` or `clone`)")
    assert RAW.search("xcrun simctl erase <udid>") and RAW.search("simctl boot X")
    assert not RAW.search("simlock simctl boot X") and not RAW.search("xcrun simctl list devices")


def test_no_text_names_raw_device_creation():
    bad = [f"{f.relative_to(ROOT)}:{n}" for f, t in texts() for n, line in enumerate(t.splitlines(), 1)
           if RAW.search(line) and PLATFORM_NAME not in line]
    assert bad == []


# ---- watchOS and visionOS: Simlock serves only iOS runtimes, so the checker keeps a device named after the platform ----

def platform_bullet():
    lines = [x for x in section("Simulators (iOS, iPadOS, watchOS, visionOS)").splitlines() if PLATFORM_NAME in x]
    assert len(lines) == 1, lines
    return lines[0]


def test_only_the_platform_bullet_names_raw_creation():
    hits = [f.relative_to(ROOT).as_posix() for f, t in texts() for line in t.splitlines() if RAW.search(line)]
    assert hits == ["agents/checker.md"]


def test_platform_device_is_named_after_its_platform():
    s = platform_bullet()
    for want in ("`sl-check-watchOS-<basename of ROOT>`", "`sl-check-visionOS-<basename of ROOT>`",
                 "`xcrun simctl create <that name> <device type> <runtime id>`", "`xcrun simctl bootstatus <that name> -b`",
                 "by that name, never by its UDID", NOTE, "append the name as one line to `<ROOT>/.superlite/simulators.txt`",
                 "`<name> (kept)`"):
        assert want in s, want
    assert "<udid>" not in s
    for m in re.finditer(r"`xcrun simctl (\w+)([^`]*)`", s):
        assert m.group(1) == "list" or "<that name>" in m.group(2), m.group(0)


def test_limits_point_to_the_platform_rule():
    lim = (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")
    lines = [x for x in lim.splitlines() if "sl-check-watchOS-" in x]
    assert len(lines) == 1 and "sl-check-visionOS-" in lines[0] and NOTE in lines[0] and "`agents/checker.md`, Simulators" in lines[0]


def test_cleanup_deletes_a_platform_device_by_name(lock):
    name = "sl-check-watchOS-wt"
    (lock.path / "devices.json").write_text(json.dumps({"devices": {"rt": [{"udid": UDID, "name": name}, {"udid": UDID[:-1] + "B", "name": "iPhone 17"}]}}))
    lock.hold(LEASE_A)
    lock.ledger(f"{LEASE_A}\n{name}\n")
    assert trees.listed_simulators(lock.worktree) == [LEASE_A, name]
    assert trees.remove_simulators(lock.worktree) == ([LEASE_A, name], [], [])
    assert lock.log("simctl.log") == ["list devices -j", f"shutdown {UDID}", f"delete {UDID}"]


# ---- the checker leases and releases ----

def test_checker_leases_from_simlock():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    for want in ("`simlock lease --platform ios", "`lease.id`", "`device.address`",
                 "`simlock release <lease id>`", "`simlock simctl ", NOTE, "`simlock instructions`"):
        assert want in s, want
    assert "--label" not in s
    assert all("xcrun" not in x and "sl-check" not in x for x in s.splitlines() if PLATFORM_NAME not in x)


def test_checker_releases_on_every_ending():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "also when a check fails, is NOT REACHABLE or you report BLOCKED" in s
    assert "--detach --ttl 30m" in s and "`simlock lease renew <lease id>`" in s


def test_checker_lease_wait_is_shorter_than_the_bash_call():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "--detach --ttl 30m --timeout 60s`" in s and "its own Bash call with `timeout` 240000" in s
    assert "`QUEUE_TIMEOUT`" in s and "go on with the checks that need no simulator" in s


def test_checker_records_the_lease_at_once():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "append `lease.id` as one line to `<ROOT>/.superlite/simulators.txt` in your next command, before you use the device" in s


def test_checker_report_names_lease_ids():
    s = section("Report")
    assert "- Then `Simulators: <lease id> <model> (released|held), ...` or `Simulators: none`." in s
    assert "udid" not in s.lower()


# ---- the briefs record lease ids ----

def lead_brief():
    return fleet_lead.plan_brief("docs/plans/p.md", "/w", "/x/sl")


def test_brief_records_lease_ids():
    line = sim_line(lead_brief())
    assert "append the lease id of each lease you or a worker takes, as soon as Simlock grants it (a checker appends its own)," in line
    assert "a lease already released counts as gone" in line
    assert "as one line to /w/.superlite/simulators.txt" in line
    assert "`simlock lease`" in line and NOTE in line
    assert "copy this sentence into every worker brief" in line
    assert "UDID" not in line and "xcrun" not in line and not RAW.search(line)


def test_lead_brief_releases_before_done():
    assert "release each listed one (`simlock release <lease id>`) before you end your turn with DONE" in sim_line(lead_brief())


# ---- the cleanup releases the listed leases ----

def test_listed_lease_ids_are_kept_as_written(lock):
    lock.ledger(f"{LEASE_A} iPhone 17\n{LEASE_A}\n{UDID.lower()}\n")
    assert trees.listed_simulators(lock.worktree) == [LEASE_A, UDID]


def test_simlock_argv_override(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SIMLOCK", "py 'a b'")
    assert trees.simlock_argv() == ["py", "a b"]
    monkeypatch.delenv("SUPERLITE_SIMLOCK")
    assert trees.simlock_argv() == ["simlock"]


def test_cleanup_releases_each_listed_lease(lock):
    lock.hold(LEASE_A, "lse_other")
    lock.ledger(f"{LEASE_A} iPhone 17\n{LEASE_B}\n")
    assert trees.remove_simulators(lock.worktree) == ([LEASE_A], [LEASE_B], [])
    assert lock.held() == ["lse_other"]
    assert lock.log() == [f"release {LEASE_A}", f"release {LEASE_B}"]
    assert lock.log("simctl.log") == []


def test_failed_release_is_owed(lock):
    lock.hold(LEASE_A)
    lock.ledger(f"{LEASE_A}\n")
    (lock.path / "release_fail").write_text("1")
    assert trees.remove_simulators(lock.worktree) == ([], [], [{"sim": LEASE_A, "why": "release failed: FORBIDDEN"}])


def test_simlock_missing_program(lock, monkeypatch):
    lock.ledger(f"{LEASE_A}\n")
    monkeypatch.setenv("SUPERLITE_SIMLOCK", str(lock.path / "no-such-program"))
    removed, gone, owed = trees.remove_simulators(lock.worktree)
    assert removed == [] and gone == [] and owed[0]["sim"] == LEASE_A and owed[0]["why"].startswith("simlock not runnable: ")


def test_present_leases(lock):
    lock.hold(LEASE_A)
    assert trees.present_simulators([LEASE_A, LEASE_B]) == [LEASE_A]
    assert lock.log("simctl.log") == []
    (lock.path / "list_fail").write_text("1")
    assert trees.present_simulators([LEASE_A]) is None


def test_owed_line_names_the_release_command():
    line = backlog_shipped.simulators_owed_line("B1", [{"sim": LEASE_A, "why": "release failed: FORBIDDEN"}])
    assert line == (f"B1 simulators owed: {LEASE_A} (release failed: FORBIDDEN); release each with simlock release <lease id> "
                    "(a UDID: xcrun simctl delete <udid>), then sl backlog status")
