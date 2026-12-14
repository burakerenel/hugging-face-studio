"""LoRAs: step-saving ones chosen by the speed setting, drawing styles chosen by the smart model."""

import io
import json
import threading
from dataclasses import replace
from pathlib import Path

from hugging_face_studio import atlas, hub, pipelines, planner, runner
from hugging_face_studio.schema import Candidate, Download, Step

QWEN = "Qwen/Qwen-Image"


def drawer(model_id=QWEN, pipeline="QwenImagePipeline", style=""):
    downloads = [Download(QWEN if style else model_id, "rev", {"model_index.json": 1})]
    components = {"transformer": 40.9}
    if style:
        downloads.append(Download(model_id, "rev2", {style: 9}))
        components["style"] = 0.3
    return Candidate(model_id, "text-to-image", pipeline, 20.4, "apache-2.0", 1, components, downloads, "full", 60)


def test_qwen_image_takes_few_steps_with_lightning(make_step):
    step, qwen = make_step(model_id=QWEN), drawer()
    assert pipelines.call_settings(step, qwen, "fast") | {"width": 0, "height": 0} == {
        "num_inference_steps": 4, "true_cfg_scale": 1.0, "width": 0, "height": 0}
    assert pipelines.call_settings(step, qwen, "balanced")["num_inference_steps"] == 8
    assert pipelines.call_settings(step, qwen, "best")["num_inference_steps"] == 50
    assert pipelines.speedup(drawer("someone/qwen-image-lightning-merged"), "fast") is None  # distilled already
    assert pipelines.speedup(drawer("Tongyi-MAI/Z-Image-Turbo", "ZImagePipeline"), "fast") is None


def test_each_speed_downloads_its_own_lora(monkeypatch):
    monkeypatch.setattr(hub, "lora", lambda repo, name: Download(repo, "rev", {name: 1}))
    fast, balanced, best = (runner.downloads_for(drawer(), speed) for speed in ("fast", "balanced", "best"))
    assert [d.repo for d in fast] == [QWEN, "lightx2v/Qwen-Image-Lightning"]
    assert list(fast[1].files) == ["Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors"]
    assert list(balanced[1].files) == ["Qwen-Image-Lightning-8steps-V2.0-bf16.safetensors"]
    assert best == drawer().downloads
    sd = Candidate("Lykon/dreamshaper-7", "text-to-image", "StableDiffusionPipeline", 0.9, "", 1, {}, [])
    assert list(runner.downloads_for(sd, "fast")[0].files) == ["pytorch_lora_weights.safetensors"]


def test_the_smart_model_sets_the_strength_of_a_style(make_step):
    style = drawer("a/pixel-art-qwen", style="pixel.safetensors")
    assert pipelines.call_settings(make_step(), style, "best")["lora_scale"] == pipelines.STYLE_SCALE
    assert pipelines.call_settings(make_step(lora_scale=0.4), style, "best")["lora_scale"] == 0.4
    assert pipelines.call_settings(make_step(lora_scale=9), style, "best")["lora_scale"] == 2.0
    assert "lora_scale" not in pipelines.call_settings(make_step(lora_scale=0.4), drawer(), "best")


class FakeProcess:
    """Answers every job at once and keeps the job file for the test."""

    def __init__(self):
        self.popen = type("Popen", (), {"stdin": io.StringIO()})()

    def events(self):
        yield "result", {"path": "x.png", "data": {}, "previews": []}


def test_the_worker_is_told_which_loras_to_load(make_step, monkeypatch, tmp_path):
    process = FakeProcess()
    keys = []
    monkeypatch.setattr(runner.WORKERS, "get", lambda key: keys.append(key) or process)
    monkeypatch.setattr(hub, "lora", lambda repo, name: Download(repo, "rev", {name: 1}))
    style = drawer("a/pixel-art-qwen", style="pixel.safetensors")
    runner.run_step(make_step(lora_scale=1.1), style, [], None, tmp_path, 1, "fast", threading.Event(),
                    lambda *a: None, lambda p: None)
    job = json.loads(Path(process.popen.stdin.getvalue().strip()).read_text(encoding="utf-8"))
    assert job["style"] == "pixel.safetensors"
    assert job["settings"]["lora_scale"] == 1.1
    assert job["speedup"]["file"] == "Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors"
    assert job["speedup"]["schedule"]["shift_terminal"] is None
    assert [d["repo"] for d in job["downloads"]] == [QWEN, "a/pixel-art-qwen", "lightx2v/Qwen-Image-Lightning"]
    assert keys[0].endswith("|Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors")


def style_found(id, prompt=""):
    return {"id": id, "sha": "abc", "likes": 9, "downloads": 900, "gated": False, "tags": ["license:apache-2.0"],
            "cardData": {"instance_prompt": prompt}, "siblings": [{"rfilename": "style.safetensors"}]}


def test_z_image_styles_are_found_although_turbo_is_in_their_name(mac):
    big = replace(mac, ram_gb=68.7)
    found = atlas.judge(style_found("someone/Pixel-Art-Z-Image-Turbo", "pixel art"), big, atlas.ZIMAGE)
    assert (found.why, found.pipeline, found.trigger) == ("", "ZImagePipeline", "pixel art")
    assert atlas.judge(style_found("someone/Pixel-Art-Z-Image-Turbo"), mac, atlas.ZIMAGE).why == "big"
    for helper in ("someone/z-image-lightning-art", "someone/zimage-turbo-hyper-style"):
        assert atlas.judge(style_found(helper), big, atlas.ZIMAGE) is None
    rtx_4080 = replace(mac, backend="cuda", vram_gb=16.0, ram_gb=34.0)
    assert atlas.judge(style_found("someone/Pixel-Art-Z-Image-Turbo"), rtx_4080, atlas.ZIMAGE).mode == "offload"
    candidate = drawer("someone/Pixel-Art-Z-Image-Turbo", "ZImagePipeline", style="style.safetensors")
    assert atlas.tag_of(candidate) == atlas.ZIMAGE


def test_added_styles_are_offered_to_the_smart_model():
    plain, style = drawer(), drawer("a/pixel-art-qwen", style="pixel.safetensors")
    assert hub.offered([plain, style], [plain], "draw a castle") == [plain, style]
    described = planner.menu([plain, style])["text-to-image"]["models"]
    assert [m["model_id"] for m in described] == [QWEN, "a/pixel-art-qwen"]


def test_steps_saved_by_earlier_versions_still_load(make_step):
    data = make_step().model_dump()
    del data["lora_scale"]
    assert Step(**data).lora_scale is None
    assert "default" not in Step.model_json_schema()["properties"]["lora_scale"]
