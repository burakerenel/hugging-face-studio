"""All of Hugging Face: browse every public model, work out what runs on this computer, and put it to work.

Hugging Face shows a hardware estimate on its web pages, but not through its API. This module makes its own: the
number of parameters and their precision come with every search result, and the memory follows from how the engine
that would run the model loads it. Before a model is added, its files are measured exactly.
"""

import random
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, field

from . import hub, pipelines
from .hardware import Hardware
from .hub import HUB, HubError
from .schema import Candidate, Download

FIELDS = ["safetensors", "downloads", "gated", "tags", "sha", "config", "pipeline_tag", "likes", "cardData", "siblings"]
SORTS = ("trendingScore", "likes", "downloads", "createdAt")
SD, XL, ZIMAGE, QWEN = "style-sd", "style-xl", "style-zimage", "style-qwen"
# style -> (base model named by the style, pipeline, model that draws, its weights in GB: main network and the rest)
BASES = {
    SD: ("runwayml/stable-diffusion-v1-5", "StableDiffusionPipeline", "Lykon/dreamshaper-7",
         {"unet": 1.7, "rest": 1.1}),
    XL: ("stabilityai/stable-diffusion-xl-base-1.0", "StableDiffusionXLPipeline",
         "stabilityai/stable-diffusion-xl-base-1.0", {"unet": 5.1, "rest": 2.0}),
    ZIMAGE: ("Tongyi-MAI/Z-Image-Turbo", "ZImagePipeline", "Tongyi-MAI/Z-Image-Turbo",
             {"transformer": 12.3, "rest": 8.2}),
    QWEN: ("Qwen/Qwen-Image", "QwenImagePipeline", "Qwen/Qwen-Image", {"transformer": 40.9, "rest": 16.9}),
}
# Styles for Z-Image Turbo say so in their name; that alone does not make them step-saving helpers.
BASE_NAMES = {style: re.compile("[-_ ]?".join(map(re.escape, re.split(r"[-_ ]", base[0].split("/")[-1]))), re.I)
              for style, base in BASES.items()}


@dataclass(frozen=True)
class Rule:
    task: str
    pipeline: str
    architectures: str  # pattern for the class named in the model's config
    bytes: int = 0  # per parameter once loaded; 0: as stored


