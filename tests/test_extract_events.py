from unittest.mock import MagicMock
from crawler.extract_events import extract_events_list, ExtractedEvent

NEIGHBORHOODS = ["Koramangala", "JP Nagar"]


def _mock_client(response_text: str) -> MagicMock:
    client = MagicMock()
    message = MagicMock()
    content_block = MagicMock()
    content_block.text = response_text
    message.content = [content_block]
    client.messages.create.return_value = message
    return client


def test_extract_events_list_parses_multiple_events():
    client = _mock_client(
        '[{"headline": "Japanese Kintsugi", "subtitle": "Workshop at Koramangala, Aug 29", '
        '"neighborhood": "Koramangala", "confidence": "high"},'
        '{"headline": "Golden Ace Shooting Academy", "subtitle": "Experience at JP Nagar", '
        '"neighborhood": "JP Nagar", "confidence": "high"}]'
    )

    results = extract_events_list("Listing page text with two events.", NEIGHBORHOODS, client, "Bangalore")

    assert len(results) == 2
    assert results[0] == ExtractedEvent(
        headline="Japanese Kintsugi",
        subtitle="Workshop at Koramangala, Aug 29",
        neighborhood="Koramangala",
        confidence="high",
        topics=[],
    )
    assert results[1].headline == "Golden Ace Shooting Academy"


def test_extract_events_list_empty_array_for_non_listing_page():
    client = _mock_client("[]")

    results = extract_events_list("Generic homepage text with no distinct events.", NEIGHBORHOODS, client, "Bangalore")

    assert results == []


def test_extract_events_list_returns_empty_on_invalid_json():
    client = _mock_client("not json")

    results = extract_events_list("Some page.", NEIGHBORHOODS, client, "Bangalore")

    assert results == []


def test_extract_events_list_returns_empty_on_api_error():
    client = MagicMock()
    client.messages.create.side_effect = Exception("API down")

    results = extract_events_list("Some page.", NEIGHBORHOODS, client, "Bangalore")

    assert results == []
