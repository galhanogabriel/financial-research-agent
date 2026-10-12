import httpx
import pytest

from fra.data.http import HttpClient, ResponseCache, send_with_retries
from fra.errors import AuthError, HostNotAllowed, InvalidRequest, NotFound, QuotaExhausted, RateLimited


def make_client(handler, tmp_path=None, **kwargs):
    cache = ResponseCache(tmp_path / "cache.sqlite3") if tmp_path else None
    return HttpClient(
        user_agent="Test test@example.com",
        allowed_hosts={"data.sec.gov"},
        cache=cache,
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,  # don't actually wait in tests
        **kwargs,
    )


def test_user_agent_header_is_sent():
    seen = {}

    def handler(request):
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json={"ok": True})

    make_client(handler).get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    assert seen["ua"] == "Test test@example.com"


def test_host_allowlist():
    client = make_client(lambda r: httpx.Response(200, json={}))
    with pytest.raises(HostNotAllowed):
        client.get_json("https://evil.example.com/x.json", ttl_seconds=60)


def test_retries_transient_errors_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"n": 1})

    events = []
    client = make_client(handler, on_event=events.append)
    assert client.get_json("https://data.sec.gov/x.json", ttl_seconds=60) == {"n": 1}
    assert len(calls) == 3
    assert [e["event"] for e in events].count("retry") == 2


def test_gives_up_after_max_retries_on_429():
    client = make_client(lambda r: httpx.Response(429, text="slow down"), max_retries=2)
    with pytest.raises(RateLimited):
        client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)


def test_daily_quota_is_not_retried():
    calls = []

    def send():
        calls.append(1)
        return httpx.Response(429, text='{"error": "Quota exceeded for GenerateRequestsPerDayPerProject"}')

    with pytest.raises(QuotaExhausted):
        send_with_retries(send, url="https://x", sleep=lambda s: None)
    assert len(calls) == 1


@pytest.mark.parametrize("status,error", [(400, InvalidRequest), (403, AuthError), (404, NotFound)])
def test_client_errors_are_not_retried(status, error):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status, text="no")

    with pytest.raises(error):
        make_client(handler).get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    assert len(calls) == 1


def test_a_rejected_request_keeps_the_whole_response_body():
    """The message shows the first 500 characters, as before; `body` holds all of it for callers that parse it."""
    long_body = '{"error": {"message": "' + "x" * 900 + '"}}'
    client = make_client(lambda request: httpx.Response(400, text=long_body))
    with pytest.raises(InvalidRequest) as raised:
        client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    assert raised.value.body == long_body
    assert str(raised.value) == f"HTTP 400 from https://data.sec.gov/x.json: {long_body[:500]}"


def test_body_is_optional_on_every_http_error():
    assert InvalidRequest("m").body is None and NotFound("m", url="u", status=404).body is None
    assert InvalidRequest("m", url="u", status=400, body="b").body == "b"


def test_retry_after_header_is_honoured():
    delays = []
    responses = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={})])
    send_with_retries(lambda: next(responses), url="https://x", sleep=delays.append)
    assert delays == [7.0]


def test_cache_hit_avoids_second_request(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"v": 1})

    client = make_client(handler, tmp_path)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    assert len(calls) == 1


def test_expired_cache_refetches(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"v": 1})

    client = make_client(handler, tmp_path)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=-1)  # already expired
    assert len(calls) == 2


def test_no_cache_flag(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"v": 1})

    client = make_client(handler, tmp_path, use_cache=False)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    client.get_json("https://data.sec.gov/x.json", ttl_seconds=60)
    assert len(calls) == 2
