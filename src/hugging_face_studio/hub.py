"""Find Hugging Face models by parameter count and work out what they really need in memory.

The Hub's parameter count covers only the main network. Wan2.1 "1.3B", for example, ships a text
encoder four times that size, so every component is measured from its safetensors files.
"""

import json
import os
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import lru_cache

import httpx

from . import brands, paths, store
from .hardware import Hardware
from .pipelines import ANIMATEDIFF, ROOMY, SPECS, is_style, plan
from .schema import MODEL_TASKS, Candidate, Download

HUB = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
PLAIN = re.compile(r"^(model|diffusion_pytorch_model)(-\d+-of-\d+)?\.safetensors$")
FP16 = re.compile(r"^(model|diffusion_pytorch_model)(\.fp16)?(-\d+-of-\d+)?(\.fp16)?\.safetensors$")
DTYPE_BYTES = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2}
CONFIG_SUFFIXES = (".json", ".txt", ".model", ".jinja", ".spm")
SKIP_TAGS = {
    "custom_code", "not-for-all-audiences", "gguf", "mlx", "awq", "gptq", "fp8", "bitsandbytes",
    "compressed-tensors", "4-bit", "8-bit", "onnx-only",
}
PERSONAL = re.compile(r"\b(age|gender|nsfw|emotion|face|facial|race|ethnicity)\b|rorshark")
# Tasks answered by a search: the most downloaded models of these Transformers families.
SEARCHED = {
    "object-detection": ("RTDetr", "RtDetrV2", "DFine", "Detr", "Yolos"),
    "image-classification": ("ViT", "ConvNext", "Swin", "Dinov2"),
}


class HubError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _client() -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "hugging-face-studio"})


def _get(url: str, **kwargs) -> httpx.Response:
    """Anonymous on purpose: only public models are used, and a stale saved token would turn them into 401s."""
    try:
        response = _client().get(url, **kwargs)
        response.raise_for_status()
        return response
    except httpx.HTTPError as e:
        raise HubError(f"Hugging Face: {e}") from e


def owner(token: str) -> str:
    """The account a token belongs to, or "" when Hugging Face does not accept it."""
    try:
        answer = _client().get(f"{HUB}/api/whoami-v2", headers={"Authorization": f"Bearer {token}"})
        if answer.status_code in (401, 403):
            return ""
        return str(answer.raise_for_status().json().get("name") or "?")
    except (httpx.HTTPError, ValueError) as e:
        raise HubError(f"Hugging Face: {e}") from e


def search(task: str, min_b: float, max_b: float, limit: int = 40) -> list[dict]:
    """Most downloaded models for a task whose main network is within the parameter range."""
    expand = ["safetensors", "downloads", "gated", "tags", "sha", "config"]
    return _get(
        f"{HUB}/api/models",
        params={
            "pipeline_tag": task,
            "num_parameters": f"min:{int(min_b * 1e9)},max:{int(max_b * 1e9)}",
            "sort": "downloads",
            "limit": limit,
            "expand[]": expand,
        },
    ).json()


def usable(model: dict, task: str) -> bool:
    tags = set(model.get("tags") or [])
    if not (model.get("safetensors") or {}).get("total") or tags & SKIP_TAGS or model.get("gated"):
        return False
    if families := SEARCHED.get(task):
        # Unlicensed uploads and models that judge people are no use as general building blocks.
        if not any(t.startswith("license:") for t in tags) or PERSONAL.search(model["id"].lower()):
            return False
        names = (model.get("config") or {}).get("architectures") or [""]
        return "transformers" in tags and any(names[0].startswith(f + "For") for f in families)
    return any(t.startswith("diffusers:") and task in _tasks(t.removeprefix("diffusers:")) for t in tags)


def _tasks(pipeline: str) -> dict:
    return SPECS[pipeline].tasks if pipeline in SPECS else {}


@lru_cache(maxsize=512)
def _tree(repo: str, revision: str) -> dict[str, int]:
    items = _get(f"{HUB}/api/models/{repo}/tree/{revision}", params={"recursive": "true"}).json()
    return {i["path"]: i["size"] for i in items if i["type"] == "file"}


