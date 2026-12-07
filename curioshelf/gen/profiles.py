"""Injectable Comfy image-model profiles (Qwen, checkpoint/SDXL, …).

Host projects register whichever models are loaded on their Comfy box.
Templates select a profile by id; callers never pass weight filenames.
"""

from __future__ import annotations

from typing import Any

from curioshelf.gen.raster import ImageModelProfile, ImageModelRegistry, RasterGenParams

# --- Qwen Image 2512 + Lightning (Pale Blue Dot production pack; Apache 2.0) ---

QWEN_UNET = "qwen_image_2512_fp8_e4m3fn.safetensors"
QWEN_CLIP = "qwen_2.5_vl_7b_fp8_scaled.safetensors"
QWEN_VAE = "qwen_image_vae.safetensors"
QWEN_LORA = "Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors"
QWEN_NEGATIVE = (
    "blurry, text, watermark, extra limbs, cropped, multiple people, background scenery"
)


class QwenImage2512LightningProfile:
    """PBD's Qwen-Image-2512 + 4-step Lightning LoRA graph family."""

    id = "qwen-image-2512-lightning"

    def model_filename(self) -> str:
        return QWEN_UNET

    def default_negative(self) -> str:
        return QWEN_NEGATIVE

    def default_size(self) -> tuple[int, int]:
        return (1024, 1024)

    def build_graph(self, params: RasterGenParams) -> dict[str, Any]:
        g = self._models(params.prompt, params.negative)
        if params.mode == "img2img":
            if not params.source_image:
                raise ValueError("img2img requires source_image")
            denoise = float(params.denoise if params.denoise is not None else 0.45)
            steps = int(params.steps if params.steps is not None else 8)
            g.update(
                {
                    "8": {
                        "class_type": "LoadImage",
                        "inputs": {"image": params.source_image},
                    },
                    "12": {
                        "class_type": "ImageScale",
                        "inputs": {
                            "image": ["8", 0],
                            "upscale_method": "lanczos",
                            "width": params.width,
                            "height": params.height,
                            "crop": "disabled",
                        },
                    },
                    "13": {
                        "class_type": "VAEEncode",
                        "inputs": {"pixels": ["12", 0], "vae": ["3", 0]},
                    },
                    "9": {
                        "class_type": "KSampler",
                        "inputs": {
                            "model": ["5", 0],
                            "seed": params.seed,
                            "steps": steps,
                            "cfg": 1.0,
                            "sampler_name": "euler",
                            "scheduler": "simple",
                            "positive": ["6", 0],
                            "negative": ["7", 0],
                            "latent_image": ["13", 0],
                            "denoise": denoise,
                        },
                    },
                }
            )
        else:
            g.update(
                {
                    "8": {
                        "class_type": "EmptySD3LatentImage",
                        "inputs": {
                            "width": params.width,
                            "height": params.height,
                            "batch_size": 1,
                        },
                    },
                    "9": {
                        "class_type": "KSampler",
                        "inputs": {
                            "model": ["5", 0],
                            "seed": params.seed,
                            "steps": int(params.steps if params.steps is not None else 4),
                            "cfg": 1.0,
                            "sampler_name": "euler",
                            "scheduler": "simple",
                            "positive": ["6", 0],
                            "negative": ["7", 0],
                            "latent_image": ["8", 0],
                            "denoise": 1.0,
                        },
                    },
                }
            )
        g.update(
            {
                "10": {
                    "class_type": "VAEDecode",
                    "inputs": {"samples": ["9", 0], "vae": ["3", 0]},
                },
                "11": {
                    "class_type": "SaveImage",
                    "inputs": {"images": ["10", 0], "filename_prefix": params.prefix},
                },
            }
        )
        return g

    @staticmethod
    def _models(prompt: str, negative: str) -> dict[str, Any]:
        return {
            "1": {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": QWEN_UNET, "weight_dtype": "default"},
            },
            "2": {
                "class_type": "CLIPLoader",
                "inputs": {"clip_name": QWEN_CLIP, "type": "qwen_image"},
            },
            "3": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": QWEN_VAE},
            },
            "4": {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": ["1", 0],
                    "lora_name": QWEN_LORA,
                    "strength_model": 1.0,
                },
            },
            "5": {
                "class_type": "ModelSamplingAuraFlow",
                "inputs": {"model": ["4", 0], "shift": 3.1},
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["2", 0], "text": prompt},
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["2", 0], "text": negative},
            },
        }


# --- Generic SD checkpoint (SDXL / SD1.5 style) — second loaded family ---

SDXL_DEFAULT_CKPT = "sdxl/pbd-match3-v2.safetensors"
SDXL_NEGATIVE = "blurry, text, watermark, low quality, cropped"


