"""Engines for models picked from all over Hugging Face. Same contract as in engines.py."""

from . import documents, media
from .engines_more import Base, _first, _numbers


def frames_of(path, count: int) -> list:
    """`count` pictures spread evenly over a video."""
    import tempfile
    from pathlib import Path

    seconds = media.probe(path)["seconds"] or 1.0
    with tempfile.TemporaryDirectory() as folder:
        media.ffmpeg("-i", path, "-vf", f"fps={count / seconds + 0.01:.4f},scale=320:-2", Path(folder) / "%03d.png")
        files = sorted(Path(folder).glob("*.png"))
        return [media.open_image(files[min(len(files) - 1, i * len(files) // count)]) for i in range(count)]


class Text(Base):
    def counter(self, limit: int):
        """Reports every tenth word piece while a text is being written."""
        done = [0]

        def count(ids, scores, **_):
            done[0] += 1
            if done[0] % 10 == 0:
                self.emit("progress", done=min(done[0], limit), total=limit)
            return self.torch.zeros(ids.shape[0], dtype=self.torch.bool, device=ids.device)

        return [count]

    def text(self, output, text: str, **more):
        output.with_suffix(".txt").write_text(text, encoding="utf-8")
        return self.save(output, {"text": text} | more)


class Writer(Text):
    """Any language model: answers when it has learned to chat, otherwise continues the text."""

    def load(self, job):
        from transformers import AutoModelForCausalLM, AutoTokenizer

        dtype = self.torch.float32 if self.device == "cpu" else self.torch.bfloat16
        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForCausalLM.from_pretrained(self.folder, dtype=dtype, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        prompt, limit = job["prompt"].strip(), 700
        if inputs:
            prompt += "\n\n" + documents.whole(inputs[0])[:16_000]
        chat = bool(self.tokenizer.chat_template)
        if chat:
            messages = [{"role": "user", "content": prompt}]
            options = {"tokenize": False, "add_generation_prompt": True}
            try:
                shown = self.tokenizer.apply_chat_template(messages, enable_thinking=False, **options)
            except TypeError:
                shown = self.tokenizer.apply_chat_template(messages, **options)
        else:
            shown, limit = prompt, 250
        values = self.tokenizer(shown, return_tensors="pt", add_special_tokens=not chat)
        room = getattr(self.model.config, "max_position_embeddings", None) or 4096
        ids = values["input_ids"][:, -max(16, room - limit) :].to(self.device)
        self.torch.manual_seed(job["seed"])
        pad = self.tokenizer.pad_token_id
        result = self.model.generate(
            ids, attention_mask=self.torch.ones_like(ids), max_new_tokens=min(limit, room - ids.shape[1]),
            do_sample=True, temperature=0.7 if chat else 0.9, top_p=0.95, repetition_penalty=1.08,
            pad_token_id=self.tokenizer.eos_token_id if pad is None else pad, stopping_criteria=self.counter(limit),
        )
        self.tokens = result.shape[1]
        text = self.tokenizer.decode(result[0, ids.shape[1] :], skip_special_tokens=True)
        return self.text(output, text.split("</think>")[-1].strip() if chat else f"{prompt} {text.strip()}")


class Rewrite(Text):
    """Translation and summaries with encoder-decoder models."""

    def load(self, job):
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForSeq2SeqLM.from_pretrained(self.folder, dtype=self.torch.float32, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        short = job["task"] == "summarization"
        source = documents.whole(inputs[0]) if inputs else job["prompt"]
        pieces = self.pieces(source[:60_000], 2400 if short else 350)
        start = "summarize: " if short and "T5" in type(self.model).__name__ else ""
        parts = []
        for batch in self.batches(pieces, 4):
            values = self.tokenizer([start + p for p in batch], return_tensors="pt", padding=True, truncation=True,
                                    max_length=900 if short else 400)
            values.pop("token_type_ids", None)
            ids = self.model.generate(**values.to(self.device), max_new_tokens=200 if short else 400, num_beams=4,
                                      no_repeat_ngram_size=3 if short else 0)
            self.tokens += values["input_ids"].numel() + ids.numel()
            parts += [t.strip() for t in self.tokenizer.batch_decode(ids, skip_special_tokens=True)]
        return self.text(output, "\n".join(parts), original=source[:2000])

    @staticmethod
    def pieces(text: str, size: int) -> list[str]:
        """Whole sentences, joined up to about `size` characters; new lines stay apart."""
        import re

        result = []
        for line in filter(None, (x.strip() for x in text.splitlines())):
            piece = ""
            for sentence in re.split(r"(?<=[.!?…。])\s+", line):
                if piece and len(piece) + len(sentence) > size:
                    result.append(piece)
                    piece = ""
                piece = f"{piece} {sentence}".strip()
            result.append(piece)
        return result or [""]


class Voice(Base):
    """VITS: one small voice per language, more than a thousand languages."""

    def load(self, job):
        from transformers import AutoTokenizer, VitsModel

        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = VitsModel.from_pretrained(self.folder, dtype=self.torch.float32, use_safetensors=True).eval()
        self.model.to("cuda" if self.device == "cuda" else "cpu")  # tiny, and not complete on Apple's graphics chip

    def run(self, job, inputs, output):
        import numpy as np

        rate, parts = self.model.config.sampling_rate, []
        self.torch.manual_seed(job["seed"])
        for batch in self.batches(Rewrite.pieces(job["prompt"], 200), 1):
            values = self.tokenizer(batch[0], return_tensors="pt").to(self.model.device)
            if values["input_ids"].shape[1] < 2:
                continue  # nothing this voice can pronounce
            parts += [self.model(**values).waveform[0].float().cpu().numpy(), np.zeros(int(rate * 0.25), np.float32)]
        if not parts:
            raise ValueError("This voice does not know the letters of the text.")
        path = output.with_suffix(".wav")
        media.save_wav(path, np.concatenate(parts), rate)
        return path, {"text": job["prompt"]}, []


class Bark(Base):
    """Suno's Bark: writes speech as sound tokens in three rounds, about a sentence or two at a time."""

    VOICES = ("de", "en", "es", "fr", "hi", "it", "ja", "ko", "pl", "pt", "ru", "tr", "zh")

    def load(self, job):
        from transformers import AutoTokenizer, BarkModel, BarkProcessor

        self.processor = BarkProcessor(AutoTokenizer.from_pretrained(self.folder))
        half = self.torch.float32 if self.device == "cpu" else self.torch.float16
        self.model = BarkModel.from_pretrained(self.folder, dtype=half, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        import numpy as np

        from .engines import Speech

        language = (job["step"]["language"] or "en").lower()[:2]
        if language not in self.VOICES:
            raise ValueError(f"Bark does not speak this language: {language}")
        # The same voice for every sentence, otherwise each one sounds like somebody else.
        voice = {f"{part}_prompt": np.load(self.folder / "speaker_embeddings" / "v2" /
                                           f"{language}_speaker_0_{part}_prompt.npy", allow_pickle=False)
                 for part in ("semantic", "coarse", "fine")}
        rate, parts = self.model.generation_config.sample_rate, []
        sentences = Speech._sentences(job["prompt"], 140)
        self.torch.manual_seed(job["seed"])
        for number, sentence in enumerate(sentences, 1):
            values = self.processor(sentence, voice_preset=voice).to(self.device)
            history = {k: v.to(self.device) for k, v in values.pop("history_prompt").items()}
            with self.torch.no_grad():
                audio = self.model.generate(**values, history_prompt=history, do_sample=True,
                                            semantic_temperature=job["settings"]["temperature"], min_eos_p=0.05,
                                            # Not passed on by itself; without it everything takes ten times as long.
                                            semantic_use_cache=True, coarse_use_cache=True)
            parts += [audio[0].float().cpu().numpy(), np.zeros(int(rate * 0.15), np.float32)]
            self.emit("progress", done=number, total=len(sentences))
        path = output.with_suffix(".wav")
        media.save_wav(path, np.concatenate(parts), rate)
        return path, {"text": job["prompt"]}, []


class Tune(Base):
    """MusicGen: up to 30 seconds of music or sound."""

    def load(self, job):
        from transformers import AutoProcessor, MusicgenForConditionalGeneration

        self.processor = AutoProcessor.from_pretrained(self.folder)
        self.model = MusicgenForConditionalGeneration.from_pretrained(
            self.folder, dtype=self.torch.float32, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        total = round(job["settings"]["duration"] * self.model.config.audio_encoder.frame_rate)
        values = self.processor(text=[job["prompt"]], padding=True, return_tensors="pt").to(self.device)
        self.torch.manual_seed(job["seed"])
        done = [0]

        def count(ids, scores, **_):
            done[0] += 1
            if done[0] % 10 == 0:
                self.emit("progress", done=min(done[0], total), total=total)
            return self.torch.zeros(ids.shape[0], dtype=self.torch.bool, device=ids.device)

        audio = self.model.generate(**values, max_new_tokens=total, do_sample=True, guidance_scale=3.0,
                                    stopping_criteria=[count])[0, 0]
        path = output.with_suffix(".wav")
        media.save_wav(path, audio.float().cpu().numpy(), self.model.config.audio_encoder.sampling_rate)
        return path, {}, []


class Caption(Base):
    """One sentence about a picture, or the text on it, depending on what the model has learned."""

    def load(self, job):
        from transformers import AutoImageProcessor, AutoModelForImageTextToText, AutoTokenizer

        self.look = AutoImageProcessor.from_pretrained(self.folder)
        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForImageTextToText.from_pretrained(self.folder, dtype=self.torch.float32,
                                                                 use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        image = media.open_image(inputs[0])
        pixels = self.look(images=image, return_tensors="pt")["pixel_values"].to(self.device)
        ids = self.model.generate(pixel_values=pixels, max_new_tokens=120, num_beams=3)
        text = self.tokenizer.batch_decode(ids, skip_special_tokens=True)[0].strip()
        return self.save(output, {"text": text}, [media.preview(image, output.with_name(output.name + "-view.jpg"))])


class Moves(Base):
    """What happens in a video, from the labels the model has learned."""

    def load(self, job):
        from transformers import AutoImageProcessor, AutoModelForVideoClassification

        self.look = AutoImageProcessor.from_pretrained(self.folder)
        self.model = AutoModelForVideoClassification.from_pretrained(
            self.folder, dtype=self.torch.float32, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        frames = frames_of(inputs[0], self.model.config.num_frames)
        pixels = self.look(frames, return_tensors="pt")["pixel_values"]
        pixels = pixels if pixels.ndim == 5 else pixels[None]
        scores = self.model(pixel_values=pixels.to(self.device)).logits[0].float().softmax(-1).cpu()
        best = scores.argsort(descending=True)[:8].tolist()
        labels = [{"label": self.model.config.id2label[i], "score": _numbers([scores[i]])[0]} for i in best]
        return self.save(output, {"labels": labels}, media.video_previews(inputs[0]))


class Letters(Base):
    """Speech recognition that hears letter by letter (wav2vec 2.0 and its relatives)."""

    def load(self, job):
        from transformers import AutoFeatureExtractor, AutoModelForCTC, AutoTokenizer

        self.listen = AutoFeatureExtractor.from_pretrained(self.folder)
        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForCTC.from_pretrained(self.folder, dtype=self.torch.float32, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        rate, length = self.listen.sampling_rate, 20
        sound, chunks = media.samples(_first(inputs), rate), []
        for batch in self.batches(list(range(0, max(1, len(sound)), rate * length)), 1):
            piece = sound[batch[0] : batch[0] + rate * length]
            if len(piece) < rate // 4:
                continue
            values = self.listen(piece, sampling_rate=rate, return_tensors="pt").to(self.device)
            ids = self.model(**values).logits.argmax(-1).cpu()
            text = self.tokenizer.batch_decode(ids, skip_special_tokens=True)[0].strip()
            chunks.append({"start": batch[0] / rate, "end": (batch[0] + len(piece)) / rate, "text": text})
        data = {"text": " ".join(c["text"] for c in chunks), "chunks": chunks}
        output.with_suffix(".srt").write_text(media.srt(chunks), encoding="utf-8")
        output.with_suffix(".txt").write_text(data["text"], encoding="utf-8")
        return self.save(output, data)


ENGINES = {"writer": Writer, "rewrite": Rewrite, "vits": Voice, "bark": Bark, "musicgen": Tune, "caption": Caption,
           "moves": Moves, "letters": Letters}
