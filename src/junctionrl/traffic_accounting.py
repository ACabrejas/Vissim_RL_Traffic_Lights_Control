"""Fixed-window vehicle accounting independent of reward and learner settings."""
from math import isclose, isfinite
from xml.etree import ElementTree


def admission_counts(scheduled, inserted, arrived):
    if (any(type(n) is not int for n in (scheduled, inserted, arrived))
            or not 0 <= arrived <= inserted <= scheduled):
        raise ValueError("Vehicle counts must be integers with 0 <= arrived <= inserted <= scheduled.")
    return dict(scheduled=scheduled, inserted=inserted, arrived=arrived,
                not_inserted=scheduled - inserted, inserted_without_arrival=inserted - arrived,
                scheduled_without_arrival=scheduled - arrived,
                admission_fraction=inserted / scheduled if scheduled else None,
                completion_fraction=arrived / scheduled if scheduled else None)


def trip_populations(trips):
    """Separate undeparted TripInfo rows before evaluating legacy metrics."""
    seen = set()
    inserted, arrived, pending = [], [], []
    for trip in trips:
        a = trip.attrib
        ident = a.get("id")
        if ident is not None:
            if ident in seen:
                raise ValueError(f"Duplicate TripInfo vehicle ID {ident}.")
            seen.add(ident)
        if float(a.get("depart", "0")) < 0:
            if float(a["arrival"]) >= 0:
                raise ValueError(f"Undeparted vehicle {ident} has an arrival.")
            pending.append(trip)
        else:
            inserted.append(trip)
            if float(a["arrival"]) >= 0:
                arrived.append(trip)
    return inserted, arrived, pending


def trip_accounting(scheduled, inserted, arrived, pending, *, due=None, cutoff=None):
    """Compute accrued time only with reconciled due IDs and a clean cutoff."""
    counts = admission_counts(scheduled, len(inserted), len(arrived))
    delays = [float(t.attrib.get("departDelay", "nan")) for t in inserted]
    delay = sum(delays) if all(isfinite(d) and d >= 0 for d in delays) else None
    removals = sum(t.attrib.get("vaporized", "") not in ("", "0", "end")
                   and float(t.attrib["arrival"]) < 0 for t in inserted)
    pending_wait = accrued = None
    if due is not None:
        ids = {t.attrib.get("id") for t in (*inserted, *pending)}
        if len(due) != scheduled or not ids <= due.keys():
            raise ValueError("TripInfo vehicles and the scheduled departure cohort disagree.")
        if ids == due.keys():
            pending_wait = sum(cutoff - due[t.attrib["id"]] for t in pending)
            total = pending_wait
            for trip in inserted:
                a = trip.attrib
                depart, arrival = float(a["depart"]), float(a["arrival"])
                end = arrival if arrival >= 0 else cutoff
                end_reason = a.get("vaporized", "")
                ended_at_cutoff = arrival < 0 and end_reason == "end"
                if (not due[a["id"]] <= depart <= end <= cutoff
                        or not isclose(float(a.get("duration", "nan")), end - depart, abs_tol=1e-6)
                        or (end_reason not in ("", "0") and not ended_at_cutoff)):
                    break
                total += end - due[a["id"]]
            else:
                accrued = total
    elif scheduled == len(inserted):
        pending_wait = 0
    return dict(counts, recorded_removals_without_arrival=removals,
                inserted_departure_delay_vehicle_seconds=delay,
                pending_departure_delay_vehicle_seconds=pending_wait,
                accrued_system_time_vehicle_seconds=accrued,
                accrued_system_time_per_scheduled_vehicle_seconds=(
                    accrued / scheduled if accrued is not None and scheduled else None))


def due_vehicles(routes, cutoff):
    """Read explicit vehicle departures due strictly before the episode ends."""
    due = {}
    seen = set()
    for vehicle in ElementTree.parse(routes).getroot().iterfind("vehicle"):
        ident = vehicle.attrib["id"]
        depart = float(vehicle.attrib["depart"])
        if not isfinite(depart) or depart < 0 or ident in seen:
            raise ValueError("Invalid or duplicate scheduled departure.")
        seen.add(ident)
        if depart < cutoff:
            due[ident] = depart
    return due
