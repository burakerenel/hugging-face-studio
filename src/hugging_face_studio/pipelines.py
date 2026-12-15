"""What the app knows about each supported engine: defaults, hints and memory needs."""

import math
from dataclasses import dataclass, field

from .hardware import Hardware
from .schema import QUANTIZED, Candidate, Step


@dataclass(frozen=True)
class Speedup:
    """A LoRA that cuts the number of steps for the fast and balanced settings."""

    repo: str
    files: tuple[str, str] = ("pytorch_lora_weights.safetensors",) * 2  # for fast, for balanced
    steps: tuple[int, int] = (4, 8)
    guidance: float = 1.5
    scheduler: str = "LCMScheduler"
    schedule: tuple[tuple[str, object], ...] = ()  # scheduler settings that differ from the model's own

    def file(self, speed: str) -> str:
        return self.files[speed != "fast"]

    def steps_for(self, speed: str) -> int:
        return self.steps[speed != "fast"]


LOG3 = math.log(3)  # the shift Qwen-Image-Lightning was distilled with
LIGHTNING = Speedup(
    "lightx2v/Qwen-Image-Lightning",
    ("Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors", "Qwen-Image-Lightning-8steps-V2.0-bf16.safetensors"),
    guidance=1.0, scheduler="FlowMatchEulerDiscreteScheduler",
    schedule=(("base_shift", LOG3), ("max_shift", LOG3), ("shift_terminal", None)),
)
STYLE_SCALE = 0.9  # how strongly a drawing style shows unless the smart model asks for more or less


@dataclass(frozen=True)
class Spec:
    tasks: dict[str, str]  # task -> class or function the worker loads
    dtype: str = "bfloat16"
    size: int = 1024
    steps: int = 25
    guidance: float = 5.0
    fps: int = 0
    max_frames: int = 0
    frame_step: int = 1  # valid frame counts are k * frame_step + 1 (or any when 1)
    speedup: Speedup | None = None
    params: tuple[str, ...] = field(default=())  # further Step fields the engine understands
    hint: str = ""
    true_cfg: bool = False  # guidance goes to true_cfg_scale, which works only with a negative prompt
    working_gb: float = 0.0  # measured working memory, where more than the task's overhead (see BIG_DECODE_GB)


T2I, I2I, T2V, I2V = "text-to-image", "image-to-image", "text-to-video", "image-to-video"
# Z-Image Turbo on an M2 Max: 20.8 GB of weights, 22.4 GB while denoising, 28.3 GB once the VAE has decoded
# 1024x1024. The decoding comes after the denoising, so it does not add up when parts take turns on a GPU.
BIG_DECODE_GB = 7.5
V2V = "video-to-video"
ANIMATEDIFF = "animatediff-lightning"
TURBO = ("turbo", "lightning", "lcm", "hyper", "schnell", "distilled")
PIXELS = ("width", "height")