@lru_cache(maxsize=2048)
def _dtype(repo: str, revision: str, path: str) -> str:
    """Dominant dtype of a safetensors file, read from its header with range requests."""
    url = f"{HUB}/{repo}/resolve/{revision}/{path}"
    size = struct.unpack("<Q", _get(url, headers={"Range": "bytes=0-7"}).content[:8])[0]
    if size > 50_000_000:
        raise HubError(f"{repo}: implausible safetensors header")
    header = json.loads(_get(url, headers={"Range": f"bytes=8-{7 + size}"}).content[:size])
    totals: dict[str, int] = {}
    for name, tensor in header.items():
        if name != "__metadata__":
            start, end = tensor["data_offsets"]
            totals[tensor["dtype"]] = totals.get(tensor["dtype"], 0) + end - start
    return max(totals, key=totals.get) if totals else "F16"


def pick_weights(files: dict[str, int], folder: str) -> list[str]:
    """Weight files for one component: half precision when published, safetensors only (never pickles)."""
    prefix = f"{folder}/" if folder else ""
    names = [p for p in files if p.startswith(prefix) and "/" not in p[len(prefix) :]]
    half = [p for p in names if ".fp16" in p and FP16.match(p[len(prefix) :])]
    return half or [p for p in names if PLAIN.match(p[len(prefix) :])]


def _weights_gb(repo: str, revision: str, files: dict[str, int], paths: list[str]) -> float:
    """Size in memory once loaded in 16-bit."""
    stored = DTYPE_BYTES.get(_dtype(repo, revision, paths[0]), 2)
    return sum(files[p] for p in paths) * 2 / stored / 1e9


def _has_weights(files: dict[str, int], folder: str) -> bool:
    return any(p.startswith(f"{folder}/") and p.endswith((".safetensors", ".bin", ".pth")) for p in files)


def inspect_diffusers(repo: str, revision: str) -> tuple[str, dict[str, float], Download]:
    files = _tree(repo, revision)
    index = _get(f"{HUB}/{repo}/resolve/{revision}/model_index.json").json()
    parts = [k for k, v in index.items() if isinstance(v, list) and v and v[0]]
    chosen, components = {"model_index.json": files["model_index.json"]}, {}
    for part in parts:
        if weights := pick_weights(files, part):
            components[part] = _weights_gb(repo, revision, files, weights)
            chosen |= {p: files[p] for p in weights}
        elif _has_weights(files, part):
            raise HubError(f"{repo}: {part} has no safetensors weights")
        chosen |= {p: s for p, s in files.items() if p.startswith(f"{part}/") and p.endswith(CONFIG_SUFFIXES)}
    return index["_class_name"], components, Download(repo, revision, chosen)


def inspect_files(repo: str, revision: str, patterns: tuple[str, ...], as_stored: bool) -> tuple[float, Download]:
    """Memory and files of a model outside Diffusers. Without patterns: configs plus the safetensors weights."""
    files = _tree(repo, revision)
    if patterns:
        chosen = {p: s for p, s in files.items() if any(re.fullmatch(x, p) for x in patterns)}
        weights = [p for p in chosen if p.endswith((".safetensors", ".onnx", ".onnx_data"))]
    else:
        weights = pick_weights(files, "")
        chosen = {p: s for p, s in files.items() if "/" not in p and p.endswith(CONFIG_SUFFIXES)}
        chosen |= {p: files[p] for p in weights}
    if not weights:
        raise HubError(f"{repo}: no safe weights")
    if as_stored:
        memory = sum(files[p] for p in weights) / 1e9
    else:
        memory = _weights_gb(repo, revision, files, weights)
    return memory, Download(repo, revision, chosen)


def _license(tags: list[str]) -> str:
    return next((t.removeprefix("license:") for t in tags if t.startswith("license:")), "?")


