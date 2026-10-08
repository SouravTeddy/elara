from crawler.dedupe import canonical_url, title_similarity, is_duplicate, is_semantic_duplicate


def test_canonical_url_strips_tracking_params():
    url = "https://example.com/article?utm_source=twitter&id=5"
    assert canonical_url(url) == "https://example.com/article?id=5"


def test_canonical_url_strips_fragment():
    assert canonical_url("https://example.com/a#section") == "https://example.com/a"


def test_canonical_url_leaves_clean_url_unchanged():
    assert canonical_url("https://example.com/a?id=5") == "https://example.com/a?id=5"


def test_title_similarity_identical_is_one():
    assert title_similarity("Bengaluru rally at Lalbagh", "Bengaluru rally at Lalbagh") == 1.0


def test_title_similarity_different_is_low():
    assert title_similarity("Bengaluru rally at Lalbagh", "Hebbal tunnel traffic") < 0.3


def test_title_similarity_near_duplicate_is_high():
    a = "Bengaluru citizens rally at Lalbagh against Parks Act amendment"
    b = "Citizens rally at Lalbagh against Bengaluru Parks Act amendment"
    assert title_similarity(a, b) > 0.7


def test_is_duplicate_true_for_seen_url():
    seen_urls = {"https://example.com/a"}
    assert is_duplicate("New title", "https://example.com/a", seen_urls, []) is True


def test_is_duplicate_true_for_similar_title():
    seen_titles = ["Bengaluru citizens rally at Lalbagh against Parks Act amendment"]
    dup_title = "Citizens rally at Lalbagh against Bengaluru Parks Act amendment"
    assert is_duplicate(dup_title, "https://example.com/b", set(), seen_titles) is True


def test_is_duplicate_false_for_new_item():
    assert is_duplicate("Completely different story", "https://example.com/c", set(), []) is False


# is_semantic_duplicate — real headline pairs measured directly against
# production data (see pipeline.py's comment above is_semantic_duplicate).
# Plain title_similarity alone wrongly flags both of these as duplicates;
# folding in neighborhood is what the fix actually relies on.

def test_semantic_duplicate_false_for_similar_text_different_neighborhood():
    existing = [{"headline": "Traffic diverted near Silk Board", "neighborhood": "silk-board", "category": "traffic"}]
    assert is_semantic_duplicate(
        "Traffic diverted near Hebbal", "hebbal", "traffic", existing,
    ) is False


def test_semantic_duplicate_false_for_similar_text_different_neighborhood_civic():
    existing = [{"headline": "BBMP begins pothole repair work in Koramangala", "neighborhood": "koramangala", "category": "civic"}]
    assert is_semantic_duplicate(
        "BBMP begins pothole repair work in Jayanagar", "jayanagar", "civic", existing,
    ) is False


def test_semantic_duplicate_true_for_same_neighborhood_same_category():
    existing = [{"headline": "Water supply disrupted in HSR Layout today", "neighborhood": "hsr-layout", "category": "civic"}]
    assert is_semantic_duplicate(
        "Water supply disrupted today in HSR Layout", "hsr-layout", "civic", existing,
    ) is True


def test_semantic_duplicate_requires_higher_bar_when_category_differs():
    # Same neighborhood, same rough wording, but different category — the
    # moderate same-neighborhood-same-category bar (0.6) must NOT apply
    # here; this needs the stricter 0.8 bar instead, so two genuinely
    # different stories in the same place (a civic report vs a crime
    # report) don't get merged just because they're both about that place.
    existing = [{"headline": "Garbage pileup reported in Indiranagar", "neighborhood": "indiranagar", "category": "civic"}]
    assert is_semantic_duplicate(
        "Noise complaint reported in Indiranagar", "indiranagar", "crime", existing,
    ) is False


def test_semantic_duplicate_true_for_near_identical_text_even_without_neighborhood():
    # No location signal to lean on (neighborhood unresolved on both
    # sides), but the text is a near-verbatim repost — still caught by the
    # conservative no-match fallback threshold.
    existing = [{"headline": "Bangalore techie raises $2M for his startup", "neighborhood": None, "category": "business"}]
    assert is_semantic_duplicate(
        "Bangalore techie raises $2M for his startup", None, "business", existing,
    ) is True


def test_semantic_duplicate_false_for_unresolved_neighborhoods_moderate_similarity():
    existing = [{"headline": "Fee hike protest at Bangalore University", "neighborhood": None, "category": "protest"}]
    assert is_semantic_duplicate(
        "Fee hike protest at Mysore University", None, "protest", existing,
    ) is False
