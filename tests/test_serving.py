from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


@patch("main.get_supabase_client")
def test_city_feed_returns_rows_for_city(mock_get_client):
    mock_supabase = MagicMock()
    mock_response = MagicMock()
    mock_response.data = [
        {
            "id": "abc123",
            "city": "bangalore",
            "neighborhood": "Lalbagh",
            "category": "protest",
            "headline": "Rally at Lalbagh",
            "subtitle": "Citizens protest.",
            "source_url": "https://example.com/rally",
            "confidence": "high",
        }
    ]
    (
        mock_supabase.table.return_value
        .select.return_value
        .eq.return_value
        .order.return_value
        .limit.return_value
        .execute.return_value
    ) = mock_response
    mock_get_client.return_value = mock_supabase

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["headline"] == "Rally at Lalbagh"
    mock_supabase.table.assert_called_with("city_events")
    mock_supabase.table.return_value.select.return_value.eq.return_value.order.assert_called_with(
        "fetched_at", desc=True
    )
    mock_supabase.table.return_value.select.return_value.eq.return_value.order.return_value.limit.assert_called_with(
        200
    )


@patch("main.get_supabase_client")
def test_city_feed_returns_empty_list_when_no_supabase(mock_get_client):
    mock_get_client.return_value = None

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    assert response.json() == []


def test_city_feed_requires_city_param():
    response = client.get("/city-feed")
    assert response.status_code == 422


def test_city_neighborhoods_returns_bangalore_data():
    response = client.get("/city/bangalore/neighborhoods")

    assert response.status_code == 200
    body = response.json()
    by_id = {n["id"]: n for n in body}
    assert "koramangala" in by_id
    assert by_id["koramangala"]["name"] == "Koramangala"
    assert by_id["koramangala"]["lat"] == 12.9352
    assert by_id["koramangala"]["lon"] == 77.6245
    assert "lalbagh" in by_id
    assert by_id["lalbagh"]["name"] == "Lalbagh"


def test_city_neighborhoods_returns_empty_list_for_unknown_city():
    response = client.get("/city/atlantis/neighborhoods")

    assert response.status_code == 200
    assert response.json() == []
