"""Engines for language, documents, tables, poses and video understanding. Same contract as in engines.py."""

import json
from pathlib import Path

from . import documents, labs, media


def _first(inputs: list[Path]) -> Path | None:
    return inputs[0] if inputs else None


def _numbers(scores) -> list[float]:
    return [round(float(s), 4) for s in scores]


class Base:
    def __init__(self, job, folders, torch, device, emit):
        self.folder, self.torch, self.device, self.emit = folders[0], torch, device, emit
        self.load(job)

    def load(self, job) -> None:
        raise NotImplementedError

    def save(self, output: Path, data: dict, previews=()) -> tuple[Path, dict, list[Path]]:
        from .engines import _save_data

        return _save_data(output, data), data, list(previews)

    def batches(self, items: list, size: int):
        for start in range(0, len(items), size):
            yield items[start : start + size]
            self.emit("progress", done=min(start + size, len(items)), total=len(items))


class Assistant(Base):
    """A small vision-language model: answers questions about pictures, pages and videos, or writes text."""

    def load(self, job):
        from transformers import AutoModelForImageTextToText, AutoProcessor

        dtype = self.torch.float32 if self.device == "cpu" else self.torch.float16
        if self.device == "cuda" or self.device == "mps":
            dtype = self.torch.bfloat16
        self.processor = AutoProcessor.from_pretrained(self.folder)
        self.model = AutoModelForImageTextToText.from_pretrained(self.folder, dtype=dtype, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        content, previews = [], []
        question = job["prompt"].strip()
        if job["task"] == "text-generation":
            if inputs:
                question += "\n\n" + documents.whole(inputs[0])[:24_000]
        else:
            pictures = []
            for path in inputs[:8]:
                pictures += media.video_previews(path, 6) if media.kind_of(path) == "video" else [path]
            for path in pictures[:12]:
                image = media.open_image(path)
                image.thumbnail((1280, 1280) if len(pictures) < 3 else (640, 640))
                content.append({"type": "image", "image": image})
            previews = [media.preview(content[0]["image"], output.with_name(output.name + "-view.jpg"))]
        content.append({"type": "text", "text": question})
        messages = [{"role": "user", "content": content}]
        options = {"tokenize": True, "add_generation_prompt": True, "return_dict": True, "return_tensors": "pt"}
        try:
            values = self.processor.apply_chat_template(messages, enable_thinking=False, **options)
        except TypeError:
            values = self.processor.apply_chat_template(messages, **options)
        values = values.to(self.device, dtype=self.model.dtype)
        emit, limit, done = self.emit, 900, [0]

        def count(ids, scores, **_):
            done[0] += 1
            if done[0] % 10 == 0:
                emit("progress", done=done[0], total=limit)
            return self.torch.zeros(ids.shape[0], dtype=self.torch.bool, device=ids.device)

        result = self.model.generate(**values, max_new_tokens=limit, do_sample=False, repetition_penalty=1.05,
                                     stopping_criteria=[count])
        self.tokens = result.shape[1]
        text = self.processor.batch_decode(result[:, values["input_ids"].shape[1] :], skip_special_tokens=True)[0]
        text = text.split("</think>")[-1].strip()
        output.with_suffix(".txt").write_text(text, encoding="utf-8")
        return self.save(output, {"text": text}, previews)


class Florence(Base):
    def load(self, job):
        from transformers import AutoProcessor, Florence2ForConditionalGeneration

        self.processor = AutoProcessor.from_pretrained(self.folder)
        self.model = Florence2ForConditionalGeneration.from_pretrained(
            self.folder, dtype=self.torch.float32, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        image = media.open_image(inputs[0])
        data = {}
        for i, (name, task) in enumerate((("description", "<MORE_DETAILED_CAPTION>"), ("written", "<OCR>"))):
            values = self.processor(text=task, images=image, return_tensors="pt").to(self.device)
            ids = self.model.generate(**values, max_new_tokens=400, num_beams=3, do_sample=False)
            raw = self.processor.batch_decode(ids, skip_special_tokens=False)[0]
            parsed = self.processor.post_process_generation(raw, task=task, image_size=image.size)
            data[name] = str(parsed[task]).replace("<pad>", "").strip()
            self.emit("progress", done=i + 1, total=2)
        data["text"] = data["description"] + (f"\n\n{data['written']}" if data["written"] else "")
        return self.save(output, data, [media.preview(image, output.with_name(output.name + "-view.jpg"))])


class Pages(Base):
    """ColQwen2: compares a question with every patch of every page."""

    def load(self, job):
        from transformers import ColQwen2ForRetrieval, ColQwen2Processor

        dtype = self.torch.float32 if self.device == "cpu" else self.torch.bfloat16
        self.processor = ColQwen2Processor.from_pretrained(self.folder)
        self.model = ColQwen2ForRetrieval.from_pretrained(self.folder, dtype=dtype, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        pages = []
        for path in self.batches(inputs, 1):
            image = media.open_image(path[0])
            image.thumbnail((1024, 1024))
            pages.append(self.model(**self.processor(images=[image]).to(self.device)).embeddings[0].float().cpu())
        query = self.model(**self.processor(text=[job["prompt"]]).to(self.device)).embeddings.float().cpu()
        scores = self.processor.score_retrieval(query, pages)[0]
        best = sorted(range(len(inputs)), key=lambda i: -float(scores[i]))
        top = float(scores[best[0]]) or 1.0
        data = {"labels": [{"label": inputs[i].stem, "score": round(float(scores[i]) / top, 4)} for i in best],
                "best": inputs[best[0]].stem}
        view = media.preview(media.open_image(inputs[best[0]]), output.with_name(output.name + "-view.jpg"))
        return self.save(output, data, [view])


class Pose(Base):
    BONES = ((15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11), (6, 12), (5, 6), (5, 7), (6, 8), (7, 9),
             (8, 10), (1, 2), (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6))

    def load(self, job):
        from transformers import AutoProcessor, VitPoseForPoseEstimation

        self.processor = AutoProcessor.from_pretrained(self.folder)
        self.model = VitPoseForPoseEstimation.from_pretrained(self.folder, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        import numpy as np
        from PIL import ImageDraw

        from .tools import _boxes

        image = media.open_image(inputs[0])
        people = [b["box"] for b in _boxes(inputs[1], image.size) if b["label"].lower() in ("person", "people", "man",
                                                                                            "woman", "child")]
        if not people:
            raise ValueError("No person was found in this picture.")
        boxes = np.array([[x0, y0, x1 - x0, y1 - y0] for x0, y0, x1, y1 in people], np.float32)
        values = self.processor(image, boxes=[boxes], return_tensors="pt").to(self.device)
        options = {}
        if getattr(self.model.config.backbone_config, "num_experts", 1) > 1:
            options["dataset_index"] = self.torch.zeros(len(people), dtype=self.torch.long, device=self.device)
        found = self.processor.post_process_pose_estimation(self.model(**values, **options), boxes=[boxes])[0]
        marked, data = image.copy(), {"people": []}
        draw, width = ImageDraw.Draw(marked), max(3, round(max(image.size) / 220))
        names = self.model.config.id2label
        for i, person in enumerate(found):
            color = labs.COLORS[i % len(labs.COLORS)]
            points = person["keypoints"].float().cpu().numpy()
            scores = person["scores"].float().cpu().numpy()
            for a, b in self.BONES:
                if scores[a] > 0.3 and scores[b] > 0.3:
                    draw.line((*points[a], *points[b]), fill=color, width=width)
            for point, score in zip(points, scores, strict=True):
                if score > 0.3:
                    r = width * 1.3
                    draw.ellipse((point[0] - r, point[1] - r, point[0] + r, point[1] + r), fill="white", outline=color,
                                 width=max(1, width // 2))
            data["people"].append({names[k]: [round(float(v)) for v in p]
                                   for k, (p, s) in enumerate(zip(points, scores, strict=True)) if s > 0.3})
        data["labels"] = [{"label": f"{i + 1}", "score": float(p["scores"].float().mean().clamp(0, 1))}
                          for i, p in enumerate(found)]
        marked.save(output.with_name(output.name + "-marked.png"))
        return self.save(output, data, [media.preview(marked, output.with_name(output.name + "-view.jpg"))])


class Masks(Base):
    def load(self, job):
        from transformers import pipeline

        try:
            self.pipe = pipeline("mask-generation", model=str(self.folder), device=self.device,
                                 dtype=self.torch.float32)
        except (NotImplementedError, RuntimeError):
            self.pipe = pipeline("mask-generation", model=str(self.folder), device="cpu")

    def run(self, job, inputs, output):
        import numpy as np
        from PIL import Image

        image = media.open_image(inputs[0])
        image.thumbnail((1280, 1280))
        found = self.pipe(image, points_per_batch=32, pred_iou_thresh=0.7, stability_score_thresh=0.85)
        masks = [np.asarray(m.cpu() if hasattr(m, "cpu") else m).astype(bool).squeeze() for m in found["masks"]]
        masks = sorted((m for m in masks if m.sum() > m.size * 0.0005), key=lambda m: -m.sum())
        canvas = np.asarray(image, np.float32) * 0.45
        for i, mask in enumerate(masks):
            color = np.array([int(labs.COLORS[i % 8][k : k + 2], 16) for k in (1, 3, 5)], np.float32)
            canvas[mask] = np.asarray(image, np.float32)[mask] * 0.4 + color * 0.6
        marked = Image.fromarray(canvas.clip(0, 255).astype("uint8"))
        marked.save(output.with_name(output.name + "-marked.png"))
        data = {"pieces": len(masks), "largest_share": round(float(masks[0].mean()), 3) if masks else 0.0,
                "text": f"{len(masks)}"}
        return self.save(output, data, [media.preview(marked, output.with_name(output.name + "-view.jpg"))])


class Likeness(Base):
    def load(self, job):
        from transformers import AutoImageProcessor, AutoModel

        self.processor = AutoImageProcessor.from_pretrained(self.folder)
        self.model = AutoModel.from_pretrained(self.folder, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        vectors = []
        for (path,) in self.batches(inputs, 1):
            values = self.processor(media.open_image(path), return_tensors="pt").to(self.device)
            vectors.append(self.model(**values).last_hidden_state[0, 0].float().cpu())
        stack = self.torch.nn.functional.normalize(self.torch.stack(vectors), dim=-1)
        scores = (stack[1:] @ stack[0]).clamp(0, 1)
        found = [{"label": p.stem, "score": s} for p, s in zip(inputs[1:], _numbers(scores), strict=True)]
        view = media.preview(media.open_image(inputs[0]), output.with_name(output.name + "-view.jpg"))
        return self.save(output, {"labels": sorted(found, key=lambda f: -f["score"])}, [view])


class Actions(Base):
    """X-CLIP: which of the given sentences fits a video best."""

    def load(self, job):
        from transformers import AutoProcessor, XCLIPModel

        self.processor = AutoProcessor.from_pretrained(self.folder)
        self.model = XCLIPModel.from_pretrained(self.folder, use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        import tempfile

        labels = [x.strip() for x in job["step"]["labels"] if x.strip()]
        count = self.model.config.vision_config.num_frames
        seconds = media.probe(inputs[0])["seconds"] or 1.0
        with tempfile.TemporaryDirectory() as folder:
            media.ffmpeg("-i", inputs[0], "-vf", f"fps={count / seconds + 0.01:.4f},scale=320:-2",
                         Path(folder) / "%03d.png")
            files = sorted(Path(folder).glob("*.png"))
            frames = [media.open_image(files[min(len(files) - 1, i * len(files) // count)]) for i in range(count)]
        tokens = self.processor.tokenizer(labels, return_tensors="pt", padding=True)
        pixels = self.processor.image_processor(frames, return_tensors="pt")["pixel_values"]
        pixels = pixels if pixels.ndim == 5 else pixels[None]
        result = self.model(**tokens.to(self.device), pixel_values=pixels.to(self.device))
        scores = result.logits_per_video[0].softmax(-1)
        found = [{"label": n, "score": s} for n, s in zip(labels, _numbers(scores), strict=True)]
        return self.save(output, {"labels": sorted(found, key=lambda f: -f["score"])}, media.video_previews(inputs[0]))


class Dream(Base):
    """Unconditional diffusion: every seed is a new picture."""

    def load(self, job):
        from diffusers import DDIMScheduler, DDPMScheduler, UNet2DModel

        dtype = self.torch.float32
        net, plan = ({"subfolder": n} if (self.folder / n).is_dir() else {} for n in ("unet", "scheduler"))
        self.net = UNet2DModel.from_pretrained(self.folder, dtype=dtype, use_safetensors=True, **net).to(self.device)
        self.scheduler = DDIMScheduler.from_config(DDPMScheduler.from_pretrained(self.folder, **plan).config)

    def run(self, job, inputs, output):
        from PIL import Image

        count, size, channels = 4, self.net.config.sample_size, self.net.config.in_channels
        size = size if isinstance(size, int) else size[0]
        random = self.torch.Generator("cpu").manual_seed(job["seed"])
        noise = self.torch.randn((count, channels, size, size), generator=random).to(self.device)
        self.scheduler.set_timesteps(40)
        for i, t in enumerate(self.scheduler.timesteps):
            noise = self.scheduler.step(self.net(noise, t).sample, t, noise, eta=0.0).prev_sample
            self.emit("progress", done=i + 1, total=40)
        arrays = ((noise.clamp(-1, 1) + 1) * 127.5).permute(0, 2, 3, 1).float().cpu().numpy().astype("uint8")
        sheet = Image.new("RGB", (size * 2, size * 2))
        for i, array in enumerate(arrays):
            one = Image.fromarray(array if channels == 3 else array[..., 0]).convert("RGB")
            sheet.paste(one, (i % 2 * size, i // 2 * size))
        if sheet.width < 512:
            sheet = sheet.resize((512, 512), Image.LANCZOS)
        path = output.with_suffix(".png")
        sheet.save(path)
        return path, {}, [media.preview(sheet, output.with_name(output.name + "-view.jpg"))]


class Words(Base):
    """Classification, names and missing words through Transformers pipelines."""

    def load(self, job):
        from transformers import pipeline

        self.task = job["loader"]
        options = {"aggregation_strategy": "simple"} if self.task == "token-classification" else {}
        self.pipe = pipeline(self.task, model=str(self.folder), device=self.device, dtype=self.torch.float32,
                             **options)

    def run(self, job, inputs, output):
        if self.task == "fill-mask":
            text = job["prompt"].replace("[MASK]", self.pipe.tokenizer.mask_token)
            found = self.pipe(text, top_k=8)
            return self.save(output, {"labels": [{"label": f["token_str"].strip(), "score": round(f["score"], 4)}
                                                 for f in found]})
        if self.task == "table-question-answering":
            frame = documents.read_table(inputs[0]).head(60).fillna("").astype(str)
            found = self.pipe(table=frame, query=job["prompt"])
            return self.save(output, {"text": found["answer"], "cells": found.get("cells", [])[:40]})
        if self.task == "token-classification":
            return self.names(documents.whole(inputs[0]) if inputs else job["prompt"], output)
        texts = documents.lines(_first(inputs), job["prompt"])
        labels = [x.strip() for x in job["step"]["labels"] if x.strip()]
        options = {"candidate_labels": labels, "hypothesis_template": "{}"} if labels else {"top_k": 3}
        rows, totals = [], {}
        for part in self.batches(texts, 16):
            for text, found in zip(part, self.pipe([t[:1500] for t in part], truncation=True, **options)
                                   if not labels else self.pipe([t[:1500] for t in part], **options), strict=True):
                if labels:
                    found = [{"label": n, "score": s} for n, s in zip(found["labels"], found["scores"], strict=True)]
                best = found[0]
                totals[best["label"]] = totals.get(best["label"], 0) + 1
                rows.append({"text": text[:300], "label": best["label"], "score": round(float(best["score"]), 3)})
                one = found
        data = {"rows": rows}
        shares = ([{"label": f["label"], "score": round(float(f["score"]), 4)} for f in one] if len(texts) == 1 else
                  [{"label": n, "score": round(c / len(texts), 4)} for n, c in totals.items()])
        data["labels"] = sorted(shares, key=lambda s: -s["score"])
        return self.save(output, data)

    def names(self, text: str, output: Path):
        found, pieces = {}, [text[i : i + 1200] for i in range(0, min(len(text), 60_000), 1200)]
        kinds = {"PER": "person", "ORG": "organization", "LOC": "place", "MISC": "other", "DATE": "date"}
        for part in self.batches(pieces, 8):
            for entities in self.pipe(part):
                for item in entities:
                    if item["score"] > 0.6 and len(item["word"]) > 1:
                        key = (item["word"].strip(), kinds.get(item["entity_group"], item["entity_group"]))
                        found[key] = found.get(key, 0) + 1
        rows = [{"name": n, "kind": k, "times": c} for (n, k), c in sorted(found.items(), key=lambda f: -f[1])]
        return self.save(output, {"rows": rows[:200]})


class Passage(Base):
    """Extractive question answering over a long text."""

    def load(self, job):
        from transformers import AutoModelForQuestionAnswering, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForQuestionAnswering.from_pretrained(self.folder, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        context = documents.whole(inputs[0])[:120_000]
        values = self.tokenizer(job["prompt"], context, truncation="only_second", max_length=384, stride=128,
                                return_overflowing_tokens=True, return_offsets_mapping=True, padding="max_length",
                                return_tensors="pt")
        offsets, found = values.pop("offset_mapping"), []
        values.pop("overflow_to_sample_mapping")
        for part in self.batches(list(range(len(offsets))), 16):
            result = self.model(**{k: v[part].to(self.device) for k, v in values.items()})
            starts, ends = result.start_logits.float().cpu(), result.end_logits.float().cpu()
            for row, i in enumerate(part):
                inside = self.torch.tensor([s == 1 for s in values.sequence_ids(i)])
                nothing = float(starts[row, 0] + ends[row, 0])
                begin = starts[row].masked_fill(~inside, -1e9)
                end = ends[row].masked_fill(~inside, -1e9)
                pairs = (begin[:, None] + end[None]).triu().tril(40)
                pairs[pairs == 0] = -1e9
                best = int(pairs.argmax())
                a, b = divmod(best, pairs.shape[1])
                found.append((float(pairs[a, b]) - nothing, int(offsets[i, a, 0]), int(offsets[i, b, 1])))
        found.sort(reverse=True)
        rows, seen = [], set()
        for score, a, b in found:
            answer = context[a:b].strip()
            if answer and answer not in seen and len(rows) < 5:
                seen.add(answer)
                rows.append({"answer": answer, "certainty": round(1 / (1 + 2.718 ** -score), 3),
                             "context": " ".join(context[max(0, a - 90) : b + 90].split())})
        return self.save(output, {"text": rows[0]["answer"] if rows else "", "rows": rows})


class Meaning(Base):
    """Sentence vectors: semantic search and the map of meaning."""

    def load(self, job):
        from transformers import AutoModel, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModel.from_pretrained(self.folder, use_safetensors=True).to(self.device).eval()
        pooling = self.folder / "1_Pooling" / "config.json"
        self.first = pooling.is_file() and json.loads(pooling.read_text()).get("pooling_mode_cls_token", False)

    def vectors(self, texts: list[str]):
        parts = []
        for batch in self.batches(texts, 32):
            values = self.tokenizer(batch, padding=True, truncation=True, max_length=256, return_tensors="pt")
            hidden = self.model(**values.to(self.device)).last_hidden_state
            mask = values["attention_mask"][..., None].to(hidden.dtype)
            whole = hidden[:, 0] if self.first else (hidden * mask).sum(1) / mask.sum(1)
            parts.append(whole.float().cpu())
        return self.torch.nn.functional.normalize(self.torch.cat(parts), dim=-1)

    def run(self, job, inputs, output):
        if job["task"] == "feature-extraction":
            return self.map(documents.lines(_first(inputs), job["prompt"], 300), output)
        query, texts = _query(job, inputs)
        vectors = self.vectors([query, *texts])
        return self.save(output, _ranking(texts, (vectors[1:] @ vectors[0]).clamp(0, 1)))

    def map(self, texts, output):
        import numpy as np
        from PIL import Image, ImageDraw
        from sklearn.cluster import KMeans
        from sklearn.decomposition import PCA
        from sklearn.manifold import TSNE

        if len(texts) < 4:
            raise ValueError("At least four texts are needed for a map.")
        vectors = self.vectors(texts).numpy()
        groups = KMeans(min(6, max(2, round(len(texts) ** 0.5 / 1.2))), n_init=5, random_state=3).fit_predict(vectors)
        if len(texts) > 12:
            spots = TSNE(perplexity=min(30, len(texts) // 4), random_state=3, init="pca").fit_transform(vectors)
        else:
            spots = PCA(2).fit_transform(vectors)
        spots = (spots - spots.min(0)) / (np.ptp(spots, axis=0) + 1e-9)
        width, height, scale = 1200, 820, 2
        image = Image.new("RGB", (width * scale, height * scale), labs.BACK)
        draw, font = ImageDraw.Draw(image), media.font(14 * scale)
        used = []
        for text, (x, y), group in zip(texts, spots, groups, strict=True):
            px, py = (110 + x * (width - 220)) * scale, (50 + y * (height - 100)) * scale
            r = 7 * scale
            draw.ellipse((px - r, py - r, px + r, py + r), fill=labs.COLORS[group], outline=labs.BACK, width=scale)
            short = text[:34] + ("…" if len(text) > 34 else "")
            half = draw.textlength(short, font=font) / 2 + 8 * scale  # keep the text inside the picture
            px = min(max(px, half), width * scale - half)
            box = draw.textbbox((px, py + 11 * scale), short, font=font, anchor="mt")
            if not any(box[0] < u[2] and box[2] > u[0] and box[1] < u[3] and box[3] > u[1] for u in used):
                used.append(box)
                draw.text((px, py + 11 * scale), short, font=font, fill=labs.INK, anchor="mt",
                          stroke_width=3 * scale, stroke_fill=labs.BACK)
        path = output.with_suffix(".png")
        image.resize((width, height), Image.LANCZOS).save(path)
        data = {"groups": [[texts[i][:120] for i in np.flatnonzero(groups == g)[:12]] for g in sorted(set(groups))]}
        return path, data, [media.preview(image, output.with_name(output.name + "-view.jpg"))]


def _query(job, inputs) -> tuple[str, list[str]]:
    query, _, rest = job["prompt"].strip().partition("\n")
    if not query:
        raise ValueError("The first line of the prompt must say what to look for.")
    return query, documents.lines(_first(inputs), rest)


def _ranking(texts: list[str], scores) -> dict:
    found = sorted(zip(texts, _numbers(scores), strict=True), key=lambda f: -f[1])[:20]
    return {"labels": [{"label": t[:200], "score": s} for t, s in found]}


class Ranking(Base):
    def load(self, job):
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.folder)
        self.model = AutoModelForSequenceClassification.from_pretrained(self.folder, use_safetensors=True)
        self.model.to(self.device).eval()

    def run(self, job, inputs, output):
        query, texts = _query(job, inputs)
        scores = []
        for batch in self.batches(texts, 16):
            values = self.tokenizer([query] * len(batch), batch, padding=True, truncation=True, max_length=400,
                                    return_tensors="pt").to(self.device)
            scores += self.model(**values).logits[:, 0].float().sigmoid().cpu().tolist()
        return self.save(output, _ranking(texts, scores))


class Voices(Base):
    """Silero: a 2 MB network that only knows whether somebody is speaking."""

    def load(self, job):
        import onnxruntime

        self.session = onnxruntime.InferenceSession(str(self.folder / "onnx" / "model.onnx"),
                                                    providers=["CPUExecutionProvider"])

    def run(self, job, inputs, output):
        import numpy as np

        audio, size = media.samples(inputs[0], 16_000), 512
        state, context, spoken = np.zeros((2, 1, 128), np.float32), np.zeros(64, np.float32), []
        total = len(audio) // size
        for i in range(total):
            part = audio[i * size : (i + 1) * size]
            chance, state = self.session.run(None, {
                "input": np.concatenate([context, part])[None].astype(np.float32), "state": state,
                "sr": np.array(16_000, np.int64),
            })
            context = part[-64:]
            spoken.append(float(chance.squeeze()))
            if i % 2000 == 0:
                self.emit("progress", done=i, total=total)
        chunks, start, quiet = [], None, 0
        for i, chance in enumerate([*spoken, *[0.0] * 12]):
            if chance > 0.5:
                start, quiet = i if start is None else start, 0
            elif start is not None and chance < 0.35:
                quiet += 1
                if quiet >= 12:  # about 0.4 s of silence ends a span
                    end = i - quiet + 1
                    if end - start >= 8:
                        chunks.append({"start": round(max(0, start * size / 16_000 - 0.1), 2),
                                       "end": round(min(len(audio) / 16_000, end * size / 16_000 + 0.15), 2),
                                       "text": ""})
                    start, quiet = None, 0
        seconds = len(audio) / 16_000
        speech = sum(c["end"] - c["start"] for c in chunks)
        data = {"seconds": round(seconds, 1), "speech_seconds": round(speech, 1), "parts": len(chunks),
                "labels": [{"label": "speech", "score": round(min(1, speech / max(seconds, 0.1)), 3)}],
                "chunks": chunks}
        return self.save(output, data)


class Forecast(Base):
    def load(self, job):
        from transformers import TimesFm2_5ModelForPrediction

        self.model = TimesFm2_5ModelForPrediction.from_pretrained(self.folder, dtype=self.torch.float32,
                                                                 use_safetensors=True).to(self.device).eval()

    def run(self, job, inputs, output):
        import pandas as pd

        name, _, count = job["prompt"].partition(";")
        frame = documents.read_table(inputs[0])
        column = labs._column(frame, name)
        values = pd.to_numeric(frame[column], errors="coerce").interpolate().dropna()
        if len(values) < 16:
            raise ValueError("At least 16 numbers are needed for a forecast.")
        horizon = self.model.config.horizon_length
        steps = min(int("".join(c for c in count if c.isdigit()) or 24), horizon, 256)
        past = self.torch.tensor(values.to_numpy()[-2048:], dtype=self.torch.float32, device=self.device)
        result = self.model(past_values=[past], return_dict=True)
        ahead = [float(v) for v in result.mean_predictions[0][:steps].float().cpu()]
        spread = result.full_predictions[0][:steps].float().cpu()
        low, high = ([float(v) for v in spread[:, k]] for k in (1, -1))  # 10% and 90%
        shown = [float(v) for v in values.to_numpy()[-max(60, steps * 3) :]]
        names = [str(i - len(shown)) for i in range(len(shown))] + [f"+{i + 1}" for i in range(steps)]
        marked = labs.draw_chart(output.with_name(output.name + "-marked.png"), "line", names,
                                 {str(column): shown + ahead}, split=len(shown), band=(low, high))
        rows = [{"step": f"+{i + 1}", "forecast": round(v, 3), "low": round(a, 3), "high": round(b, 3)}
                for i, (v, a, b) in enumerate(zip(ahead, low, high, strict=True))]
        pd.DataFrame(rows).to_csv(output.with_suffix(".csv"), index=False, encoding="utf-8-sig")
        return self.save(output, {"column": str(column), "history": len(values), "rows": rows},
                         [media.preview(media.open_image(marked), output.with_name(output.name + "-view.jpg"))])


ENGINES = {"assistant": Assistant, "florence": Florence, "colqwen2": Pages, "vitpose": Pose, "sam2": Masks,
           "dinov2": Likeness, "xclip": Actions, "ddpm": Dream, "words": Words, "passage": Passage,
           "meaning": Meaning, "ranking": Ranking, "silero": Voices, "timesfm": Forecast}
