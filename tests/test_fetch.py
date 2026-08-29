from unittest.mock import patch, MagicMock
import requests
from crawler.fetch import fetch_article_text


@patch("crawler.fetch.trafilatura.extract")
@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_extracted_text(mock_get, mock_extract):
    mock_response = MagicMock()
    mock_response.text = "<html><body><p>Real article content.</p></body></html>"
    mock_response.raise_for_status.return_value = None
    mock_get.return_value = mock_response
    mock_extract.return_value = "Real article content."

    result = fetch_article_text("https://example.com/article")

    assert result == "Real article content."
    mock_get.assert_called_once()
    assert mock_get.call_args.kwargs["timeout"] == 10


@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_none_on_http_error(mock_get):
    mock_get.side_effect = requests.RequestException("403 Forbidden")

    result = fetch_article_text("https://example.com/blocked")

    assert result is None


@patch("crawler.fetch.trafilatura.extract")
@patch("crawler.fetch.requests.get")
def test_fetch_article_text_returns_none_when_extraction_empty(mock_get, mock_extract):
    mock_response = MagicMock()
    mock_response.text = "<html></html>"
    mock_response.raise_for_status.return_value = None
    mock_get.return_value = mock_response
    mock_extract.return_value = None

    result = fetch_article_text("https://example.com/empty")

    assert result is None
