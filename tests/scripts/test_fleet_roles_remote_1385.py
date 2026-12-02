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