# Diffusers classes are keyed by the name in model_index.json. Anything not listed is not offered,
# because its calling convention is unknown to the worker.
SPECS: dict[str, Spec] = {
    "StableDiffusionPipeline": Spec(
        {T2I: "StableDiffusionPipeline", I2I: "StableDiffusionImg2ImgPipeline"}, "float16", 512, 25, 7.0,
        speedup=Speedup("latent-consistency/lcm-lora-sdv1-5"), params=PIXELS,
        hint="512x512 or 512x768; comma-separated tags, under 75 tokens. For image-to-image describe the whole "
             "new picture, strength 0.4-0.7",
    ),
    "StableDiffusionXLPipeline": Spec(
        {T2I: "StableDiffusionXLPipeline"}, "float16", 1024, 28, 6.0, params=PIXELS,
        speedup=Speedup("latent-consistency/lcm-lora-sdxl"), hint="1024x1024 (sdxl-turbo: 512); prompt under 75 tokens",
    ),
    "StableDiffusionInstructPix2PixPipeline": Spec(
        {I2I: "StableDiffusionInstructPix2PixPipeline"}, "float16", 512, 20, 7.5,
        hint="prompt is an English command: 'make it snow', 'turn the car red'. Keeps the composition",
    ),
    "StableDiffusion3Pipeline": Spec({T2I: "StableDiffusion3Pipeline"}, params=PIXELS, hint="natural language"),
    "FluxPipeline": Spec({T2I: "FluxPipeline"}, params=PIXELS, guidance=3.5, hint="natural language"),
    "Flux2KleinPipeline": Spec(
        {T2I: "Flux2KleinPipeline", I2I: "Flux2KleinPipeline"}, steps=4, guidance=1.0, params=PIXELS,
        hint="natural language; for image-to-image give an instruction",
    ),
    "ZImagePipeline": Spec({T2I: "ZImagePipeline"}, steps=9, guidance=0.0, params=PIXELS, working_gb=BIG_DECODE_GB,
                           hint="natural language"),
    "QwenImagePipeline": Spec(
        {T2I: "QwenImagePipeline"}, steps=50, guidance=4.0, params=PIXELS, true_cfg=True, speedup=LIGHTNING,
        working_gb=BIG_DECODE_GB,  # not measured; same size and a VAE of the same kind
        hint="natural language, as detailed as you like; put words to be written in the picture in quotes",
    ),
    "PixArtSigmaPipeline": Spec({T2I: "PixArtSigmaPipeline"}, steps=20, guidance=4.5, params=PIXELS),
    "SanaPipeline": Spec({T2I: "SanaPipeline"}, steps=20, guidance=4.5, params=PIXELS),
    "WanPipeline": Spec(
        {T2V: "WanPipeline"}, size=832, steps=30, fps=16, max_frames=81, frame_step=4, params=PIXELS,
        hint="832x480; long, cinematic natural language",
    ),
    "WanImageToVideoPipeline": Spec(
        {I2V: "WanImageToVideoPipeline"}, size=832, steps=30, fps=16, max_frames=81, frame_step=4, params=PIXELS,
        hint="832x480; describe the motion",
    ),
    "LTXPipeline": Spec(
        {T2V: "LTXPipeline", I2V: "LTXImageToVideoPipeline"}, size=704, steps=30, guidance=3.0, fps=24,
        max_frames=161, frame_step=8, params=PIXELS, hint="704x480; one long descriptive paragraph",
    ),
    "CogVideoXPipeline": Spec(
        {T2V: "CogVideoXPipeline"}, size=720, steps=50, guidance=6.0, fps=8, max_frames=49, frame_step=8,
        params=PIXELS, hint="720x480",
    ),
    "StableVideoDiffusionPipeline": Spec(
        {I2V: "StableVideoDiffusionPipeline"}, "float16", fps=7, max_frames=25, params=PIXELS,
        hint="1024x576; ignores the prompt",
    ),
    ANIMATEDIFF: Spec(
        {T2V: ANIMATEDIFF, V2V: V2V}, "float16", 512, 4, 1.0, fps=8, max_frames=32, params=PIXELS,
        hint="512x512; comma-separated tags, under 75 tokens; one subject, simple motion; up to 4 seconds",
    ),
    "AceStepPipeline": Spec(
        {"text-to-music": "AceStepPipeline"}, steps=8, guidance=1.0,
        hint="10-120 s. Prompt: comma-separated English style tags and tempo. Sings 'lyrics' in many languages, "
             "Turkish included; write 'instrumental' in the prompt and leave lyrics null for no vocals",
    ),
    "shap-e": Spec(
        {"text-to-3d": "ShapEPipeline", "image-to-3d": "ShapEImg2ImgPipeline"}, "float32", steps=48, guidance=12.0,
        hint="a few English words naming one object, e.g. 'a red armchair'; toy-like detail",
    ),
    "chatterbox": Spec(
        {"text-to-speech": "chatterbox"}, params=("temperature", "expressiveness"),
        hint="Natural speech in 23 languages, Turkish included; clones the persona's voice. Write numbers as words. "
             "Use separate steps and join-audio for a dialogue",
    ),
    "bark": Spec(
        {"text-to-speech": "bark"}, "float32", params=("temperature",),
        hint="Speaks Turkish, English, German, Spanish, French, Italian, Portuguese, Polish, Russian, Hindi, Japanese, "
             "Korean and Chinese with voices of its own; it cannot use a persona's voice. Short sentences. May contain "
             "[laughs], [sighs], [clears throat], or song lines between ♪ signs. Write numbers as words",
    ),
    "birefnet": Spec({"background-removal": "birefnet"}),
    "swin2sr": Spec({"image-upscale": "swin2sr"}),
    "whisper": Spec({"speech-recognition": "whisper"}, "float16"),
    "transformers": Spec({t: t for t in (
        "depth-estimation", "image-classification", "zero-shot-image-classification", "object-detection",
        "zero-shot-object-detection", "image-segmentation", "audio-classification",
    )}, "float32"),
    "assistant": Spec({t: t for t in ("image-text-to-text", "text-generation")}),
    "florence": Spec({"image-to-text": "florence"}, "float32", hint="English descriptions; reads Latin script"),
    "colqwen2": Spec({"visual-document-retrieval": "colqwen2"}),
    "vitpose": Spec({"keypoint-detection": "vitpose"}, "float32"),
    "sam2": Spec({"mask-generation": "sam2"}, "float32"),
    "dinov2": Spec({"image-feature-extraction": "dinov2"}, "float32"),
    "xclip": Spec({"video-classification": "xclip"}, "float32", hint="labels as short English sentences"),
    "ddpm": Spec({"unconditional-image-generation": "ddpm"}, "float32"),
    "words": Spec({t: t for t in (
        "text-classification", "zero-shot-classification", "token-classification", "table-question-answering",
        "fill-mask",
    )}, "float32"),
    "passage": Spec({"question-answering": "passage"}, "float32"),
    "meaning": Spec({t: "meaning" for t in ("sentence-similarity", "feature-extraction")}, "float32"),
    "ranking": Spec({"text-ranking": "ranking"}, "float32"),
    "silero": Spec({"voice-activity-detection": "silero"}),
    "timesfm": Spec({"time-series-forecasting": "timesfm"}, "float32", hint="up to 128 steps ahead"),
    # For models picked from all of Hugging Face
    "writer": Spec({"text-generation": "writer"}),
    "rewrite": Spec({t: t for t in ("translation", "summarization")}, "float32"),
    "vits": Spec({"text-to-speech": "vits"}, "float32", hint="one fixed voice that speaks only its own language; "
                 "write numbers as words"),
    "musicgen": Spec({"text-to-music": "musicgen"}, "float32", hint="5-30 s, instrumental only; a short English "
                     "description"),
    "caption": Spec({"image-to-text": "caption"}, "float32"),
    "moves": Spec({"video-classification": "moves"}, "float32", hint="fixed labels; leave 'labels' empty"),
    "letters": Spec({"speech-recognition": "letters"}, "float32", hint="only its own language, no punctuation"),
}
# Engines that take none of the usual generation settings.
PLAIN = ("whisper", "transformers", "birefnet", "swin2sr", "assistant", "florence", "colqwen2", "vitpose", "sam2",
         "dinov2", "xclip", "ddpm", "words", "passage", "meaning", "ranking", "silero", "timesfm", "writer", "rewrite",
         "vits", "caption", "moves", "letters")

