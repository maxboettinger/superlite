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
SIMULATOR_INSTRUCTIONS = (
    ("agents/checker.md", ""),
    ("skills/subagent-driven-development/fleet.md", "- Checker: `--role checker`"),
    ("skills/subagent-driven-development/backlog.md", "- Simulators:"),
    ("skills/subagent-driven-development/SKILL.md", "Green: freeze."),
)

STAND_IN = '''import json, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "simlock.log", "a") as f:
    f.write(" ".join(args) + "\\n")
held = here / "leases.json"
ids = json.loads(held.read_text())
runs = json.loads((here / "runs.json").read_text()) if (here / "runs.json").exists() else {}
if args == ["list", "--requests"]:
    if (here / "requests_fail").exists():
        sys.stderr.write('{"error":{"code":"DAEMON_DOWN","message":"no daemon"}}\\n'); sys.exit(1)
    requests = here / "requests.txt"
    print(requests.read_text() if requests.exists() else "No requests are waiting.")
    if (here / "grant_on_requests").exists():
        held.write_text(json.dumps(list(runs)))
    sys.exit(0)
if args == ["list", "--leases"]:
    if (here / "list_fail").exists():
        sys.stderr.write('{"error":{"code":"DAEMON_DOWN","message":"no daemon"}}\\n'); sys.exit(1)
    if (here / "malformed_leases").exists():
        print("{}"); sys.exit(0)
    print(json.dumps([{"id": i, **({"runId": runs[i]} if i in runs else {})} for i in ids])); sys.exit(0)
if args[0] == "release":
    if (here / "release_fail").exists():
        print(json.dumps({"error": {"code": (here / "release_fail").read_text(), "message": "release failed"}}), file=sys.stderr); sys.exit(1)
    if args[1] == "--run":
        if (here / "release_run_fail").exists():
            print(json.dumps({"error": {"code": "FORBIDDEN", "message": "release failed"}}), file=sys.stderr); sys.exit(1)
        mine = [i for i in ids if runs.get(i) == args[2]]
        held.write_text(json.dumps([i for i in ids if i not in mine]))
        print(json.dumps({"leaseIds": mine, "requestIds": ["req_1"] if (here / "queued").exists() else []})); sys.exit(0)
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


def raw_simulator_instructions(root):
    hits = []
    for path, prefix in SIMULATOR_INSTRUCTIONS:
        lines = (root / path).read_text(encoding="utf-8").splitlines()
        hits.extend(f"{path}:{n}" for n, line in enumerate(lines, 1) if line.startswith(prefix) and RAW.search(line))
    return hits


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

def test_raw_pattern_knows_the_wrapped_forms():
    assert RAW.search("run `xcrun simctl create <name>`") and RAW.search("(`xcrun simctl create` or `clone`)")
    assert RAW.search("xcrun simctl erase <udid>") and RAW.search("simctl boot X")
    assert not RAW.search("simlock simctl boot X") and not RAW.search("xcrun simctl list devices")
    assert not RAW.search("simctl-watch boot X") and not RAW.search("`<simctl-watch> erase <that name>`")


def test_raw_scan_checks_simulator_instructions_instead_of_unrelated_prose(tmp_path):
    for path, prefix in SIMULATOR_INSTRUCTIONS:
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        non_instruction = "Unrelated example: xcrun simctl create.\n" if prefix else "Other checker rules.\n"
        file.write_text(f"{non_instruction}{prefix} Run xcrun simctl boot <name>.\n")
    assert raw_simulator_instructions(tmp_path) == [f"{path}:2" for path, _ in SIMULATOR_INSTRUCTIONS]


def test_simulator_instructions_have_no_raw_device_commands():
    assert raw_simulator_instructions(ROOT) == []
    batch = backlog_brief.lead_brief({"id": "B1"}, {"repo": "o/r", "sl": "/x/sl", "backlog_md": "/x/backlog.md"})
    for brief in (lead_brief(), batch):
        assert not RAW.search(sim_line(brief))


# ---- watchOS and visionOS: Simlock serves only iOS runtimes, so the checker goes through max-core's simctl-watch ----

class Watch:
    STAND_IN = """import json, sys
from pathlib import Path
here = Path(__file__).parent
with open(here / "watch.log", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
names = json.loads((here / "watch.json").read_text())
verb, name = sys.argv[1], sys.argv[2]
fail = (here / "watch_fail").read_text() if (here / "watch_fail").exists() else ""
if verb == "delete" and fail:
    sys.stderr.write(json.dumps({"schema_version": 1, "error": fail, "message": "no"}) + "\\n"); sys.exit(2 if fail != "simctl" else 149)
if name not in names:
    sys.stderr.write(json.dumps({"schema_version": 1, "error": "not_found", "message": repr(name) + " matches no device"}) + "\\n"); sys.exit(2)
if verb == "delete":
    names.remove(name); (here / "watch.json").write_text(json.dumps(names))
print(json.dumps({"schema_version": 1, "verb": verb, "udid": "U", "name": name})); sys.exit(0)
"""

    def __init__(self, lock, monkeypatch, *names):
        self.path = lock.path
        (self.path / "watch.py").write_text(self.STAND_IN)
        (self.path / "watch.json").write_text(json.dumps(list(names)))
        launcher = self.path / "simctl-watch"
        launcher.write_text(f"#!/bin/sh\nexec {sys.executable} {self.path / 'watch.py'} \"$@\"\n")
        launcher.chmod(0o755)
        monkeypatch.setenv("SUPERLITE_SIMCTL_WATCH", str(launcher))

    def names(self):
        return json.loads((self.path / "watch.json").read_text())


WATCH, VISION = "sl-check-watchOS-wt", "sl-check-visionOS-wt"


def platform_bullet():
    lines = [x for x in section("Simulators (iOS, iPadOS, watchOS, visionOS)").splitlines() if PLATFORM_NAME in x]
    assert len(lines) == 1, lines
    return lines[0]


def test_platform_device_goes_through_simctl_watch():
    s = platform_bullet()
    for want in ("`sl-check-watchOS-<basename of ROOT>`", "`sl-check-visionOS-<basename of ROOT>`", NOTE,
                 "`~/github/max-core/tools/simctl-watch`", "~/github/max-core/tools/simctl-watch.md",
                 "`<simctl-watch> ensure <that name> <device type> <runtime>`", "`<simctl-watch> erase <that name>`",
                 "`<simctl-watch> boot <that name>`", "`<simctl-watch> bootstatus <that name>`",
                 "`<simctl-watch> shutdown <that name>`", "`<name> (kept)`"):
        assert want in s, want
    assert set(re.findall(r"xcrun simctl (\w+)", s)) == {"install", "launch", "openurl", "io", "terminate"}
    assert " -b" not in s


def test_platform_name_is_recorded_before_the_device_exists():
    s = platform_bullet()
    assert s.index("First append that name as one line to `<ROOT>/.superlite/simulators.txt`") < s.index("<simctl-watch> ensure")


def test_checker_reports_missing_runtime_before_using_the_platform_device():
    rule = platform_bullet()
    guard, ensure = rule.split("`<simctl-watch> ensure", 1)
    assert "`Runtime:`" in guard
    assert "Setup error: the watchOS or visionOS checker brief must name an installed simulator runtime." in guard
    assert "skip all simulator commands for that target" in guard and "NOT REACHABLE" in guard
    assert "pass the `Runtime:` value as one argument" in ensure


def test_platform_device_is_recreated_when_it_does_not_match_the_brief():
    s = platform_bullet()
    assert 'Exit 2 with `"error": "mismatch"` on stderr' in s and "`<simctl-watch> delete <that name>`, then `ensure` again" in s
    assert "deviceTypeIdentifier" not in s


def test_platform_boot_retries_while_two_are_booted():
    s = platform_bullet()
    assert "Exit 75 from `boot` means two watchOS or visionOS simulators already run" in s
    assert "retry it every 30 s for at most 5 minutes" in s
    assert "still 75: each check that needs the device is NOT REACHABLE, naming that" in s


def test_limits_point_to_the_platform_rule():
    lim = (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")
    lines = [x for x in lim.splitlines() if "sl-check-watchOS-" in x]
    assert len(lines) == 1 and "sl-check-visionOS-" in lines[0] and NOTE in lines[0] and "`agents/checker.md`, Simulators" in lines[0]
    assert "simctl-watch" in lines[0]


def test_simctl_watch_argv_override(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SIMCTL_WATCH", "py 'a b'")
    assert trees.simctl_watch_argv() == ["py", "a b"]
    monkeypatch.delenv("SUPERLITE_SIMCTL_WATCH")
    assert trees.simctl_watch_argv() == [str(Path.home() / "github" / "max-core" / "tools" / "simctl-watch")]


def test_cleanup_deletes_platform_devices_through_simctl_watch(lock, monkeypatch):
    watch = Watch(lock, monkeypatch, WATCH, "sl-check-watchOS-other")
    lock.hold(LEASE_A)
    lock.ledger(f"{LEASE_A}\n{WATCH}\n{VISION}\n")
    assert trees.listed_simulators(lock.worktree) == [LEASE_A, WATCH, VISION]
    assert trees.remove_simulators(lock.worktree) == ([LEASE_A, WATCH], [VISION], [])
    assert watch.names() == ["sl-check-watchOS-other"]
    assert lock.log("watch.log") == [f"shutdown {WATCH}", f"delete {WATCH}", f"shutdown {VISION}", f"delete {VISION}"]
    assert lock.log("simctl.log") == []


@pytest.mark.parametrize("error, why", [("refused", "delete failed: refused"), ("ambiguous", "delete failed: ambiguous"), ("simctl", "delete failed: simctl")])
def test_failed_platform_delete_is_owed(lock, monkeypatch, error, why):
    watch = Watch(lock, monkeypatch, WATCH)
    (lock.path / "watch_fail").write_text(error)
    lock.ledger(f"{WATCH}\n")
    assert trees.remove_simulators(lock.worktree) == ([], [], [{"sim": WATCH, "why": why}])
    assert watch.names() == [WATCH]


def test_simctl_watch_missing_program(lock, monkeypatch):
    lock.ledger(f"{WATCH}\n")
    monkeypatch.setenv("SUPERLITE_SIMCTL_WATCH", str(lock.path / "no-such-program"))
    removed, gone, owed = trees.remove_simulators(lock.worktree)
    assert removed == [] and gone == [] and owed[0]["sim"] == WATCH and owed[0]["why"].startswith("simctl-watch not runnable: ")
    assert lock.log("simctl.log") == []


def test_other_names_keep_the_older_ledger_path(lock, monkeypatch):
    Watch(lock, monkeypatch)
    (lock.path / "devices.json").write_text(json.dumps({"devices": {"rt": [{"udid": UDID, "name": "sl-check-wt"}]}}))
    lock.ledger("sl-check-wt\n")
    assert trees.remove_simulators(lock.worktree) == (["sl-check-wt"], [], [])
    assert lock.log("simctl.log") == ["list devices -j", f"shutdown {UDID}", f"delete {UDID}"] and lock.log("watch.log") == []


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


def test_checker_releases_its_run_before_reporting_when_the_lease_id_never_arrived():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    line = next(x for x in s.splitlines() if "attempted a lease but got no lease ID" in x)
    assert "`simlock release --run <run id>` with your own run ID" in line
    assert "before your report" in line and "a failure, BLOCKED or NOT REACHABLE" in line
    assert "keep the run entry and report the error" in line


def test_checker_lease_wait_is_shorter_than_the_bash_call():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "--detach --ttl 30m --timeout 60s`" in s and "its own Bash call with `timeout` 240000" in s
    assert "`QUEUE_TIMEOUT`" in s and "go on with the checks that need no simulator" in s


def test_checker_records_the_lease_at_once():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "append `lease.id` as one line to `<ROOT>/.superlite/simulators.txt` in your next command, before you use the device" in s


def test_checker_report_names_leases_and_platform_devices():
    s = section("Report")
    assert "`<lease id> <model> (released|held)`" in s
    assert "`<name> (kept)`" in s and "`Simulators: none`" in s
    assert "udid" not in s.lower()


def test_checker_uses_the_simulator_commands_of_each_platform():
    ios = section("Simulators (iOS, iPadOS, watchOS, visionOS)").split("### iOS and iPadOS", 1)[1].split("###", 1)[0]
    watch = platform_bullet()
    assert "`simlock lease renew <lease id>`" in ios and "`simlock release <lease id>`" in ios
    assert "`simlock simctl terminate <udid> <bundle id>`" in ios
    assert all(f"`xcrun simctl {command}" in watch for command in ("launch ", "io ", "terminate "))
    assert "`simlock " not in watch
    common = section("Simulators (iOS, iPadOS, watchOS, visionOS)").split("###", 1)[0]
    assert "signed out and unpaired" in common and "terminate it using the target's platform command" in common
    assert "`simlock " not in common


# ---- the briefs record lease ids ----

def lead_brief():
    return fleet_lead.plan_brief("docs/plans/p.md", "/w", "/x/sl")


def test_brief_records_lease_ids():
    line = sim_line(lead_brief())
    assert "append each lease id as soon as Simlock grants it," in line and "(a checker appends its own)" in line
    assert "where one already gone counts as done" in line
    assert "as one line to /w/.superlite/simulators.txt" in line
    assert NOTE in line
    assert "copy this sentence into every worker brief" in line
    assert "UDID" not in line and not RAW.search(line)


def test_lead_brief_releases_before_done():
    assert "before you end your turn with DONE, release each listed lease (`simlock release <lease id>`)" in sim_line(lead_brief())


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
    (lock.path / "release_fail").write_text("FORBIDDEN")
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
                    "(run:<id>: simlock release --run <id>; sl-check-watchOS- or sl-check-visionOS-: ~/github/max-core/tools/simctl-watch delete <name>; another device: xcrun simctl delete <udid>), then sl backlog status")


# ---- a run id, recorded before the lease request, also releases a queued or booting request ----

RUN = "slrun-wt-1797238947"


def test_checker_scopes_each_lease_to_a_recorded_run():
    s = section("Simulators (iOS, iPadOS, watchOS, visionOS)")
    record = s.index("append `run:<run id> plan:<absolute PLAN>` as one line to `<ROOT>/.superlite/simulators.txt`")
    assert "this turn's `Simlock run:` value from your brief" in s
    assert "fresh UUID" in s and "`uuidgen`" in s and "`slrun-<uuid>`" in s
    assert record < s.index("`simlock lease --platform ios")
    assert "--run <run id> --detach --ttl 30m --timeout 60s`" in s


def test_listed_run_entry_is_its_first_word(lock):
    lock.ledger(f"run:{RUN} plan:/some checkout/docs/the plan.md\nrun:{RUN}\n{LEASE_A}\n")
    assert trees.listed_simulators(lock.worktree) == [f"run:{RUN}", LEASE_A]


def test_cleanup_releases_a_listed_run(lock):
    lock.hold(LEASE_A, LEASE_B)
    (lock.path / "runs.json").write_text(json.dumps({LEASE_A: RUN, LEASE_B: "other"}))
    lock.ledger(f"run:{RUN}\n{LEASE_A}\n")
    assert trees.present_simulators([f"run:{RUN}", "run:none", LEASE_A]) == [f"run:{RUN}", LEASE_A]
    assert trees.remove_simulators(lock.worktree) == ([f"run:{RUN}"], [LEASE_A], [])
    assert lock.held() == [LEASE_B]
    assert [call for call in lock.log() if call.startswith("release ")] == [f"release --run {RUN}"]
    assert lock.log("simctl.log") == []
    assert trees.remove_simulators(lock.worktree) == ([], [f"run:{RUN}", LEASE_A], [])
    assert lock.log()[-2:] == [f"release --run {RUN}", f"release {LEASE_A}"]


def test_cleanup_releases_run_before_a_lease_listed_earlier(lock):
    lock.hold(LEASE_A, LEASE_B)
    (lock.path / "runs.json").write_text(json.dumps({LEASE_A: RUN}))
    lock.ledger(f"{LEASE_A}\nrun:{RUN}\n{LEASE_B}\n")
    assert trees.remove_simulators(lock.worktree) == ([f"run:{RUN}", LEASE_B], [LEASE_A], [])
    assert lock.log() == [f"release --run {RUN}", f"release {LEASE_B}"]


def test_cleanup_keeps_failed_run_owed_and_releases_known_lease(lock):
    lock.hold(LEASE_A)
    (lock.path / "release_run_fail").touch()
    lock.ledger(f"run:{RUN}\n{LEASE_A}\n")
    assert trees.remove_simulators(lock.worktree) == ([LEASE_A], [], [{"sim": f"run:{RUN}", "why": "release failed: FORBIDDEN"}])
    assert lock.log() == [f"release --run {RUN}", f"release {LEASE_A}"]


def test_cleanup_counts_a_queued_request_of_a_run(lock):
    (lock.path / "queued").write_text("1")
    lock.ledger(f"run:{RUN}\n")
    assert trees.remove_simulators(lock.worktree) == ([f"run:{RUN}"], [], [])


@pytest.mark.parametrize("code", ["FORBIDDEN", "UNKNOWN_LEASE"])
def test_failed_run_release_is_owed(lock, code):
    lock.ledger(f"run:{RUN}\n")
    (lock.path / "release_fail").write_text(code)
    assert trees.remove_simulators(lock.worktree) == ([], [], [{"sim": f"run:{RUN}", "why": f"release failed: {code}"}])


@pytest.mark.parametrize("stage", ["queued at 1", "starting", "unrecognized response"])
def test_request_lookup_keeps_unattributed_runs(lock, stage):
    waiting = f"Request req_1: checker, ios class medium, {stage}, waiting 2s"
    (lock.path / "requests.txt").write_text(waiting if stage != "unrecognized response" else stage)
    assert trees.present_simulators([f"run:{RUN}", LEASE_A]) == [f"run:{RUN}"]


def test_request_becomes_a_lease_before_the_lookup_finishes(lock):
    (lock.path / "grant_on_requests").touch()
    (lock.path / "runs.json").write_text(json.dumps({LEASE_A: RUN}))
    assert trees.present_simulators([f"run:{RUN}"]) == [f"run:{RUN}"]
    assert lock.log() == ["list --requests", "list --leases"]


@pytest.mark.parametrize("failure", ["requests_fail", "list_fail", "malformed_leases"])
def test_run_lookup_failure_leaves_owed_entries_uncertain(lock, failure):
    (lock.path / failure).touch()
    assert trees.present_simulators([f"run:{RUN}"]) is None


# ---- fleet and lead texts point to the checker's platform rules ----

PLATFORM_RULES = "a checker follows the platform rules of agents/checker.md (Simulators)"


def test_lead_brief_points_to_the_platform_rules():
    line = sim_line(lead_brief())
    assert PLATFORM_RULES in line and "each run id and each watchOS or visionOS device name before its first use" in line
    assert "in each watchOS or visionOS checker brief, give a `Runtime:` line with an installed simulator runtime ID or name" in line
    assert "on the Mac where the checker will run" in line
    assert "and never create, clone, boot or erase one yourself" not in line
    assert "(`simlock release --run <run id>`)" in line and "delete each listed device (`~/github/max-core/tools/simctl-watch delete <name>`)" in line


def test_fleet_bullet_names_freeze_for_leases_and_devices():
    lines = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8").splitlines()
    s = next(x for x in lines if x.startswith("- Checker: `--role checker`"))
    assert "follow the simulator rules of its platform" in s and "never create or clone one" not in s
    assert "`run:<id> plan:<absolute PLAN>`" in s and "matching this plan's absolute path" in s
    run_release = s.index("`simlock release --run <id>`")
    skip_released = s.index("skip lease IDs returned in `leaseIds`")
    lease_release = s.index("`simlock release <lease id>`")
    assert run_release < skip_released < lease_release
    assert "Keep that cache through freeze" in s
    assert "even if no lease ID or report arrived" in s
    assert "keep its entry and report the error" in s
    assert "`UNKNOWN_LEASE` means already gone" in s
    early, freeze = s.split("At freeze,", 1)
    assert "simctl-watch delete" not in early
    assert "stop this plan's workers first" in freeze
    assert "Confirm all this plan's checkers have stopped before cleaning up its unassigned entries or deleting any `kept` device" in freeze
    assert "Only at freeze, delete this plan's recorded `kept` devices (`~/github/max-core/tools/simctl-watch delete <name>`)" in freeze
    assert "Use the device names in the ledger if no report arrived" in freeze


def test_stopped_checker_cleanup_uses_only_the_ended_turns_run_and_held_leases():
    skill_dir = ROOT / "skills" / "subagent-driven-development"
    sdd = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    before_freeze = sdd.split("## Freeze, rulings, finish", 1)[0]
    assert "clean up stopped checkers as `fleet.md` says" in before_freeze
    rule = next(x for x in (skill_dir / "fleet.md").read_text(encoding="utf-8").splitlines()
                if x.startswith("- Checker: `--role checker`"))
    assert "`Simlock run: slrun-<uuid>`" in rule and "before each iOS or iPadOS checker turn" in rule
    early = rule.split("At freeze,", 1)[0]
    assert "stopped or missing-report checker" in early and "confirm its turn ended" in early
    assert "use only the exact run ID from that turn's brief and the lease IDs its `Simulators:` line marks `held`, if it reported" in early
    assert "Leave still-active siblings alone" in early
    assert "Keep each `kept` device and its ledger entry until freeze" in early


def test_fleet_checker_brief_requires_an_installed_runtime_for_watch_and_vision():
    lines = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8").splitlines()
    rule = next(line for line in lines if line.startswith("- Checker: `--role checker`"))
    assert "for watchOS or visionOS, a `Runtime:` line with an installed simulator runtime ID or name" in rule
    assert "on the Mac where the checker will run" in rule