TEXT = r"\w+For"
RULES: dict[str, tuple[Rule, ...]] = {
    "image-classification": (Rule("image-classification", "transformers", TEXT + "ImageClassification"),),
    "object-detection": (Rule("object-detection", "transformers", TEXT + "ObjectDetection"),),
    "depth-estimation": (Rule("depth-estimation", "transformers",
                              "(DepthAnything|DPT|ZoeDepth|GLPN)ForDepthEstimation"),),
    "image-segmentation": (Rule("image-segmentation", "transformers",
                                r"(Segformer|UperNet|Beit)ForSemanticSegmentation|"
                                r"(Mask2Former|OneFormer|Eomt)ForUniversalSegmentation"),),
    "zero-shot-image-classification": (Rule("zero-shot-image-classification", "transformers",
                                            "(CLIP|Siglip2?|AltCLIP|ChineseCLIP)Model"),),
    "zero-shot-object-detection": (Rule("zero-shot-object-detection", "transformers",
                                        "(GroundingDino|Owlv2|OwlViT)ForObjectDetection"),),
    "image-to-image": (Rule("image-upscale", "swin2sr", "Swin2SRForImageSuperResolution"),),
    "image-to-text": (Rule("image-to-text", "caption", "(Blip|VisionEncoderDecoder)\\w*|GitForCausalLM", 4),),
    "image-text-to-text": (Rule("image-text-to-text", "assistant",
                                r"(Qwen\w*|Idefics3|SmolVLM|Lfm2Vl|Gemma\w+|InternVL|LlavaOnevision)"
                                "ForConditionalGeneration", 2),),
    "text-generation": (Rule("text-generation", "writer", TEXT + "CausalLM|GPT2LMHeadModel", 2),),
    "translation": (Rule("translation", "rewrite", "MarianMTModel", 4),),
    "summarization": (Rule("summarization", "rewrite",
                           "(T5|MT5|LongT5|Bart|Pegasus|PegasusX|LED)ForConditionalGeneration|"
                           "EncoderDecoderModel", 4),),
    "text-classification": (Rule("text-classification", "words", TEXT + "SequenceClassification", 4),),
    "zero-shot-classification": (Rule("zero-shot-classification", "words", TEXT + "SequenceClassification", 4),),
    "token-classification": (Rule("token-classification", "words", TEXT + "TokenClassification", 4),),
    "fill-mask": (Rule("fill-mask", "words", TEXT + "MaskedLM", 4),),
    "question-answering": (Rule("question-answering", "passage", TEXT + "QuestionAnswering", 4),),
    "sentence-similarity": (Rule("sentence-similarity", "meaning",
                                 "(Bert|ModernBert|XLMRoberta|Roberta|DistilBert|MPNet)Model", 4),),
    "text-ranking": (Rule("text-ranking", "ranking",
                          "(Bert|ModernBert|XLMRoberta|Roberta|DebertaV2)ForSequenceClassification", 4),),
    "automatic-speech-recognition": (Rule("speech-recognition", "whisper", "WhisperForConditionalGeneration", 2),
                                     Rule("speech-recognition", "letters", "(Wav2Vec2|Hubert|WavLM)ForCTC", 4)),
    "audio-classification": (Rule("audio-classification", "transformers",
                                  r"\w+ForSequenceClassification|\w+ForAudioClassification"),),
    "text-to-speech": (Rule("text-to-speech", "vits", "VitsModel", 4),),
    "text-to-audio": (Rule("text-to-music", "musicgen", "MusicgenForConditionalGeneration", 4),
                      Rule("text-to-speech", "vits", "VitsModel", 4)),
    "video-classification": (Rule("video-classification", "moves",
                                  "(VideoMAE|Timesformer|Vivit)ForVideoClassification", 4),),
}
DRAWN = {"text-to-image": "text-to-image", "image-to-image": "image-to-image", "text-to-video": "text-to-video",
         "image-to-video": "image-to-video"}
TAGS = (*DRAWN, *BASES, "unconditional-image-generation", *(t for t in RULES if t not in DRAWN))
# Weights next to the main network (text encoders, decoder) in GB, for the estimate only.
EXTRA = {
    "StableDiffusionPipeline": 0.5, "StableDiffusionXLPipeline": 2.0, "StableDiffusionInstructPix2PixPipeline": 0.5,
    "StableDiffusion3Pipeline": 11.5, "FluxPipeline": 10.0, "PixArtSigmaPipeline": 9.7, "SanaPipeline": 5.5,
    "WanPipeline": 11.5, "WanImageToVideoPipeline": 13.0, "LTXPipeline": 10.5, "CogVideoXPipeline": 10.0,
    "ZImagePipeline": 8.2, "Flux2KleinPipeline": 8.4, "QwenImagePipeline": 16.9, "StableVideoDiffusionPipeline": 1.5,
}
MADE = ("text-to-image", "image-to-image", "text-to-video", "image-to-video", "unconditional-image-generation")
# Models that make pictures are left out when they are about nudity; so are styles that copy a person.
ADULT = re.compile(r"nsfw|porn|hentai|nude|naked|undress|cloth\w*[-_ ]?(off|remov)|remov\w*[-_ ]?cloth|sex|erotic|"
                   r"boob|breast|lewd|fetish|lingerie|uncensored|xxx|waifu|loli|shota", re.I)
STYLE = re.compile(r"style|art|pixel|sticker|emoji|icon|logo|sketch|cartoon|comic|manga|anime|paint|watercolou?r|"
                   r"colou?ring|doodle|drawing|papercut|lego|minifig|voxel|clay|yarn|embroider|knit|3d|render|"
                   r"crayon|texture|"
                   r"vintage|retro|poster|print|game|sprite|isometric|origami|ascii|blueprint|instruction|tshirt|"
                   r"t-shirt|cereal|illustration|storyboard|palette|interior|architect|landscape|toy|felt|mosaic", re.I)
