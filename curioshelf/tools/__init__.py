"""CurioShelf product tools — same registry for Studio, REST, and tests.

Sprite generation and other asset utilities live here as named functions with
declared arguments (CMS ``@op`` pattern). ``StudioDesk.run_tool`` and
``POST /api/v1/tools/execute`` both call ``execute()``.

Host projects (e.g. FOLK) register their own tool namespaces via plugins /
``import folk.host_tools`` — CurioShelf does not hard-import host packages.
"""

import curioshelf.tools.gen  # register gen.* tools
import curioshelf.tools.sprites  # noqa: F401  — register sprite tools
from curioshelf.tools.registry import TOOLS, ToolFailed, execute, list_tools, ok

__all__ = ["TOOLS", "ToolFailed", "execute", "list_tools", "ok"]
