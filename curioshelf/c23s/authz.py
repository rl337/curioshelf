"""Principal capabilities (ADR 003; stories VD-09, KS-04, RQ-06, CM-CM-10)."""

from __future__ import annotations

from dataclasses import dataclass

Action = str  # read|propose|approve|promote|publish
Jurisdiction = str

# Default capability matrix for personas / tests
_DEFAULT: dict[str, set[tuple[Action, Jurisdiction]]] = {
    "rafe.eggleston": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),
        ("approve", "visual_dev"),
        ("publish", "visual_dev"),
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),
        ("approve", "shared_knowledge"),
        ("promote", "shared_knowledge"),
        ("publish", "shared_knowledge"),
    },
    "carter.goodridge": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),
        ("propose", "shared_knowledge"),
        ("read", "shared_knowledge"),
    },
    "harlan.jessop": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),
        ("propose", "shared_knowledge"),
        ("read", "shared_knowledge"),
    },
    "frances.walden": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),
    },
    "dace.tsutsuma": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),
        ("propose", "shared_knowledge"),
        ("read", "shared_knowledge"),
    },
    "karin.bergeron": {
        ("read", "comic"),
        ("propose", "comic"),
        ("approve", "comic"),
        ("publish", "comic"),
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),  # UpstreamRequest only — not approve shared
        ("read", "visual_dev"),
    },
    "scot.allin": {
        ("read", "comic"),
        ("propose", "comic"),
        ("approve", "comic"),
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),
    },
    "peter.docteur": {
        ("read", "animation"),
        ("propose", "animation"),
        ("approve", "animation"),
        ("publish", "animation"),
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),
        ("read", "visual_dev"),
    },
    "mina.ashton": {
        ("read", "shared_knowledge"),
        ("propose", "shared_knowledge"),
        ("promote", "shared_knowledge"),
        ("read", "visual_dev"),
        ("read", "comic"),
        ("propose", "comic"),  # register derived comic media (BR-07, CM-CM-07)
    },
    "stephen.mayhew": {
        ("read", "platform"),
        ("propose", "platform"),
        ("approve", "platform"),
        ("publish", "platform"),
        ("read", "shared_knowledge"),
        ("read", "visual_dev"),
        ("read", "comic"),
        ("read", "animation"),
    },
    # R-DIR-9 / RDG-* — graph templates, folk-runs, model adapter (no creative approve)
    "jules.mayhew": {
        ("read", "platform"),
        ("propose", "platform"),
        ("approve", "platform"),
        ("publish", "platform"),
        ("read", "shared_knowledge"),
        ("read", "visual_dev"),
        ("read", "comic"),
        ("read", "animation"),
    },
    # R-DIR-8 / RDG-05 — independent QA only; cannot approve cells or publish bible
    "quinn.avery": {
        ("read", "visual_dev"),
        ("propose", "visual_dev"),  # QA verdicts only — enforce in RDG gate
        ("read", "shared_knowledge"),
    },
}


class AuthzError(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    id: str

    def can(self, action: Action, jurisdiction: Jurisdiction) -> bool:
        return (action, jurisdiction) in _DEFAULT.get(self.id, set())

    def require(self, action: Action, jurisdiction: Jurisdiction) -> None:
        if not self.can(action, jurisdiction):
            raise AuthzError(
                f"principal {self.id!r} cannot {action} on {jurisdiction}"
            )
