"""incident.py loads by file path (as probe_run does) without the scripts folder on sys.path (#1523)."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

CODE = """
import importlib.util, sys
sys.path[:] = [p for p in sys.path if 'subagent-driven-development' not in p]
spec = importlib.util.spec_from_file_location("_superlite_incident", sys.argv[2])
incident = importlib.util.module_from_spec(spec)
spec.loader.exec_module(incident)
incident.append(sys.argv[1], [incident.make_entry("a.py", 1, "ctx", agent="probe_run")])
"""


def test_incident_loads_by_path_and_appends(tmp_path):
    log = tmp_path / "incidents.jsonl"
    r = subprocess.run([sys.executable, "-c", CODE, str(log), str(SCRIPTS / "incident.py")],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    lines = log.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["file"] == "a.py"
