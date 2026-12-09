"""CurioShelf import format: a stream of YAML documents, one record each.

Spec: IMPORT_FORMAT.md.  ``python -m curioshelf.importfmt --help`` for the CLI.
"""

from curioshelf.importfmt.apply import Report, import_stream
from curioshelf.importfmt.export import dump_stream, export_project, export_records
from curioshelf.importfmt.records import SPEC, SPEC2, Problem, Stream, parse_stream

__all__ = [
    "SPEC",
    "SPEC2",
    "Problem",
    "Report",
    "Stream",
    "dump_stream",
    "export_project",
    "export_records",
    "import_stream",
    "parse_stream",
]
