from datetime import datetime, timezone
from unittest.mock import patch, MagicMock
from crawler.pipeline import run_crawl_cycle, CrawlSummary, _validate_event_time, _is_result_too_old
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
        event_time=None, topics=[],
    )
    mock_extract_events.return_value = [
        ExtractedEvent(headline="Music Night", subtitle="At a venue.",
                        neighborhood="Lalbagh", confidence="high", topics=[])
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
    # The table's primary key is `id` (a generated UUID never supplied in
    # the row); without an explicit conflict target PostgREST resolves
    # against the primary key, finds no conflict, and attempts a plain
    # INSERT that violates the `dedupe_key` unique constraint. Every upsert
    # must target dedupe_key explicitly.
    for call in upsert_calls:
        assert call.kwargs.get("on_conflict") == "dedupe_key"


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
        event_time=None, topics=[],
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


def test_validate_event_time_accepts_iso():
    assert _validate_event_time("2026-08-30T18:00:00") == "2026-08-30T18:00:00"


def test_validate_event_time_rejects_malformed_text():
    assert _validate_event_time("Aug 30, 6pm") is None


def test_validate_event_time_handles_none():
    assert _validate_event_time(None) is None


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_writes_none_for_malformed_event_time(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """The LLM prompt asks for ISO time or null, but nothing enforces that.
    A malformed event_time string must never crash the pipeline or be
    written verbatim into the timestamptz column — it must be coerced to
    None instead."""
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
        event_time="tomorrow evening",  # malformed, not ISO 8601
        topics=[],
    )

    mock_supabase = MagicMock()

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    assert summary.written == 1
    written_row = mock_supabase.table.return_value.upsert.call_args_list[0].args[0]
    assert written_row["event_time"] is None


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_continues_after_search_failure(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """A raised exception from search_news for one query template must not
    abort the whole cycle — later templates and Path B must still run."""
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh")

    def flaky_search_news(query, api_key):
        if query == "Bangalore":
            raise RuntimeError("Serper 500")
        return [
            SearchResult(title="Traffic jam", link="https://example.com/traffic", snippet="...")
        ]

    mock_search_news.side_effect = flaky_search_news
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="traffic", neighborhood="Lalbagh", headline="Traffic jam",
        subtitle="Bad traffic.", confidence="high", source_language="English",
        event_time=None, topics=[],
    )

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=MagicMock(),
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # The failing "Bangalore" template raised, but "Bangalore protest" and
    # "Bangalore traffic" still ran and produced a written row.
    assert summary.written >= 1


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_continues_after_write_failure(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """A raised exception from _write_row (e.g. a Postgres error) for one
    result must not abort the whole cycle — later results must still be
    processed."""
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh")
    mock_search_news.return_value = [
        SearchResult(title="Rally one", link="https://example.com/one", snippet="..."),
        SearchResult(title="Rally two", link="https://example.com/two", snippet="..."),
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    # Deliberately distinct headlines — identical ones would now be
    # correctly caught by is_semantic_duplicate (same neighborhood, same
    # category, near-identical text), which would make this test's second
    # item never reach the write step at all, for the wrong reason.
    mock_extract_news.side_effect = [
        ExtractedNewsItem(
            category="protest", neighborhood="Lalbagh", headline="Rally over water supply",
            subtitle="Citizens protest.", confidence="high", source_language="English",
            event_time=None, topics=[],
        ),
        ExtractedNewsItem(
            category="protest", neighborhood="Lalbagh", headline="Separate rally over bus fares",
            subtitle="Citizens protest.", confidence="high", source_language="English",
            event_time=None, topics=[],
        ),
    ]

    mock_supabase = MagicMock()
    mock_supabase.table.return_value.upsert.return_value.execute.side_effect = [
        RuntimeError("Postgres error"), None,
    ]

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # First result's write raised; second result's write still happened.
    assert summary.written == 1


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_skips_item_matching_recent_db_history(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """A story already written to the DB within the lookback window (by an
    earlier crawl cycle, possibly from a different publisher) must stop a
    near-identical same-neighborhood story from being written again —
    this is the actual cross-cycle repetition bug, which the old
    in-memory-only seen_urls/seen_titles could never catch."""
    mock_neighborhood_names.return_value = ["Lalbagh"]
    mock_find_neighborhood.return_value = MagicMock(id="lalbagh")
    mock_search_news.return_value = [
        SearchResult(title="Rally at Lalbagh", link="https://example.com/rally2", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="protest", neighborhood="Lalbagh", headline="Citizens rally at Lalbagh park",
        subtitle="Citizens protest.", confidence="high", source_language="English",
        event_time=None, topics=[],
    )

    mock_supabase = MagicMock()
    mock_supabase.table.return_value.select.return_value.eq.return_value.gte.return_value.execute.return_value.data = [
        {"headline": "Citizens rally at Lalbagh gardens", "neighborhood": "lalbagh", "category": "protest"},
    ]

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # Extraction happened (the Claude call was made and paid for)...
    assert summary.extracted == 1
    # ...but it was recognized as a duplicate of recent DB history and not written.
    assert summary.written == 0
    mock_supabase.table.return_value.upsert.assert_not_called()


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_keeps_similar_headline_different_neighborhood(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """The exact false-positive this fix exists to prevent: a new item
    with a textually similar headline to recent history, but about a
    DIFFERENT neighborhood, must still be written — not silently dropped
    the way the old flat-threshold title_similarity check would have."""
    mock_neighborhood_names.return_value = ["Hebbal"]
    mock_find_neighborhood.return_value = MagicMock(id="hebbal")
    mock_search_news.return_value = [
        SearchResult(title="Traffic diverted near Hebbal", link="https://example.com/traffic2", snippet="...")
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="traffic", neighborhood="Hebbal", headline="Traffic diverted near Hebbal",
        subtitle="Diversion in effect.", confidence="high", source_language="English",
        event_time=None, topics=[],
    )

    mock_supabase = MagicMock()
    mock_supabase.table.return_value.select.return_value.eq.return_value.gte.return_value.execute.return_value.data = [
        {"headline": "Traffic diverted near Silk Board", "neighborhood": "silk-board", "category": "traffic"},
    ]

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    assert summary.written == 1
    mock_supabase.table.return_value.upsert.assert_called_once()


_NOW = datetime(2026, 10, 19, 12, 0, 0, tzinfo=timezone.utc)


def test_is_result_too_old_true_for_old_date():
    assert _is_result_too_old("3 weeks ago", now=_NOW) is True


def test_is_result_too_old_false_for_fresh_date():
    assert _is_result_too_old("2 hours ago", now=_NOW) is False


def test_is_result_too_old_false_for_missing_date():
    # Can't prove staleness without a date — must not block on absence.
    assert _is_result_too_old(None, now=_NOW) is False


def test_is_result_too_old_false_for_unparseable_date():
    assert _is_result_too_old("sometime recently", now=_NOW) is False


def test_is_result_too_old_boundary_just_inside_cutoff():
    # _MAX_RESULT_AGE_DAYS is 2 — 1 day 23 hours ago is still within it.
    assert _is_result_too_old("47 hours ago", now=_NOW) is False


def test_is_result_too_old_boundary_just_past_cutoff():
    assert _is_result_too_old("49 hours ago", now=_NOW) is True


@patch("crawler.pipeline.find_neighborhood")
@patch("crawler.pipeline.neighborhood_names")
@patch("crawler.pipeline.extract_events_list")
@patch("crawler.pipeline.extract_news_item")
@patch("crawler.pipeline.fetch_article_text")
@patch("crawler.pipeline.search_web")
@patch("crawler.pipeline.search_news")
def test_run_crawl_cycle_skips_old_news_result_without_fetching(
    mock_search_news,
    mock_search_web,
    mock_fetch,
    mock_extract_news,
    mock_extract_events,
    mock_neighborhood_names,
    mock_find_neighborhood,
):
    """The actual bug this fix exists for: a generic query ranks an old
    article highly on Google News. It must never reach fetch/extract —
    confirmed here by asserting fetch_article_text is never called at all
    for an old-dated result, even though a fresh-dated result in the same
    batch proceeds normally."""
    mock_neighborhood_names.return_value = []
    mock_search_news.return_value = [
        SearchResult(title="Old civic story", link="https://example.com/old", snippet="...", date="3 weeks ago"),
        SearchResult(title="Fresh civic story", link="https://example.com/fresh", snippet="...", date="2 hours ago"),
    ]
    mock_search_web.return_value = []
    mock_fetch.return_value = "fetched article text"
    mock_extract_news.return_value = ExtractedNewsItem(
        category="civic", neighborhood=None, headline="Fresh civic story",
        subtitle="Something happened recently.", confidence="high",
        source_language="English", event_time=None, topics=[],
    )

    mock_supabase = MagicMock()

    summary = run_crawl_cycle(
        city_id="bangalore",
        city_name="Bangalore",
        supabase_client=mock_supabase,
        anthropic_client=MagicMock(),
        serper_api_key="fake-key",
    )

    # Only the fresh result should ever reach fetch_article_text.
    fetched_links = [call.args[0] for call in mock_fetch.call_args_list]
    assert fetched_links == ["https://example.com/fresh"]
    assert summary.fetched == 1
    assert summary.written == 1
