import yaml

from auxen_growth.config import ROOT
from auxen_growth.ingest.contracts import CONTRACTS, DICTIONARY_PATH, SOURCES, TEMPLATES_DIR


def test_template_headers_match_contracts():
    for c in CONTRACTS:
        first_line = (TEMPLATES_DIR / c.file_name).read_text(encoding="utf-8").splitlines()[0]
        assert first_line == ",".join(c.column_names), c.file_name


def test_no_duplicate_column_names():
    for c in CONTRACTS:
        assert len(c.column_names) == len(set(c.column_names)), c.file_name


def test_key_column_is_required_and_present():
    for c in CONTRACTS:
        assert c.key in c.column_names
        assert next(col for col in c.columns if col.name == c.key).required


def test_dictionary_mentions_every_column():
    text = DICTIONARY_PATH.read_text(encoding="utf-8")
    for c in CONTRACTS:
        for name in c.column_names:
            assert f"`{name}`" in text, f"{c.file_name}: {name}"


def test_channels_cover_exactly_the_lead_sources():
    channels = yaml.safe_load((ROOT / "config" / "channels.yaml").read_text(encoding="utf-8"))
    assert set(channels) == set(SOURCES)