NOT_STYLE = re.compile(r"controlnet|control-|lcm|turbo|lightning|hyper|flash|tcd|vae|temporal|inpaint|adapter|"
                       r"person|celeb|actress|actor|portrait|selfie|face|woman|girl|man\b|model[-_ ]lora", re.I)
TEST = re.compile(r"test|tiny-random|dummy|debug|checkpoint|tmp|demo-|my[-_]awesome|internal-testing|"
                  r"finetuned-\w+-\d", re.I)


@dataclass(frozen=True)
class Found:
    """One model of a search, judged for this computer."""

    repo: str
    tag: str
    revision: str
    likes: int
    downloads: int
    license: str
    task: str = ""
    pipeline: str = ""
    params_b: float = 0.0
    need_gb: float = 0.0
    mode: str = ""
    why: str = ""  # gated | code | weights | engine | big | "" when it runs here
    trigger: str = ""  # words that call up a style
    languages: tuple[str, ...] = ()
    files: tuple[str, ...] = field(default=(), repr=False)

    @property
    def owner(self) -> str:
        return self.repo.split("/")[0]


def _plain(text, limit: int) -> str:
    """Text written by strangers, cut down to harmless words."""
    return " ".join(re.sub(r"[^\w ,.'&+-]", " ", str(text)).split())[:limit]


def _stored_gb(weights: dict) -> float:
    sizes = weights.get("parameters") or {"F32": weights.get("total", 0)}
    return sum(n * hub.DTYPE_BYTES.get(kind, 1) for kind, n in sizes.items()) / 1e9


def judge(model: dict, hw: Hardware, style: str = "") -> Found | None:
    """What a search result is, and whether it runs here. None: not offered at all."""
    tags, card = set(model.get("tags") or []), model.get("cardData") or {}
    tag, weights = style or model.get("pipeline_tag") or "", model.get("safetensors") or {}
    if "not-for-all-audiences" in tags:
        return None
    if (style or tag in MADE) and ADULT.search(model["id"]):
        return None
    files = tuple(s["rfilename"] for s in model.get("siblings") or [] if s["rfilename"].endswith(".safetensors"))
    languages = card.get("language") or []
    languages = [languages] if isinstance(languages, str) else languages
    facts = {
        "repo": model["id"], "tag": tag, "revision": model.get("sha", ""), "likes": model.get("likes", 0),
        "downloads": model.get("downloads", 0), "license": hub._license(list(tags)),
        "params_b": weights.get("total", 0) / 1e9, "files": files,
        "languages": tuple(_plain(x, 8) for x in languages[:12] if isinstance(x, str)),
    }

    def no(why: str) -> Found:
        return Found(**facts, why=why)

    if style:
        name = BASE_NAMES[style].sub("", f"{model['id']} {card.get('instance_prompt') or ''}")
        root = [f for f in files if "/" not in f]
        if len(root) != 1 or NOT_STYLE.search(name) or not STYLE.search(name):
            return None  # several files, a helper network, or the likeness of somebody
        _, pipeline, _, base_gb = BASES[style]
        facts |= {"task": "text-to-image", "pipeline": pipeline, "files": tuple(root),
                  "trigger": _plain(card.get("instance_prompt") or "", 80)}
        parts = base_gb | {"style": 0.2}  # by component, so that offloading is judged as for the base
    else:
        if model.get("gated"):
            return no("gated")
        if "custom_code" in tags:
            return no("code")
        if tags & hub.SKIP_TAGS:
            return no("engine")
        if not weights.get("total"):
            return no("weights")
        if rule := _rule(tag, model, tags):
            size = weights["total"] * rule.bytes / 1e9 if rule.bytes else _stored_gb(weights)
            facts |= {"task": rule.task, "pipeline": rule.pipeline}
            parts = {"model": size}
        else:
            return no("engine")
        if rule.pipeline in EXTRA:
            parts["rest"] = EXTRA[rule.pipeline]
    mode, need = pipelines.fit(parts, facts["task"], hw, facts["pipeline"])
    return Found(**facts, mode=mode, need_gb=need, why="" if mode else "big")


