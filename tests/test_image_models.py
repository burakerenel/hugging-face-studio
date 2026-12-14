"""Strong text-to-image models (Z-Image Turbo, Qwen-Image) become the standard only where they run well."""

from dataclasses import replace

from hugging_face_studio import hub, pipelines
from hugging_face_studio.hardware import Hardware
from hugging_face_studio.schema import Candidate, Download

# Measured from the published files: weights in GB once loaded in 16-bit.
Z_IMAGE = {"text_encoder": 8.04, "transformer": 12.31, "vae": 0.17}
QWEN_IMAGE = {"text_encoder": 16.58, "transformer": 40.86, "vae": 0.25}
DREAMSHAPER = {"safety_checker": 0.61, "text_encoder": 0.25, "unet": 1.72, "vae": 0.17}
MAC_64 = Hardware("Darwin", "Apple M2 Max", 68.7, "mps", "Apple M2 Max", 0, 700)
MAC_128 = replace(MAC_64, ram_gb=137.4)
MAC_16 = replace(MAC_64, ram_gb=17.2)
MAC_32 = replace(MAC_64, ram_gb=34.4)
MAC_48 = replace(MAC_64, ram_gb=51.5)
RTX_4090 = Hardware("Windows", "x86", 68.7, "cuda", "RTX 4090", 25.8, 700)
RTX_4080 = replace(RTX_4090, gpu="RTX 4080", vram_gb=16.0)
RTX_3060 = Hardware("Windows", "x86", 34.0, "cuda", "RTX 3060", 12.9, 700)


# The published GGUF transformers, in bytes, best first.
Z_IMAGE_GGUF = Download("unsloth/Z-Image-Turbo-GGUF", "rev", {"z-image-turbo-Q8_0.gguf": 7_220_000_000})
QWEN_IMAGE_GGUF = Download("unsloth/Qwen-Image-GGUF", "rev", {"qwen-image-Q8_0.gguf": 22_350_000_000,
                                                              "qwen-image-Q4_K_M.gguf": 12_840_000_000})


def drawers(hw: Hardware, installed: tuple[str, ...] = (), quantized: bool = True) -> list[Candidate]:
    found = []
    for name, pipeline, components, gguf in (
        ("Tongyi-MAI/Z-Image-Turbo", "ZImagePipeline", Z_IMAGE, Z_IMAGE_GGUF),
        ("Qwen/Qwen-Image", "QwenImagePipeline", QWEN_IMAGE, QWEN_IMAGE_GGUF),
        ("Lykon/dreamshaper-7", "StableDiffusionPipeline", DREAMSHAPER, None),
    ):
        candidate = Candidate(name, "text-to-image", pipeline, 1.0, "apache-2.0", 1, components,
                              [Download(name, "rev", {})], installed=name in installed,
                              gguf=gguf if quantized else None)
        candidate.mode, candidate.peak_gb, candidate.quant = pipelines.plan(candidate, hw)
        found.append(candidate)
    return found


def standard(hw: Hardware, installed: tuple[str, ...] = (), chosen: dict | None = None, quantized: bool = True) -> str:
    return hub.standards(drawers(hw, installed, quantized), chosen or {})[0].model_id


def test_the_strong_model_is_the_standard_where_it_runs_well():
    assert standard(MAC_64) == "Tongyi-MAI/Z-Image-Turbo"
    assert standard(RTX_4090) == "Tongyi-MAI/Z-Image-Turbo"
    assert drawers(RTX_4090)[0].mode == "offload"  # the decoding happens while the transformer waits on the CPU
    assert drawers(RTX_4080)[0].mode == "offload"  # whole components take turns on the GPU
    assert standard(RTX_4080) == "Tongyi-MAI/Z-Image-Turbo"


def test_small_machines_keep_dreamshaper():
    assert standard(MAC_16) == "Lykon/dreamshaper-7"  # does not fit at all, not even quantized
    # Without a quantized transformer: the weights alone would fit, but decoding a 1024x1024 picture needs about
    # 7.5 GB more (measured), and on a 12 GB card it would need layer-by-layer offloading, far too slow.
    assert standard(MAC_32, quantized=False) == "Lykon/dreamshaper-7"
    assert standard(RTX_3060, quantized=False) == "Lykon/dreamshaper-7"
    assert standard(MAC_48) == "Tongyi-MAI/Z-Image-Turbo"


def test_an_upgrade_wins_over_an_installed_small_model_but_not_over_the_users_choice():
    assert standard(MAC_64, installed=("Lykon/dreamshaper-7",)) == "Tongyi-MAI/Z-Image-Turbo"
    chosen = {"text-to-image": "Lykon/dreamshaper-7"}
    assert standard(MAC_64, installed=("Lykon/dreamshaper-7",), chosen=chosen) == "Lykon/dreamshaper-7"


def test_qwen_image_needs_a_big_machine_and_an_installed_upgrade_is_kept():
    fitting = {c.model_id for c in drawers(MAC_64, quantized=False) if c.mode}
    assert fitting == {"Tongyi-MAI/Z-Image-Turbo", "Lykon/dreamshaper-7"}
    assert standard(MAC_128) == "Tongyi-MAI/Z-Image-Turbo"
    assert standard(MAC_128, installed=("Qwen/Qwen-Image",)) == "Qwen/Qwen-Image"


def test_upgrades_are_not_offered_without_a_gpu(monkeypatch):
    cpu = Hardware("Linux", "x86", 128.0, "cpu", "", 0, 700)
    asked = []
    monkeypatch.setattr(hub, "_info", lambda repo: asked.append(repo) or {})
    upgrades = [p for p in hub.PICKS if p.upgrade]
    assert upgrades and all(hub.pick(p, cpu) is None for p in upgrades)
    assert asked == []


def test_qwen_image_uses_true_guidance(make_step):
    qwen = drawers(MAC_128)[1]
    settings = pipelines.call_settings(make_step(model_id=qwen.model_id), qwen, "best")
    assert settings == {"num_inference_steps": 50, "true_cfg_scale": 4.0, "width": 1024, "height": 1024}
    z_image = drawers(MAC_64)[0]
    settings = pipelines.call_settings(make_step(model_id=z_image.model_id, inference_steps=30), z_image, "fast")
    assert settings == {"num_inference_steps": 9, "guidance_scale": 0.0, "width": 1024, "height": 1024}
