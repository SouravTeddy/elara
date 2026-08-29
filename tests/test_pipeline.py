from unittest.mock import patch, MagicMock
from crawler.pipeline import run_crawl_cycle, CrawlSummary
from crawler.search import SearchResult
from crawler.extract_news import ExtractedNewsItem
from crawler.extract_events import ExtractedEvent


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_writes_news_and_event_rows(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh", lat=12.9507, lon=77.5848)

    mock_search_news.return_value = [
        SearchResult(title="Rally at Lalbagh", link="https://example.com/rally", snippet="...")
    ]
    mock_search_web.return_value = [
        SearchResult(title="Events today", link="https://example.com/events", snippet="...")
    ]
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="protest", neighborhood="Lalbagh", headline="Rally at Lalbagh",
        subtitle="Citizens protest.", confidence="high", source_language="English",
        event_time=None,
    )
    mock_extract_events.return_value = [
        ExtractedEvent(headline="Music Night", subtitle="At a venue.",
                        neighborhood="Lalbagh", confidence="high")
    ]

    mock_supabase = MagicMock()
    mock_anthropic = MagicMock()

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=mock_anthropic,
        serper_api_key="fake-key",
    )

    assert isinstance(summary, CrawlSummary)
    assert summary.city_id == "bangalore"
    assert summary.written == 2  # one news item + one event
    upsert_calls = mock_supabase.table.return_value.upsert.call_args_list
    assert len(upsert_calls) == 2
    # Both rows store the gazetteer's stable id ("lalbagh"), not the raw
    # LLM-extracted display name ("Lalbagh") — this is what makes the
    # frontend's neighborhood -> coordinates lookup deterministic.
    written_neighborhoods = {call.args[0]["neighborhood"] for call in upsert_calls}
    assert written_neighborhoods == {"lalbagh"}


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_skips_failed_fetch(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    mock_neighborhood_names.return_value = []
    mock_search_news.return_value = [
        SearchResult(title="Blocked article", link="https://example.com/blocked", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = None  # fetch failed (e.g. 403)

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    assert summary.written == 0
    mock_extract_news.assert_not_called()


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_handles_no_supabase_client(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """When supabase_client is None (local/dev mode), the pipeline still
    runs search/fetch/extract but skips the write step without crashing.
    Uses non-empty search/extract results so this actually exercises the
    "extracted but not written" path, rather than trivially passing because
    there was nothing to write in the first place."""
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh")
    mock_search_news.return_value = [
        SearchResult(title="Rally at Lalbagh", link="https://example.com/rally", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="protest", neighborhood="Lalbagh", headline="Rally at Lalbagh",
        subtitle="Citizens protest.", confidence="high", source_language="English",
        event_time=None,
    )

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=None,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # The pipeline ran all the way through extraction (proving None-supabase
    # doesn't short-circuit early)...
    assert summary.fetched == 1
    assert summary.extracted == 1
    # ...but genuinely skipped the write step rather than crashing on it.
    assert summary.written == 0
