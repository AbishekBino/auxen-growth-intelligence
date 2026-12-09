"""Stage 11 tests: statistics (T-15), EXP-001 schedule, plan and analysis, benchmark. All data here is SYNTHETIC."""
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps
from sqlalchemy import text
from statsmodels.stats.proportion import confint_proportions_2indep, proportion_confint, proportions_ztest

from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import POSTS
from auxen_growth.pipeline import main as pipeline_main
from auxen_growth.stats import ab, experiments
from test_stage4 import post, write_csv
from test_stage6 import build

BEFORE = date(2026, 12, 7)
AFTER = date(2027, 3, 1)

# A fixed copy of the settings, so editing config/experiments.yaml never breaks the tests
TEST_CONFIG = """
EXP-001:
  hypothesis: B beats A
  unit: post
  variants: {A: usual, B: proof}
  primary_metric: save_share_rate
  guardrails: [like_rate, comment_rate]
  guardrail_max_relative_drop: 0.10
  alpha: 0.05
  power: 0.8
  planned_n_per_arm: 12
  metrics_after_days: 7
  assignment_method: randomised_slot
  format: carousel
  start_date: 2026-12-15
  weekdays: [tue, thu, sat]
  topics: [web_dev, app_dev, ui_ux, graphic_design, ai_automation, data_dashboard]
  times: ["13:00", "19:00"]
  cta_types: [dm, comment]
"""


