"""Let a test import a tool that is a script, so that the type checker sees its real types."""

import sys
from pathlib import Path

TOOLS = str(Path(__file__).resolve().parents[1])
# A script imports the modules beside it by name. Last place keeps every other name as it was.
if TOOLS not in sys.path:
    sys.path.append(TOOLS)
