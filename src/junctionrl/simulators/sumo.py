"""Create the SUMO Gymnasium environment for a named road layout."""

from ..corridor import SCENARIOS as CORRIDORS
from ..corridor_env import CorridorEnv
from ..gymnasium_env import SingleCrossEnv
from ..junction_env import JunctionEnv
from ..junctions import JUNCTIONS
from ..scenarios import SCENARIOS as CROSSROADS


def make_env(scenario: str, **settings) -> SingleCrossEnv | JunctionEnv | CorridorEnv:
    """Pass settings directly to the matching environment. See its action space."""
    if scenario in JUNCTIONS:
        return JunctionEnv(scenario=scenario, **settings)
    if scenario in CORRIDORS:
        return CorridorEnv(scenario=scenario, **settings)
    if scenario in CROSSROADS:
        return SingleCrossEnv(scenario=scenario, **settings)
    names = ", ".join((*JUNCTIONS, *CROSSROADS, *CORRIDORS))
    raise ValueError(f"Unknown SUMO scenario {scenario!r}. Choose one of {names}.")
