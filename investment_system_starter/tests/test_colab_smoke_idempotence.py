import json
from pathlib import Path


def test_colab_workspace_notebook_is_valid_and_python_cells_compile():
    notebook = Path(__file__).resolve().parents[1] / "notebooks" / "colab_workspace.ipynb"
    document = json.loads(notebook.read_text(encoding="utf-8"))
    assert document["nbformat"] == 4
    assert document["cells"]

    code_cells = [cell for cell in document["cells"] if cell["cell_type"] == "code"]
    assert code_cells
    for index, cell in enumerate(code_cells):
        source = "".join(cell["source"])
        compile(source, f"{notebook.name}:cell-{index}", "exec")

    all_source = "\n".join(
        "".join(cell["source"]) for cell in document["cells"]
    )
    assert "COLAB_SMOKE_TEST: PASS" in all_source
    assert "execution_authorized" in all_source
    assert "/api/v1/backtesting/run" in all_source
    assert "COLAB-SMOKE-BT" in all_source
    assert "/api/v1/departments/analyze-all" in all_source
    assert "/api/v1/research-packages/build" in all_source
    assert "/api/v1/reports/lineage" in all_source
    assert "/api/v1/system/overview-report" in all_source


def test_colab_smoke_test_reuses_existing_fixture_data_and_reports():
    notebook = Path(__file__).resolve().parents[1] / "notebooks" / "colab_workspace.ipynb"
    document = json.loads(notebook.read_text(encoding="utf-8"))
    source = "\\n".join(
        "".join(cell["source"])
        for cell in document["cells"]
        if cell["cell_type"] == "code"
    )

    assert "existing_market = requests.get(" in source
    assert "missing_departments =" in source
    assert "existing_overview = requests.get(" in source
