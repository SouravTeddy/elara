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
        .execute.return_value
    ) = mock_response
    mock_get_client.return_value = mock_supabase

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["headline"] == "Rally at Lalbagh"
    mock_supabase.table.assert_called_with("city_events")


@patch("main.get_supabase_client")
def test_city_feed_returns_empty_list_when_no_supabase(mock_get_client):
    mock_get_client.return_value = None

    response = client.get("/city-feed", params={"city": "bangalore"})

    assert response.status_code == 200
    assert response.json() == []


def test_city_feed_requires_city_param():
    response = client.get("/city-feed")
    assert response.status_code == 422