class CheckpointTxt2ImgProfile:
    """CheckpointLoaderSimple + EmptyLatent + KSampler family (SDXL / SD1.x).

    Weights come from construction or template ``extras.ckpt_name`` /
    ``RasterGenParams.extras['ckpt_name']``.
    """

    id = "checkpoint-txt2img"

    def __init__(
        self,
        *,
        profile_id: str = "checkpoint-txt2img",
        ckpt_name: str = SDXL_DEFAULT_CKPT,
        steps: int = 20,
        cfg: float = 7.0,
        sampler_name: str = "euler",
        scheduler: str = "normal",
        default_size: tuple[int, int] = (1024, 1024),
        negative: str = SDXL_NEGATIVE,
    ) -> None:
        self.id = profile_id
        self.ckpt_name = ckpt_name
        self.steps = steps
        self.cfg = cfg
        self.sampler_name = sampler_name
        self.scheduler = scheduler
        self._default_size = default_size
        self._negative = negative

    def model_filename(self) -> str:
        return self.ckpt_name.split("/")[-1]

    def default_negative(self) -> str:
        return self._negative

    def default_size(self) -> tuple[int, int]:
        return self._default_size

    def build_graph(self, params: RasterGenParams) -> dict[str, Any]:
        ckpt = str(params.extras.get("ckpt_name") or self.ckpt_name)
        steps = int(params.steps if params.steps is not None else self.steps)
        if params.mode == "img2img":
            if not params.source_image:
                raise ValueError("img2img requires source_image")
            denoise = float(params.denoise if params.denoise is not None else 0.55)
            return {
                "1": {
                    "class_type": "CheckpointLoaderSimple",
                    "inputs": {"ckpt_name": ckpt},
                },
                "2": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"text": params.prompt, "clip": ["1", 1]},
                },
                "3": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"text": params.negative, "clip": ["1", 1]},
                },
                "4": {
                    "class_type": "LoadImage",
                    "inputs": {"image": params.source_image},
                },
                "5": {
                    "class_type": "ImageScale",
                    "inputs": {
                        "image": ["4", 0],
                        "upscale_method": "lanczos",
                        "width": params.width,
                        "height": params.height,
                        "crop": "disabled",
                    },
                },
                "6": {
                    "class_type": "VAEEncode",
                    "inputs": {"pixels": ["5", 0], "vae": ["1", 2]},
                },
                "7": {
                    "class_type": "KSampler",
                    "inputs": {
                        "model": ["1", 0],
                        "seed": params.seed,
                        "steps": steps,
                        "cfg": self.cfg,
                        "sampler_name": self.sampler_name,
                        "scheduler": self.scheduler,
                        "positive": ["2", 0],
                        "negative": ["3", 0],
                        "latent_image": ["6", 0],
                        "denoise": denoise,
                    },
                },
                "8": {
                    "class_type": "VAEDecode",
                    "inputs": {"samples": ["7", 0], "vae": ["1", 2]},
                },
                "9": {
                    "class_type": "SaveImage",
                    "inputs": {"images": ["8", 0], "filename_prefix": params.prefix},
                },
            }
        return {
            "1": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": ckpt},
            },
            "2": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": params.prompt, "clip": ["1", 1]},
            },
            "3": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": params.negative, "clip": ["1", 1]},
            },
            "4": {
                "class_type": "EmptyLatentImage",
                "inputs": {
                    "width": params.width,
                    "height": params.height,
                    "batch_size": 1,
                },
            },
            "5": {
                "class_type": "KSampler",
                "inputs": {
                    "model": ["1", 0],
                    "seed": params.seed,
                    "steps": steps,
                    "cfg": self.cfg,
                    "sampler_name": self.sampler_name,
                    "scheduler": self.scheduler,
                    "positive": ["2", 0],
                    "negative": ["3", 0],
                    "latent_image": ["4", 0],
                    "denoise": 1.0,
                },
            },
            "6": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["5", 0], "vae": ["1", 2]},
            },
            "7": {
                "class_type": "SaveImage",
                "inputs": {"images": ["6", 0], "filename_prefix": params.prefix},
            },
        }


def default_image_model_registry() -> ImageModelRegistry:
    """Studio defaults: Qwen (PBD) + a checkpoint profile (SDXL match-3 stub)."""
    return ImageModelRegistry(
        [
            QwenImage2512LightningProfile(),
            CheckpointTxt2ImgProfile(
                profile_id="sdxl-match3",
                ckpt_name=SDXL_DEFAULT_CKPT,
                steps=20,
                cfg=7.0,
            ),
            CheckpointTxt2ImgProfile(),  # generic id checkpoint-txt2img
        ]
    )


class DefaultImageModelRegistry(ImageModelRegistry):
    """pyiv-bound default registry (multiple loaded image models)."""

    def __init__(self) -> None:
        base = default_image_model_registry()
        super().__init__([])
        self._profiles = dict(base._profiles)


# Satisfy type checkers that treat Protocol implementers structurally.
_: list[ImageModelProfile] = [
    QwenImage2512LightningProfile(),
    CheckpointTxt2ImgProfile(),
]