def _candidate(model: dict, task: str, hw: Hardware) -> Candidate | None:
    repo, revision = model["id"], model["sha"]
    try:
        if task in SEARCHED:
            memory, download = inspect_files(repo, revision, (), as_stored=True)
            pipeline, components = "transformers", {"model": memory}
        else:
            pipeline, components, download = inspect_diffusers(repo, revision)
    except (HubError, KeyError, ValueError, struct.error):
        return None  # unusual layout; not worth failing the whole search
    if task not in _tasks(pipeline):
        return None
    params = model["safetensors"]["total"] / 1e9
    return _finish(
        Candidate(model["id"], task, pipeline, params, _license(model["tags"]), model.get("downloads", 0),
                  components, [download]),
        hw,
    )


def _finish(candidate: Candidate, hw: Hardware) -> Candidate:
    whole = all(store.is_complete(d) for d in candidate.downloads)  # with the 16-bit transformer
    candidate.mode, candidate.peak_gb, candidate.quant = plan(candidate, hw, whole)
    candidate.installed = all(store.is_complete(d) for d in candidate.files) if candidate.quant else whole
    return candidate


@dataclass(frozen=True)
class Pick:
    """A model chosen by hand because it is small, good at its job and loads without custom code."""

    task: str
    repo: str
    pipeline: str
    params_b: float
    note: str = ""
    patterns: tuple[str, ...] = ()
    license: str = ""  # only where the repository does not state it
    # Much better but large: the standard wherever it fits without layer-by-layer offloading, even over an installed
    # alternative. Not offered without a GPU, where it would take many minutes per picture.
    upgrade: bool = False
    gguf: tuple[str, tuple[str, ...]] = ()  # repository and files of its transformer in GGUF, best first
    revision: str = ""  # a fixed commit, where the safe weights are not in the main branch


ONNX_SPEECH = (
    r"(tokenizer|tokenizer_config|Cangjie5_TC)\.json", r"default_voice\.wav",
    r"onnx/(conditional_decoder|embed_tokens|speech_encoder|language_model_q4)\.onnx(_data)?",
)
BARK = (r"(config|generation_config|tokenizer|tokenizer_config|special_tokens_map)\.json", r"vocab\.txt",
        r"model\.safetensors", r"speaker_embeddings/v2/[a-z]{2}_speaker_0_(semantic|coarse|fine)_prompt\.npy")
