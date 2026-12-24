"""Bound the work before opening any local study."""
import pytest

from junctionrl.gui import research_plan
from junctionrl.gui.app import _research
from test_research_investigation import bundle, offline, study


@pytest.mark.parametrize("change", [
    {"target": "batch"}, {"metric": "accuracy"}, {"reviewer": " "},
    {"alternative": True}, {"alternative": 9}, {"workers": 2},
])
def test_preview_rejects_extra_authority(study, change):
    server, data, _, jobs = study
    with pytest.raises(ValueError):
        _research(server, "preview", {**data, **change})
    assert not jobs and not _research(server, "list", {})["investigations"]


def test_limits_include_every_variant_and_seed():
    training = dict(policy_seeds=[11, 12], episodes=6,
                    recording=dict(profile="research", every_episodes=1, byte_limit=25_000_000_000))
    definition = dict(variants=[dict(config=dict(
        training=training, environment=dict(duration_s=108, decision_s=s),
        algorithm=dict(device="cpu"))) for s in (9, 6)])
    assert research_plan._workload(definition, "response") == dict(
        variants=2, learners=4, episodes=24, seconds=2592, recordingBytes=100_000_000_000, workers=1)
    training["recording"]["byte_limit"] += 1
    with pytest.raises(ValueError, match="100 GB"):
        research_plan._workload(definition, "timeLoss")
    del training["recording"]
    with pytest.raises(ValueError, match="every training episode"):
        research_plan._workload(definition, "response")
    assert research_plan._workload(definition, "timeLoss")["recordingBytes"] == 0
