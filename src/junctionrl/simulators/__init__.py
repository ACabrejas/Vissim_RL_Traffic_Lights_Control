"""Capabilities exposed through this toolkit, independent of optional installations."""

CAPABILITIES = {
    "sumo": frozenset({"gymnasium", "train", "evaluate", "playback", "pedestrians",
                       "vehicle_mix", "record", "protected_cross_windows_replay"}),
    "uxsim": frozenset({"fixed_plan_replay"}),
    "vissim": frozenset({"gymnasium", "com_signal_control"}),
}
