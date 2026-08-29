from crawler.dedupe import canonical_url, title_similarity, is_duplicate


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