@pytest.fixture(autouse=True)
def fixed_config(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("cfg") / "experiments.yaml"
    path.write_text(TEST_CONFIG, encoding="utf-8")
    monkeypatch.setattr(experiments, "CONFIG_PATH", path)


def test_the_real_config_file_is_valid():
    path = experiments.ROOT / "config" / "experiments.yaml"
    assert experiments.load_experiment_config(path=path)["primary_metric"] == "save_share_rate"


# ---------- pure statistics ----------

def test_wilson_matches_known_values_and_statsmodels():
    lo, hi = ab.wilson_ci(8, 10)
    assert (round(lo, 4), round(hi, 4)) == (0.4902, 0.9433)
    for x, n in [(0, 7), (7, 7), (3, 11), (120, 1000)]:
        assert ab.wilson_ci(x, n) == pytest.approx(proportion_confint(x, n, method="wilson"), abs=1e-9)
    assert all(math.isnan(v) for v in ab.wilson_ci(0, 0))


def test_two_proportion_test_matches_statsmodels_and_switches_to_fisher():
    big = ab.two_proportion_test(100, 1000, 140, 1000)
    assert big["test_name"] == "two_proportion_z"
    assert big["p_value"] == pytest.approx(proportions_ztest([140, 100], [1000, 1000])[1])
    expected = confint_proportions_2indep(140, 1000, 100, 1000, method="newcomb", compare="diff")
    assert (big["ci_low"], big["ci_high"]) == pytest.approx(expected, abs=1e-9)
    small = ab.two_proportion_test(1, 8, 6, 9)
    assert small["test_name"] == "fisher_exact"
    assert small["p_value"] == pytest.approx(sps.fisher_exact([[1, 7], [6, 3]]).pvalue)


def test_sample_size_and_srm():
    n = ab.required_sample_size_two_prop(0.10, 0.02)
    assert 3800 <= n <= 3880                       # textbook value is about 3,841 per arm
    assert ab.required_sample_size_two_prop(0.10, 0.04) < n
    assert ab.srm_check([150, 850], [0.15, 0.85])["mismatch"] is False
    assert ab.srm_check([500, 500], [0.15, 0.85])["mismatch"] is True


def test_resampling_tests_separate_a_clear_gap_from_no_gap():
    a, b = [1, 2, 3, 4, 5, 6], [11, 12, 13, 14, 15, 16]
    assert ab.permutation_test(a, b) < 0.01 and ab.mann_whitney(a, b) < 0.01
    assert ab.permutation_test(a, a) == 1.0
    lo, hi = ab.bootstrap_diff_ci(a, b)
    assert 0 < lo < 10 < hi
    assert ab.permutation_test(a, b) == ab.permutation_test(a, b)   # same seed, same answer
    with pytest.raises(ValueError):
        ab.permutation_test([1.0], [2.0, 3.0])


def test_power_grows_with_sample_size_and_effect():
    values = np.random.default_rng(1).normal(0.05, 0.02, 60).clip(0.001)
    small = ab.power_simulation(values, 0.3, 6, n_sim=400)
    large = ab.power_simulation(values, 0.3, 40, n_sim=400)
    assert small < large
    assert ab.power_simulation(values, 0.8, 12, n_sim=400) > ab.power_simulation(values, 0.1, 12, n_sim=400)
    assert ab.power_simulation(values, 0.0, 12, n_sim=1000) < 0.09   # no real effect: false alarms near 5%
    assert ab.minimum_detectable_effect(values, 40, n_sim=200) <= ab.minimum_detectable_effect(values, 8, n_sim=200)


def test_funnel_table_and_cramers_v():
    df = pd.DataFrame({"source": ["a"] * 4 + ["b"], "outcome": ["won", "lost", "open", "open", "open"]})
    t = ab.funnel_ci_table(df, "source", min_n=2).set_index("source")
    assert t.loc["a", "win_rate"] == 0.25 and t.loc["a", "decided_win_rate"] == 0.5 and bool(t.loc["a", "enough_n"])
    assert math.isnan(t.loc["b", "decided_win_rate"]) and not t.loc["b", "enough_n"]
    assert ab.cramers_v(["x", "x", "y", "y"], ["p", "p", "q", "q"]) == pytest.approx(1.0)
    assert ab.cramers_v(["x", "x", "y", "y"], ["p", "q", "p", "q"]) == pytest.approx(0.0)


# ---------- schedule and plan ----------

def test_schedule_is_balanced_and_repeatable():
    cfg = experiments.load_experiment_config()
    s = experiments.assign_slots(cfg, 42)
    assert len(s) == 24 and s["date"].is_unique and s["date"].min() == cfg["start_date"]
    assert s["style_variant"].value_counts().to_dict() == {"A": 12, "B": 12}
    for col in ("topic", "time_ist", "cta_type"):
        table = pd.crosstab(s[col], s["style_variant"])
        assert (table["A"] == table["B"]).all()
    assert s.equals(experiments.assign_slots(cfg, 42))
    assert not s["style_variant"].equals(experiments.assign_slots(cfg, 7)["style_variant"])


@pytest.fixture
def exp_db(clean_db, tmp_path, monkeypatch):
    """Clean test database; the plan and schedule are written to a temporary folder, never into your docs."""
    monkeypatch.setattr(experiments, "PLAN_DIR", tmp_path / "docs")
    monkeypatch.setattr(experiments, "SCHEDULE_DIR", tmp_path / "schedule")
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM mart.experiment_result"))
    return tmp_path


def load_posts(folder, rows):
    write_csv(folder, POSTS, rows)
    summary = ingest_all(1, folder)
    assert not summary.aborted and all(r.rejected == 0 for r in summary.results if r.status == "loaded")
    build()


def experiment_posts(per_arm_a, per_arm_b, lift, likes_b=100):
    """Posts that follow the real schedule. B's saves are A's saves plus `lift`."""
    cfg = experiments.load_experiment_config()
    left = {"A": per_arm_a, "B": per_arm_b}
    out = []
    for i, r in enumerate(experiments.assign_slots(cfg, 42).itertuples(), start=1):
        if left[r.style_variant] == 0:
            continue
        left[r.style_variant] -= 1
        is_b = r.style_variant == "B"
        out.append(post(i, publish_datetime=f"{r.date} {r.time_ist}", format="carousel", experiment_id="EXP-001",
                        style_variant=r.style_variant, reach="1000", likes=str(likes_b if is_b else 100),
                        comments="10", saves=str(20 + r.pair + (lift if is_b else 0)), shares="10"))
    return out


def results():
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT * FROM mart.experiment_result"), conn)


def test_plan_without_history_says_insufficient_data_and_is_then_protected(exp_db):
    load_posts(exp_db, [post(1)])
    plan_path, schedule_path = experiments.write_plan(today=BEFORE)
    body = plan_path.read_text(encoding="utf-8")
    assert "insufficient data" in body and "No peeking" in body and body.count("| carousel |") == 0
    assert len(pd.read_csv(schedule_path)) == 24
    with pytest.raises(experiments.ExperimentError, match="already exists"):
        experiments.write_plan(today=BEFORE)
    experiments.write_plan(today=BEFORE, force=True)


def test_plan_with_history_states_a_minimum_detectable_effect(exp_db):
    load_posts(exp_db, [post(i, reach="1000", likes="80", comments="5", saves=str(20 + 3 * i), shares="10")
                        for i in range(1, 13)])
    plan_path, _ = experiments.write_plan(today=BEFORE)
    assert "Minimum detectable effect: about +" in plan_path.read_text(encoding="utf-8")


def test_plan_is_frozen_once_an_experiment_post_exists(exp_db):
    load_posts(exp_db, experiment_posts(1, 1, 0))
    with pytest.raises(experiments.ExperimentError, match="frozen"):
        experiments.write_plan(today=BEFORE, force=True)


def test_runs_with_no_posts(exp_db):
    load_posts(exp_db, [post(1)])
    r = experiments.run_experiment(today=BEFORE)
    assert (r.unlocked, r.n_a, r.n_b) == (False, 0, 0) and "in progress" in r.message
    assert pipeline_main(["experiment"]) == 0


def test_no_peeking_while_the_experiment_is_incomplete(exp_db):
    load_posts(exp_db, experiment_posts(5, 4, 30))
    r = experiments.run_experiment(today=date(2027, 1, 5))
    assert (r.unlocked, r.n_a, r.n_b) == (False, 5, 4)
    t = results()
    assert len(t) == 6 and t[["mean_value", "effect_abs", "p_value"]].isna().all().all()


def write_matching_plan():
    cfg = experiments.load_experiment_config()
    experiments.PLAN_DIR.mkdir(parents=True, exist_ok=True)
    (experiments.PLAN_DIR / "experiment_plan_EXP-001.md").write_text(f"`{experiments.fingerprint(cfg)}`")


@pytest.mark.parametrize("lift, likes_b, verdict", [(40, 100, "adopt B"), (0, 100, "keep A"), (40, 50, "keep A")])
def test_decision_rule_on_a_complete_experiment(exp_db, lift, likes_b, verdict):
    write_matching_plan()
    load_posts(exp_db, experiment_posts(12, 12, lift, likes_b))
    r = experiments.run_experiment(today=date(2027, 1, 1))     # complete, so it unlocks before the due date
    assert r.unlocked and r.message.startswith(f"EXP-001 {verdict}")
    assert "did not follow" not in r.message and "WARNING" not in r.message
    t = results()
    diff = t[(t.metric == "save_share_rate") & (t.test_name == "permutation")].iloc[0]
    assert float(diff["effect_abs"]) == pytest.approx(lift / 1000) and diff["n"] == 24
    assert not t["underpowered"].any() and len(t) == 12


def test_short_experiment_is_directional_only_after_the_due_date(exp_db):
    write_matching_plan()
    load_posts(exp_db, experiment_posts(6, 6, 40))
    r = experiments.run_experiment(today=AFTER)
    assert r.unlocked and "directional only" in r.message and results()["underpowered"].all()


def test_missing_plan_and_off_schedule_posts_are_reported(exp_db):
    rows = experiment_posts(12, 12, 40)
    rows[0]["publish_datetime"] = "2026-12-14 13:00"
    load_posts(exp_db, rows)
    r = experiments.run_experiment(today=AFTER)
    assert "directional only" in r.message and "no pre-registered plan" in r.message
    assert "1 post(s) did not follow the schedule" in r.message


def test_criteo_benchmark_on_a_synthetic_file(tmp_path):
    rng = np.random.default_rng(0)
    treatment = (rng.random(20000) < 0.85).astype(int)
    path = tmp_path / "criteo_SYNTHETIC.csv.gz"
    pd.DataFrame({"f0": 0.0, "treatment": treatment,
                  "conversion": (rng.random(20000) < np.where(treatment, 0.03, 0.02)).astype(int),
                  "visit": (rng.random(20000) < np.where(treatment, 0.10, 0.07)).astype(int),
                  "exposure": 0}).to_csv(path, index=False)
    out = experiments.run_criteo_ab(path, rows=15000)
    assert (out["rows_in_file"], out["rows_used"]) == (20000, 15000) and out["srm"]["mismatch"] is False
    visit = out["uplift"].set_index("metric").loc["visit"]
    assert visit["uplift_abs"] > 0 and visit["abs_ci_low"] < visit["uplift_abs"] < visit["abs_ci_high"]
    assert len(out["arms"]) == 4