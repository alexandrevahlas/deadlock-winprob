import math

from model_fixtures import synthetic_rows

from deadlock_winprob.train_model import worth_table

ROWS = synthetic_rows(300, seed=1)


class ClaimsAndKills:
    """A stand-in model: claims are worth 0.10 and kills 0.05 each, for either team."""

    def predict(self, f: dict) -> float:
        claims = f["mid_boss_claims_0"] - f["mid_boss_claims_1"]
        kills = f["mid_boss_kills_0"] - f["mid_boss_kills_1"]
        return 0.5 + 0.10 * claims + 0.05 * kills


def test_a_steal_is_weighed_against_the_enemy_claiming_the_mid_boss():
    worth = worth_table(ClaimsAndKills(), ROWS)

    steals = [w for w in worth if w["event"] == "Mid Boss steal vs enemy claim" and w["delta"] is not None]
    assert steals
    for w in steals:
        # Steal: Team0 claim, Team1 kill (0.10 - 0.05). Enemy claim: Team1 claim and kill (-0.15).
        assert math.isclose(w["delta"], 0.20)