QWEN = (r"[^/]+\.(json|txt|jinja)", r"model\.safetensors-\d+-of-\d+\.safetensors")
SHAP_E = (r".*config\.json", r"tokenizer/.*", r"(prior|renderer|text_encoder|image_encoder)/.*fp16\.safetensors")
# Quantized transformers for smaller machines. Q8_0 is close to the 16-bit weights, Q4_K_M under a third of their
# size. Z-Image Turbo gets no Q4: its text encoder and the decoding need more memory than its transformer.
ZIMAGE_GGUF = ("unsloth/Z-Image-Turbo-GGUF", ("z-image-turbo-Q8_0.gguf",))
QWEN_GGUF = ("unsloth/Qwen-Image-GGUF", ("qwen-image-Q8_0.gguf", "qwen-image-Q4_K_M.gguf"))
PICKS = (
    Pick("text-to-image", "Tongyi-MAI/Z-Image-Turbo", "", 6.15, "Photorealistic and detailed, follows long prompts, "
         "writes short English and Chinese text in the picture", upgrade=True, gguf=ZIMAGE_GGUF),
    Pick("text-to-image", "Qwen/Qwen-Image", "", 20.4, "Best at text in pictures, posters and complex scenes; slow",
         upgrade=True, gguf=QWEN_GGUF),
    Pick("text-to-image", "Lykon/dreamshaper-7", "", 0.86, "Fast, versatile, good at art and portraits"),
    Pick("image-to-image", "Lykon/dreamshaper-7", "", 0.86, "Redraws a picture in another style"),
    Pick("image-to-image", "timbrooks/instruct-pix2pix", "", 0.86, "Follows an edit command"),
    Pick("image-upscale", "caidas/swin2SR-classical-sr-x2-64", "swin2sr", 0.012, "2x"),
    Pick("background-removal", "onnx-community/BiRefNet_lite-ONNX", "birefnet", 0.044, "Clean edges, hair included",
         (r"(config|preprocessor_config)\.json", r"onnx/model\.onnx")),
    Pick("depth-estimation", "depth-anything/Depth-Anything-V2-Small-hf", "transformers", 0.025),
    Pick("zero-shot-image-classification", "google/siglip2-base-patch16-224", "transformers", 0.375),
    Pick("zero-shot-object-detection", "IDEA-Research/grounding-dino-tiny", "transformers", 0.172),
    Pick("image-segmentation", "facebook/mask2former-swin-tiny-coco-instance", "transformers", 0.047,
         "Outlines 80 kinds of everyday objects"),
    Pick("speech-recognition", "openai/whisper-large-v3-turbo", "whisper", 0.809, "Accurate, 99 languages"),
    Pick("speech-recognition", "openai/whisper-small", "whisper", 0.242, "Smaller and less accurate"),
    Pick("audio-classification", "MIT/ast-finetuned-audioset-10-10-0.4593", "transformers", 0.087, "527 sounds"),
    Pick("text-to-speech", "onnx-community/chatterbox-multilingual-ONNX", "chatterbox", 0.8, "", ONNX_SPEECH),
    # Suno publishes pickles only. These are the same weights as converted by Hugging Face's own bot, in a pull request
    # that was never merged. The commit is fixed, so nobody can put something else in its place.
    Pick("text-to-speech", "suno/bark", "bark", 1.12, "Suno's Bark: lively, expressive, takes its time", BARK,
         revision="afbb34e9057c4b94c1f204eb6f097efdbaaddbec"),
    Pick("text-to-speech", "suno/bark-small", "bark", 0.42, "Suno's Bark, smaller and quicker, less clear", BARK,
         revision="4a5e4b1982cc053d534ce4f6f1a9c974569bf488"),
    Pick("text-to-music", "Runware/acestep-v15-turbo-diffusers", "", 1.58, "Songs with vocals or instrumental",
         license="mit (ACE-Step 1.5)"),
    # Understanding pictures and video
    Pick("image-classification", "google/vit-base-patch16-224", "transformers", 0.087, "1,000 kinds of things"),
    Pick("image-classification", "microsoft/resnet-50", "transformers", 0.026, "1,000 kinds of things, very fast"),
    Pick("image-classification", "ISxOdin/vit-base-oxford-iiit-pets", "transformers", 0.086, "37 cat and dog breeds"),
    Pick("object-detection", "facebook/detr-resnet-50", "transformers", 0.042, "80 kinds of everyday objects"),
    Pick("object-detection", "microsoft/conditional-detr-resnet-50", "transformers", 0.044, "80 kinds of objects"),
    Pick("zero-shot-object-detection", "google/owlv2-base-patch16-ensemble", "transformers", 0.155),
    Pick("image-to-text", "florence-community/Florence-2-base", "florence", 0.232, "Microsoft's Florence-2"),
    Pick("image-text-to-text", "Qwen/Qwen3.5-0.8B", "assistant", 0.873, "Small and quick", QWEN),
    Pick("image-text-to-text", "Qwen/Qwen3.5-2B", "assistant", 2.27, "Better answers, reads small print", QWEN),
    Pick("visual-document-retrieval", "vidore/colqwen2-v1.0-hf", "colqwen2", 2.21),
    Pick("mask-generation", "facebook/sam2.1-hiera-tiny", "sam2", 0.039),
    Pick("keypoint-detection", "usyd-community/vitpose-base-simple", "vitpose", 0.086),
    Pick("image-feature-extraction", "facebook/dinov2-small", "dinov2", 0.022),
    Pick("video-classification", "microsoft/xclip-base-patch32", "xclip", 0.197),
    Pick("unconditional-image-generation", "google/ddpm-cat-256", "ddpm", 0.114, "Cats that never existed"),
    # Language
    Pick("text-generation", "Qwen/Qwen3.5-0.8B", "assistant", 0.873, "Small and quick", QWEN),
    Pick("text-generation", "Qwen/Qwen3.5-2B", "assistant", 2.27, "Better, slower", QWEN),
    Pick("text-classification", "SamLowe/roberta-base-go_emotions", "words", 0.125, "28 emotions, English"),
    Pick("zero-shot-classification", "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli", "words", 0.279),
    Pick("token-classification", "Davlan/distilbert-base-multilingual-cased-ner-hrl", "words", 0.135,
         "10 languages; also usable for Turkish"),
    Pick("question-answering", "deepset/xlm-roberta-base-squad2", "passage", 0.277, "About 100 languages"),
    Pick("table-question-answering", "google/tapas-large-finetuned-wtq", "words", 0.337, "Up to 60 rows"),
    Pick("fill-mask", "google-bert/bert-base-multilingual-cased", "words", 0.179, "104 languages"),
    Pick("sentence-similarity", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "meaning", 0.118,
         "50 languages"),
    Pick("feature-extraction", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "meaning", 0.118,
         "50 languages"),
    Pick("text-ranking", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "ranking", 0.118, "14 languages and more"),
    Pick("voice-activity-detection", "onnx-community/silero-vad", "silero", 0.0005, "", (r"onnx/model\.onnx",)),
    Pick("time-series-forecasting", "google/timesfm-2.5-200m-transformers", "timesfm", 0.231),
    Pick("text-to-3d", "openai/shap-e", "shap-e", 0.3, "", SHAP_E),
    Pick("image-to-3d", "openai/shap-e-img2img", "shap-e", 0.3, "", SHAP_E),
)


