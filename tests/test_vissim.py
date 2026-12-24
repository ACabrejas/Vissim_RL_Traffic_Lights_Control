from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

gym = pytest.importorskip("gymnasium")
np = pytest.importorskip("numpy")

from junctionrl.rewards import queue_squared
from junctionrl.simulators.vissim import VissimEnv, VissimError, VissimSignalConfig
from junctionrl.simulators.vissim import session
from junctionrl.stages import StageTiming


class MockComError(Exception):
    pass


class Collection:
    def __init__(self, objects):
        self.objects = objects

    def ItemByKey(self, number):
        if number not in self.objects:
            raise MockComError(f"Unknown key {number}")
        return self.objects[number]

    def GetAll(self):
        return tuple(self.objects.values())


class Attributes:
    def __init__(self, **values):
        self.values = values

    def AttValue(self, name):
        return self.values[name]

    def SetAttValue(self, name, value):
        assert name in self.values
        self.values[name] = value


class SignalGroup(Attributes):
    def __init__(self, number, application):
        super().__init__(No=number, ContrByCOM=False, SigState="GREEN")
        self.application = application
        self.pending = "GREEN"

    def SetAttValue(self, name, value):
        self.application.commands.append((self.AttValue("No"), name, value))
        assert name == "SigState"
        if self.application.reject_state == value:
            raise MockComError("Command rejected")
        self.values["ContrByCOM"] = True
        self.pending = value

    def controller_tick(self):
        if self.AttValue("ContrByCOM") and self.pending != self.application.ignore_state:
            self.values["SigState"] = self.pending


class Vehicles:
    def __init__(self, simulation):
        self.simulation = simulation
        self.reads = 0

    @property
    def Count(self):
        return 6 if self.simulation.ticks else 0

    def GetMultipleAttributes(self, attrs):
        assert attrs == ("Lane", "InQueue")
        assert self.Count
        self.reads += 1
        return ("10-1", True), ("10-2", -1), ("21-1", False), ("21-1", 1), ("12-1", True), ("999-1", True)


class Simulation(Attributes):
    def __init__(self, application, resolution=2):
        super().__init__(SimPeriod=3600, SimRes=resolution, RandSeed=1, NumRuns=3, SimBreakAt=200)
        self.application = application
        self.ticks = 0
        self.running = False
        self.timeline = []

    def AttValue(self, name):
        if name == "SimSec":
            return self.ticks / self.values["SimRes"]
        return super().AttValue(name)

    def SetAttValue(self, name, value):
        assert not self.running
        super().SetAttValue(name, value)

    def RunSingleStep(self):
        assert self.AttValue("SimSec") < self.values["SimPeriod"]
        self.running = True
        if self.application.stall:
            return
        self.ticks += 1
        if self.AttValue("SimSec") == self.values["SimPeriod"]:
            self.Stop()
        elif self.ticks % self.values["SimRes"] == 0:
            groups = self.application.groups
            for group in groups.values():
                group.controller_tick()
            self.timeline.append({key: group.AttValue("SigState") for key, group in groups.items()})

    def Stop(self):
        assert self.running
        self.application.events.append("stop")
        self.ticks = 0
        self.running = False


class MockVissim:
    def __init__(self):
        self.events = []
        self.commands = []
        self.loads = []
        self.group_ids = (18, 9, 32, 4, 12, 21, 7, 25, 30, 35)
        self.reject_state = None
        self.ignore_state = None
        self.stall = False
        self.fail_load = False
        self.Simulation = None

    def LoadNet(self, path, additional):
        assert additional is False
        assert Path(path).is_absolute()
        assert self.Simulation is None or not self.Simulation.running
        self.events.append("load")
        if self.fail_load:
            raise MockComError("Load failed")
        self.loads.append(path)
        self.groups = {key: SignalGroup(key, self) for key in self.group_ids}
        self.other_group = Attributes(No=1, ContrByCOM=False, SigState="GREEN")
        self.Simulation = Simulation(self)
        self.Net = SimpleNamespace(
            SignalControllers=Collection({
                1: SimpleNamespace(SGs=Collection({1: self.other_group})),
                61: SimpleNamespace(SGs=Collection(self.groups)),
            }),
            Links=Collection({10: Attributes(NumLanes=2), 12: Attributes(NumLanes=1), 21: Attributes(NumLanes=1)}),
            Vehicles=Vehicles(self.Simulation),
            VehicleInputs=Collection({14: Attributes(**{"Volume(1)": 500}), 53: Attributes(**{"Volume(1)": 600})}),
        )

    def Exit(self):
        self.events.append("exit")


