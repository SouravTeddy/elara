from unittest.mock import patch, MagicMock
from crawler.search import search_news, search_web, SearchResult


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