# Models with a job of their own, next to the general one for the same task.
JOBS = {"timbrooks/instruct-pix2pix": "image-to-image:edit",
        "ISxOdin/vit-base-oxford-iiit-pets": "image-classification:pets"}


def job(candidate: Candidate) -> str:
    """What a model is used for: its task, or a narrower job within it."""
    return JOBS.get(candidate.model_id, candidate.task)


def standards(candidates: list[Candidate], chosen: dict[str, str]) -> list[Candidate]:
    """Exactly one model per job, so the same request always meets the same workers.

    The user's choice wins. Otherwise it is an upgrade that runs well here, else the first hand-picked model, or one
    of its hand-picked alternatives when only that one is installed. A model that merely happens to be installed never
    becomes the standard by itself.
    """
    rank = {(p.repo, p.task): i for i, p in enumerate(PICKS)}
    upgrades = {(p.repo, p.task) for p in PICKS if p.upgrade}
    jobs: dict[str, list[Candidate]] = {}
    for c in candidates:
        if c.mode:
            jobs.setdefault(job(c), []).append(c)
    result = []
    for name, models in jobs.items():
        wanted = next((c for c in models if c.model_id == chosen.get(name)), None)
        picked = sorted((c for c in models if (c.model_id, c.task) in rank), key=lambda c: rank[c.model_id, c.task])
        better = [c for c in picked if (c.model_id, c.task) in upgrades and c.mode in ROOMY]
        plain = [c for c in picked if (c.model_id, c.task) not in upgrades]
        result.append(wanted or next((c for c in better if c.installed), None) or next(iter(better), None)
                      or next((c for c in plain if c.installed), None) or (plain or picked or models)[0])
    return result


PER_JOB = 6


def choices(candidates: list[Candidate], preferred: dict[str, str], picked: dict[str, str]) -> list[Candidate]:
    """What the smart model may decide between, the usual model of every job first.

    `picked` are jobs the user decided for this one request: nothing else is offered for them. `preferred` are the
    models the user set or kept for good; they are only marked, so that the smart model can weigh them.
    """
    rank = {(p.repo, p.task) for p in PICKS}
    result = []
    for usual in standards(candidates, preferred | picked):
        name = job(usual)
        if picked.get(name) == usual.model_id:
            result.append(usual)
            continue
        first = usual
        if preferred.get(name) == usual.model_id:
            first = replace(usual, note=". ".join(filter(None, ("The user prefers this one", usual.note))))
        rest = [c for c in candidates if job(c) == name and c.model_id != usual.model_id and not is_style(c)
                and c.mode in ("full", "offload") and c.task == usual.task]
        rest.sort(key=lambda c: (not c.installed, (c.model_id, c.task) not in rank))  # keeps their order otherwise
        result += [first, *rest[: PER_JOB - 1]]
    return result