# Working memory on top of the weights. Deliberately rough and slightly pessimistic.
OVERHEAD_GB = {T2I: 2.0, I2I: 2.0, T2V: 3.5, I2V: 4.0, "text-to-music": 2.5, "text-to-3d": 2.5, "image-to-3d": 2.5,
               "background-removal": 3.0, V2V: 3.5, "image-text-to-text": 1.5, "visual-document-retrieval": 1.5}
SPEEDS = ("fast", "balanced", "best")


def fit(components: dict[str, float], task: str, hw: Hardware, pipeline: str = "") -> tuple[str, float]:
    """Choose the fastest memory mode that fits. Returns (mode, peak GB); mode '' means it does not fit."""
    if not components:
        return "", 0.0
    diffusion = task in (T2I, I2I, T2V, I2V, V2V)
    scale = 2 if hw.backend == "cpu" and diffusion else 1  # CPU inference runs in float32
    total = sum(components.values()) * scale
    overhead = OVERHEAD_GB.get(task, 1.0)
    working = (SPECS[pipeline].working_gb if pipeline in SPECS else 0.0) * scale
    full = total + max(overhead, working)
    if full <= hw.budget_gb:
        return "full", full
    # Offloading moves weights between RAM and VRAM; with unified memory there is nothing to gain.
    if hw.backend == "cuda" and diffusion and total <= hw.ram_gb * 0.75:
        offload = max(max(components.values()) + overhead, working)
        if offload <= hw.budget_gb:
            return "offload", offload
        sequential = max(1.0 + overhead, working)
        if sequential <= hw.budget_gb:
            return "sequential", sequential
    return "", full


