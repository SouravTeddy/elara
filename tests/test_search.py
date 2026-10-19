from datetime import datetime, timezone
from unittest.mock import patch, MagicMock
from crawler.search import search_news, search_web, SearchResult, parse_result_date


@patch("crawler.search.requests.post")
def test_search_news_parses_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "news": [
            {
                "title": "Bengaluru citizens rally at Lalbagh",
                "link": "https://example.com/rally",
                "snippet": "Over 100 citizens protested...",
                "date": "2 hours ago",
                "source": "The Hindu",
            }
        ]
    }
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_news("Bangalore protest", api_key="fake-key")

    assert len(results) == 1
    assert results[0] == SearchResult(
        title="Bengaluru citizens rally at Lalbagh",
        link="https://example.com/rally",
        snippet="Over 100 citizens protested...",
        date="2 hours ago",
        source="The Hindu",
    )
    mock_post.assert_called_once()
    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["json"]["q"] == "Bangalore protest"
    assert call_kwargs["headers"]["X-API-KEY"] == "fake-key"


@patch("crawler.search.requests.post")
def test_search_news_empty_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {}
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_news("obscure query", api_key="fake-key")
    assert results == []


@patch("crawler.search.requests.post")
def test_search_web_parses_organic_results(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "organic": [
            {
                "title": "Events Happening Today in Bangalore",
                "link": "https://highape.com/bangalore/dates/today",
                "snippet": "Discover events...",
            }
        ]
    }
    mock_response.raise_for_status.return_value = None
    mock_post.return_value = mock_response

    results = search_web("events in Bangalore today", api_key="fake-key")

    assert len(results) == 1
    assert results[0].title == "Events Happening Today in Bangalore"
    assert results[0].link == "https://highape.com/bangalore/dates/today"
    assert results[0].date is None
    assert results[0].source is None


_NOW = datetime(2026, 10, 19, 12, 0, 0, tzinfo=timezone.utc)


def test_parse_result_date_relative_hours():
    assert parse_result_date("2 hours ago", now=_NOW) == _NOW.replace(hour=10)


def test_parse_result_date_relative_weeks():
    from datetime import timedelta
    assert parse_result_date("3 weeks ago", now=_NOW) == _NOW - timedelta(weeks=3)


def test_parse_result_date_singular_unit():
    from datetime import timedelta
    assert parse_result_date("1 day ago", now=_NOW) == _NOW - timedelta(days=1)


def test_parse_result_date_yesterday():
    from datetime import timedelta
    assert parse_result_date("Yesterday", now=_NOW) == _NOW - timedelta(days=1)


def test_parse_result_date_just_now():
    assert parse_result_date("Just now", now=_NOW) == _NOW


def test_parse_result_date_absolute():
    assert parse_result_date("20 Aug 2026", now=_NOW) == datetime(2026, 8, 20, tzinfo=timezone.utc)


def test_parse_result_date_unparseable_returns_none():
    assert parse_result_date("sometime recently", now=_NOW) is None


def test_parse_result_date_none_input_returns_none():
    assert parse_result_date(None, now=_NOW) is None


def test_parse_result_date_case_insensitive():
    from datetime import timedelta
    assert parse_result_date("2 HOURS AGO", now=_NOW) == _NOW - timedelta(hours=2)
