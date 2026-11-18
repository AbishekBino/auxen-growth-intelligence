"""The four Auxen input files, described once.

Stage 3 uses this to write the header-only templates and docs/data_dictionary.md.
Stage 4 will use the same lists to check every row, so the rules never drift apart.
"""
import csv
from dataclasses import dataclass

from ..config import ROOT

TEMPLATES_DIR = ROOT / "data" / "templates"
DICTIONARY_PATH = ROOT / "docs" / "data_dictionary.md"

SOURCES = (
    "instagram_organic", "instagram_dm", "whatsapp", "referral", "linkedin",
    "marketplace_freelance", "website_form", "college_network", "cold_outreach", "other",
)
LEAD_TYPES = ("inbound", "outbound")
SERVICES = ("web_dev", "app_dev", "ui_ux", "graphic_design", "ai_automation", "data_dashboard", "other")
CLIENT_TYPES = ("student_academic", "small_business", "individual", "agency", "other")
OUTCOMES = ("open", "won", "lost")
LOST_REASONS = ("price", "no_response", "scope", "timing", "competitor", "other")
PAYMENT_STATUSES = ("paid", "partial", "pending")
POST_FORMATS = ("poster", "carousel", "reel", "story", "text")
STYLE_VARIANTS = ("A", "B", "none")
CTA_TYPES = ("dm", "link_in_bio", "comment", "none")


@dataclass(frozen=True)
class Column:
    name: str
    type: str                       # text | integer | number | boolean | date | datetime
    required: bool = False          # must always be filled in
    allowed: tuple[str, ...] = ()   # allowed values; empty means any value of that type
    rule: str = ""                  # plain-English note shown in the data dictionary


@dataclass(frozen=True)
class FileContract:
    file_name: str
    table: str
    key: str
    description: str
    columns: tuple[Column, ...]

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


LEADS = FileContract(
    "auxen_leads.csv", "raw.auxen_leads", "lead_id",
    "One row per lead (a possible client who contacted you or you contacted).",
    (
        Column("lead_id", "text", True, rule="Unique. Pattern L-0001, L-0002 and so on."),
        Column("client_id", "text", rule="Pseudonym like C-001, never a real name. Required when outcome is won."),
        Column("created_date", "date", True, rule="The day the lead first appeared."),
        Column("source", "text", True, SOURCES, "Where the lead came from."),
        Column("source_detail", "text", rule="Optional short note. No personal names."),
        Column("utm_campaign", "text", rule="Optional campaign tag. No personal names."),
        Column("lead_type", "text", True, LEAD_TYPES, "inbound = they contacted you. outbound = you contacted them."),
        Column("service_interest", "text", True, SERVICES, "What they asked about."),
        Column("client_type", "text", allowed=CLIENT_TYPES),
        Column("region", "text", rule="Indian state, or unknown."),
        Column("first_response_date", "date", rule="The day you first replied."),
        Column("qualified_flag", "boolean", rule="true if budget and need are confirmed. Empty counts as false."),
        Column("qualified_date", "date", rule="Required if qualified_flag is true."),
        Column("proposal_sent_date", "date"),
        Column("quote_value_inr", "number", rule="0 or more."),
        Column("outcome", "text", True, OUTCOMES, "open = still running."),
        Column("outcome_date", "date", rule="Required if outcome is won or lost."),
        Column("lost_reason", "text", allowed=LOST_REASONS, rule="Fill when outcome is lost."),
        Column("acquisition_effort_hours", "number", rule="Hours spent winning this lead. 0 or more."),
        Column("ad_spend_inr", "number", rule="0 or more. Empty counts as 0."),
    ),
)

PROJECTS = FileContract(
    "auxen_projects.csv", "raw.auxen_projects", "project_id",
    "One row per project you delivered or are delivering.",
    (
        Column("project_id", "text", True, rule="Unique. Pattern P-0001."),
        Column("lead_id", "text", rule="Optional. The lead this project came from; must exist in auxen_leads."),
        Column("client_id", "text", rule="Pseudonym like C-001."),
        Column("service_type", "text", True, rule="What you delivered. Tip: reuse the service_interest words so funnel and profit line up."),
        Column("start_date", "date", rule="Booked revenue is grouped by this date."),
        Column("delivery_date", "date"),
        Column("revenue_inr", "number", True, rule="Project price in INR, plain number."),
        Column("payment_status", "text", allowed=PAYMENT_STATUSES),
        Column("estimated_hours", "number"),
        Column("actual_hours", "number"),
        Column("repeat_client", "boolean", rule="true if this client bought from you before."),
    ),
)

