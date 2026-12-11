"""Repository-only developer tools: the capability benchmark (bench), the golden batches (golden) and the release command.

They import the plugin runtime; the runtime never imports them. `sl <tool>` runs each one by path."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the checkout that holds these tools
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"  # the plugin runtime the tools import
SL = str(SCRIPTS / "sl")  # the tool launcher of this checkout
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
