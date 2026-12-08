"""#1359: renovate.json lets Renovate move the dev-group pins (ty, ruff, pytest) and nothing else."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_renovate_json_targets_the_dev_group_1359():
    cfg = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert cfg["extends"] == ["config:recommended", "helpers:pinGitHubActionDigests"]
    assert cfg["enabledManagers"] == ["pep621", "github-actions"]
    (off, dev, age) = cfg["packageRules"]
    assert age["matchManagers"] == ["github-actions"] and age["minimumReleaseAge"] == "7 days"
    assert off["enabled"] is False and off["matchManagers"] == ["pep621"]
    assert dev["matchManagers"] == ["pep621"] and dev["matchDepTypes"] == ["dependency-groups"] and dev["enabled"] is True
    assert dev["rangeStrategy"] == "update-lockfile"
    assert "automerge" not in json.dumps(cfg)
