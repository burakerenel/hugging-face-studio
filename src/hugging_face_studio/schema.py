"""Data exchanged between the smart model, the app and the worker."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class TaskInfo:
    output: str  # image | video | audio | model3d | table | data
    # Inputs in order. "a|b" accepts either, a trailing "+" means one or more, a trailing "?" means optional.
    inputs: tuple[str, ...] = ()
    model: bool = True  # False: a built-in tool that needs no model
    about: str = ""  # what it does, for the smart model


TASKS: dict[str, TaskInfo] = {
    # Images
    "text-to-image": TaskInfo("image", about="Draw a picture from a prompt."),
    "image-to-image": TaskInfo("image", ("image",), about=(
        "Change or restyle a picture. 'strength' is how far it may move from the original.")),
    "image-upscale": TaskInfo("image", ("image",), about="Double the resolution and sharpen. Prompt is ignored."),
    "background-removal": TaskInfo("image", ("image",), about="Cut out the main subject with transparency."),
    "depth-estimation": TaskInfo("image", ("image",), about="Depth map (bright is near)."),
    # Understanding pictures
    "image-classification": TaskInfo("data", ("image",), about="Name what a picture shows, from fixed labels."),
    "zero-shot-image-classification": TaskInfo("data", ("image",), about=(
        "Score a picture against any 'labels' you invent.")),
    "object-detection": TaskInfo("data", ("image",), about="Boxes around common everyday objects."),
    "zero-shot-object-detection": TaskInfo("data", ("image",), about=(
        "Boxes around whatever you name in 'labels', e.g. face, license plate.")),
    "image-segmentation": TaskInfo("data", ("image",), about="Split a picture into labelled regions."),
    "mask-generation": TaskInfo("data", ("image",), about="Outline every separate thing in a picture, without names."),
    "keypoint-detection": TaskInfo("data", ("image", "data"), about=(
        "Body pose: joints and a skeleton for every person. Second input: an object-detection output with persons.")),
    "image-feature-extraction": TaskInfo("data", ("image", "image+"), about=(
        "How similar pictures are. The first one is compared with each of the others.")),
    "image-to-text": TaskInfo("data", ("image",), about=(
        "Describe a picture and read the text in it (OCR), on this computer.")),
    "image-text-to-text": TaskInfo("data", ("image|video+",), about=(
        "Ask a local vision model a question about pictures, scanned pages or a video. Prompt: the question. You see "
        "previews yourself, so use this for private material, small print or when a local answer is wanted.")),
    "visual-document-retrieval": TaskInfo("data", ("image+",), about=(
        "Find the page that answers a question among many page pictures. Prompt: the question.")),
    "unconditional-image-generation": TaskInfo("image", about="Invent a random picture. The prompt is ignored."),
    # Language, only when the user wants it done locally, measured by a model, or over many rows
    "text-generation": TaskInfo("data", ("text|data?",), about=(
        "A small local language model: write, translate or summarize without sending the text anywhere. Far weaker "
        "than you; use it only when the user asks for a local or private model.")),
    "translation": TaskInfo("data", ("text|data?",), about=(
        "Translate with a small model made for one pair of languages. The prompt is the text itself.")),
    "summarization": TaskInfo("data", ("text|data?",), about=(
        "Shorten a text with a small model. The prompt is the text itself, or give a file.")),
    "text-classification": TaskInfo("data", ("text|data|table?",), about=(
        "Emotions in ENGLISH text, one score per line. For other languages use zero-shot-classification.")),
    "zero-shot-classification": TaskInfo("data", ("text|data|table?",), about=(
        "Sort lines of text in about 100 languages, Turkish included, into 'labels' you invent.")),
    "token-classification": TaskInfo("data", ("text|data?",), about="Find names of people, places, organizations."),
    "question-answering": TaskInfo("data", ("text|data",), about=(
        "Find the exact passage in a long text that answers the question in the prompt.")),
    "table-question-answering": TaskInfo("data", ("table",), about="Answer a simple ENGLISH question from a table."),
    "fill-mask": TaskInfo("data", about="Guess the missing word. The prompt contains [MASK] once."),
    "sentence-similarity": TaskInfo("data", ("text|data|table?",), about=(
        "Semantic search: rank texts by closeness in meaning to the first line of the prompt.")),
    "text-ranking": TaskInfo("data", ("text|data|table?",), about=(
        "Like sentence-similarity but more precise and slower: rank texts as answers to the first line.")),
    "feature-extraction": TaskInfo("image", ("text|data|table?",), about=(
        "Map of meaning: draws texts as dots, similar ones close together, grouped by color.")),
    # Tables
    "time-series-forecasting": TaskInfo("data", ("table",), about=(
        "Continue a column of numbers into the future. Prompt: the exact column name, a semicolon and the number of "
        "steps, e.g. 'sales; 30'.")),
    # Video
    "video-classification": TaskInfo("data", ("video",), about="Score what happens in a video against 'labels'."),
    "video-to-video": TaskInfo("video", ("video",), about=(
        "Redraw up to 2 seconds of a video in the style of the prompt. Slow, and keeps the look of "
        "a photo; 'strength' 0.5 keeps most, 0.95 changes a lot.")),
    "text-to-video": TaskInfo("video", about="Short video from a prompt."),
    "image-to-video": TaskInfo("video", ("image",), about="Animate a picture with a video model."),
    # Sound
    "text-to-speech": TaskInfo("audio", about=(
        "Speak the prompt aloud, in the voice of 'persona' when given. The prompt is exactly the words to say. "
        "'language' is required.")),
    "text-to-music": TaskInfo("audio", about=(
        "Compose music. Put genre, mood, instruments, tempo in the prompt. 'lyrics' adds singing.")),
    "speech-recognition": TaskInfo("data", ("audio|video",), about="Transcribe speech with timestamps."),
    "audio-classification": TaskInfo("data", ("audio|video",), about="Name the sounds in a recording."),
    "voice-activity-detection": TaskInfo("data", ("audio|video",), about="When somebody speaks, as time spans."),
    # 3D
    "text-to-3d": TaskInfo("model3d", about="Rough 3D model of one simple object."),
    "image-to-3d": TaskInfo("model3d", ("image",), about=(
        "Rough 3D model of one object in a picture. Needs a clean background: run background-removal first.")),
    # Data sets
    "dataset-sample": TaskInfo("image", model=False, about=(
        "Fetch a real picture or recording from a public data set. model_id is the data set, prompt is one of its "
        "filter values exactly as listed.")),
    # Tools
    "add-audio": TaskInfo("video", ("video|image", "audio+"), False, (
        "Put one or more sounds under a video, or make a video from a still picture that lasts as long as the "
        "first sound. The first sound is loudest; the others become background.")),
    "mix-audio": TaskInfo("audio", ("audio+",), False, (
        "Play sounds together. The first is the main one and sets the length; the others loop quietly under it.")),
    "join-audio": TaskInfo("audio", ("audio+",), False, "Play sounds one after another, e.g. lines of a dialogue."),
    "join-videos": TaskInfo("video", ("video+",), False, "Join clips one after another."),
    "camera-move": TaskInfo("video", ("image",), False, (
        "Slow zoom over a still picture for duration_seconds. Instant and sharp: often better than image-to-video.")),
    "parallax-video": TaskInfo("video", ("image", "image"), False, (
        "3D camera move through a still picture. Inputs: the picture, then its depth-estimation output.")),
    "smooth-video": TaskInfo("video", ("video",), False, "Raise the frame rate to 'fps' by motion interpolation."),
    "make-gif": TaskInfo("image", ("video",), False, "Looping GIF."),
    "burn-subtitles": TaskInfo("video", ("video", "data"), False, (
        "Write subtitles on a video. Second input: a speech-recognition output.")),
    "extract-audio": TaskInfo("audio", ("video",), False, "Sound track of a video."),
    "clean-audio": TaskInfo("audio", ("audio|video",), False, "Remove hum and hiss and even out the loudness."),
    "keep-speech": TaskInfo("audio", ("audio|video", "data"), False, (
        "Cut the silence out of a recording. Second input: a voice-activity-detection output.")),
    "predict-column": TaskInfo("table", ("table",), False, (
        "Train a small model on a table, right here, to predict one column, whether numbers or categories. Fills in "
        "rows where it is empty and tells which columns matter. Prompt: the exact column name.")),
    "chart": TaskInfo("image", ("table",), False, (
        "Draw a chart of a table. Prompt: 'line', 'bar' or 'scatter', a semicolon, the x column, a semicolon and one "
        "or more y columns separated by commas, e.g. 'line; month; sales, returns'.")),
    "graph-analysis": TaskInfo("image", ("table?",), False, (
        "Network of connections: finds the groups and the most influential members and draws them. Prompt: one "
        "connection per line as 'A -> B', or give a table whose first two columns are the connections.")),
    "train-agent": TaskInfo("video", (), False, (
        "Reinforcement learning you can watch: an agent learns by trial and error to escape a random maze. Prompt: "
        "the maze size from 6 to 16.")),
    "robot-arm": TaskInfo("video", ("image",), False, (
        "Robotics simulation: a two-joint robot arm works out its joint angles and redraws the outlines of a "
        "picture. A cut-out on a plain background works best.")),
    "extract-frame": TaskInfo("image", ("video",), False, "Middle frame of a video."),
    "place-on-background": TaskInfo("image", ("image", "image"), False, (
        "Place a cut-out from background-removal (first input) on another picture (second input).")),
    "blur-objects": TaskInfo("image", ("image", "data"), False, (
        "Blur everything found by a detection output (second input), e.g. faces or plates.")),
    "cut-out-objects": TaskInfo("image", ("image", "data"), False, "Contact sheet of everything a detection found."),
    "add-text": TaskInfo("image", ("image",), False, "Write the prompt as a large caption on a picture."),
    "relief-3d": TaskInfo("model3d", ("image", "image"), False, (
        "Detailed, colored 3D relief. Inputs: a picture, then a depth-estimation output. Looks far better than "
        "image-to-3d for scenes, faces and landscapes, but has no back side. For a person, animal or object, run "
        "background-removal first and give its cut-out as the first input: only the subject becomes 3D. Estimate "
        "the depth from the original picture, not from the cut-out. Keep the background only for scenery.")),
}
MODEL_TASKS = tuple(name for name, info in TASKS.items() if info.model)
TaskName = Literal[tuple(TASKS)]


# --- Produced by the smart model. No defaults: OpenAI strict schemas require every field. ---
class Step(BaseModel):
    id: str = Field(description="Short unique id such as s1")
    task: TaskName
    title: str = Field(description="Two to five words for the user, in their language")
    model_id: str = Field(description="A model_id listed under this task; the data set for dataset-sample; "
                                      "empty for tools")
    prompt: str = Field(description="Complete prompt, spoken text, caption or filter value; may be empty")
    negative_prompt: str = Field(description="What to avoid, or an empty string")
    inputs: list[str] = Field(description="Ids of earlier steps or attached files, in the order the task lists")
    labels: list[str] = Field(description="For zero-shot tasks; otherwise empty")
    persona: str | None = Field(description="Persona id for text-to-speech, or null for the standard voice")
    language: str | None = Field(description="Two-letter code for speech, lyrics and transcription")
    lyrics: str | None = Field(description="text-to-music only: words to sing, with [verse] and [chorus] tags")
    width: int | None
    height: int | None
    duration_seconds: float | None
    fps: int | None
    inference_steps: int | None = Field(description="null uses the best value for the model and speed setting")
    guidance_scale: float | None = Field(description="null uses the best value for the model")
    strength: float | None = Field(description="image-to-image: 0.2 keeps almost everything, 0.8 changes a lot")
    temperature: float | None = Field(description="Speech only: 0.3 calm and steady, 0.8 natural, 1.2 lively")
    expressiveness: float | None = Field(description="Speech only: 0.3 flat, 0.5 normal, 1.0 dramatic")
    # The only field with a default, so that plans saved by earlier versions and steps from older computers still
    # load. The schema the smart model sees has none, because not every provider accepts one.
    lora_scale: float | None = Field(None, description="Drawing styles only: 0.5 a hint of the style, 0.9 normal, "
                                                       "1.2 strong; null for normal",
                                     json_schema_extra=lambda schema: schema.pop("default", None))
    computer: str | None = Field(description="A name from <computers> if the user wants this step done there, "
                                             "otherwise null: the app then picks the one that finishes first")
    reason: str = Field(description="One short sentence for the user: what this step contributes")


class Plan(BaseModel):
    title: str
    steps: list[Step]
    follow_up: str = Field(description="What you must see before you can go on, or an empty string when finished")
    answer: str = Field(description="Your message to the user. Markdown allowed. Empty while follow_up is set")


class FlowDraft(BaseModel):
    title: str = Field(description="Two to four words")
    about: str = Field(description="One short sentence: what the user gets")
    prompt: str = Field(description="The complete instruction, with every step spelled out in order")
    needs: Literal["", "image", "video", "audio", "table", "text"] = Field(
        description="The kind of file the user must attach, or an empty string")
    tasks: list[TaskName] = Field(description="The tasks it will use, in order")
    art: str = Field(description="English description of a cover picture: one clear object or scene, no text")


class EpisodeDraft(BaseModel):
    title: str = Field(description="Two to five words, in the user's language")
    story: str = Field(description="Three to five sentences in the user's language: how it picks up the last moment of "
                                   "the episode before, what happens, and the exact moment it stops at")


class SeriesDraft(BaseModel):
    title: str = Field(description="Name of the series, two to four words, in the user's language")
    cast: str = Field(description="English, at most 45 words: every main character with fixed features that an image "
                                  "model can draw again and again: kind, age, hair or fur, clothes, colors")
    look: str = Field(description="English, at most 25 words: drawing or photo style, light and colors")
    episodes: list[EpisodeDraft]


class PersonaDraft(BaseModel):
    name: str
    character: str = Field(description="Three or four sentences: who they are and how they talk")
    portrait_prompt: str = Field(description="English image prompt for a head and shoulders portrait")
    sample_line: str = Field(description="One sentence this character would say, in the user's language")


# --- Internal ---
@dataclass
class Download:
    repo: str
    revision: str
    files: dict[str, int]  # path -> bytes

    @property
    def size(self) -> int:
        return sum(self.files.values())


QUANTIZED = "transformer"  # the component a GGUF file replaces


@dataclass
class Candidate:
    model_id: str
    task: str
    pipeline: str  # key of pipelines.SPECS
    params_b: float
    license: str
    popularity: int
    components: dict[str, float]  # component -> GB in memory
    downloads: list[Download] = field(repr=False)
    mode: str = ""  # full | offload | sequential | remote: only on a helper computer | "" when it does not fit
    peak_gb: float = 0.0
    installed: bool = False
    note: str = ""  # strengths, for the smart model
    # Pre-quantized transformers, one GGUF file per level and best first, for machines where 16-bit does not fit
    gguf: Download | None = field(default=None, repr=False)
    quant: str = ""  # the GGUF file in use; "" for the 16-bit weights

    @property
    def owner(self) -> str:
        return self.model_id.split("/")[0]

    @property
    def level(self) -> str:
        """The quantization in use, as in Q8_0; "" for 16-bit weights."""
        return self.quant.removesuffix(".gguf").rsplit("-", 1)[-1]

    @property
    def files(self) -> list[Download]:
        """What has to be downloaded: with a GGUF transformer, that one instead of the 16-bit weights."""
        if not (self.quant and self.gguf):
            return self.downloads
        base, *rest = self.downloads
        kept = {p: s for p, s in base.files.items()
                if not (p.startswith(f"{QUANTIZED}/") and p.endswith(".safetensors"))}
        gguf = Download(self.gguf.repo, self.gguf.revision, {self.quant: self.gguf.files[self.quant]})
        return [Download(base.repo, base.revision, kept), *rest, gguf]

    @property
    def download_gb(self) -> float:
        return sum(d.size for d in self.files) / 1e9

    @property
    def missing_gb(self) -> float:
        return 0.0 if self.installed else self.download_gb


@dataclass
class Output:
    """A finished step, or a file the user attached."""

    step_id: str
    task: str
    kind: str
    path: Path
    data: dict = field(default_factory=dict)  # labels, boxes, transcript...
    previews: list[Path] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"step_id": self.step_id, "task": self.task, "kind": self.kind, "path": str(self.path),
                "data": self.data, "previews": [str(p) for p in self.previews]}

    @classmethod
    def from_dict(cls, data: dict) -> "Output":
        return cls(**data | {"path": Path(data["path"]), "previews": [Path(p) for p in data["previews"]]})


KINDS = {
    "image": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".heic", ".heif"},
    "video": {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"},
    "audio": {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"},
    "table": {".csv", ".tsv", ".xlsx"},
    "text": {".txt", ".md", ".pdf", ".srt"},
}


def kind_of(path: Path) -> str | None:
    return next((kind for kind, suffixes in KINDS.items() if path.suffix.lower() in suffixes), None)