ROOMY = ("full", "offload")  # modes that keep the whole transformer on the GPU while it works


def plan(candidate: Candidate, hw: Hardware, installed: bool = False) -> tuple[str, float, str]:
    """(mode, peak GB, GGUF file). The 16-bit weights where they fit without layer-by-layer offloading, or at all when
    they are installed already; otherwise the best quantized transformer that fits. Failing both, as fit() says."""
    mode, peak = fit(candidate.components, candidate.task, hw, candidate.pipeline)
    if mode not in ROOMY and not (mode and installed) and candidate.gguf:
        for name, size in sorted(candidate.gguf.files.items(), key=lambda item: -item[1]):  # largest is best
            smaller = candidate.components | {QUANTIZED: size / 1e9}  # stays quantized in memory
            quantized, need = fit(smaller, candidate.task, hw, candidate.pipeline)
            if quantized in ROOMY:
                return quantized, need, name
    return mode, peak, ""


def video_frames(spec: Spec, seconds: float, fps: int) -> tuple[int, int]:
    """Valid (frames, fps) for the model. Keeps the duration and lowers fps when the model is too short."""
    frames = max(2, min(round(seconds * fps), spec.max_frames))
    if spec.frame_step > 1:
        frames = max(1, round((frames - 1) / spec.frame_step)) * spec.frame_step + 1
        frames = min(frames, spec.max_frames)
    return frames, max(1, round(frames / seconds))


def speedup(candidate: Candidate, speed: str) -> Speedup | None:
    """The step-saving LoRA for these settings, unless the model is distilled already."""
    distilled = any(word in candidate.model_id.lower() for word in TURBO)
    fast = SPECS[candidate.pipeline].speedup
    return fast if fast and speed != "best" and not distilled else None


def is_style(candidate: Candidate) -> bool:
    """A drawing style: a LoRA on top of a model that draws pictures (see atlas.py)."""
    return "style" in candidate.components


