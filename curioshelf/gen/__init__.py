"""Shared gen.* loop — Comfy/judge/complete, candidates, contracts, produce graph (M4)."""

from curioshelf.gen.candidates import CandidateService, DefaultCandidateService
from curioshelf.gen.contracts import ContractService, DefaultContractService
from curioshelf.gen.produce import DefaultProduceGraphService, ProduceGraphService
from curioshelf.gen.profiles import (
    CheckpointTxt2ImgProfile,
    DefaultImageModelRegistry,
    QwenImage2512LightningProfile,
    default_image_model_registry,
)
from curioshelf.gen.raster import (
    ImageModelProfile,
    ImageModelRegistry,
    RasterGenParams,
    resolve_raster_params,
)
from curioshelf.gen.service import DefaultGenService, GenService

__all__ = [
    "CandidateService",
    "CheckpointTxt2ImgProfile",
    "ContractService",
    "DefaultCandidateService",
    "DefaultContractService",
    "DefaultGenService",
    "DefaultImageModelRegistry",
    "DefaultProduceGraphService",
    "GenService",
    "ImageModelProfile",
    "ImageModelRegistry",
    "ProduceGraphService",
    "QwenImage2512LightningProfile",
    "RasterGenParams",
    "default_image_model_registry",
    "resolve_raster_params",
]
