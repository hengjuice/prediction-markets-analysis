from datetime import date

from app.services import market_parsing


def test_outcomes_from_tokens_list():
    market = {"tokens": [{"token_id": "1", "outcome": "Yes"}, {"token_id": "2", "outcome": "No"}]}
    assert market_parsing.outcomes(market) == [("Yes", "1"), ("No", "2")]


def test_outcomes_from_clob_token_ids_json_strings():
    market = {"clobTokenIds": '["1", "2"]', "outcomes": '["Yes", "No"]'}
    assert market_parsing.outcomes(market) == [("Yes", "1"), ("No", "2")]


def test_outcomes_from_clob_token_ids_native_lists():
    market = {"clobTokenIds": ["1", "2"], "outcomes": ["Yes", "No"]}
    assert market_parsing.outcomes(market) == [("Yes", "1"), ("No", "2")]


def test_yes_token_matches_case_insensitively():
    market = {"tokens": [{"token_id": "1", "outcome": "yes"}, {"token_id": "2", "outcome": "No"}]}
    assert market_parsing.yes_token(market) == "1"


def test_yes_token_missing_returns_none():
    market = {"tokens": [{"token_id": "1", "outcome": "Draw"}]}
    assert market_parsing.yes_token(market) is None


def test_token_prices_maps_parallel_arrays():
    market = {"clobTokenIds": '["1", "2"]', "outcomePrices": '["0.6", "0.4"]'}
    assert market_parsing.token_prices(market) == {"1": 0.6, "2": 0.4}


def test_token_prices_skips_unparseable_entries():
    market = {"clobTokenIds": ["1", "2"], "outcomePrices": ["0.6", "not-a-number"]}
    assert market_parsing.token_prices(market) == {"1": 0.6}


def test_token_prices_empty_when_no_price_data():
    assert market_parsing.token_prices({"question": "no prices here"}) == {}


def test_number_prefers_first_present_key():
    assert market_parsing.number({"a": None, "b": "3.5"}, "a", "b") == 3.5


def test_number_falls_back_to_default():
    assert market_parsing.number({}, "missing", default=1.5) == 1.5


def test_number_raises_without_default():
    try:
        market_parsing.number({}, "missing")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_next_match_date_parses_end_date():
    assert market_parsing.next_match_date({"endDate": "2026-09-17T00:00:00Z"}) == date(2026, 9, 17)


def test_next_match_date_none_when_missing():
    assert market_parsing.next_match_date({}) is None


def test_market_group_strips_last_slug_segment():
    assert market_parsing.market_group({"slug": "lal-bet-get-2026-09-17-bet"}) == "lal-bet-get-2026-09-17"


def test_market_group_returns_whole_slug_without_dash():
    assert market_parsing.market_group({"slug": "standalone"}) == "standalone"


def test_market_group_empty_without_slug():
    assert market_parsing.market_group({}) == ""


def test_extract_search_keyword_from_win_question():
    assert market_parsing.extract_search_keyword("Will Real Betis Balompié win on 2026-09-17?") == "Real Betis Balompié"


def test_extract_search_keyword_none_for_unrelated_question():
    assert market_parsing.extract_search_keyword("Will there be no change in Fed interest rates?") is None