COSTS = FileContract(
    "auxen_project_costs.csv", "raw.auxen_project_costs", "project_id",
    "One row per project. A project with no row has unknown costs, not zero costs.",
    (
        Column("project_id", "text", True, rule="Unique. Must exist in auxen_projects."),
        Column("software_cost_inr", "number", rule="Leave empty if unknown. Write 0 only if it truly cost nothing."),
        Column("hosting_cost_inr", "number"),
        Column("api_cost_inr", "number"),
        Column("contractor_cost_inr", "number"),
        Column("misc_cost_inr", "number"),
    ),
)

POSTS = FileContract(
    "auxen_posts.csv", "raw.auxen_posts", "post_id",
    "One row per Instagram post. The metric columns are a manual fallback if the API is not used.",
    (
        Column("post_id", "text", True, rule="Unique. Pattern IG-0001."),
        Column("publish_datetime", "datetime", True, rule="YYYY-MM-DD HH:MM in IST, 24-hour clock."),
        Column("format", "text", True, POST_FORMATS),
        Column("style_variant", "text", allowed=STYLE_VARIANTS, rule="A or B for experiment posts, none otherwise."),
        Column("experiment_id", "text", rule="Example EXP-001. Empty if not part of an experiment."),
        Column("topic", "text"),
        Column("cta_type", "text", allowed=CTA_TYPES, rule="The call to action on the post."),
        Column("has_offer", "boolean"),
        Column("instagram_media_id", "text", rule="Optional."),
        Column("reach", "integer", rule="Fill 7 days after posting."),
        Column("likes", "integer"),
        Column("comments", "integer"),
        Column("saves", "integer"),
        Column("shares", "integer"),
        Column("profile_visits", "integer"),
    ),
)

CONTRACTS = (LEADS, PROJECTS, COSTS, POSTS)


def write_templates() -> list[str]:
    """Write a header-only CSV for each contract into data/templates/."""
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for c in CONTRACTS:
        path = TEMPLATES_DIR / c.file_name
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerow(c.column_names)
        written.append(c.file_name)
    return written


def render_dictionary() -> str:
    lines = [
        "# Data dictionary: Auxen input files",
        "",
        "<!-- Generated by `python -m auxen_growth.ingest.contracts`. Edit contracts.py, not this file. -->",
        "",
        "## Rules for every file",
        "",
        "- Files go in `data/raw/auxen/` (never committed to Git). UTF-8 CSV with a header row.",
        "- Dates are `YYYY-MM-DD`. Money is INR as a plain number (no symbol, no commas).",
        "- An empty cell means unknown. Do not write 0 for something you do not know.",
        "- Booleans are `true` or `false`.",
        "- No personal data: no names, phones, emails or handles. Leads are `L-0001`, clients are `C-001`.",
        "",
    ]
    for c in CONTRACTS:
        lines += [
            f"## {c.file_name}",
            "",
            c.description,
            "",
            f"Loads into `{c.table}`. Unique key: `{c.key}`.",
            "",
            "| Column | Type | Required | Allowed values | Rule |",
            "|---|---|---|---|---|",
        ]
        for col in c.columns:
            allowed = ", ".join(f"`{v}`" for v in col.allowed)
            lines.append(
                f"| `{col.name}` | {col.type} | {'yes' if col.required else 'no'} | {allowed} | {col.rule} |"
            )
        lines.append("")
    return "\n".join(lines)


def write_dictionary() -> None:
    DICTIONARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    DICTIONARY_PATH.write_text(render_dictionary(), encoding="utf-8")


if __name__ == "__main__":
    print("templates written:", ", ".join(write_templates()))
    write_dictionary()
    print("dictionary written:", DICTIONARY_PATH.relative_to(ROOT))