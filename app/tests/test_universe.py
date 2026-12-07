"""كون الآراء: 20 رمزاً بأعلى سيولة، أسبوعياً، مع بقاء رموز المراكز المفتوحة.

قرار صاحب الحساب عبر Main، 7 ديسمبر 2026 (رسالة 74519176).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, model_advisors, universe  # noqa: E402


def _tickers(rows):
    return {"data": [{"instId": "%s-USDT" % sym.replace("USDT", ""), "volCcy24h": str(vol)}
                     for sym, vol in rows]}


def _instruments(rows):
    return {"data": [{"instId": "%s-USDT" % sym.replace("USDT", ""), "listTime": str(list_time)}
                     for sym, list_time in rows]}


OLD = 1600000000000  # 2020: قديم بما يكفي


class TestLiquidity(unittest.TestCase):
    def test_ranks_by_volume_and_skips_outsiders_and_new_listings(self):
        newcomer = universe.UNIVERSE[2]   # ليس BTC ولا ETH
        tickers = _tickers([("BTCUSDT", 900.0), ("ETHUSDT", 800.0), (newcomer, 9999.0),
                            ("NOTINUSDT", 5000.0)])
        instruments = _instruments([("BTCUSDT", OLD), ("ETHUSDT", OLD),
                                    (newcomer, 4102444800000)])   # 2100: إدراج حديث
        volumes, fresh = universe.liquidity_map(tickers=tickers, instruments=instruments)
        self.assertEqual(list(volumes), ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(fresh, [newcomer])
        self.assertNotIn("NOTINUSDT", volumes)

    def test_pick_takes_the_top_twenty(self):
        rows = [("BTCUSDT", 1000.0), ("ETHUSDT", 900.0)]
        rows += [(symbol, 10.0) for symbol in universe.UNIVERSE[2:30]]
        state = {}
        record = universe.pick(state, today="2026-12-07",
                               tickers=_tickers(rows), instruments=_instruments([(s, OLD) for s, _ in rows]))
        self.assertEqual(record["source"], "okx_liquidity")
        self.assertEqual(len(record["top_symbols"]), universe.TOP_N)
        self.assertEqual(record["top_symbols"][0], "BTCUSDT")
        self.assertEqual(record["week"], "2026-W50")
        self.assertEqual(state["advisor_universe"]["symbols"], record["symbols"])

    def test_same_week_is_not_picked_again(self):
        rows = [("BTCUSDT", 1000.0)] + [(s, 5.0) for s in universe.UNIVERSE[1:25]]
        state = {}
        universe.pick(state, today="2026-12-07", tickers=_tickers(rows),
                      instruments=_instruments([(s, OLD) for s, _ in rows]))

        def boom(*args, **kwargs):
            raise AssertionError("must not fetch again inside the same week")

        record = universe.pick(state, today="2026-12-09", tickers=boom, instruments=boom)
        self.assertEqual(record["source"], "okx_liquidity")
        self.assertEqual(len(record["symbols"]), universe.TOP_N)

    def test_a_new_week_picks_again(self):
        rows = [("BTCUSDT", 1000.0)] + [(s, 5.0) for s in universe.UNIVERSE[1:25]]
        state = {}
        universe.pick(state, today="2026-12-07", tickers=_tickers(rows),
                      instruments=_instruments([(s, OLD) for s, _ in rows]))
        record = universe.pick(state, today="2026-12-14", tickers=_tickers(rows),
                               instruments=_instruments([(s, OLD) for s, _ in rows]))
        self.assertEqual(record["week"], "2026-W51")

    def test_open_position_stays_even_outside_the_top_twenty(self):
        rows = [("BTCUSDT", 1000.0)] + [(s, 5.0) for s in universe.UNIVERSE[1:25]]
        held = universe.UNIVERSE[-1]
        state = {"positions": [{"symbol": held, "market": "crypto"}]}
        record = universe.pick(state, today="2026-12-07", tickers=_tickers(rows),
                               instruments=_instruments([(s, OLD) for s, _ in rows]))
        self.assertIn(held, record["symbols"])
        self.assertIn(held, record["kept_for_open_positions"])
        self.assertNotIn(held, record["top_symbols"])

    def test_no_liquidity_falls_back_to_the_full_universe(self):
        state = {}
        record = universe.pick(state, today="2026-12-07", tickers={}, instruments={})
        self.assertEqual(record["source"], "full_universe_fallback")
        self.assertEqual(len(record["symbols"]), len(universe.UNIVERSE))

    def test_previous_list_survives_a_failed_fetch(self):
        rows = [("BTCUSDT", 1000.0)] + [(s, 5.0) for s in universe.UNIVERSE[1:25]]
        state = {}
        first = universe.pick(state, today="2026-12-07", tickers=_tickers(rows),
                              instruments=_instruments([(s, OLD) for s, _ in rows]))
        record = universe.pick(state, today="2026-12-14", tickers={}, instruments={})
        self.assertEqual(record["source"], "stored_fallback")
        self.assertEqual(record["symbols"], first["symbols"])


class TestAdvisorSymbolsFollowTheUniverse(unittest.TestCase):
    def tearDown(self):
        model_advisors.set_universe(None)

    def test_twenty_symbols_are_split_across_the_ten_advisors(self):
        chosen = ["BTCUSDT", "ETHUSDT"] + list(universe.UNIVERSE[2:20])
        mapping = model_advisors.set_universe(chosen)
        crypto_ids = [k for k in mapping if not k.startswith("egx_global_")]
        self.assertEqual(len(crypto_ids), 10)
        self.assertEqual(len(mapping), 13)   # 10 رقمية + 3 للمصري والعالمي
        self.assertEqual(mapping["crypto_majors"], ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(set(mapping["altcoins"]), set(chosen) - {"BTCUSDT", "ETHUSDT"})
        for advisor in ("technical", "trend", "meanrev", "volatility", "risk_expert", "skeptic"):
            self.assertEqual(mapping[advisor], chosen, advisor)
        self.assertEqual(set(mapping["macro"]) <= set(chosen), True)

    def test_none_restores_the_full_universe(self):
        model_advisors.set_universe(["BTCUSDT"])
        self.assertEqual(len(model_advisors.CRYPTO), 1)
        model_advisors.set_universe(None)
        self.assertEqual(model_advisors.CRYPTO, model_advisors.ALL_CRYPTO)

    def test_unknown_symbols_are_ignored(self):
        mapping = model_advisors.set_universe(["BTCUSDT", "ZZZUSDT"])
        self.assertEqual(mapping["crypto_majors"], ["BTCUSDT"])
        self.assertNotIn("ZZZUSDT", mapping["technical"])

    def test_call_budget_is_two_hundred(self):
        self.assertEqual(config.MODEL["max_calls_per_run"], 200)


if __name__ == "__main__":
    unittest.main()
