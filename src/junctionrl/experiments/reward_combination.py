"""Versioned weighted combinations of existing SUMO decision rewards."""

from math import isfinite

from ..online_rewards import validate_online_reward
from ..reward_catalog import REWARD_CATALOG, score_composite


def normalize_combination(value, pedestrians=0):
    """Validate the ordered, explicit terms and resolve catalogue parameters."""
    if (not isinstance(value, dict) or set(value) != {"version", "terms"}
            or type(value["version"]) is not int or value["version"] != 1):
        raise ValueError("environment.reward_combination needs version 1 and terms.")
    terms = value["terms"]
    if not isinstance(terms, list) or not 2 <= len(terms) <= 8:
        raise ValueError("environment.reward_combination needs two to eight terms.")

    names, normalized = set(), []
    for index, term in enumerate(terms, 1):
        try:
            if (not isinstance(term, dict) or not {"name", "weight"} <= set(term)
                    or set(term) - {"name", "weight", "parameters"}):
                raise ValueError("Each term needs a name, a weight and optional parameters.")
            name, weight = term["name"], term["weight"]
            if not isinstance(name, str) or name not in REWARD_CATALOG:
                raise ValueError("Choose a named measurement reward from the catalogue.")
            if name in names:
                raise ValueError("Use each catalogue reward only once.")
            if type(weight) not in (int, float) or not isfinite(weight) or weight <= 0:
                raise ValueError("The weight must be positive and finite.")
            parameters = term.get("parameters", {})
            if not isinstance(parameters, dict) or any(not isinstance(key, str) for key in parameters):
                raise ValueError("Term parameters must be a mapping with string keys.")
            validate_online_reward(name, pedestrians, parameters)
            effective = REWARD_CATALOG[name]._parameters(parameters)
        except (ValueError, OverflowError) as error:
            raise ValueError(f"environment.reward_combination term {index}. {error}") from error
        normalized.append(dict(name=name, weight=weight, parameters=effective))
        names.add(name)
    return dict(version=1, terms=normalized)


def measurement_fields(combination):
    """Return the union of the configured rewards' required measurements."""
    return frozenset().union(*(REWARD_CATALOG[t["name"]].required_fields for t in combination["terms"]))


def combination_controls(combination):
    """Describe the exact reward expression for review without a simulator."""
    return dict(
        version=combination["version"],
        aggregation="Sum of weighted component scores from the same completed decision window.",
        scaling="Weights are applied as supplied, with the catalogue units and sampling intact.",
        terms=[
            dict(term, parameters=term["parameters"].copy(),
                 equation=REWARD_CATALOG[term["name"]].equation,
                 measurements=sorted(REWARD_CATALOG[term["name"]].required_fields),
                 positiveMeasurements=sorted(REWARD_CATALOG[term["name"]].positive_fields))
            for term in combination["terms"]
        ],
    )


def score_combination(combination, measurements):
    """Evaluate every configured component against one measurement record."""
    return score_composite(measurements, ((t["name"], t["weight"], t["parameters"]) for t in combination["terms"]))
