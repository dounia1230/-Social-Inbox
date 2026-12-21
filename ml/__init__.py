"""Training side of Social Inbox (run by DVC, tracked by MLflow, outside the app).

The risk rules and baselines live in backend/libs/common so that training and
the ml-inference-service use exactly the same code: we add it to the path here.
"""

import sys
from pathlib import Path

_COMMON = Path(__file__).resolve().parents[1] / "backend" / "libs" / "common"
if str(_COMMON) not in sys.path:
    sys.path.insert(0, str(_COMMON))
