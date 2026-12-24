"""Geometry and signal links for the packaged SUMO intersections."""

from dataclasses import dataclass

from .demand import APPROACHES


DEFAULT_SCENARIO = "single_cross"
OPPOSITE = {"N": "S", "E": "W", "S": "N", "W": "E"}
RIGHT = {"N": "W", "E": "N", "S": "E", "W": "S"}
AXIS_BY_APPROACH = {"N": 0, "E": 1, "S": 0, "W": 1}


@dataclass(frozen=True)
class Scenario:
    """Road geometry measured from the junction center to each arm endpoint."""

    network_filename: str
    arm_length_m: int = 1000
    lanes_per_approach: tuple[int, int, int, int] = (1, 1, 1, 1)
    right_turn_share: float = 0.0

    @property
    def lanes_by_approach(self) -> tuple[tuple[str, ...], ...]:
        return tuple(
            tuple(f"i{approach}_{lane}" for lane in range(count))
            for approach, count in zip(APPROACHES, self.lanes_per_approach, strict=True)
        )

    @property
    def signal_links(self) -> tuple[tuple[str, str, int, int], ...]:
        """Incoming edge, outgoing edge, incoming lane and outgoing lane by link index."""
        links = []
        for approach, count in zip(APPROACHES, self.lanes_per_approach, strict=True):
            if self.right_turn_share:
                links.append((f"i{approach}", f"o{RIGHT[approach]}", 0, 0))
            links.extend(
                (f"i{approach}", f"o{OPPOSITE[approach]}", lane, lane)
                for lane in range(count)
            )
        return tuple(links)

    @property
    def signals(self) -> dict[str, tuple[str, str]]:
        axes = tuple(AXIS_BY_APPROACH[edge[1:]] for edge, *_ in self.signal_links)
        green = tuple("".join("G" if stage == axis else "r" for axis in axes) for stage in (0, 1))
        return {
            "green": green,
            "amber": tuple(state.replace("G", "y") for state in green),
            "all_red": ("r" * len(axes),) * 2,
        }


SCENARIOS = {
    DEFAULT_SCENARIO: Scenario("single_cross.net.xml"),
    "short_blocks": Scenario("short_blocks.net.xml", arm_length_m=150),
    "right_turns": Scenario("right_turns.net.xml", right_turn_share=0.25),
    "arterial_lanes": Scenario("arterial_lanes.net.xml", lanes_per_approach=(2, 1, 2, 1)),
}


def get_scenario(name: str) -> Scenario:
    """Resolve a supported scenario name."""
    if not isinstance(name, str) or name not in SCENARIOS:
        raise ValueError(f"scenario must be one of {', '.join(SCENARIOS)}")
    return SCENARIOS[name]
