import pytest
from test_plan_tools import ROOT  # noqa: F401  puts the scripts folder on sys.path
import fleet_roles as fr

TXT = ("warning: the brief asks for a remote read ('{m}') but a {r} worker cannot read a remote system (no ssh; a query to another "
       "host or a remote data store is refused); fetch the data yourself and put it, or a local file holding it, into the brief (#1385)")


@pytest.mark.parametrize("text, role, hit", [
    ("ssh mac2 cat /var/log/x", "research", "ssh"),
    ("Run SSH mac2 uptime", "checker", "SSH"),
    ("query the Remote Host db", "research", "Remote Host"),
    ("open ssh://mac2/x", "checker", "ssh"),
    ("read the .ssh/config file", "research", None),
    ("sshd logs", "research", None),
    ("ssh-agent socket", "checker", None),
    ("pass --ssh to it", "research", None),
    ("ssh mac2 ls", "implementer", None),
    ("ssh mac2 ls", "writer", None),
])
def test_remote_terms(text, role, hit):
    out = [w for w in fr.brief_warnings(text, role, True) if "(#1385)" in w]
    assert out == ([TXT.format(m=hit, r=role)] if hit else [])


def test_remote_text():
    assert fr.brief_warnings("ssh mac2 cat /var/log/x", "research", False)[-1] == TXT.format(m="ssh", r="research")


def test_remote_after_existing():
    out = fr.brief_warnings("check on 0A1B2C3D-0A1B-0A1B-0A1B-0A1B2C3D4E5F after ssh mac2", "checker", False)
    assert len(out) == 2 and "(#1363)" in out[0] and out[1] == TXT.format(m="ssh", r="checker")


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text, hit", [
    ("Read the log over ssh on mxn.", "ssh"),
    ("Fetch it via SSH.", "SSH"),
    ("ssh into mxn and read the log", "ssh"),
    ("SSH to the build host first.", "SSH"),
    ("Then ssh max@mxn uptime.", "ssh"),
    ("Read x on ssh <host>.", "ssh"),
    ("Read the log (`ssh mxn cat /var/log/x`).", "ssh"),
    ("- ssh mxn 'cat /var/log/x'", "ssh"),
    ("```bash\nssh mxn uptime\n```", "ssh"),
])
def test_ssh_instruction_warns(no_path, text, hit):
    assert [w for w in fr.brief_warnings(text, "research", True) if "(#1385)" in w] == [TXT.format(m=hit, r="research")]
    assert fr.remote_ask(text) == hit


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Kinds: web, ssh, git/gh, sl output, other.",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "You have no ssh, so read local files.",
    "Do not use ssh.",
    "- ssh output: 4000 characters",
    "ssh, git and web results",
    "The `ssh` category is large.",
])
@pytest.mark.parametrize("role", ["research", "checker"])
def test_ssh_noun_is_quiet(text, role):
    assert [w for w in fr.brief_warnings(text, role, True) if "(#1385)" in w] == []
    assert fr.remote_ask(text) is None


@pytest.mark.parametrize("text", ["Please ssh mxn and read the log.", "ssh mxn uptime", "First ssh mxn, then read /var/log/x."])
def test_ssh_plain_host_instruction_warns(no_path, text):
    assert fr.remote_ask(text) == "ssh"


@pytest.mark.parametrize("text", [
    "SSH output was truncated.",
    "- ssh output by host",
    "The `ssh output` category grew.",
    "ssh sessions are counted per host.",
    "Sum the ssh calls.",
])
def test_ssh_compound_noun_is_quiet(text):
    assert fr.remote_ask(text) is None


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "SSH output was truncated.",
])
def test_ssh_noun_brief_has_no_warning_at_all(monkeypatch, text):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"ssh", "git", "ls"} else None)
    assert fr.brief_warnings(text, "research", False) == []


def test_remote_ask_is_linear_on_one_long_line():
    import time

    def best(t):
        b = None
        for _ in range(3):
            t0 = time.perf_counter()
            assert fr.remote_ask(t) == "ssh"
            d = time.perf_counter() - t0
            b = d if b is None else min(b, d)
        return b

    make = lambda n: "web, ssh, git/gh, the ssh output, " * n + "then ssh mac2"  # noqa: E731
    t1, t2 = best(make(5000)), best(make(10000))
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)


@pytest.mark.parametrize("text", [
    "Compare the categories: ssh and git.",
    "- ssh and git",
    "Kinds: ssh or git.",
    "ssh plus git results",
])
def test_ssh_list_conjunction_is_no_host(text):
    assert fr.remote_ask(text) is None


def test_ssh_bare_host_after_colon_still_warns():
    assert fr.remote_ask("Then: ssh mxn uptime") == "ssh"
