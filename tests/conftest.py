import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Isolated QA data directory so tests never touch the user's projects.
os.environ["STAGEAI_DATA_DIR"] = tempfile.mkdtemp(prefix="stageai-qa-")
os.environ.pop("STAGEAI_WB_PYTHON", None)
os.environ["STAGEAI_TESTING"] = "1"  # allow the TestClient host name "testserver"
