"""HYE instrument health and run-history capability.

The analysis scripts in this package intentionally mirror ``Projects/HYE``
byte for byte. Add this directory to the import path so their standalone-style
imports (``import config``, ``from run_analysis import ...``) also work when
the Django view imports ``capabilities.hye.main``.
"""

import sys
from pathlib import Path


_pipeline_dir = str(Path(__file__).resolve().parent)
if _pipeline_dir not in sys.path:
    sys.path.insert(0, _pipeline_dir)
