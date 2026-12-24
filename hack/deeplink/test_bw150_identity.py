"""End-to-end Docker WorkloadPlan grammar, not just a mocked create call."""

import pytest
from gpustack_runtime.deployer.__types__ import validate_label_value
from gpustack.worker.deeplink_bw150_identity import bw150_attempt_label


def test_identity_fits_actual_runtime_grammar_and_attempts_differ():
    execution = "long:execution:" + "x" * 300 + chr(0x4E2D)
    values = [
        bw150_attempt_label(*a)
        for a in (
            (1, 2, execution, 0),
            (2, 2, execution, 0),
            (1, 3, execution, 0),
            (1, 2, execution + "1", 0),
            (1, 2, execution, 1),
        )
    ]
    assert values[0] == bw150_attempt_label(1, 2, execution, 0)
    assert len(set(values)) == 5
    for v in values:
        assert len(v) <= 63 and v.startswith("v1-")
        validate_label_value(v)


@pytest.mark.parametrize(
    "bad", [(True, 2, "x", 0), (1, 0, "x", 0), (1, 2, "", 0), (1, 2, "x", -1)]
)
def test_invalid_identity_is_rejected(bad):
    with pytest.raises(ValueError):
        bw150_attempt_label(*bad)
