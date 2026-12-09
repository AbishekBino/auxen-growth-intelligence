"""EXP-001 (Instagram post-style test), funnel confidence intervals, and the public Criteo A/B benchmark.

Commands:
  python -m auxen_growth.stats.experiments plan      write the schedule and the pre-registered plan
  python -m auxen_growth.stats.experiments funnel    win rates with confidence intervals
  python -m auxen_growth.pipeline experiment         analyse EXP-001 (outcomes stay hidden until it is complete)
"""
import argparse
import hashlib
import json
import logging
import math
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import text

from .. import db
from ..config import ROOT, get_settings
from ..gates import load_gates
from . import ab

log = logging.getLogger("auxen_growth")

CONFIG_PATH = ROOT / "config" / "experiments.yaml"
PLAN_DIR = ROOT / "docs"
SCHEDULE_DIR = ROOT / "data" / "raw" / "auxen"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
REQUIRED = ("hypothesis", "unit", "variants", "primary_metric", "guardrails", "guardrail_max_relative_drop",
            "alpha", "power", "planned_n_per_arm", "metrics_after_days", "assignment_method", "format",
            "start_date", "weekdays", "topics", "times", "cta_types")
METRIC_COLUMNS = ["reach", "likes", "comments", "saves", "shares"]


class ExperimentError(Exception):
    """A setup problem the owner can fix. The message says how."""


@dataclass
class ExperimentResult:
    unlocked: bool
    n_a: int
    n_b: int
    message: str


