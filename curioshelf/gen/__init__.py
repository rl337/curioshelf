"""Shared gen.* loop — Comfy/judge/complete, candidates, contracts, produce graph (M4)."""

from curioshelf.gen.candidates import CandidateService, DefaultCandidateService
from curioshelf.gen.contracts import ContractService, DefaultContractService
from curioshelf.gen.produce import DefaultProduceGraphService, ProduceGraphService
from curioshelf.gen.service import DefaultGenService, GenService

__all__ = [
    "CandidateService",
    "ContractService",
    "DefaultCandidateService",
    "DefaultContractService",
    "DefaultGenService",
    "DefaultProduceGraphService",
    "GenService",
    "ProduceGraphService",
]