def offered(candidates: list[Candidate], standard: list[Candidate], request: str) -> list[Candidate]:
    """The standard models and the drawing styles the user added, plus any other that the request mentions by name.

    The name of who made it is enough: people say "use Suno", not "use suno/bark".
    """
    text = request.lower()
    makers = {m for c in candidates if len(m := c.owner.lower()) > 3 and re.search(rf"\b{re.escape(m)}", text)}
    rest = [c for c in candidates if c.mode and c not in standard]
    styles = [c for c in rest if is_style(c)]
    named = [c for c in rest if c not in styles
             and (c.owner.lower() in makers or c.model_id.split("/")[-1].lower() in text)]
    return [*standard, *styles, *named]


@lru_cache(maxsize=64)
def _info(repo: str) -> dict:
    return _get(f"{HUB}/api/models/{repo}").json()


def pick(item: Pick, hw: Hardware) -> Candidate | None:
    if item.upgrade and hw.backend == "cpu":
        return None
    try:
        info = _info(item.repo)
        revision, pipeline = item.revision or info["sha"], item.pipeline
        if pipeline:
            half = pipeline in ("whisper", "assistant", "colqwen2")
            memory, download = inspect_files(item.repo, revision, item.patterns, as_stored=not half)
            components = {"model": memory * 2 if pipeline == "shap-e" else memory}  # fp16 files, float32 in memory
        else:
            pipeline, components, download = inspect_diffusers(item.repo, revision)
            if pipeline == "AceStepPipeline":
                download.files["silence_latent.pt"] = _tree(item.repo, revision)["silence_latent.pt"]
    except (HubError, KeyError, ValueError, struct.error):
        return None
    return _finish(
        Candidate(item.repo, item.task, pipeline, item.params_b, item.license or _license(info["tags"]),
                  info.get("downloads", 0), components, [download], note=item.note, gguf=_gguf(item)),
        hw,
    )


def _gguf(item: Pick) -> Download | None:
    """The quantized transformers of a pick; None when there are none or the Hub does not list them."""
    if not item.gguf:
        return None
    try:
        return _files(*item.gguf)
    except (HubError, KeyError, ValueError, TypeError):
        return None


def _files(repo: str, names: tuple[str, ...]) -> Download:
    """Some files of a repository at its current revision."""
    revision = _info(repo)["sha"]
    files = _tree(repo, revision)
    return Download(repo, revision, {name: files[name] for name in names})


@lru_cache(maxsize=8)
def lora(repo: str, name: str) -> Download:
    """A step-saving LoRA used by the fast and balanced settings."""
    return _files(repo, (name,))


def animatediff(hw: Hardware, task: str = "text-to-video") -> Candidate | None:
    """Curated combination for video on small machines: a 4-step motion module on a Stable Diffusion base."""
    motion, base = "ByteDance/AnimateDiff-Lightning", "Lykon/dreamshaper-7"
    weights = "animatediff_lightning_4step_diffusers.safetensors"
    try:
        info = {repo: _info(repo) for repo in (motion, base)}
        revision = info[motion]["sha"]
        files = _tree(motion, revision)
        _, components, base_download = inspect_diffusers(base, info[base]["sha"])
        components["motion_adapter"] = _weights_gb(motion, revision, files, [weights])
    except (HubError, KeyError, ValueError):
        return None
    params = (files[weights] / 2 + base_download.files["unet/diffusion_pytorch_model.fp16.safetensors"] / 2) / 1e9
    return _finish(
        Candidate(motion, task, ANIMATEDIFF, params, _license(info[motion]["tags"]),
                  info[motion].get("downloads", 0), components,
                  [base_download, Download(motion, revision, {weights: files[weights]})]),
        hw,
    )


