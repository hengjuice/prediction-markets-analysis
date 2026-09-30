from app.services.sports_scanner import BotConfig, SportsBettingBot


def make_bot(**config_overrides) -> SportsBettingBot:
    return SportsBettingBot(client=None, config=BotConfig(**config_overrides))


def test_stake_returns_zero_for_nonpositive_price():
    bot = make_bot()
    assert bot._stake(probability=0.6, price=0.0, bankroll=100) == 0.0
    assert bot._stake(probability=0.6, price=-0.1, bankroll=100) == 0.0


def test_stake_returns_zero_when_kelly_is_negative():
    # probability below price (no edge) -> Kelly fraction is negative -> clamped to 0
    bot = make_bot()
    assert bot._stake(probability=0.4, price=0.6, bankroll=100) == 0.0


def test_stake_is_capped_by_max_bet():
    bot = make_bot(max_bet=2.0, bankroll_fraction=1.0, kelly_fraction=1.0)
    stake = bot._stake(probability=0.9, price=0.1, bankroll=1000)
    assert stake == 2.0


def test_stake_is_capped_by_bankroll_fraction():
    bot = make_bot(max_bet=1000.0, bankroll_fraction=0.02, kelly_fraction=1.0)
    stake = bot._stake(probability=0.9, price=0.1, bankroll=100)
    assert stake == 2.0  # 2% of 100


def test_stake_scales_with_kelly_fraction():
    bot_full = make_bot(max_bet=1000.0, bankroll_fraction=1.0, kelly_fraction=1.0)
    bot_quarter = make_bot(max_bet=1000.0, bankroll_fraction=1.0, kelly_fraction=0.25)
    full = bot_full._stake(probability=0.7, price=0.5, bankroll=100)
    quarter = bot_quarter._stake(probability=0.7, price=0.5, bankroll=100)
    # quarter-Kelly should stake roughly a quarter of full-Kelly (allowing for rounding)
    assert quarter == round(full / 4, 2)


def test_stake_known_kelly_value():
    # probability=0.6, price=0.5 -> odds=1, kelly = (0.6*1 - 0.4)/1 = 0.2
    # with kelly_fraction=1 and no other caps, stake = bankroll * 0.2
    bot = make_bot(max_bet=1000.0, bankroll_fraction=1.0, kelly_fraction=1.0)
    stake = bot._stake(probability=0.6, price=0.5, bankroll=100)
    assert stake == 20.0
