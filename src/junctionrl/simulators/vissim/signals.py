"""Translate shared signal timing intervals to Vissim COM commands."""

from ...control import SignalInterval
from .session import VissimError


class VissimSignalUnit:
    def __init__(self, groups: dict, stages):
        self._groups = groups
        self._stages = tuple(map(frozenset, stages))
        self._states = {}

    def take_control(self, initial_stage: int):
        # A SigState write enables Vissim's COM override for that signal group.
        self.apply(SignalInterval(initial_stage, "all_red", 1))
        self.apply(SignalInterval(initial_stage, "green", 1))

    def apply(self, interval: SignalInterval):
        active_groups = self._stages[interval.stage]
        active_state = interval.indication.upper()
        states = {
            number: active_state if interval.indication != "all_red" and number in active_groups else "RED"
            for number in self._groups
        }
        # Command red before writing a permissive state. Simulation advances
        # only once every group has accepted its new command.
        for number in sorted(states, key=lambda number: states[number] != "RED"):
            state = states[number]
            if self._states.get(number) != state:
                try:
                    self._groups[number].SetAttValue("SigState", state)
                except Exception as error:
                    raise VissimError(f"Could not command Vissim signal group {number} to {state}.") from error
        self._states = states

    def verify(self):
        # Vissim can apply signal commands at controller ticks. Verify after
        # advancing instead of treating a successful write as an indication.
        for number, group in self._groups.items():
            try:
                has_control = group.AttValue("ContrByCOM")
                state = group.AttValue("SigState")
            except Exception as error:
                raise VissimError(f"Could not read back Vissim signal group {number}.") from error
            expected = self._states[number]
            if has_control not in (True, -1) or state != expected:
                raise VissimError(
                    f"Vissim signal group {number} has ContrByCOM={has_control!r} and "
                    f"SigState={state!r}. Expected COM control and {expected}."
                )