SEARCH_TASKS = ("text-to-image", "text-to-video", "image-to-video", *SEARCHED)
CACHE_SECONDS = 24 * 3600


def discover(hw: Hardware, min_b: float, max_b: float, per_task: int = 6, refresh: bool = False) -> list[Candidate]:
    """Candidates for every task, including ones that do not fit (mode '') so the GUI can explain why."""
    found = _catalog(hw, min_b, max_b, per_task, refresh)
    known = {(c.task, c.model_id) for c in found}
    return arrange([*found, *(c for c in added(hw) if (c.task, c.model_id) not in known)])


def _catalog(hw: Hardware, min_b: float, max_b: float, per_task: int, refresh: bool) -> list[Candidate]:
    key = f"9|{hw.backend}|{hw.budget_gb}|{min_b}|{max_b}|{per_task}"
    if not refresh and (cached := _read_cache(key, hw)):
        return cached
    try:
        found = _discover(hw, min_b, max_b, per_task)
    except HubError:
        if cached := _read_cache(key, hw, any_age=True):  # offline: installed models still work
            return cached
        raise
    _cache_file().write_text(json.dumps({"key": key, "time": time.time(), "items": [asdict(c) for c in found]}),
                             encoding="utf-8")
    return found


# --- Models the user picked from all of Hugging Face (see atlas.py) ---
def _added_file():
    return paths.home() / "added.json"


def added(hw: Hardware) -> list[Candidate]:
    try:
        return [_finish(_restore(i), hw) for i in json.loads(_added_file().read_text(encoding="utf-8"))]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def add(candidate: Candidate, hw: Hardware) -> None:
    rest = [c for c in added(hw) if (c.task, c.model_id) != (candidate.task, candidate.model_id)]
    _added_file().write_text(json.dumps([asdict(c) for c in [*rest, candidate]]), encoding="utf-8")


def _restore(item: dict) -> Candidate:
    gguf = item.get("gguf")
    return Candidate(**item | {"downloads": [Download(**d) for d in item["downloads"]],
                               "gguf": Download(**gguf) if gguf else None})


def _cache_file():
    return paths.home() / "catalog.json"


def _read_cache(key: str, hw: Hardware, any_age: bool = False) -> list[Candidate]:
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
        if data["key"] != key or not (any_age or time.time() - data["time"] < CACHE_SECONDS):
            return []
        items = [_restore(i) for i in data["items"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [_finish(c, hw) for c in items]  # what is installed may have changed


def _discover(hw: Hardware, min_b: float, max_b: float, per_task: int) -> list[Candidate]:
    with ThreadPoolExecutor(12) as pool:
        picks = [pool.submit(pick, item, hw) for item in PICKS]
        extra = [pool.submit(animatediff, hw, t) for t in ("text-to-video", "video-to-video")]
        results = pool.map(
            lambda t: [m for m in search(t, min_b, max_b) if usable(m, t)][:per_task], SEARCH_TASKS
        )
        jobs = [
            pool.submit(_candidate, m, t, hw) for t, models in zip(SEARCH_TASKS, results, strict=True) for m in models
        ]
        curated = [c for c in (j.result() for j in [*picks, *extra]) if c]
        found = [c for c in (j.result() for j in jobs) if c]
    # Below 0.1B a generator is a test fixture. Curated models stay whatever the filter says: they are tiny.
    found = [c for c in found if c.task in SEARCHED or max(min_b, 0.1) <= c.params_b <= max_b]
    known = {(c.task, c.model_id) for c in curated}
    found = curated + [c for c in found if (c.task, c.model_id) not in known]
    if not found:
        raise HubError("Hugging Face is not reachable.")
    return found


def arrange(found: list[Candidate]) -> list[Candidate]:
    """By task; within a task what is already downloaded comes first, then well-known publishers."""
    order = {id(c): i for i, c in enumerate(found)}
    return sorted(found, key=lambda c: (MODEL_TASKS.index(c.task), not c.mode, not c.installed,
                                        not brands.trusted(c.owner) and c.task in SEARCHED, order[id(c)]))
