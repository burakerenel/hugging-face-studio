"""Loads local models and runs them. Imported only inside the worker process.

An engine is created once per model and kept while further jobs use the same model, which saves the loading time.
run(job, inputs, output) returns (path, data, previews); `output` is the path without its suffix.
"""

import inspect
import json
from pathlib import Path

from . import media, tools
from .engines_more import ENGINES as MORE
from .engines_open import ENGINES as OPEN
from .pipelines import ANIMATEDIFF, STYLE_SCALE, V2V
from .schema import QUANTIZED


def pick_device(torch) -> str:
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def limit_attention_memory(torch, limit_bytes: float = 1e9) -> None:
    """Split large attention calls along the batch. Metal builds the whole attention matrix at once:
    32 video frames at 512x512 ask for a single 17 GB buffer and abort the process."""
    functional = torch.nn.functional
    original = functional.scaled_dot_product_attention

    def attention(query, key, value, attn_mask=None, dropout_p=0.0, is_causal=False, **kwargs):
        batch = query.shape[0]
        per_item = query.shape[1:-1].numel() * key.shape[-2] * 4
        size = max(1, int(limit_bytes // per_item))
        if query.dim() < 3 or batch <= size:
            return original(query, key, value, attn_mask, dropout_p, is_causal, **kwargs)
        parts = []
        for start in range(0, batch, size):
            part = slice(start, start + size)
            shared = attn_mask is None or attn_mask.dim() < query.dim() or attn_mask.shape[0] == 1
            mask = attn_mask if shared else attn_mask[part]
            parts.append(original(query[part], key[part], value[part], mask, dropout_p, is_causal, **kwargs))
        return torch.cat(parts)

    functional.scaled_dot_product_attention = attention


def to_image(frame):
    """Pipelines return PIL images or float arrays in [0, 1], depending on the class."""
    import numpy as np
    from PIL import Image

    if isinstance(frame, Image.Image):
        return frame.convert("RGB")
    return Image.fromarray((np.asarray(frame) * 255).round().clip(0, 255).astype("uint8"))


BLANK = "The model produced a black image (numeric overflow or its safety filter)."


def check_blank(frame) -> None:
    """Half-precision overflow and safety filters both yield solid black. Report it instead of saving it."""
    if max(high for _, high in to_image(frame).getextrema()) == 0:
        raise RuntimeError(BLANK)


def _ratio(image, side: int, multiple: int = 8):
    from PIL import Image

    scale = side / max(image.size)
    return image.resize([max(multiple, round(v * scale / multiple) * multiple) for v in image.size], Image.LANCZOS)


class Diffusion:
    def __init__(self, job, folders, torch, device, emit):
        import diffusers

        self.torch, self.device, self.emit = torch, device, emit
        self.adapters: dict[str, float] = {}  # LoRAs kept beside the weights, with their strength
        dtype = torch.float32 if device == "cpu" else getattr(torch, job["dtype"])
        if job["pipeline"] == ANIMATEDIFF:
            self.pipe = pipe = self._animatediff(folders, dtype)
            if job["loader"] == V2V:
                self.pipe = pipe = diffusers.AnimateDiffVideoToVideoPipeline.from_pipe(pipe)
        else:
            half = any(".fp16" in name for name in job["downloads"][0]["files"])
            quant = job.get("quant")
            parts = {QUANTIZED: self._gguf(diffusers, folders, quant, dtype)} if quant else {}
            self.pipe = pipe = getattr(diffusers, job["loader"]).from_pretrained(
                folders[0], dtype=dtype, variant="fp16" if half else None, use_safetensors=True, **parts
            )
            if fast := job["speedup"]:
                scheduler = getattr(diffusers, fast["scheduler"])
                pipe.scheduler = scheduler.from_config(pipe.scheduler.config, **fast["schedule"])
                pipe.load_lora_weights(folders[-1], weight_name=fast["file"], adapter_name="speed")
                if quant:
                    self.adapters["speed"] = 1.0  # quantized weights cannot take it in; costs a little per step
                else:
                    pipe.fuse_lora(adapter_names=["speed"])
                    pipe.unload_lora_weights()  # the fused weights stay
            if job.get("style"):
                # Kept apart from the weights, so that every step can ask for its own strength.
                pipe.load_lora_weights(folders[1], weight_name=job["style"], adapter_name="style")
                self.adapters["style"] = STYLE_SCALE
            if self.adapters:
                self._set_adapters()
        if job["mode"] == "sequential" and device == "cuda":
            pipe.enable_sequential_cpu_offload()
        elif job["mode"] == "offload" and device == "cuda":
            pipe.enable_model_cpu_offload()
        else:
            pipe.to(device)
        for saver in ("enable_slicing", "enable_tiling"):
            if hasattr(getattr(pipe, "vae", None), saver):
                getattr(pipe.vae, saver)()

    def _set_adapters(self) -> None:
        self.pipe.set_adapters(list(self.adapters), list(self.adapters.values()))

    @staticmethod
    def _gguf(diffusers, folders, name: str, dtype):
        """The transformer from a GGUF file. It stays quantized in memory; each layer is expanded as it runs."""
        index = json.loads((folders[0] / "model_index.json").read_text(encoding="utf-8"))
        path = next(folder / name for folder in folders if (folder / name).is_file())
        return getattr(diffusers, index[QUANTIZED][1]).from_single_file(
            str(path), config=str(folders[0]), subfolder=QUANTIZED, dtype=dtype, local_files_only=True,
            quantization_config=diffusers.GGUFQuantizationConfig(compute_dtype=dtype),
        )

    @staticmethod
    def _animatediff(folders, dtype):
        """A distilled motion module on top of a Stable Diffusion 1.5 checkpoint."""
        from diffusers import AnimateDiffPipeline, EulerDiscreteScheduler, MotionAdapter
        from safetensors.torch import load_file

        base, motion = folders
        adapter = MotionAdapter()
        adapter.load_state_dict(load_file(next(motion.glob("*.safetensors"))))
        pipe = AnimateDiffPipeline.from_pretrained(
            base, motion_adapter=adapter.to(dtype=dtype), dtype=dtype, variant="fp16", use_safetensors=True
        )
        pipe.scheduler = EulerDiscreteScheduler.from_config(
            pipe.scheduler.config, timestep_spacing="trailing", beta_schedule="linear"
        )
        return pipe

    @staticmethod
    def _clip(path: Path, settings: dict, fps: int) -> dict:
        """The first frames of a video, at the size the model works in."""
        import tempfile

        info = media.probe(path)
        scale = 512 / max(1, min(info["width"], info["height"]))
        width, height = (min(768, max(256, round(info[k] * scale / 64) * 64)) for k in ("width", "height"))
        with tempfile.TemporaryDirectory() as folder:
            media.ffmpeg("-i", path, "-vf", f"fps={fps},scale={width}:{height}", "-frames:v", settings["num_frames"],
                         Path(folder) / "%03d.png")
            frames = [media.open_image(p) for p in sorted(Path(folder).glob("*.png"))]
        if len(frames) < 4:
            raise ValueError("The video is too short.")
        frames += [frames[-1]] * (settings["num_frames"] - len(frames))
        return {"video": frames, "width": width, "height": height}

    def run(self, job, inputs, output):
        from PIL import Image, ImageOps

        pipe, settings = self.pipe, dict(job["settings"])
        fps, smooth = settings.pop("fps", None), settings.pop("smooth", False)
        scale = settings.pop("lora_scale", None)
        if job.get("style") and scale is not None and scale != self.adapters["style"]:
            self.adapters["style"] = scale
            self._set_adapters()
        if job["loader"] == ANIMATEDIFF:
            # The module was trained on 16 frames; slide a window over longer clips.
            if settings["num_frames"] > 16:
                pipe.enable_free_noise(context_length=16, context_stride=4)
            else:
                pipe.disable_free_noise()
        accepted = inspect.signature(pipe.__call__).parameters
        total, emit = settings["num_inference_steps"], self.emit
        arguments = settings | {
            "prompt": job["prompt"],
            # True classifier-free guidance is off without a negative prompt; a blank one is the documented default.
            "negative_prompt": job["negative_prompt"] or (" " if settings.get("true_cfg_scale", 0) > 1 else None),
            "generator": self.torch.Generator("cpu").manual_seed(job["seed"]),
            "decode_chunk_size": 4,  # Stable Video Diffusion decodes all frames at once otherwise
        }
        if job["loader"] == V2V:
            arguments |= self._clip(inputs[0], settings, fps)
            total = max(1, round(settings["num_inference_steps"] * settings["strength"]))
        elif inputs:
            image = media.open_image(inputs[0])
            if job["task"] == "image-to-image":
                image = _ratio(image, 768 if job["dtype"] == "float16" else 1024, 16)
                arguments |= {"width": image.width, "height": image.height}
                if "strength" in settings and "image_guidance_scale" not in accepted:
                    # Only part of the schedule runs, so ask for enough steps that the wanted number remains.
                    arguments["num_inference_steps"] = min(60, round(total / settings["strength"]) + 1)
            else:
                image = ImageOps.fit(image, (settings["width"], settings["height"]), Image.LANCZOS)
            arguments["image"] = image
        if "callback_on_step_end" in accepted:
            # GPUs queue the work: without waiting, every step reports done before the first one has run.
            wait = getattr(self.torch, self.device).synchronize if self.device in ("cuda", "mps") else None

            def on_step(_pipe, index, _timestep, kwargs):
                if wait:
                    wait()
                emit("progress", done=min(index + 1, total), total=total)
                return kwargs

            arguments["callback_on_step_end"] = on_step
        result = pipe(**{k: v for k, v in arguments.items() if k in accepted})

        if "num_frames" in settings:
            frames = result.frames[0]
            check_blank(frames[len(frames) // 2])
            path = output.with_suffix(".mp4")
            raw = output.with_name(output.name + "-raw.mp4") if smooth and fps < 24 else path
            tools._write_video((to_image(f) for f in frames), raw, fps)
            if raw != path:
                try:
                    tools.smooth(raw, path, 24)
                    raw.unlink()
                except media.MediaError:
                    raw.replace(path)
            return path, {}, media.video_previews(path)
        check_blank(result.images[0])
        path = output.with_suffix(".png")
        result.images[0].save(path)
        return path, {}, [media.preview(result.images[0], output.with_name(output.name + "-view.jpg"))]


class Music:
    def __init__(self, job, folders, torch, device, emit):
        from diffusers import AceStepPipeline

        self.torch, self.emit = torch, emit
        dtype = torch.float32 if device == "cpu" else torch.bfloat16
        self.pipe = AceStepPipeline.from_pretrained(folders[0], dtype=dtype, use_safetensors=True)
        if job["mode"] == "offload" and device == "cuda":
            self.pipe.enable_model_cpu_offload()
        else:
            self.pipe.to(device)

    def run(self, job, inputs, output):
        settings, step = job["settings"], job["step"]
        total = settings["num_inference_steps"]

        def on_step(_pipe, index, _timestep, kwargs):
            self.emit("progress", done=index + 1, total=total)
            return kwargs

        audio = self.pipe(
            prompt=job["prompt"], lyrics=step["lyrics"] or "[instrumental]", audio_duration=settings["duration"],
            vocal_language=step["language"] or "en", num_inference_steps=total,
            guidance_scale=settings["guidance_scale"], callback_on_step_end=on_step,
            generator=self.torch.Generator("cpu").manual_seed(job["seed"]),
        ).audios[0]
        path = output.with_suffix(".wav")
        media.save_wav(path, audio.float().cpu().numpy().T, self.pipe.sample_rate)
        return path, {"lyrics": step["lyrics"] or ""}, []


class ShapE:
    def __init__(self, job, folders, torch, device, emit):
        import diffusers
        import transformers
        from diffusers.pipelines.shap_e.renderer import ShapERenderer

        folder, self.torch = folders[0], torch
        options = {"variant": "fp16", "dtype": torch.float32, "use_safetensors": True}
        parts = {
            "prior": diffusers.PriorTransformer.from_pretrained(folder, subfolder="prior", **options),
            "scheduler": diffusers.HeunDiscreteScheduler.from_pretrained(folder, subfolder="scheduler"),
            # The repository publishes the same renderer twice; only this copy has safetensors weights.
            "shap_e_renderer": ShapERenderer.from_pretrained(folder, subfolder="renderer", **options),
        }
        if job["loader"] == "ShapEPipeline":
            parts["text_encoder"] = transformers.CLIPTextModelWithProjection.from_pretrained(
                folder, subfolder="text_encoder", **options)
            parts["tokenizer"] = transformers.CLIPTokenizer.from_pretrained(folder, subfolder="tokenizer")
        else:
            parts["image_encoder"] = transformers.CLIPVisionModel.from_pretrained(
                folder, subfolder="image_encoder", **options)
            parts["image_processor"] = transformers.CLIPImageProcessor.from_pretrained(
                folder, subfolder="image_processor")
        self.pipe = getattr(diffusers, job["loader"])(**parts).to(device)

    def run(self, job, inputs, output):
        import numpy as np
        import trimesh
        from PIL import Image

        settings, subject = job["settings"], job["prompt"]
        guidance = settings["guidance_scale"]
        if inputs:
            cut = media.open_image(inputs[0], "RGBA")
            if box := cut.getchannel("A").getbbox():
                cut = cut.crop(box)
            side = round(max(cut.size) * 1.2)
            subject = Image.new("RGB", (side, side), "white")
            subject.paste(cut, ((side - cut.width) // 2, (side - cut.height) // 2), cut.getchannel("A"))
            guidance = min(guidance, 3.0)
        mesh = self.pipe(
            subject, num_inference_steps=settings["num_inference_steps"], guidance_scale=guidance,
            generator=self.torch.Generator("cpu").manual_seed(job["seed"]), output_type="mesh",
        ).images[0]
        points = mesh.verts.float().cpu().numpy()[:, [0, 2, 1]] * [1, 1, -1]  # Z up to Y up
        faces = mesh.faces.cpu().numpy()
        colors = np.stack([mesh.vertex_channels[c].float().cpu().numpy() for c in "RGB"], -1).clip(0, 1) * 255
        path = output.with_suffix(".glb")
        trimesh.Trimesh(points, faces, vertex_colors=colors.astype("uint8"), process=False).export(path)
        return path, {}, mesh_previews(points, faces, colors, output)


def mesh_previews(points, faces, colors, output: Path) -> list[Path]:
    return [tools.render_mesh(points, faces, colors, output.with_name(f"{output.name}-view{i}.jpg"), angle)
            for i, angle in enumerate((0.5, 2.6))]


class Speech:
    """Chatterbox Multilingual through ONNX Runtime: 23 languages and voice cloning from a short sample."""

    RATE, START, STOP = 24_000, 6561, 6562
    LETTERS = 2352  # the model knows this many; its tokenizer has some more at the end
    LAYERS, HEADS, WIDTH = 30, 16, 64

    def __init__(self, job, folders, torch, device, emit):
        import onnxruntime
        from transformers import AutoTokenizer

        self.folder, self.emit = folders[0], emit
        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)

        def session(name):
            return onnxruntime.InferenceSession(str(self.folder / "onnx" / f"{name}.onnx"),
                                                providers=["CPUExecutionProvider"])

        self.encoder, self.embed = session("speech_encoder"), session("embed_tokens")
        self.language, self.decoder = session("language_model_q4"), session("conditional_decoder")
        self.voices: dict[str, list] = {}
        try:
            import perth

            self.watermark = perth.PerthImplicitWatermarker()
        except Exception as e:  # optional package; its absence must not cost the user the recording
            print(f"no watermark: {e}", flush=True)
            self.watermark = None

    def _voice(self, sample: str | None):
        key = sample or str(self.folder / "default_voice.wav")
        if key not in self.voices:
            audio = media.samples(Path(key), self.RATE)[: self.RATE * 12]
            self.voices[key] = self.encoder.run(None, {"audio_values": audio[None]})
        return self.voices[key]

    @staticmethod
    def _sentences(text: str, limit: int = 220) -> list[str]:
        import re

        parts: list[str] = []
        for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
            while len(sentence) > limit:
                cut = max(sentence.rfind(",", 0, limit), sentence.rfind(" ", 0, limit), 40)
                parts.append(sentence[: cut + 1].strip())
                sentence = sentence[cut + 1 :].strip()
            if parts and sentence and len(parts[-1]) + len(sentence) < 110:
                parts[-1] += " " + sentence
            elif sentence:
                parts.append(sentence)
        return parts

    @staticmethod
    def spell(text: str, language: str) -> str:
        """The model learned small letters, with their marks as signs of their own: ş is s and a cedilla."""
        import unicodedata

        if language == "tr":
            text = text.replace("I", "ı").replace("İ", "i")
        return unicodedata.normalize("NFKD", text.lower())

    def _say(self, text: str, language: str, voice, settings: dict, random):
        import numpy as np

        condition, prompt_tokens, speaker, features = voice
        ids = self.tokenizer(f"[{language}]{self.spell(text, language)}", return_tensors="np")["input_ids"]
        ids = ids[(ids < self.LETTERS) | (ids >= self.START)][None].astype(np.int64)
        positions = np.where(ids >= self.START, 0, np.arange(ids.shape[1])[None] - 1).astype(np.int64)
        exaggeration = np.array([settings["expressiveness"]], np.float32)
        embeds = self.embed.run(None, {"input_ids": ids, "position_ids": positions, "exaggeration": exaggeration})[0]
        embeds = np.concatenate((condition, embeds), axis=1)
        past = {f"past_key_values.{i}.{kv}": np.zeros((1, self.HEADS, 0, self.WIDTH), np.float32)
                for i in range(self.LAYERS) for kv in ("key", "value")}
        mask = np.ones(embeds.shape[:2], np.int64)
        tokens = [self.START]
        for i in range(min(1000, 80 + len(text) * 5)):
            logits, *present = self.language.run(None, {"inputs_embeds": embeds, "attention_mask": mask, **past})
            scores = logits[0, -1].astype(np.float64)
            seen = np.unique(tokens)
            scores[seen] = np.where(scores[seen] < 0, scores[seen] * 1.2, scores[seen] / 1.2)
            scores = scores / settings["temperature"]
            chance = np.exp(scores - scores.max())
            chance[chance < 0.05] = 0  # drop everything far less likely than the best choice
            token = int(random.choice(len(chance), p=chance / chance.sum()))
            if token == self.STOP:
                break
            tokens.append(token)
            embeds = self.embed.run(None, {
                "input_ids": np.array([[token]], np.int64), "position_ids": np.array([[i + 1]], np.int64),
                "exaggeration": exaggeration,
            })[0]
            mask = np.concatenate([mask, np.ones((1, 1), np.int64)], axis=1)
            past = dict(zip(past, present, strict=True))
        speech = np.concatenate([prompt_tokens, np.array([tokens[1:]], np.int64)], axis=1)
        return self.decoder.run(None, {
            "speech_tokens": speech, "speaker_embeddings": speaker, "speaker_features": features,
        })[0].squeeze()

    def run(self, job, inputs, output):
        import numpy as np

        voice, random = self._voice(job["voice"]), np.random.default_rng(job["seed"])
        sentences = self._sentences(job["prompt"])
        language = (job["step"]["language"] or "en").lower()[:2]
        parts = []
        for i, sentence in enumerate(sentences):
            parts += [self._say(sentence, language, voice, job["settings"], random), np.zeros(int(self.RATE * 0.18))]
            self.emit("progress", done=i + 1, total=len(sentences))
        audio = np.concatenate(parts).astype(np.float32)
        if self.watermark:
            audio = self.watermark.apply_watermark(audio, sample_rate=self.RATE)
        path = output.with_suffix(".wav")
        media.save_wav(path, audio, self.RATE)
        return path, {"text": job["prompt"]}, []


class Cutout:
    def __init__(self, job, folders, torch, device, emit):
        import onnxruntime

        self.session = onnxruntime.InferenceSession(str(folders[0] / "onnx" / "model.onnx"),
                                                    providers=["CPUExecutionProvider"])

    def run(self, job, inputs, output):
        import numpy as np
        from PIL import Image

        image = media.open_image(inputs[0])
        small = np.asarray(image.resize((1024, 1024), Image.BILINEAR), np.float32) / 255
        small = (small - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        name = self.session.get_inputs()[0].name
        mask = self.session.run(None, {name: small.transpose(2, 0, 1)[None].astype(np.float32)})[-1].squeeze()
        if mask.min() < 0 or mask.max() > 1:
            mask = 1 / (1 + np.exp(-mask))
        alpha = Image.fromarray((mask * 255).astype("uint8")).resize(image.size, Image.BILINEAR)
        image.putalpha(alpha)
        path = output.with_suffix(".png")
        image.save(path)
        return path, {}, [media.preview(image, output.with_name(output.name + "-view.jpg"))]


class Upscale:
    def __init__(self, job, folders, torch, device, emit):
        from transformers import AutoImageProcessor, Swin2SRForImageSuperResolution

        self.torch, self.device, self.emit = torch, device, emit
        self.processor = AutoImageProcessor.from_pretrained(folders[0])
        self.model = Swin2SRForImageSuperResolution.from_pretrained(folders[0], use_safetensors=True).to(device)

    def run(self, job, inputs, output):
        from PIL import Image

        image = media.open_image(inputs[0])
        if max(image.size) > 1280:
            image = _ratio(image, 1280)
        tile, edge = 256, 16  # overlapping tiles keep memory flat whatever the picture size
        result = Image.new("RGB", (image.width * 2, image.height * 2))
        spots = [(x, y) for y in range(0, image.height, tile) for x in range(0, image.width, tile)]
        for i, (x, y) in enumerate(spots):
            box = (max(0, x - edge), max(0, y - edge), min(image.width, x + tile + edge),
                   min(image.height, y + tile + edge))
            values = self.processor(image.crop(box), return_tensors="pt").to(self.device)
            large = to_image(self.model(**values).reconstruction[0].clamp(0, 1).permute(1, 2, 0).float().cpu().numpy())
            left, top = (x - box[0]) * 2, (y - box[1]) * 2
            part = large.crop((left, top, left + min(tile, image.width - x) * 2, top + min(tile, image.height - y) * 2))
            result.paste(part, (x * 2, y * 2))
            self.emit("progress", done=i + 1, total=len(spots))
        path = output.with_suffix(".png")
        result.save(path)
        return path, {}, [media.preview(result, output.with_name(output.name + "-view.jpg"))]


class Transcribe:
    def __init__(self, job, folders, torch, device, emit):
        from transformers import pipeline

        dtype = torch.float32 if device == "cpu" else torch.float16
        self.pipe = pipeline("automatic-speech-recognition", model=str(folders[0]), dtype=dtype, device=device)

    def run(self, job, inputs, output):
        options = {"task": "transcribe"}
        if language := job["step"]["language"]:
            options["language"] = language
        result = self.pipe(
            {"raw": media.samples(inputs[0]), "sampling_rate": media.RATE}, chunk_length_s=30,
            return_timestamps=True, generate_kwargs=options,
        )
        chunks = [{"start": c["timestamp"][0] or 0.0, "end": c["timestamp"][1] or (c["timestamp"][0] or 0) + 3,
                   "text": c["text"].strip()} for c in result["chunks"]]
        data = {"text": result["text"].strip(), "chunks": chunks}
        output.with_suffix(".srt").write_text(media.srt(chunks), encoding="utf-8")
        output.with_suffix(".txt").write_text(data["text"], encoding="utf-8")
        return _save_data(output, data), data, []


def _save_data(output: Path, data: dict) -> Path:
    path = output.with_suffix(".json")
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


class Understand:
    """Classification, detection, segmentation and depth through Transformers pipelines."""

    def __init__(self, job, folders, torch, device, emit):
        from transformers import pipeline

        self.task = job["loader"]
        try:
            self.pipe = pipeline(self.task, model=str(folders[0]), device=device)
        except (NotImplementedError, RuntimeError):
            self.pipe = pipeline(self.task, model=str(folders[0]), device="cpu")

    def run(self, job, inputs, output):
        labels = [x.strip() for x in job["step"]["labels"] if x.strip()]
        if self.task == "audio-classification":
            rate = self.pipe.feature_extractor.sampling_rate
            found = self.pipe({"raw": media.samples(inputs[0], rate), "sampling_rate": rate}, top_k=8)
            data = {"labels": _scores(found)}
            return _save_data(output, data), data, []
        image = media.open_image(inputs[0])
        if self.task == "depth-estimation":
            depth = self.pipe(image)["depth"].resize(image.size).convert("L")
            path = output.with_suffix(".png")
            depth.save(path)
            return path, {}, [media.preview(depth, output.with_name(output.name + "-view.jpg"))]
        view = output.with_name(output.name + "-view.jpg")
        if "classification" in self.task:
            found = self.pipe(image, candidate_labels=labels) if labels else self.pipe(image, top_k=8)
            data = {"labels": _scores(found)}
            return _save_data(output, data), data, [media.preview(image, view)]
        if self.task == "image-segmentation":
            found = [item | {"box": item["mask"].getbbox()} for item in self.pipe(image)]
            found = [item for item in found if item["box"]]
        elif self.task == "zero-shot-object-detection":
            found = self.pipe(image, candidate_labels=[f"{x.rstrip('.')}." for x in labels], threshold=0.28)
        else:
            found = self.pipe(image, threshold=0.5)
        objects = [{
            "label": str(i["label"]).strip(" ."), "score": round(float(i["score"] or 0), 3),
            "box": [round(v) for v in (i["box"].values() if isinstance(i["box"], dict) else i["box"])],
        } for i in found]
        data = {"objects": sorted(objects, key=lambda o: -o["score"])}
        marked = draw_objects(image, objects, [i.get("mask") for i in found])
        marked.save(output.with_name(output.name + "-marked.png"))
        return _save_data(output, data), data, [media.preview(marked, view)]


def _scores(found) -> list[dict]:
    return [{"label": i["label"], "score": round(float(i["score"]), 4)} for i in found]


COLORS = ("#3b82f6", "#22c55e", "#f59e0b", "#ec4899", "#a855f7", "#06b6d4", "#ef4444", "#84cc16")


def draw_objects(image, objects: list[dict], masks: list):
    from PIL import Image, ImageDraw

    image = image.copy()
    names = list(dict.fromkeys(o["label"] for o in objects))
    width = max(2, round(max(image.size) / 350))
    chosen = media.font(max(13, round(max(image.size) / 45)))
    for item, mask in zip(objects, masks, strict=True):
        color = COLORS[names.index(item["label"]) % len(COLORS)]
        if mask is not None:
            image.paste(Image.new("RGB", image.size, color), mask=mask.convert("L").point(lambda v: 110 if v else 0))
        draw = ImageDraw.Draw(image)
        x0, y0, x1, y1 = item["box"]
        draw.rectangle((x0, y0, max(x0, x1), max(y0, y1)), outline=color, width=width)
        text = f" {item['label']} {item['score']:.0%} "
        area = draw.textbbox((x0, y0), text, font=chosen)
        draw.rectangle(area, fill=color)
        draw.text((x0, y0), text, font=chosen, fill="white")
    return image


ENGINES = {"AceStepPipeline": Music, "shap-e": ShapE, "chatterbox": Speech, "birefnet": Cutout, "swin2sr": Upscale,
           "whisper": Transcribe, "transformers": Understand} | MORE | OPEN


def create(job, folders, torch, device, emit):
    return ENGINES.get(job["pipeline"], Diffusion)(job, folders, torch, device, emit)
