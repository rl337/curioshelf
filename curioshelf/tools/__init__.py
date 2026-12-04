"""CurioShelf product tools — same registry for Studio, REST, and tests.

Sprite generation and other asset utilities live here as named functions with
declared arguments (CMS ``@op`` pattern). ``StudioDesk.run_tool`` and
``POST /api/v1/tools/execute`` both call ``execute()``.
"""

from curioshelf.tools.registry import TOOLS, ToolFailed, execute, list_tools, ok
import curioshelf.tools.sprites  # noqa: F401  — register sprite tools
import curioshelf.tools.folk  # noqa: F401  — register FOLK asset one-offs

__all__ = ["TOOLS", "ToolFailed", "execute", "list_tools", "ok"]
