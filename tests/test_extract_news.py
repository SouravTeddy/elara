from unittest.mock import MagicMock
from crawler.extract_news import extract_news_item, ExtractedNewsItem

NEIGHBORHOODS = ["Koramangala", "Lalbagh", "Hebbal"]


def _mock_client(response_text: str) -> MagicMock:
    client = MagicMock()
    message = MagicMock()
    content_block = MagicMock()
    content_block.text = response_text
    message.content = [content_block]
    client.messages.create.return_value = message
    return client


def test_extract_news_item_parses_valid_json():
    client = _mock_client(
        '{"category": "protest", "neighborhood": "Lalbagh", '
        '"headline": "Rally at Lalbagh", "subtitle": "Citizens protest park rules.", '
        '"confidence": "high", "source_language": "English", "event_time": null}'
    )

    result = extract_news_item("Some article text about a rally.", NEIGHBORHOODS, client, "Bangalore")

    assert result == ExtractedNewsItem(
        category="protest",
        neighborhood="Lalbagh",
        headline="Rally at Lalbagh",
        subtitle="Citizens protest park rules.",
        confidence="high",
        source_language="English",
        event_time=None,
        topics=[],
    )


def test_extract_news_item_strips_markdown_code_fences():
    client = _mock_client(
        '```json\n{"category": "traffic", "neighborhood": "Hebbal", '
        '"headline": "Tunnel delays", "subtitle": "Congestion expected.", '
        '"confidence": "high", "source_language": "English", "event_time": null}\n```'
    )

    result = extract_news_item("Article about traffic.", NEIGHBORHOODS, client, "Bangalore")

    assert result is not None
    assert result.category == "traffic"


def test_extract_news_item_returns_none_on_invalid_json():
    client = _mock_client("not valid json at all")

    result = extract_news_item("Some article.", NEIGHBORHOODS, client, "Bangalore")

    assert result is None


def test_extract_news_item_returns_none_on_api_error():
    client = MagicMock()
    client.messages.create.side_effect = Exception("API down")

    result = extract_news_item("Some article.", NEIGHBORHOODS, client, "Bangalore")

    assert result is None