def load_experiment_config(exp_id: str = "EXP-001", path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if exp_id not in data:
        raise ExperimentError(f"{path.name} has no experiment called {exp_id}")
    cfg = data[exp_id]
    missing = [k for k in REQUIRED if k not in cfg]
    if missing:
        raise ExperimentError(f"{path.name} {exp_id} is missing: {missing}")
    if set(cfg["variants"]) != {"A", "B"}:
        raise ExperimentError("variants must be exactly A and B")
    if not isinstance(cfg["start_date"], date):
        raise ExperimentError("start_date must be written as YYYY-MM-DD without quotes")
    bad_days = [d for d in cfg["weekdays"] if d not in WEEKDAYS]
    if bad_days or not cfg["weekdays"]:
        raise ExperimentError(f"weekdays must be from {WEEKDAYS}")
    if int(cfg["planned_n_per_arm"]) < 2:
        raise ExperimentError("planned_n_per_arm must be at least 2")
    return {**cfg, "exp_id": exp_id}


def fingerprint(cfg: dict) -> str:
    """A short code for the settings. If the settings change after pre-registration, the code changes."""
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()[:16]


def assign_slots(cfg: dict, seed: int) -> pd.DataFrame:
    """Randomised posting schedule, balanced on topic, time and call-to-action.

    Slots come in pairs that share topic, time and CTA. A seeded coin flip decides whether A or B goes first,
    so each style gets exactly the same mix and neither is favoured by the calendar.
    """
    n_pairs = int(cfg["planned_n_per_arm"])
    wanted = {WEEKDAYS.index(d) for d in cfg["weekdays"]}
    dates, day = [], cfg["start_date"]
    while len(dates) < 2 * n_pairs:
        if day.weekday() in wanted:
            dates.append(day)
        day += timedelta(days=1)
    rng = np.random.default_rng(seed)
    topics, times, ctas = cfg["topics"], cfg["times"], cfg["cta_types"]
    rows = []
    for pair in range(n_pairs):
        order = ["A", "B"] if rng.random() < 0.5 else ["B", "A"]
        for k, variant in enumerate(order):
            slot = 2 * pair + k
            rows.append({
                "slot": slot + 1, "pair": pair + 1, "date": dates[slot],
                "time_ist": times[pair % len(times)], "style_variant": variant,
                "topic": topics[pair % len(topics)], "cta_type": ctas[(pair // len(times)) % len(ctas)],
                "format": cfg["format"], "experiment_id": cfg["exp_id"],
            })
    return pd.DataFrame(rows)


def analysis_date(cfg: dict, schedule: pd.DataFrame) -> date:
    """The day the last post's metrics are due. Outcomes may be read from this day even if posts were missed."""
    return schedule["date"].max() + timedelta(days=int(cfg["metrics_after_days"]))


def _posts(exp_id: str) -> pd.DataFrame:
    with db.get_engine().connect() as conn:
        if not conn.execute(text("SELECT to_regclass('mart.fact_post') IS NOT NULL")).scalar_one():
            raise ExperimentError("mart.fact_post does not exist yet: run 'python -m auxen_growth.pipeline build-marts' first")
        df = pd.read_sql(text(
            "SELECT post_id, publish_datetime, format, style_variant, experiment_id, reach, likes, comments, saves, shares "
            "FROM mart.fact_post ORDER BY publish_datetime, post_id"), conn)
    for col in METRIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["is_exp"] = df["experiment_id"].fillna("").str.upper() == exp_id.upper()
    df["arm"] = df["style_variant"].fillna("").str.upper()
    return df


def _with_rates(posts: pd.DataFrame) -> pd.DataFrame:
    """Keep only posts with every number filled in and reach above 0, then calculate the rates."""
    full = posts.dropna(subset=METRIC_COLUMNS)
    full = full[full["reach"] > 0].copy()
    full["save_share_rate"] = (full["saves"] + full["shares"]) / full["reach"]
    full["like_rate"] = full["likes"] / full["reach"]
    full["comment_rate"] = full["comments"] / full["reach"]
    return full


# ---------- pre-registration ----------

def _mde_text(cfg: dict, history: pd.DataFrame, seed: int) -> str:
    need = load_gates()["comparison_min_n"]
    metric = cfg["primary_metric"]
    n = len(history)
    if n < need:
        return (f"**Cannot be estimated: insufficient data.** It needs at least {need} earlier posts with full metrics; "
                f"there are {n}. The experiment can still run, but its sensitivity is unknown in advance.")
    values = history[metric].to_numpy()
    if values.mean() <= 0:
        return f"**Cannot be estimated:** all {n} earlier posts have a {metric} of zero."
    mde = ab.minimum_detectable_effect(values, int(cfg["planned_n_per_arm"]), alpha=cfg["alpha"],
                                       power=cfg["power"], seed=seed)
    basis = f"Based on {n} earlier posts: mean {metric} {values.mean():.4f}, standard deviation {values.std(ddof=1):.4f}."
    if mde is None:
        return (f"{basis}\n\nEven a 300% lift would be detected less than {cfg['power']:.0%} of the time. "
                "Expect a result that cannot separate the two styles.")
    return (f"{basis}\n\n**Minimum detectable effect: about +{mde:.0%} relative** "
            f"(B's mean would need to be about {values.mean() * (1 + mde):.4f}) with {cfg['power']:.0%} power "
            f"and {cfg['planned_n_per_arm']} posts per arm. Smaller real differences will probably be missed.")


def render_plan(cfg: dict, schedule: pd.DataFrame, history: pd.DataFrame, seed: int, today: date) -> str:
    table = "\n".join(
        f"| {r.slot} | {r.pair} | {r.date} | {r.time_ist} | {r.style_variant} | {r.topic} | {r.cta_type} |"
        for r in schedule.itertuples())
    guards = ", ".join(cfg["guardrails"])
    return f"""# Pre-registered experiment plan: {cfg['exp_id']}

Written on {today} before the first experiment post. The git commit date of this file is the proof.
Settings fingerprint: `{fingerprint(cfg)}` (random seed {seed})

## Hypothesis
{cfg['hypothesis']}

- **A:** {cfg['variants']['A']}
- **B:** {cfg['variants']['B']}
- Unit: one Instagram {cfg['unit']}. Format for both styles: {cfg['format']}.

## Metrics
- Primary: `{cfg['primary_metric']}` = (saves + shares) / reach, averaged over posts.
- Guardrails: {guards} (likes / reach, comments / reach).
- Every number is typed in exactly {cfg['metrics_after_days']} days after the post is published.

## Sample size and what it can detect
Planned: {cfg['planned_n_per_arm']} posts per arm.

{_mde_text(cfg, history, seed)}

## Analysis (fixed now)
1. Effect = mean(B) - mean(A).
2. 95% bootstrap confidence interval of the effect (this decides).
3. Permutation test p-value (two-sided, alpha {cfg['alpha']}).
4. Mann-Whitney p-value as a robustness check.
5. **No peeking:** outcomes are not calculated until both arms have {cfg['planned_n_per_arm']} complete posts,
   or until {analysis_date(cfg, schedule)}, whichever comes first.
6. If more posts than planned exist, only the first {cfg['planned_n_per_arm']} per arm are used.

## Decision rule
- **Adopt B** only if the confidence interval is entirely above 0 AND every guardrail holds.
- A guardrail holds if B's mean is no more than {cfg['guardrail_max_relative_drop']:.0%} below A's mean.
- Otherwise **keep A**.
- If either arm has fewer than {cfg['planned_n_per_arm']} complete posts, the result is **directional only**
  and B is not adopted on it.

## Rules while posting
- Post in the slot's order, date, time, style, topic and call-to-action.
- A and B in the same pair cover the same topic with different content.
- No paid promotion on any experiment post.
- In `auxen_posts.csv` set `experiment_id` = {cfg['exp_id']} and `style_variant` = A or B.
- A post that goes out on another date or in the other style is reported as a deviation.

## Limitations
- Posts are not users: the same followers see both styles.
- Reach depends on Instagram's algorithm, which we do not control.
- Saves and shares show interest, not revenue.
- One account and a short period; the result may not apply elsewhere.
- The test compares the two arms as independent groups and does not use the pairing, which is usually cautious.

## Posting schedule
| Slot | Pair | Date | Time (IST) | Style | Topic | CTA |
|---|---|---|---|---|---|---|
{table}
"""


def write_plan(exp_id: str = "EXP-001", force: bool = False, today: date | None = None) -> tuple[Path, Path]:
    today = today or date.today()
    cfg = load_experiment_config(exp_id)
    seed = get_settings().random_seed
    posts = _posts(exp_id)
    plan_path = PLAN_DIR / f"experiment_plan_{exp_id}.md"
    schedule_path = SCHEDULE_DIR / f"{exp_id.lower().replace('-', '')}_schedule.csv"
    if posts["is_exp"].any():
        raise ExperimentError(f"{exp_id} posts already exist, so the plan is frozen. Changing it now would not be pre-registration.")
    if plan_path.exists() and not force:
        raise ExperimentError(f"{plan_path.name} already exists. Add --force only if you have not posted anything yet.")
    if cfg["start_date"] <= today:
        raise ExperimentError(f"start_date {cfg['start_date']} is not in the future. Move it in config/experiments.yaml.")
    schedule = assign_slots(cfg, seed)
    history = _with_rates(posts[~posts["is_exp"]])
    document = render_plan(cfg, schedule, history, seed, today)
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    schedule_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(document, encoding="utf-8")
    schedule.to_csv(schedule_path, index=False)
    return plan_path, schedule_path


# ---------- analysis ----------

def _plan_warning(cfg: dict) -> str:
    plan_path = PLAN_DIR / f"experiment_plan_{cfg['exp_id']}.md"
    if not plan_path.exists():
        return "no pre-registered plan found"
    if f"`{fingerprint(cfg)}`" not in plan_path.read_text(encoding="utf-8"):
        return "settings changed after the plan was written"
    return ""


def _deviations(cfg: dict, posts: pd.DataFrame, schedule: pd.DataFrame) -> int:
    planned = {(r.date, r.style_variant) for r in schedule.itertuples()}
    return sum((p.publish_datetime.date(), p.arm) not in planned or p.format != cfg["format"]
               for p in posts.itertuples())


def _row(cfg, metric, arm, n, underpowered, note, **values) -> dict:
    row = {"exp_id": cfg["exp_id"], "scope": "auxen", "metric": metric, "arm": arm, "n": n,
           "underpowered": underpowered, "decision_note": note,
           "mean_value": None, "ci_low": None, "ci_high": None, "effect_abs": None, "effect_rel": None,
           "p_value": None, "test_name": None}
    for key, value in values.items():
        row[key] = None if isinstance(value, float) and math.isnan(value) else value
    return row


def _save(exp_id: str, rows: list[dict]) -> None:
    """Replace the previous result for this experiment (one transaction)."""
    cols = list(rows[0])
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM mart.experiment_result WHERE exp_id = :e AND scope = 'auxen'"), {"e": exp_id})
        conn.execute(text(f"INSERT INTO mart.experiment_result ({', '.join(cols)}) "
                          f"VALUES ({', '.join(':' + c for c in cols)})"), rows)


def run_experiment(exp_id: str = "EXP-001", today: date | None = None) -> ExperimentResult:
    today = today or date.today()
    cfg = load_experiment_config(exp_id)
    seed = get_settings().random_seed
    planned = int(cfg["planned_n_per_arm"])
    schedule = assign_slots(cfg, seed)
    metrics = [cfg["primary_metric"], *cfg["guardrails"]]

    all_posts = _posts(exp_id)
    exp = all_posts[all_posts["is_exp"] & all_posts["arm"].isin(["A", "B"])]
    complete = _with_rates(exp)
    arms = {arm: complete[complete["arm"] == arm].head(planned) for arm in ("A", "B")}
    n = {arm: len(part) for arm, part in arms.items()}
    underpowered = min(n.values()) < planned

    notes = []
    warning = _plan_warning(cfg)
    if warning and len(exp):
        notes.append(f"WARNING: {warning}")
    deviations = _deviations(cfg, exp, schedule)
    if deviations:
        notes.append(f"{deviations} post(s) did not follow the schedule")

    due = analysis_date(cfg, schedule)
    unlocked = not underpowered or today >= due
    counts = f"A {n['A']}/{planned}, B {n['B']}/{planned} complete posts"

    if not unlocked or min(n.values()) < 2:
        if not unlocked:
            head = f"in progress: {counts}; outcomes hidden until both arms are complete or {due}"
        else:
            head = f"insufficient data: {counts}"
        note = "; ".join([head, *notes])
        _save(exp_id, [_row(cfg, m, arm, n[arm], underpowered, note) for m in metrics for arm in ("A", "B")])
        return ExperimentResult(False, n["A"], n["B"], f"{exp_id} {note}")

    alpha = float(cfg["alpha"])
    stats_by_metric, failed_guardrails = {}, []
    for metric in metrics:
        a, b = arms["A"][metric].to_numpy(), arms["B"][metric].to_numpy()
        effect = float(b.mean() - a.mean())
        relative = effect / float(a.mean()) if a.mean() else math.nan
        lo, hi = ab.bootstrap_diff_ci(a, b, alpha=alpha, seed=seed)
        stats_by_metric[metric] = {
            "a": a, "b": b, "effect": effect, "relative": relative, "lo": lo, "hi": hi,
            "p_perm": ab.permutation_test(a, b, seed=seed), "p_mw": ab.mann_whitney(a, b),
        }
        if metric in cfg["guardrails"] and b.mean() < a.mean() * (1 - float(cfg["guardrail_max_relative_drop"])):
            failed_guardrails.append(metric)

    primary = stats_by_metric[cfg["primary_metric"]]
    summary = (f"{cfg['primary_metric']} B-A = {primary['effect']:+.4f} "
               f"(95% CI {primary['lo']:+.4f} to {primary['hi']:+.4f}); {counts}")
    guard_text = f"guardrails failed: {', '.join(failed_guardrails)}" if failed_guardrails else "guardrails held"
    if underpowered or warning:
        verdict = "directional only, do not adopt B on this"
    elif primary["lo"] > 0 and not failed_guardrails:
        verdict = "adopt B"
    else:
        verdict = "keep A"
    note = "; ".join([verdict, summary, guard_text, *notes])

    rows = []
    for metric, s in stats_by_metric.items():
        for arm, values in (("A", s["a"]), ("B", s["b"])):
            lo, hi = ab.bootstrap_mean_ci(values, alpha=alpha, seed=seed)
            rows.append(_row(cfg, metric, arm, n[arm], underpowered, note,
                             mean_value=float(values.mean()), ci_low=lo, ci_high=hi))
        rows.append(_row(cfg, metric, "B-A", n["A"] + n["B"], underpowered, note,
                         ci_low=s["lo"], ci_high=s["hi"], effect_abs=s["effect"], effect_rel=s["relative"],
                         p_value=s["p_perm"], test_name="permutation"))
        rows.append(_row(cfg, metric, "B-A", n["A"] + n["B"], underpowered, note,
                         effect_abs=s["effect"], p_value=s["p_mw"], test_name="mann_whitney"))
    _save(exp_id, rows)
    return ExperimentResult(True, n["A"], n["B"], f"{exp_id} {note}")


# ---------- funnel intervals ----------

def funnel_report(group: str) -> pd.DataFrame:
    """Business question: which source / service / client type wins more, and how sure can we be?"""
    queries = {
        "source": "SELECT c.channel_code AS source, f.outcome FROM mart.fact_lead f JOIN mart.dim_channel c USING (channel_key)",
        "service": "SELECT s.service_code AS service, f.outcome FROM mart.fact_lead f JOIN mart.dim_service s USING (service_key)",
        "client_type": "SELECT COALESCE(client_type, 'unknown') AS client_type, outcome FROM mart.fact_lead",
    }
    with db.get_engine().connect() as conn:
        df = pd.read_sql(text(queries[group]), conn)
    return ab.funnel_ci_table(df, group, min_n=load_gates()["comparison_min_n"])


# ---------- public benchmark (NOT Auxen data) ----------

def run_criteo_ab(sample_path: str | Path, rows: int | None = None, seed: int | None = None,
                  treatment_share: float = 0.85) -> dict:
    """A/B analysis of the Criteo uplift benchmark: SRM check, rate per arm, uplift with CIs.

    Compares by assigned group ('treatment'), not by who actually saw an ad ('exposure'):
    exposure is not randomised, so comparing on it would be biased.
    """
    settings = get_settings()
    seed = settings.random_seed if seed is None else seed
    rows = settings.criteo_sample_rows if rows is None else rows
    df = pd.read_csv(sample_path, usecols=["treatment", "conversion", "visit"], dtype="int8")
    total = len(df)
    if rows and rows < total:
        df = df.sample(n=rows, random_state=seed)

    n_control, n_treated = int((df["treatment"] == 0).sum()), int((df["treatment"] == 1).sum())
    srm = ab.srm_check([n_control, n_treated], [1 - treatment_share, treatment_share])
    arms, uplift = [], []
    for metric in ("visit", "conversion"):
        x_c = int(df.loc[df["treatment"] == 0, metric].sum())
        x_t = int(df.loc[df["treatment"] == 1, metric].sum())
        for name, x, n in (("control", x_c, n_control), ("treated", x_t, n_treated)):
            lo, hi = ab.wilson_ci(x, n)
            arms.append({"metric": metric, "arm": name, "n": n, "successes": x, "rate": x / n,
                         "ci_low": lo, "ci_high": hi})
        test = ab.two_proportion_test(x_c, n_control, x_t, n_treated)
        rel_lo, rel_hi = ab.relative_uplift_ci(x_c, n_control, x_t, n_treated)
        uplift.append({"metric": metric, "uplift_abs": test["effect_abs"], "abs_ci_low": test["ci_low"],
                       "abs_ci_high": test["ci_high"], "uplift_rel": test["effect_rel"], "rel_ci_low": rel_lo,
                       "rel_ci_high": rel_hi, "p_value": test["p_value"], "test_name": test["test_name"]})
    return {"rows_in_file": total, "rows_used": len(df), "seed": seed, "srm": srm,
            "arms": pd.DataFrame(arms), "uplift": pd.DataFrame(uplift)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m auxen_growth.stats.experiments")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="write the EXP-001 schedule and pre-registered plan")
    plan.add_argument("--force", action="store_true", help="overwrite a plan, only before the first experiment post")
    funnel = sub.add_parser("funnel", help="win rates with confidence intervals")
    funnel.add_argument("--by", choices=["source", "service", "client_type"], default="source")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "plan":
            plan_path, schedule_path = write_plan(force=args.force)
            print(f"plan written:     {plan_path}\nschedule written: {schedule_path}\n"
                  "Read the plan, then commit it BEFORE the first experiment post.")
        else:
            table = funnel_report(args.by)
            print(table.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
            print("\nIntervals are 95% Wilson. enough_n = False means too few decided leads to compare.\n"
                  "Observed differences are not proof of cause.")
    except ExperimentError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())