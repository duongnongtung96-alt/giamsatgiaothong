"""Shared unittest setup that keeps all database writes outside production."""

import tempfile
import os
from pathlib import Path

from model_paths import THREE_MODEL_PATHS


_TEST_DB_DIRECTORY = tempfile.TemporaryDirectory(prefix="traffic_ai_unittest_")
TEST_DB_PATH = Path(_TEST_DB_DIRECTORY.name) / "traffic_evidence.db"
os.environ['TRAFFIC_AI_DB_PATH'] = str(TEST_DB_PATH)
os.environ['TRAFFIC_AI_UPLOAD_DIR'] = str(Path(_TEST_DB_DIRECTORY.name) / 'uploads')
os.environ['TRAFFIC_AI_OUTPUT_DIR'] = str(Path(_TEST_DB_DIRECTORY.name) / 'outputs')

# Importing app does not initialize SQLite.  Redirect its DB path immediately
# so the first test request that initializes the schema uses the temp database.
import app as app_module

app_module.DB_PATH = TEST_DB_PATH
