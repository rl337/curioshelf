"""Versioned CMS core: git-like universe repositories (development/design-cms-versioned-core.md)."""

from curioshelf.c23s.vcs.canon import MISSING
from curioshelf.c23s.vcs.checkout import checkout
from curioshelf.c23s.vcs.records import (
    RecordType,
    record_type,
    record_types,
    register_record_type,
    validate_snapshot,
)
from curioshelf.c23s.vcs.repository import (
    ConflictError,
    RecordValidationError,
    Repository,
    Staging,
    VcsError,
    WorkArea,
    merge_record,
)
from curioshelf.c23s.vcs.vocab import BASE_AXES, Vocabulary

__all__ = [
    "BASE_AXES",
    "MISSING",
    "ConflictError",
    "RecordType",
    "RecordValidationError",
    "Repository",
    "Staging",
    "VcsError",
    "Vocabulary",
    "WorkArea",
    "checkout",
    "merge_record",
    "record_type",
    "record_types",
    "register_record_type",
    "validate_snapshot",
]
