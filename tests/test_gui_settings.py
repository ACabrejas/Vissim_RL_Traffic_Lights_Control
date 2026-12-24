"""Workspace controls through loopback only. Never start a worker or provider."""
from test_batch_acceptance import Transport, approval, ids, no_processes, prepare, session  # noqa: F401


def read(api):
    return api.request("/budget/read", {})


def save(api, previous, enabled, limit="5.25", status=200, **changes):
    body = dict(enabled=enabled, currency="EUR", limit=limit, revision=previous["revision"])
    return api.request("/budget/save", {**body, **changes}, status=status,
                       **{"X-JunctionRL-Settings-Session": previous["session"]})


def test_operator_settings_and_restart(tmp_path):
    with session(tmp_path, None, enabled=False) as api:
        first = read(api)
        assert first["enabled"] is False and first["limit"] == "0"
        api.request("/budget/save", dict(enabled=True, currency="EUR", limit="2", revision=0), status=409)
        api.request("/budget/read", {}, status=403, Origin="https://elsewhere.invalid")
        for extra in (dict(enabled="true"), dict(limit=3), dict(currency="XYZ"),
                      dict(limit="1.0000001"), dict(approve=True)):
            save(api, first, status=400, **{"enabled": True, **extra})
        assert read(api) == first
        current = save(api, first, True)
        save(api, first, False, status=409)
        assert current["enabled"] is True
        assert not api.request("/batch-capabilities")["enabled"]
        api.request("/batch/list", {}, status=404)
    with session(tmp_path, None) as preview:
        persisted = read(preview)
        assert persisted["enabled"] is True and persisted["limit"] == "5.25"
        save(preview, current, False, status=409)
        pending = prepare(preview)
        receipt = preview.batch("quote", **ids(pending), review_sha256=pending["review_sha256"],
                                currency="EUR", amount="1", assumptions="Gross cost")
        assert receipt["budget"]["allowed"]
        preview.reject("submit", **approval(receipt))
        save(preview, persisted, False)
    with session(tmp_path, None, enabled=False) as api:
        assert read(api)["enabled"] is False


def test_toggle_invalidates_review_and_preserves_stop(tmp_path):
    fake = Transport()
    with session(tmp_path, fake) as api:
        receipt = prepare(api)
        key = ids(receipt)
        quote = dict(**key, review_sha256=receipt["review_sha256"], currency="EUR",
                     amount="1.20", assumptions="Gross CPU and storage before credits")
        api.request("/batch/quote", dict(quote, review_sha256="0"*64), status=409)
        off = api.batch("quote", **quote)
        assert not off["budget"]["allowed"]
        api.reject("submit", **approval(off))
        on = save(api, read(api), True)
        reviewed = api.batch("current", jobId=key["jobId"])
        assert reviewed["budget"]["allowed"]
        disabled = save(api, on, False)
        api.reject("submit", **approval(reviewed))
        assert api.batch("history", jobId=key["jobId"])
        enabled = save(api, disabled, True)
        api.reject("submit", **approval(reviewed))
        assert fake.calls == []
        fresh = api.batch("current", jobId=key["jobId"])
        api.batch("submit", **approval(fresh))
        save(api, enabled, False)
        api.batch("refresh", **key)
        api.batch("cancel", **key)
        api.batch("refresh", **key)
        api.reject("retry", **key)
        assert fake.calls.count("submit") == fake.calls.count("cancel") == 1
