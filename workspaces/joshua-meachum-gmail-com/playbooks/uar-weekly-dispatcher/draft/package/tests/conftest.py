import sys
from pathlib import Path

# The package and the uar_review lib, importable without installing them.
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[7] / "libs" / "uar_review"))
