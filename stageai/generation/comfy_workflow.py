"""Engine B's ComfyUI graph: SDXL inpainting guided by depth + line ControlNets.

Graph (API format), in plain words:

  Checkpoint (SDXL) --[optional style LoRA]--> model / clip / vae
  clip -> positive prompt, negative prompt
  ControlNet Union (one model, many types)
     -> type "depth" -> applied with depth.png   (keeps the room's 3D shape)
     -> type "mlsd"  -> applied with lines.png   (keeps wall corners / window frames)
  InpaintModelConditioning(room photo, paint mask) -> only the masked area is generated
  KSampler -> VAEDecode -> SaveImage

All nodes are in core ComfyUI (no custom nodes), so it runs on any ComfyUI install.
"""

from dataclasses import dataclass

CHECKPOINT = "RealVisXL_V5.0_fp16.safetensors"
CONTROLNET_UNION = "controlnet-union-sdxl-promax.safetensors"


@dataclass
class SDXLSettings:
    steps: int = 30
    cfg: float = 6.0
    sampler: str = "dpmpp_2m_sde"
    scheduler: str = "karras"
    denoise: float = 1.0          # inside the mask: draw furniture from scratch
    # Both guides come from the EMPTY room: its depth says "flat floor, bare wall" and its
    # lines say "nothing in front of the skirting board". Strong or late guidance therefore
    # erases tall furniture (beds with headboards, desks, nightstands) and leaves only flat
    # things (rugs) or one chair. Keep both light and early: enough to set the perspective,
    # then let the model draw. The structure lock + QC keep the room itself unchanged.
    depth_strength: float = 0.15
    depth_end: float = 0.3
    lines_strength: float = 0.25  # straight lines: wall corners, window frames
    lines_end: float = 0.35
    speed_lora: str | None = None  # e.g. SDXL-Lightning: fewer steps, faster


# Full quality: 30 steps (~3.5 min on an M1 Pro).
QUALITY = SDXLSettings()

# Fast preview: SDXL-Lightning 8-step LoRA. Lightning is trained for cfg ~1 and the
# euler / sgm_uniform sampler; at cfg 1 the negative prompt has no effect.
PREVIEW = SDXLSettings(steps=8, cfg=1.0, sampler="euler", scheduler="sgm_uniform",
                       speed_lora="sdxl_lightning_8step_lora.safetensors")


def build_workflow(
    *,
    room_image: str,
    depth_image: str,
    lines_image: str,
    mask_image: str,
    positive: str,
    negative: str,
    seed: int,
    settings: SDXLSettings,
    lora: dict | None = None,
    filename_prefix: str = "stageai",
) -> dict:
    """Return a ComfyUI API-format graph. Image args are names of files already uploaded to ComfyUI."""
    s = settings
    g: dict[str, dict] = {}

    def node(nid: str, cls: str, **inputs) -> list:
        g[nid] = {"class_type": cls, "inputs": inputs}
        return [nid, 0]

    node("ckpt", "CheckpointLoaderSimple", ckpt_name=CHECKPOINT)
    model, clip, vae = ["ckpt", 0], ["ckpt", 1], ["ckpt", 2]

    if lora:  # style LoRA, e.g. {"file": "scandi.safetensors", "weight": 0.7}
        node("lora", "LoraLoader", model=model, clip=clip, lora_name=lora["file"],
             strength_model=lora.get("weight", 0.7), strength_clip=lora.get("weight", 0.7))
        model, clip = ["lora", 0], ["lora", 1]

    if s.speed_lora:  # only changes the model (UNet), not the text encoder
        node("speed_lora", "LoraLoaderModelOnly", model=model, lora_name=s.speed_lora, strength_model=1.0)
        model = ["speed_lora", 0]

    node("pos", "CLIPTextEncode", text=positive, clip=clip)
    node("neg", "CLIPTextEncode", text=negative, clip=clip)

    node("room", "LoadImage", image=room_image)
    node("depth", "LoadImage", image=depth_image)
    node("lines", "LoadImage", image=lines_image)
    node("mask_img", "LoadImage", image=mask_image)
    node("mask", "ImageToMask", image=["mask_img", 0], channel="red")

    node("cn", "ControlNetLoader", control_net_name=CONTROLNET_UNION)
    node("cn_depth", "SetUnionControlNetType", control_net=["cn", 0], type="depth")
    node("cn_lines", "SetUnionControlNetType", control_net=["cn", 0], type="canny/lineart/anime_lineart/mlsd")

    node("apply_depth", "ControlNetApplyAdvanced", positive=["pos", 0], negative=["neg", 0],
         control_net=["cn_depth", 0], image=["depth", 0], strength=s.depth_strength,
         start_percent=0.0, end_percent=s.depth_end, vae=vae)
    node("apply_lines", "ControlNetApplyAdvanced", positive=["apply_depth", 0], negative=["apply_depth", 1],
         control_net=["cn_lines", 0], image=["lines", 0], strength=s.lines_strength,
         start_percent=0.0, end_percent=s.lines_end, vae=vae)

    node("inpaint", "InpaintModelConditioning", positive=["apply_lines", 0], negative=["apply_lines", 1],
         vae=vae, pixels=["room", 0], mask=["mask", 0], noise_mask=True)

    node("sample", "KSampler", model=model, seed=seed, steps=s.steps, cfg=s.cfg,
         sampler_name=s.sampler, scheduler=s.scheduler,
         positive=["inpaint", 0], negative=["inpaint", 1], latent_image=["inpaint", 2], denoise=s.denoise)
    node("decode", "VAEDecode", samples=["sample", 0], vae=vae)
    node("save", "SaveImage", images=["decode", 0], filename_prefix=filename_prefix)
    return g
