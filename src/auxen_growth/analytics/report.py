"""Join the notebooks of one folder into a single HTML report.

Business question: how do I show all my analysis in one file that anyone can open in a browser?
Why it matters:    a recruiter can read one page without installing Python or running anything.
How to read it:    the report shows what each notebook printed THE LAST TIME YOU RAN AND SAVED IT.
                   This code does not run the notebooks. Run each one ("Run All") and save it first.

    python -m auxen_growth.analytics.report auxen     writes reports/EDA_REPORT_auxen.html
    python -m auxen_growth.analytics.report retail    writes reports/EDA_REPORT_retail.html
"""
import sys
from pathlib import Path

import nbformat
from nbconvert import HTMLExporter

from ..config import ROOT

NOTEBOOK_DIR = ROOT / "notebooks"
REPORT_DIR = ROOT / "reports"
TITLES = {"auxen": "Auxen Growth Intelligence: Auxen analysis (own business data)",
          "retail": "Auxen Growth Intelligence: public retail data analysis (UK 2009-2011, not Auxen data)"}


def merge_notebooks(paths: list[Path], title: str) -> nbformat.NotebookNode:
    merged = nbformat.v4.new_notebook()
    merged.cells.append(nbformat.v4.new_markdown_cell(f"# {title}"))
    for path in paths:
        merged.cells.extend(nbformat.read(path, as_version=4).cells)
    return merged


def export_html(kind: str, notebook_dir: Path | None = None, out_dir: Path | None = None) -> Path:
    folder = (notebook_dir or NOTEBOOK_DIR) / kind
    paths = sorted(folder.glob("*.ipynb"))
    if not paths:
        raise FileNotFoundError(f"no notebooks found in {folder}")
    body, _ = HTMLExporter().from_notebook_node(merge_notebooks(paths, TITLES[kind]))
    out_dir = out_dir or REPORT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"EDA_REPORT_{kind}.html"
    out.write_text(body, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in TITLES:
        print("usage: python -m auxen_growth.analytics.report auxen|retail")
        return 2
    try:
        print(f"report written: {export_html(args[0])}")
    except FileNotFoundError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())