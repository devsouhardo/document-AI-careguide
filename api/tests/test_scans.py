"""CI must look for secrets and for known bugs in the dependencies, before anything is deployed."""

import re

from app.settings import ROOT

CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
MAKE = (ROOT / "Makefile").read_text()


def recipe(target: str) -> str:
    found = re.search(rf"^{target}:.*\n((?:\t.*\n)+)", MAKE, re.MULTILINE)
    assert found, target
    return found[1]


def test_both_scans_run_and_a_deployment_waits_for_them() -> None:
    targets = re.search(r"target: \[(.+)\]", CI)
    assert targets
    assert "audit" in targets[1].split(", ")
    assert re.search(r"^ +- run: make secrets$", CI, re.MULTILINE)
    # Without the whole history, a secret in an earlier commit would be missed.
    assert "fetch-depth: 0" in CI
    assert re.search(r"^  deploy:\n    needs: \[check, secrets\]$", CI, re.MULTILINE)
    assert "continue-on-error" not in CI


def test_a_scan_that_finds_something_fails() -> None:
    audit, secrets = recipe("audit"), recipe("secrets")
    assert "uv audit --locked" in audit
    assert "pnpm audit" in audit
    assert "$(GITLEAKS) git" in secrets
    for forgiving in ("|| true", "--exit-code", "--exit-zero", "--audit-level", "--ignore "):
        assert forgiving not in audit + secrets