def _rule(tag: str, model: dict, tags: set[str]) -> Rule | None:
    for name in (t.removeprefix("diffusers:") for t in tags if t.startswith("diffusers:")):
        if name == "DDPMPipeline" and tag == "unconditional-image-generation":
            return Rule(tag, "ddpm", "", 4)
        if tag in DRAWN and tag in hub._tasks(name):
            return Rule(tag, name, "", 2)
    names = (model.get("config") or {}).get("architectures") or [""]
    return next((r for r in RULES.get(tag, ()) if re.fullmatch(r.architectures, names[0] or "")), None)


def page(hw: Hardware, tag: str = "", words: str = "", sort: str = SORTS[0], url: str = "", runs: bool = True,
         limit: int = 200, language: str = "", **more) -> tuple[list[Found], str, int]:
    """One page of all models: (judged results, address of the next page, how many were looked at).

    `language` is a code such as "tr"; only models whose authors name that language are found then."""
    style = tag if tag in BASES else ""
    if url:
        if not url.startswith(f"{HUB}/api/models"):
            raise HubError("Unexpected address")
        answer = hub._get(url)
    else:
        query = {"sort": sort, "limit": limit, "expand[]": FIELDS} | more
        if words.strip():
            query["search"] = words.strip()
        must = [language] if language else []
        if style:
            must.append(f"base_model:adapter:{BASES[style][0]}")
        elif tag:
            query["pipeline_tag"] = tag
        if runs and not style:  # let the server leave out what cannot run anyway
            must.append("safetensors")
            query["gated"] = "false"
            query.setdefault("num_parameters", f"max:{int(hw.budget_gb * 1e9)}")
        if must:
            query["filter"] = must
        answer = hub._get(f"{HUB}/api/models", params=query)
    models = answer.json()
    found = [f for f in (judge(m, hw, style) for m in models) if f and (not runs or not f.why)]
    return found, answer.links.get("next", {}).get("url", ""), len(models)


def browse(hw: Hardware, wanted: int = 36, pages: int = 6, **query) -> tuple[list[Found], str, int]:
    """Turn pages until there is enough to show."""
    found, looked, url = [], 0, query.pop("url", "")
    for _ in range(pages):
        part, url, count = page(hw, url=url, **query)
        found += part
        looked += count
        if len(found) >= wanted or not url:
            break
    return found, url, looked


