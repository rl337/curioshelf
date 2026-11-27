"""Universe CMS operations: one implementation behind the CLI and the test harness.

- ``spec``    — argument declarations, ``Result``, exit codes, the ``OPS`` registry
- ``core``    — ``Context`` (who, which repository, models, roots) and ``execute()``
- ``ops``     — generic operations (ingest, refs, edit, media-add, promote, drop, …)
- ``models``  — empty default model registry (hosts register LM backends)
- ``cli``     — argparse generated from the declarations
- ``harness`` — ``CmsHarness`` for in-process tests

Host projects (e.g. FOLK) register extension ops such as ``run`` / ``lockplan`` /
``render`` into the same ``OPS`` registry.
"""

from curioshelf.cms import ops as _ops  # noqa: F401  (registers the operations)
from curioshelf.cms.core import Context, execute
from curioshelf.cms.harness import PERSONAS, CmsHarness, OperationFailed
from curioshelf.cms.spec import (
    EXIT_CONFLICT,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_PARTIAL,
    EXIT_USAGE,
    OPS,
    Arg,
    Result,
    UsageError,
)

__all__ = [
    "EXIT_CONFLICT",
    "EXIT_ERROR",
    "EXIT_OK",
    "EXIT_PARTIAL",
    "EXIT_USAGE",
    "OPS",
    "PERSONAS",
    "Arg",
    "CmsHarness",
    "Context",
    "OperationFailed",
    "Result",
    "UsageError",
    "execute",
]