@pytest.fixture
def mock_vissim(monkeypatch):
    application = MockVissim()

    def init(apartment):
        assert apartment == 2
        application.events.append("initialize")

    def dispatch(prog_id, *, clsctx):
        assert prog_id == "Vissim.Vissim"
        assert clsctx == 4
        application.events.append("dispatch")
        return application

    monkeypatch.setattr(session, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setitem(sys.modules, "pythoncom", SimpleNamespace(
        CoInitializeEx=init, CoUninitialize=lambda: application.events.append("uninitialize"),
        COINIT_APARTMENTTHREADED=2, CLSCTX_LOCAL_SERVER=4, com_error=MockComError,
    ))
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32com.client", SimpleNamespace(DispatchEx=dispatch))
    return application


@pytest.fixture
def network_path(tmp_path):
    path = tmp_path / "test network.inpx"
    path.write_text("<network/>")
    return path


@pytest.fixture
def config():
    return VissimSignalConfig(
        controller_id=61,
        signal_group_ids=(4, 7, 9, 12, 18, 21, 25, 30, 32, 35),
        stages=((4, 7), (9,), (12,), (18,), (21,), (25,), (30,), (7, 32)),
        approach_lanes=(("10-2", "10-1"), ("21-1",), ("12-1",)),
    )


def test_vissim_timing_uses_eight_explicit_stages_and_live_queues(network_path, config, mock_vissim):
    with VissimEnv(
        network_path, config, duration=8, decision_interval_s=2,
        timing=StageTiming(minimum_green_s=2, amber_s=2, all_red_s=1),
        vehicle_input_volumes={53: 750}, reward_fn=queue_squared,
    ) as env:
        assert mock_vissim.events == []
        assert env.action_space.n == 8
        obs, info = env.reset(options={"vissim_seed": 42})
        assert mock_vissim.Simulation.values == {
            "SimPeriod": 9, "SimRes": 2, "RandSeed": 42, "NumRuns": 1, "SimBreakAt": 0,
        }
        assert mock_vissim.Net.VehicleInputs.ItemByKey(53).AttValue("Volume(1)") == 750
        assert mock_vissim.Net.VehicleInputs.ItemByKey(14).AttValue("Volume(1)") == 500
        assert all(group.AttValue("ContrByCOM") is True for group in mock_vissim.groups.values())
        assert mock_vissim.other_group.AttValue("ContrByCOM") is False
        assert info == {
            "vissim_seed": 42, "sim_time_s": 0, "step_duration_s": 0,
            "queues": (0, 0, 0), "signal_indication": "green",
        }
        assert env.observation_space.contains(obs)
        np.testing.assert_array_equal(obs, [0, 0, 0, 0, 0, 0, 0, 1])
        assert mock_vissim.Net.Vehicles.reads == 0

        obs, reward, terminated, truncated, info = env.step(np.int64(7))
        assert reward == -6
        assert not terminated and not truncated
        assert info["queues"] == (2, 1, 1)
        np.testing.assert_array_equal(obs, [2, 1, 1, 0, 2, 0, 0, .75])

        obs, _, _, _, info = env.step(7)
        assert info["signal_indication"] == "amber"
        np.testing.assert_array_equal(obs, [2, 1, 1, 0, 0, 1, 7, .5])
        obs, _, _, _, info = env.step(6)
        assert info["signal_indication"] == "green"
        np.testing.assert_array_equal(obs, [2, 1, 1, 7, 1, 0, 7, .25])
        assert mock_vissim.Simulation.ticks == 12

        _, _, terminated, truncated, info = env.step(7)
        assert terminated and not truncated and info["step_duration_s"] == 2
        assert info["sim_time_s"] == 8
        timeline = mock_vissim.Simulation.timeline
        assert [[states[key] for key in (4, 7, 32)] for states in timeline] == [
            ["GREEN", "GREEN", "RED"], ["GREEN", "GREEN", "RED"],
            ["AMBER", "AMBER", "RED"], ["AMBER", "AMBER", "RED"],
            ["RED", "RED", "RED"],
            ["RED", "GREEN", "GREEN"], ["RED", "GREEN", "GREEN"], ["RED", "GREEN", "GREEN"],
        ]
        assert mock_vissim.Net.Vehicles.reads == 4
        assert all(states[key] == "RED" for states in timeline for key in (9, 12, 18, 21, 25, 30, 35))
        with pytest.raises(gym.error.ResetNeeded):
            env.step(7)
    env.close()
    assert mock_vissim.events == ["initialize", "dispatch", "load", "stop", "exit", "uninitialize"]


def test_vissim_reset_reloads_and_final_interval_is_short(network_path, config, mock_vissim):
    with VissimEnv(network_path, config, duration=5, decision_interval_s=3, sim_resolution=4) as env:
        with pytest.raises(gym.error.ResetNeeded):
            env.step(0)
        _, first = env.reset(seed=0)
        first_simulation = mock_vissim.Simulation
        for action in (True, -1, 8, 1.5):
            with pytest.raises(ValueError, match="action"):
                env.step(action)
        assert first_simulation.ticks == 0
        env.step(1)
        assert first_simulation.ticks == 12
        _, next_reset = env.reset()
        assert next_reset["vissim_seed"] != first["vissim_seed"]
        assert mock_vissim.Simulation is not first_simulation
        _, repeated = env.reset(seed=0)
        assert repeated == first
        assert mock_vissim.Simulation.ticks == 0
        env.step(1)
        _, reward, terminated, truncated, info = env.step(1)
        assert terminated and not truncated and info["step_duration_s"] == 2
        assert info["sim_time_s"] == 5 and reward == -4
        assert mock_vissim.events.count("dispatch") == 1
        assert mock_vissim.loads == [str(network_path)] * 3


@pytest.mark.parametrize("stage", [(999,), (), (7, 7), (7, 4)])
def test_vissim_rejects_invalid_stages(config, stage):
    with pytest.raises(ValueError):
        VissimSignalConfig(config.controller_id, config.signal_group_ids, ((4, 7), stage), config.approach_lanes)


@pytest.mark.parametrize("field,value,error", [
    ("controller_id", 9, "signal controller 9"),
    ("signal_group_ids", tuple(range(1, 33)), "complete signal-group roster"),
    ("approach_lanes", (("10-3",),), "has no lane 3"),
    ("approach_lanes", (("100-1",),), "Vissim link 100"),
])
def test_vissim_rejects_mismatched_network_before_writing_signals(
    network_path, config, mock_vissim, field, value, error,
):
    kwargs = dict(vars(config))
    kwargs[field] = value
    env = VissimEnv(network_path, VissimSignalConfig(**kwargs))
    with pytest.raises(VissimError, match=error):
        env.reset()
    assert mock_vissim.commands == []
    assert mock_vissim.events == ["initialize", "dispatch", "load", "exit", "uninitialize"]


@pytest.mark.parametrize("failure,error", [
    ("reject_state", "Could not command"),
    ("ignore_state", "Expected COM control and AMBER"),
    ("stall", "Expected Vissim simulation time"),
])
def test_vissim_failed_step_discards_episode_and_closes(network_path, config, mock_vissim, failure, error):
    env = VissimEnv(
        network_path, config, decision_interval_s=1,
        timing=StageTiming(minimum_green_s=1, amber_s=1, all_red_s=1, maximum_green_s=1),
    )
    env.reset()
    env.step(0)
    setattr(mock_vissim, failure, True if failure == "stall" else "AMBER")
    with pytest.raises(VissimError, match=error):
        env.step(0)
    assert mock_vissim.events[-3:] == ["stop", "exit", "uninitialize"]
    env.close()
    with pytest.raises(gym.error.ResetNeeded):
        env.step(0)


def test_vissim_load_failure_releases_com(network_path, config, mock_vissim):
    env = VissimEnv(network_path, config)
    mock_vissim.fail_load = True
    with pytest.raises(VissimError, match="Could not load or configure") as caught:
        env.reset()
    assert isinstance(caught.value.__cause__, MockComError)
    assert mock_vissim.events == ["initialize", "dispatch", "load", "exit", "uninitialize"]


def test_vissim_detects_loss_of_com_control_with_matching_signal_state(network_path, config, mock_vissim):
    with VissimEnv(network_path, config) as env:
        env.reset()
        env.step(0)
        inactive_group = mock_vissim.groups[35]
        assert inactive_group.AttValue("SigState") == "RED"
        inactive_group.values["ContrByCOM"] = False
        with pytest.raises(VissimError, match="Expected COM control and RED"):
            env.step(0)
    assert mock_vissim.events[-3:] == ["stop", "exit", "uninitialize"]


def test_vissim_dispatch_failure_releases_com(network_path, config, mock_vissim, monkeypatch):
    def fail_dispatch(*args, **kwargs):
        raise MockComError("Class not registered")

    monkeypatch.setattr(sys.modules["win32com.client"], "DispatchEx", fail_dispatch)
    env = VissimEnv(network_path, config)
    with pytest.raises(VissimError, match="Help > Register COM Server") as caught:
        env.reset()
    assert isinstance(caught.value.__cause__, MockComError)
    env.close()
    assert mock_vissim.events == ["initialize", "uninitialize"]


def test_vissim_close_releases_com_after_stop_failure(network_path, config, mock_vissim, monkeypatch):
    def fail_stop():
        raise MockComError("Stop failed")

    env = VissimEnv(network_path, config)
    env.reset()
    env.step(0)
    monkeypatch.setattr(mock_vissim.Simulation, "Stop", fail_stop)
    with pytest.raises(VissimError, match="Could not stop"):
        env.close()
    env.close()
    assert mock_vissim.events[-2:] == ["exit", "uninitialize"]


def test_vissim_close_releases_com_after_exit_failure(network_path, config, mock_vissim, monkeypatch):
    def fail_exit():
        raise MockComError("Exit failed")

    env = VissimEnv(network_path, config)
    env.reset()
    env.step(0)
    monkeypatch.setattr(mock_vissim, "Exit", fail_exit)
    with pytest.raises(VissimError, match="Could not close"):
        env.close()
    env.close()
    assert mock_vissim.events[-2:] == ["stop", "uninitialize"]


def test_vissim_rejects_duplicate_lanes_and_keeps_config_sequences_immutable(config):
    with pytest.raises(ValueError, match="lane may appear only once"):
        VissimSignalConfig(config.controller_id, config.signal_group_ids, config.stages, (("10-1",), ("10-1",)))
    groups = list(config.signal_group_ids)
    stages = [list(stage) for stage in config.stages]
    approaches = [list(approach) for approach in config.approach_lanes]
    mutable_inputs = VissimSignalConfig(config.controller_id, groups, stages, approaches)
    groups.clear()
    stages[0].clear()
    approaches[0].append("100-1")
    assert mutable_inputs == config


def test_vissim_thread_ownership(network_path, config, mock_vissim):
    with VissimEnv(network_path, config) as env:
        env.reset()
        with ThreadPoolExecutor(max_workers=1) as executor:
            for function in (env.close, env.reset, lambda: env.step(0)):
                with pytest.raises(VissimError, match="owning thread"):
                    executor.submit(function).result()
        env.step(0)
