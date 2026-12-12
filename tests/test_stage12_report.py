"""Report export test: notebooks of one folder become one HTML file. Notebooks here are tiny SYNTHETIC ones.

Business question: does the export join the notebooks in order and keep what each one printed?
Why it matters:    the report is what a recruiter reads, so it must not silently lose a notebook.
How to read it:    both tests should pass.
"""
import nbformat
import pytest

from auxen_growth.analytics import report


def tiny_notebook(path, heading, printed):
    nb = nbformat.v4.new_notebook()
    nb.cells.append(nbformat.v4.new_markdown_cell(f"## {heading}"))
    cell = nbformat.v4.new_code_cell("print('x')")
    cell.outputs = [nbformat.v4.new_output("stream", name="stdout", text=printed)]
    nb.cells.append(cell)
    nbformat.write(nb, path)


def test_notebooks_are_joined_in_file_order_with_their_outputs(tmp_path):
    folder = tmp_path / "nb" / "auxen"
    folder.mkdir(parents=True)
    tiny_notebook(folder / "02_second.ipynb", "Second notebook", "output two")
    tiny_notebook(folder / "01_first.ipynb", "First notebook", "output one")
    out = report.export_html("auxen", notebook_dir=tmp_path / "nb", out_dir=tmp_path / "reports")
    html = out.read_text(encoding="utf-8")
    assert out.name == "EDA_REPORT_auxen.html"
    assert html.index("First notebook") < html.index("Second notebook")
    assert "output one" in html and "output two" in html and "own business data" in html


def test_empty_folder_is_a_readable_error(tmp_path):
    (tmp_path / "nb" / "retail").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="no notebooks"):
        report.export_html("retail", notebook_dir=tmp_path / "nb", out_dir=tmp_path / "r")
    assert report.main(["bad"]) == 2