def call_settings(step: Step, candidate: Candidate, speed: str = "balanced") -> dict:
    """Turn the smart model's wishes into safe, valid settings for the worker."""
    spec = SPECS[candidate.pipeline]
    out: dict = {}
    if candidate.pipeline in ("chatterbox",):
        return {
            "temperature": _clamp(_or(step.temperature, 0.8), 0.1, 1.5),
            "expressiveness": _clamp(_or(step.expressiveness, 0.5), 0.1, 1.5),
        }
    if candidate.pipeline == "bark":
        return {"temperature": _clamp(_or(step.temperature, 0.7), 0.3, 1.0)}
    if candidate.pipeline in PLAIN:
        return out
    if candidate.pipeline == "musicgen":
        return {"duration": _clamp(step.duration_seconds or 12.0, 5.0, 30.0)}
    out["num_inference_steps"] = _clamp(step.inference_steps or spec.steps, 1, 60)
    out["guidance_scale"] = float(_clamp(_or(step.guidance_scale, spec.guidance), 0.0, 20.0))
    name = candidate.model_id.lower()
    if fast := speedup(candidate, speed):
        out |= {"num_inference_steps": fast.steps_for(speed), "guidance_scale": fast.guidance}
    elif candidate.pipeline == ANIMATEDIFF or spec.steps <= 9:
        out |= {"num_inference_steps": spec.steps, "guidance_scale": spec.guidance}  # fixed by the distillation
    elif any(word in name for word in TURBO):
        out |= {"num_inference_steps": _clamp(step.inference_steps or 4, 1, 8),
                "guidance_scale": _or(step.guidance_scale, 0.0)}
    elif speed == "fast":
        out["num_inference_steps"] = max(8, round(out["num_inference_steps"] * 0.6))
    if step.task == "text-to-music":
        out["duration"] = _clamp(step.duration_seconds or 30.0, 5.0, 120.0)
        return out
    if spec.params:
        wide = spec.fps and spec.size != 512
        out["width"] = _size(step.width or spec.size)
        out["height"] = _size(step.height or (round(spec.size * 0.577) if wide else spec.size))
        if spec.size == 512:  # Stable Diffusion 1.5 repeats the subject on larger canvases
            largest = max(out["width"], out["height"])
            if largest > 768:
                out |= {k: _size(round(out[k] * 768 / largest)) for k in ("width", "height")}
    if spec.true_cfg:
        out["true_cfg_scale"] = out.pop("guidance_scale")
    if is_style(candidate):
        out["lora_scale"] = float(_clamp(_or(step.lora_scale, STYLE_SCALE), 0.0, 2.0))
    if step.task == I2I:
        out["strength"] = _clamp(_or(step.strength, 0.55), 0.1, 0.95)
    if step.task == V2V:
        return out | {"strength": _clamp(_or(step.strength, 0.8), 0.5, 0.95), "num_frames": 16, "fps": 8,
                      "num_inference_steps": 5, "smooth": True}
    if spec.fps:
        seconds = _clamp(step.duration_seconds or 4.0, 0.5, 20.0)
        frames, fps = video_frames(spec, seconds, _clamp(step.fps or spec.fps, 1, 60))
        if candidate.pipeline == ANIMATEDIFF and speed == "fast" and frames > 16:
            frames, fps = 16, max(1, round(16 / seconds))  # half the work; the worker fills in between frames
        out |= {"num_frames": frames, "fps": fps, "smooth": speed != "best" or fps < 12}
    return out


def work_units(step_task: str, settings: dict, seconds: float = 0.0, characters: int = 0) -> float:
    """Amount of work, so measured times can be scaled to other settings."""
    if "num_frames" in settings:
        pixels = settings["width"] * settings["height"] / 512**2
        return settings["num_inference_steps"] * settings["num_frames"] * pixels
    if step_task in (T2I, I2I):
        return settings["num_inference_steps"] * settings.get("width", 512) * settings.get("height", 512) / 512**2
    if step_task == "text-to-music":
        return settings["duration"]
    if step_task == "text-to-speech":
        return max(10, characters)
    if step_task in ("speech-recognition", "audio-classification"):
        return max(1.0, seconds)
    return 1.0


def _or(value, default):
    return default if value is None else value


def _clamp(value, low, high):
    return max(low, min(high, value))


def _size(value: int) -> int:
    return _clamp(round(value / 64) * 64, 256, 1536)
