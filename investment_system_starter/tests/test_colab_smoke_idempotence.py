import json
from pathlib import Path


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
