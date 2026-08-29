from city.gazetteer import load_neighborhoods, neighborhood_names, find_neighborhood


def test_load_neighborhoods_returns_real_bangalore_data():
    neighborhoods = load_neighborhoods("bangalore")
    assert len(neighborhoods) >= 10
    ids = {n.id for n in neighborhoods}
    assert "koramangala" in ids
    assert "hebbal" in ids


def test_neighborhood_names_returns_display_names():
    names = neighborhood_names("bangalore")
    assert "Koramangala" in names
    assert "Hebbal" in names


def test_find_neighborhood_matches_by_name_case_insensitive():
    n = find_neighborhood("bangalore", "koramangala")
    assert n is not None
    assert n.id == "koramangala"
    assert n.lat == 12.9352
    assert n.lon == 77.6245


def test_find_neighborhood_returns_none_for_unknown():
    assert find_neighborhood("bangalore", "Atlantis") is None


def test_load_neighborhoods_unknown_city_raises():
    import pytest
    with pytest.raises(ValueError, match="city_not_found"):
        load_neighborhoods("nowhere")
