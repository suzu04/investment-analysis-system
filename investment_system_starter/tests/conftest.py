"""Isolate pytest runs from the user's persistent analysis database.

This file is loaded by pytest before test modules import the application.
A per-process SQLite file keeps real Colab data out of tests and prevents
old test rows from affecting later test runs.
"""
import os
import tempfile
from pathlib import Path

TEST_DATABASE_PATH = (
    Path(tempfile.gettempdir()) / f"investment-system-tests-{os.getpid()}.db"
)

# Override any inherited DATABASE_URL before config.settings is imported.
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DATABASE_PATH}"
