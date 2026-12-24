"""Metadata for optional single-signal agents. Does not import PyTorch."""

PROVIDERS = {
    "double_dqn": "DoubleDQN",
    "dueling_dqn": "DuelingDQN",
    "double_dueling_dqn": "DoubleDuelingDQN",
    "c51": "C51",
    "rainbow": "Rainbow",
    "discrete_sac": "DiscreteSAC",
}


def register_algorithms(register):
    common = {"batch_size", "tau", "train_freq", "gradient_steps",
              "target_update_interval", "max_grad_norm"}
    for name, cls in PROVIDERS.items():
        options = common.copy()
        defaults = {"buffer_size": 20000, "learning_starts": 128}
        if name == "discrete_sac":
            defaults.update(ent_coef=0.2, tau=0.005, target_update_interval=1)
        elif name == "rainbow":
            defaults.update(n_steps=3, priority_alpha=0.5, priority_beta=0.4)
        else:
            options.update({"exploration_fraction", "exploration_initial_eps",
                            "exploration_final_eps", "n_steps"})
        if name in ("rainbow", "c51"):
            defaults.update(v_min=-10000.0, v_max=0.0, atoms=51)
        register(name, f"junctionrl.online:{cls}", defaults=defaults, parameters=options,
                 kinds=("junction", "single_cross"), off_policy=True)