def find(repo: str, tag: str, hw: Hardware) -> Found:
    """One model by name. `tag` matters only for drawing styles."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise HubError(f"{repo!r} is not the name of a model")
    model = hub._get(f"{HUB}/api/models/{repo}", params={"expand[]": FIELDS}).json()
    if not (found := judge(model, hw, tag if tag in BASES else "")):
        raise HubError(f"{repo} is not offered")
    return found


# --- Putting a model to work ---
def build(found: Found, hw: Hardware) -> Candidate:
    """Measure the real files. Raises HubError when the model cannot be used after all."""
    try:
        return hub._finish(_build(found), hw)
    except (KeyError, ValueError, TypeError, AttributeError, struct.error) as e:
        raise HubError(f"{found.repo}: {e}") from e


def _build(found: Found) -> Candidate:
    repo, note = found.repo, []
    if found.tag in BASES:
        base = BASES[found.tag][2]
        pipeline, components, download = hub.inspect_diffusers(base, hub._info(base)["sha"])
        size = hub._tree(repo, found.revision)[found.files[0]]
        downloads = [download, Download(repo, found.revision, {found.files[0]: size})]
        components["style"] = size / 1e9
        note.append("A drawing style" + (f"; always write '{found.trigger}' in the prompt" if found.trigger else ""))
    elif found.tag in DRAWN and found.pipeline in EXTRA:
        pipeline, components, download = hub.inspect_diffusers(repo, found.revision)
        downloads = [download]
        if found.task not in hub._tasks(pipeline):
            raise HubError(f"{repo}: unknown pipeline {pipeline}")
    elif found.pipeline == "ddpm" and "model_index.json" in hub._tree(repo, found.revision) and \
            hub.pick_weights(hub._tree(repo, found.revision), "unet"):
        _, components, download = hub.inspect_diffusers(repo, found.revision)
        pipeline, downloads = "ddpm", [download]
    else:
        pipeline = found.pipeline
        half = pipeline in ("whisper", "assistant", "writer")
        memory, download = hub.inspect_files(repo, found.revision, (), as_stored=not half)
        if not half and found.params_b:
            memory = max(memory, found.params_b * 4) if pipeline != "transformers" else memory
        components, downloads = {"model": memory}, [download]
        note += _details(found, download)
    return Candidate(repo, found.task, pipeline, found.params_b, found.license, found.downloads, components, downloads,
                     note=". ".join(note))


def _details(found: Found, download: Download) -> list[str]:
    """Facts the smart model needs to write a good step, and files outside the main folder."""
    files, note = hub._tree(found.repo, found.revision), []

    def read(name: str) -> dict:
        data = hub._get(f"{HUB}/{found.repo}/resolve/{found.revision}/{name}").json()
        return data if isinstance(data, dict) else {}

    if "classification" in found.task and not found.task.startswith("zero-shot") or found.task == "object-detection":
        labels = [_plain(v, 30) for v in (read("config.json").get("id2label") or {}).values()]
        if labels and not labels[0].upper().startswith("LABEL"):
            note.append(f"Knows {len(labels)} labels: {', '.join(labels[:25])}" + (" ..." if len(labels) > 25 else ""))
    if found.pipeline == "vits" and "tokenizer_config.json" in files and read("tokenizer_config.json").get("is_uroman"):
        raise HubError(f"{found.repo}: this language needs an extra tool to spell it")
    if found.pipeline == "meaning" and "1_Pooling/config.json" in files:
        download.files["1_Pooling/config.json"] = files["1_Pooling/config.json"]
    if found.pipeline == "writer" and "chat_template.jinja" not in files and not (
            "tokenizer_config.json" in files and read("tokenizer_config.json").get("chat_template")):
        note.append("Does not follow instructions: it only continues the text in the prompt, so write the beginning")
    if found.languages:
        note.append(f"Languages: {', '.join(found.languages)}")
    return note


# --- Feeling lucky ---
NOT_LUCKY = ("video-classification", "text-ranking", "image-text-to-text", "image-to-video", "text-to-video")
FUN = ("text-to-image", SD, XL, "unconditional-image-generation", "text-to-speech", "text-to-audio",
       "text-generation")
LARGEST = 4.5  # GB to download for a surprise


def lucky(hw: Hardware, seen: set[str] = frozenset(), say: Callable[[int], None] = lambda looked: None,
          dice: random.Random | None = None) -> Candidate:
    """A random model from anywhere on Hugging Face that runs on this computer."""
    dice, looked, problem = dice or random.Random(), 0, ""
    for _ in range(14):
        tags = [t for t in TAGS if t not in NOT_LUCKY]
        tag = dice.choices(tags, [4 if t in FUN else 1 for t in tags])[0]
        query: dict = {"tag": tag, "sort": dice.choice(SORTS[:3])}
        if tag not in BASES:  # a random range of sizes reaches models far below the top of every list
            low = 10 ** dice.uniform(6.5, 9.4)
            query["num_parameters"] = f"min:{int(low)},max:{int(low * 6)}"
        try:
            found, _, count = page(hw, limit=500, **query)
        except HubError as e:
            problem = str(e)
            continue
        looked += count
        say(looked)
        good = [f for f in found if f.repo not in seen and f.license != "?" and (f.likes >= 3 or f.downloads >= 300)
                and not TEST.search(f.repo) and not hub.PERSONAL.search(f.repo.lower())
                and not ADULT.search(f.repo)]
        for item in dice.sample(good, min(3, len(good))):
            try:
                candidate = build(item, hw)
            except HubError as e:
                problem = str(e)
                continue
            if candidate.mode and candidate.missing_gb <= LARGEST:
                return candidate
    raise HubError(problem or "Nothing suitable was found this time.")


def tag_of(candidate: Candidate) -> str:
    """The Hugging Face name of what a model does."""
    if pipelines.is_style(candidate):
        return next((tag for tag, base in BASES.items() if base[1] == candidate.pipeline), SD)
    other = {"speech-recognition": "automatic-speech-recognition", "text-to-music": "text-to-audio",
             "image-upscale": "image-to-image"}
    return other.get(candidate.task, candidate.task)

