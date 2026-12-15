"""Quantized (GGUF) transformers let Z-Image Turbo and Qwen-Image run on machines where 16-bit does not fit."""

import json
import threading
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from test_image_models import MAC_16, MAC_32, MAC_48, MAC_64, MAC_128, RTX_3060, RTX_4080, RTX_4090, drawers
from test_lora import FakeProcess

from hugging_face_studio import hub, peers, pipelines, runner
from hugging_face_studio.schema import Download

MAC_36 = replace(MAC_64, ram_gb=38.7)
MAC_96 = replace(MAC_64, ram_gb=103.1)
RTX_4070 = replace(RTX_3060, gpu="RTX 4070", vram_gb=8.6)
RTX_5090 = replace(RTX_4090, gpu="RTX 5090", vram_gb=34.2)


def chosen(hw):
    """(mode, quantization) of Z-Image Turbo and of Qwen-Image."""
    z_image, qwen, _ = drawers(hw)
    return (z_image.mode, z_image.level), (qwen.mode, qwen.level)


@pytest.mark.parametrize(("hw", "z_image", "qwen"), [
    (MAC_16, ("", ""), ("", "")),
    (MAC_32, ("full", "Q8_0"), ("", "")),
    (MAC_36, ("full", "Q8_0"), ("", "")),
    (MAC_48, ("full", ""), ("", "")),
    (MAC_64, ("full", ""), ("full", "Q4_K_M")),
    (MAC_96, ("full", ""), ("full", "")),
    (MAC_128, ("full", ""), ("full", "")),
    (RTX_4070, ("sequential", ""), ("", "")),  # as before: too small even for Q8_0, offloaded layer by layer
    (RTX_3060, ("offload", "Q8_0"), ("", "")),
    (RTX_4080, ("offload", ""), ("", "")),
    (RTX_4090, ("offload", ""), ("offload", "Q4_K_M")),
    (RTX_5090, ("full", ""), ("offload", "Q8_0")),
])
def test_16_bit_where_it_runs_well_else_the_best_quantization_that_does(hw, z_image, qwen):
    assert chosen(hw) == (z_image, qwen)


def test_quantized_models_count_as_running_well():
    assert hub.standards(drawers(MAC_32), {})[0].level == "Q8_0"
    assert hub.standards(drawers(RTX_3060), {})[0].model_id == "Tongyi-MAI/Z-Image-Turbo"
    qwen = drawers(MAC_64)[1]
    assert qwen.peak_gb < MAC_64.budget_gb < qwen.components["transformer"] + qwen.components["text_encoder"] + 7.5


def test_without_quantized_files_layer_by_layer_offloading_stays_as_before():
    z_image = drawers(RTX_3060, quantized=False)[0]
    assert (z_image.mode, z_image.quant) == ("sequential", "")


def test_a_quantized_model_downloads_the_gguf_file_instead_of_the_16_bit_transformer():
    base = Download("Qwen/Qwen-Image", "rev", {"model_index.json": 1, "transformer/config.json": 2,
                                               "transformer/diffusion_pytorch_model-00001-of-00009.safetensors": 10,
                                               "text_encoder/model-00001-of-00004.safetensors": 20})
    qwen = replace(drawers(MAC_64)[1], downloads=[base])
    files = qwen.files
    assert files[0].files.keys() == {"model_index.json", "transformer/config.json",
                                     "text_encoder/model-00001-of-00004.safetensors"}
    assert files[1] == Download("unsloth/Qwen-Image-GGUF", "rev", {"qwen-image-Q4_K_M.gguf": 12_840_000_000})
    assert qwen.download_gb == pytest.approx(12.84, abs=0.01)
    assert replace(qwen, quant="").files == [base]


def test_the_worker_is_told_which_gguf_file_to_load(make_step, monkeypatch, tmp_path):
    process, keys = FakeProcess(), []
    monkeypatch.setattr(runner.WORKERS, "get", lambda key: keys.append(key) or process)
    monkeypatch.setattr(hub, "lora", lambda repo, name: Download(repo, "rev", {name: 1}))
    qwen = drawers(MAC_64)[1]
    runner.run_step(make_step(model_id=qwen.model_id), qwen, [], None, tmp_path, 1, "fast", threading.Event(),
                    lambda *a: None, lambda p: None)
    job = json.loads(Path(process.popen.stdin.getvalue().strip()).read_text(encoding="utf-8"))
    assert job["quant"] == "qwen-image-Q4_K_M.gguf"
    assert [d["repo"] for d in job["downloads"]] == ["Qwen/Qwen-Image", "unsloth/Qwen-Image-GGUF",
                                                     "lightx2v/Qwen-Image-Lightning"]
    assert "|qwen-image-Q4_K_M.gguf|" in keys[0]  # another quantization is another model in memory


def test_saved_candidates_keep_their_quantized_files(monkeypatch, tmp_path):
    monkeypatch.setattr(hub, "_cache_file", lambda: tmp_path / "catalog.json")
    qwen = drawers(MAC_64)[1]
    restored = hub._finish(hub._restore(json.loads(json.dumps(asdict(qwen)))), MAC_64)
    assert (restored.gguf, restored.quant, restored.mode) == (qwen.gguf, "qwen-image-Q4_K_M.gguf", "full")
    old = asdict(qwen)
    del old["gguf"], old["quant"]  # saved by an earlier version
    assert hub._restore(old).gguf is None


def test_a_pick_lists_its_gguf_files(monkeypatch):
    item = next(p for p in hub.PICKS if p.repo == "Qwen/Qwen-Image")
    monkeypatch.setattr(hub, "_info", lambda repo: {"sha": "abc"})
    monkeypatch.setattr(hub, "_tree", lambda repo, rev: {"qwen-image-Q8_0.gguf": 5, "qwen-image-Q4_K_M.gguf": 3,
                                                         "qwen-image-Q2_K.gguf": 1})
    assert hub._gguf(item) == Download("unsloth/Qwen-Image-GGUF", "abc", {"qwen-image-Q8_0.gguf": 5,
                                                                         "qwen-image-Q4_K_M.gguf": 3})
    monkeypatch.setattr(hub, "_tree", lambda repo, rev: {})
    assert hub._gguf(item) is None  # renamed upstream: the 16-bit weights still work


def test_a_helper_that_fits_the_quantized_model_is_not_turned_away():
    qwen = drawers(MAC_128)[1]
    state = {"models": [], "hardware": asdict(MAC_64) | {"budget_gb": MAC_64.budget_gb}}
    assert peers.obstacle(qwen, state) == {"why": "unknown"}
    assert peers.obstacle(qwen, state | {"hardware": asdict(MAC_48)})["why"] == "memory"


def test_installed_16_bit_weights_are_kept_rather_than_downloading_a_quantized_file():
    z_image = drawers(RTX_3060)[0]
    assert pipelines.plan(z_image, RTX_3060, installed=True) == ("sequential", 7.5, "")  # slow, but no download
    assert pipelines.plan(z_image, RTX_3060)[2] == "z-image-turbo-Q8_0.gguf"
    assert pipelines.plan(z_image, MAC_16, installed=True)[0] == ""  # does not fit either way
