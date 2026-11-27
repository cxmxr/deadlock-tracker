import asyncio
import json

import pytest

from deadtrack.http import Http, HttpError, QueryTimeout, RawResponse
from deadtrack.stats.collect import summarise


class FakeNet:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    async def __call__(self, url, params):
        self.calls += 1
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(data):
    return RawResponse(200, {}, json.dumps(data))


class Clock:
    def __init__(self):
        self.t = 1_000.0

    def __call__(self):
        return self.t


def make(tmp_path, net, clock=None, sleeps=None):
    async def sleep(s):
        (sleeps if sleeps is not None else []).append(s)
    return Http(tmp_path, "test", fetcher=net, sleep=sleep, clock=clock or Clock())


def run(coro):
    return asyncio.run(coro)


def test_ttl_cache_and_expiry(tmp_path):
    net, clock = FakeNet([ok(1), ok(2)]), Clock()
    http = make(tmp_path, net, clock)
    assert run(http.get_json("u", {"a": 1}, ttl=60)) == 1
    assert run(http.get_json("u", {"a": 1}, ttl=60)) == 1 and net.calls == 1
    clock.t += 61
    assert run(http.get_json("u", {"a": 1}, ttl=60)) == 2 and net.calls == 2


def test_param_order_and_none_do_not_change_key(tmp_path):
    net = FakeNet([ok(1)])
    http = make(tmp_path, net)
    run(http.get_json("u", {"a": 1, "b": 2}, ttl=60))
    assert run(http.get_json("u", {"b": 2, "a": 1, "c": None}, ttl=60)) == 1 and net.calls == 1


def test_immutable_promotion_refetches_once(tmp_path):
    net = FakeNet([ok("early"), ok("final")])
    http = make(tmp_path, net)
    assert run(http.get_json("u", ttl=3600)) == "early"
    assert run(http.get_json("u", immutable=True)) == "final"
    assert run(http.get_json("u", ttl=1)) == "final" and net.calls == 2


def test_retry_after_is_honoured(tmp_path):
    sleeps = []
    net = FakeNet([RawResponse(429, {"Retry-After": "3"}, ""), RawResponse(503, {"retry-after": "7"}, ""), ok("x")])
    http = make(tmp_path, net, sleeps=sleeps)
    assert run(http.get_json("u", ttl=60)) == "x"
    assert sleeps == [3.0, 7.0]


def test_504_is_not_retried(tmp_path):
    net = FakeNet([RawResponse(504, {"Retry-After": "120"}, "timeout"), ok("never")])
    http = make(tmp_path, net)
    with pytest.raises(QueryTimeout):
        run(http.get_json("u", ttl=60))
    assert net.calls == 1


def test_stale_cache_used_when_network_fails(tmp_path):
    net, clock = FakeNet([ok("old"), RawResponse(500, {}, "boom")]), Clock()
    http = make(tmp_path, net, clock)
    run(http.get_json("u", ttl=60))
    clock.t += 3600
    assert run(http.get_json("u", ttl=60)) == "old"
    assert http.stale_hits == ["u"]
    with pytest.raises(HttpError):
        run(make(tmp_path / "empty", FakeNet([RawResponse(500, {}, "")])).get_json("u", ttl=60))


def test_summary_numbers():
    data = {
        "heroes": [{"hero_id": 1, "matches": 1200}, {"hero_id": 2, "matches": 2400}],
        "heroes_daily": [{"bucket": 10}, {"bucket": 11}, {"bucket": 11}],
        "bans": [{"hero_id": 1, "matches": 250, "bans": 3}, {"hero_id": 2, "matches": 250, "bans": 9}],
        "items": [{"item_id": 5}, {"item_id": 6}],
    }
    s = summarise(data, provisional_min=2000)
    assert s == {"approx_matches": 300, "heroes_with_stats": 2, "min_hero_matches": 1200, "provisional": True,
                 "ban_matches": 250, "items_with_stats": 2, "days": 2}
