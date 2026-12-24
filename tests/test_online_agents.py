"""Numerical checks and save/load over a short synthetic control fixture."""
import pytest

th = pytest.importorskip("torch")
gym = pytest.importorskip("gymnasium")
pytest.importorskip("stable_baselines3")

from junctionrl.online import C51, DiscreteSAC, NoisyLinear, project
from junctionrl.online_registry import PROVIDERS
from junctionrl.experiments.algorithms import REGISTRY


def test_projection_clips_and_keeps_integer_atoms():
    p = th.tensor([[0.2, 0.3, 0.5]])
    grid = th.arange(-1., 2.)
    th.testing.assert_close(project(p, grid[None], grid), p)
    th.testing.assert_close(project(p, th.tensor([[-2., .5, 4.]]), grid), th.tensor([[.2, .15, .65]]))
    th.testing.assert_close(project(p, th.zeros_like(p), grid), th.tensor([[0., 1., 0.]]))


def test_noise_only_during_exploration():
    layer = NoisyLinear(4, 3)
    x = th.ones(1, 4)
    assert not th.equal(layer(x), layer(x))
    layer.eval()
    th.testing.assert_close(layer(x), layer(x))


def test_invalid_parameters():
    with pytest.raises(ValueError, match="support"):
        C51("MlpPolicy", None, v_max=-10001)
    with pytest.raises(ValueError, match="ent_coef"):
        DiscreteSAC("MlpPolicy", None, ent_coef=-1)


@pytest.mark.parametrize("name", PROVIDERS)
def test_learn_roundtrip(name, tmp_path):
    spec = REGISTRY[name]
    cls = spec.resolve()
    options = {**spec.defaults, "buffer_size": 32, "learning_starts": 4, "batch_size": 4}
    if name in ("rainbow", "c51"):
        options.update(v_min=-3., v_max=50., atoms=17)
    with gym.make("CartPole-v1", max_episode_steps=8) as env:
        obs, _ = env.reset(seed=13)
        agent = cls(spec.policy, env, **options, seed=13, device="cpu")
        agent.learn(40)
        assert agent._n_updates > 0
        assert all(th.isfinite(p).all() for p in agent.q_net.parameters())
        agent.save(tmp_path / "policy")
        agent.save_replay_buffer(tmp_path / "replay")
        agent.policy.save(tmp_path / "actor")
        standalone = type(agent.policy).load(tmp_path / "actor", device="cpu")
        assert standalone.predict(obs, deterministic=True)[0] == agent.predict(obs, deterministic=True)[0]
        copy = cls.load(tmp_path / "policy", env=env, device="cpu")
        copy.load_replay_buffer(tmp_path / "replay")
        assert copy.predict(obs, deterministic=True)[0] == agent.predict(obs, deterministic=True)[0]
        if name == "rainbow":
            assert copy.replay_buffer.n_steps == 3
            assert copy.replay_buffer.priorities.std() > 0
        copy.learn(8, reset_num_timesteps=False)
        assert copy.num_timesteps == 48
