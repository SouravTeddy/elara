from fastapi.testclient import TestClient
import main
from main import app

client = TestClient(app)


class _FakeResult:
    def __init__(self, data=None, count=None):
        self.data = data or []
        self.count = count


class _FakeQuery:
    """Minimal stand-in for the supabase-py chainable query builder — just
    enough of the interface main.py actually calls (table/select/eq/gte/
    upsert/insert/execute) to exercise the anti-abuse logic without a real
    network call."""

    def __init__(self, result: _FakeResult):
        self._result = result

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def gte(self, *a, **k):
        return self

    def upsert(self, *a, **k):
        return self

    def insert(self, *a, **k):
        return self

    def execute(self):
        return self._result


class FakeSupabase:
    """existing_user=None simulates a brand-new device (no app_users row
    yet); recent_point_events simulates how many point_earned rows the
    rate-limit query would find in the last minute."""

    def __init__(self, existing_user=None, recent_point_events=0):
        self._existing_user = existing_user
        self._recent_point_events = recent_point_events

    def table(self, name):
        if name == "app_users":
            data = [self._existing_user] if self._existing_user else []
            return _FakeQuery(_FakeResult(data=data))
        if name == "app_events":
            return _FakeQuery(_FakeResult(count=self._recent_point_events))
        raise AssertionError(f"unexpected table: {name}")


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_track_without_supabase_configured_is_a_noop(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)

    response = client.post(
        "/track",
        json={"device_id": "11111111-1111-1111-1111-111111111111", "event_type": "session_start"},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "skipped"}


def test_track_rejects_unknown_event_type(monkeypatch):
    monkeypatch.setattr(main, "get_supabase_client", lambda: FakeSupabase())

    response = client.post(
        "/track",
        json={"device_id": "22222222-2222-2222-2222-222222222222", "event_type": "give_me_points"},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "rejected", "reason": "unknown_event_type"}


def test_track_city_unlock_rejected_when_points_insufficient(monkeypatch):
    # Server's own record says 5 points; the ladder's first rung costs 20.
    # A forged client-side "unlocked_count"/"points" can't buy the unlock —
    # only what the server itself has on record counts.
    monkeypatch.setattr(
        main, "get_supabase_client",
        lambda: FakeSupabase(existing_user={"device_id": "d", "points": 5, "unlocked_count": 0}),
    )

    response = client.post(
        "/track",
        json={"device_id": "d", "event_type": "city_unlock", "city": "Mumbai"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "insufficient_points"
    assert body["points"] == 5  # untouched, not deducted


def test_track_point_earned_rejected_past_rate_limit(monkeypatch):
    monkeypatch.setattr(
        main, "get_supabase_client",
        lambda: FakeSupabase(
            existing_user={"device_id": "d", "points": 3, "unlocked_count": 0},
            recent_point_events=main.MAX_POINT_EVENTS_PER_MINUTE,
        ),
    )

    response = client.post("/track", json={"device_id": "d", "event_type": "point_earned"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "rate_limited"
    assert body["points"] == 3  # not incremented
