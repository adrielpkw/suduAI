"""Each audited defect must still reproduce. If upstream fixes one, this test
fails and tells you the gateway workaround can be reviewed."""
import pytest

from scripts.audit_catalog import run_checks

FINDINGS = {f.key: f for f in run_checks()}


@pytest.mark.parametrize("key", [k for k in FINDINGS if k != "keyword_baseline"])
def test_defect_reproduces(key):
    assert FINDINGS[key].defect, FINDINGS[key].evidence


def test_baseline_is_10_of_20():
    assert not FINDINGS["keyword_baseline"].defect
