import json
import struct

import httpx
import pytest

from hugging_face_studio import categories, flows, hub, knowledge, pipelines, planner, recipes, runner, runs
from hugging_face_studio.hardware import parse_nvidia_smi
from hugging_face_studio.pipelines import SPECS, fit, video_frames
from hugging_face_studio.schema import Candidate, Output, Plan

WAN = {"text_encoder": 11.36, "transformer": 2.84, "vae": 0.25}


def test_nvidia_smi_picks_largest_gpu():
    assert parse_nvidia_smi("GTX 1050, 2048\nRTX 4090, 24564\n[N/A], [N/A]") == ("RTX 4090", 25.8)
    assert parse_nvidia_smi("") == ("", 0.0)


def test_small_parameter_count_can_still_be_too_large(mac):
    assert fit(WAN, "text-to-video", mac)[0] == ""  # "1.3B", but 14 GB of weights


def test_cuda_falls_back_to_offloading(nvidia):
    assert fit({"unet": 5.1, "vae": 0.2}, "text-to-image", nvidia)[0] == "full"
    assert fit({"unet": 8.0, "text_encoder": 8.0}, "text-to-image", nvidia)[0] == "offload"
    assert fit(WAN, "text-to-video", nvidia)[0] == "sequential"


@pytest.mark.parametrize(
    ("pipeline", "seconds", "fps", "expected"),
    [
        (pipelines.ANIMATEDIFF, 4, 8, (32, 8)),
        (pipelines.ANIMATEDIFF, 4, 24, (32, 8)),  # too many frames: keep 4 seconds, lower the fps
        ("WanPipeline", 4, 16, (65, 16)),
        ("LTXPipeline", 4, 24, (97, 24)),
        ("StableVideoDiffusionPipeline", 10, 7, (25, 2)),
    ],
)
def test_video_frames(pipeline, seconds, fps, expected):
    assert video_frames(SPECS[pipeline], seconds, fps) == expected


def test_settings_are_clamped(make_step, candidates):
    step = make_step(width=5000, height=10, inference_steps=900, guidance_scale=-3)
    assert pipelines.call_settings(step, candidates[0], "best") == {
        "width": 768, "height": 256, "num_inference_steps": 60, "guidance_scale": 0.0,
    }


def test_weights_prefer_fp16_and_never_pickles():
    files = {
        "unet/diffusion_pytorch_model.safetensors": 4, "unet/diffusion_pytorch_model.fp16.safetensors": 2,
        "unet/diffusion_pytorch_model.non_ema.safetensors": 4, "vae/diffusion_pytorch_model.bin": 1,
        "text_encoder/model-00001-of-00002.safetensors": 1, "text_encoder/model-00002-of-00002.safetensors": 1,
    }
    assert hub.pick_weights(files, "unet") == ["unet/diffusion_pytorch_model.fp16.safetensors"]
    assert len(hub.pick_weights(files, "text_encoder")) == 2
    assert hub.pick_weights(files, "vae") == []


def test_inspect_measures_components_in_16_bit(monkeypatch):
    header = json.dumps({"w": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()

    def handler(request):
        path = request.url.path
        if "/tree/" in path:
            files = {
                "model_index.json": 10, "unet/config.json": 5, "big.safetensors": 10**12,
                "unet/diffusion_pytorch_model.safetensors": 4 * 10**9,
            }
            return httpx.Response(200, json=[{"type": "file", "path": p, "size": s} for p, s in files.items()])
        if path.endswith("model_index.json"):
            index = {"_class_name": "WanPipeline", "unet": ["diffusers", "X"], "safety_checker": [None, None]}
            return httpx.Response(200, json=index)
        first = request.headers["range"] == "bytes=0-7"
        return httpx.Response(206, content=struct.pack("<Q", len(header)) if first else header)

    monkeypatch.setattr(hub, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    name, components, download = hub.inspect_diffusers("a/b", "rev1")
    assert (name, components) == ("WanPipeline", {"unet": 2.0})
    assert "big.safetensors" not in download.files  # duplicate single-file checkpoint in the repo root


def test_unusable_models_are_skipped():
    good = {"safetensors": {"total": 1}, "gated": False, "tags": ["diffusers:WanPipeline"]}
    assert hub.usable(good, "text-to-video")
    assert not hub.usable(good, "text-to-image")
    assert not hub.usable(good | {"gated": "auto"}, "text-to-video")
    assert not hub.usable(good | {"tags": ["diffusers:WanPipeline", "custom_code"]}, "text-to-video")
    assert not hub.usable(good | {"safetensors": None}, "text-to-video")


def plan(*steps):
    return Plan(title="t", steps=list(steps), follow_up="", answer="")


def test_check_accepts_a_chained_plan(make_step, candidates):
    steps = plan(make_step("a"), make_step("b", "image-to-video", "org/video", inputs=["a"]),
                 make_step("c", "train-agent", "", prompt=""))
    assert list(planner.check(steps, candidates, {}, [])) == ["a", "b"]


def test_check_reports_every_problem(make_step, candidates):
    with pytest.raises(planner.PlanError) as error:
        planner.check(plan(make_step("a", model_id="org/invented"), make_step("a", "image-to-video", "org/video"),
                           make_step("../x", prompt="")), candidates, {}, [])
    for part in ("org/invented", "already taken", "needs inputs", "'../x'", "empty prompt"):
        assert part in str(error.value)


def test_models_that_do_not_fit_are_rejected(make_step, candidates):
    candidates[0].mode = ""
    with pytest.raises(planner.PlanError):
        planner.check(plan(make_step()), candidates, {}, [])


class FakeProvider:
    def __init__(self, *answers):
        self.answers, self.texts, self.systems = list(answers), [], []

    def ask(self, model, system, text, images, schema):
        self.texts.append(text)
        self.systems.append(system)
        return self.answers.pop(0)


def test_invalid_plan_is_sent_back_once(make_step, candidates, mac):
    provider = FakeProvider(plan(make_step(model_id="org/invented")), plan(make_step()))
    result = planner.next_plan(provider, "m", "a fox", mac, candidates, [], [], [], [], "", False, False,
                               {"rules": "vertical videos"})
    assert result.steps[0].model_id == "org/image"
    assert "org/invented" in provider.texts[1]
    assert "vertical videos" in provider.systems[0]
    assert provider.systems[0] == provider.systems[1]  # otherwise the provider's cache is of no use


def test_installed_models_come_first_then_known_publishers():
    def one(name, installed):
        return Candidate(name, "object-detection", "transformers", 1.0, "mit", 1, {}, [], mode="full", peak_gb=1,
                         installed=installed)

    found = hub.arrange([one("some/one", False), one("google/two", False), one("other/three", True)])
    assert [c.model_id for c in found] == ["other/three", "google/two", "some/one"]


def test_flows_survive_markdown():
    for flow in recipes.RECIPES:
        again = flows.parse(flows.to_markdown(flow), "mine")[0]
        assert (again.title, again.prompt, again.needs, again.tasks) == (
            flow.title, flow.prompt, flow.needs, flow.tasks)
    assert len(flows.community()) >= 4


def test_broken_community_entries_are_skipped():
    entry = "## T\n\n- id: {0}\n- tasks: text-to-image, rm-rf\n\nAbout\n\n```prompt\nDo it\n```\n"
    text = entry.format("good-one") + entry.format("../bad") + entry.format("good-one") + "## empty\n"
    found = flows.parse(text, "community")
    assert [f.key for f in found] == ["good-one"]
    assert found[0].tasks == ("text-to-image",)


def test_every_hugging_face_category_has_a_flow():
    covered = {c for f in [*recipes.RECIPES, *flows.community()] for c in f.categories}
    assert set(categories.NAMES) == covered
    assert len({f.key for f in recipes.RECIPES}) == len(recipes.RECIPES)


def test_knowledge_is_kept_and_limited():
    base = knowledge.create("Kahve Atölyesi")
    base.notes = [knowledge.Note("a", "x" * knowledge.LIMIT), knowledge.Note("b", "y"), knowledge.Note("c", "z", False)]
    base.save()
    again = knowledge.load(base.id)
    assert again == base
    assert [n["title"] for n in again.for_model()["reference"]] == ["a"]
    assert knowledge.load("../settings") is None


def _model(name, task="text-to-image", installed=False):
    return Candidate(name, task, "transformers", 1.0, "mit", 1, {}, [], mode="full", peak_gb=1, installed=installed)


def test_every_job_has_one_stable_standard_model():
    found = [_model("stabilityai/stable-diffusion-xl-base-1.0", installed=True), _model("Lykon/dreamshaper-7"),
             _model("openai/whisper-large-v3-turbo", "speech-recognition"),
             _model("openai/whisper-small", "speech-recognition", installed=True),
             _model("Lykon/dreamshaper-7", "image-to-image"), _model("timbrooks/instruct-pix2pix", "image-to-image")]
    standard = hub.standards(found, {})
    assert [c.model_id for c in standard] == [
        "Lykon/dreamshaper-7", "openai/whisper-small", "Lykon/dreamshaper-7", "timbrooks/instruct-pix2pix"]
    other = hub.standards(found, {"text-to-image": "stabilityai/stable-diffusion-xl-base-1.0"})
    assert other[0].model_id == "stabilityai/stable-diffusion-xl-base-1.0"
    assert hub.standards(found, {"text-to-image": "gone/model"})[0].model_id == "Lykon/dreamshaper-7"
    assert len(hub.offered(found, standard, "draw a fox")) == 4
    assert len(hub.offered(found, standard, "draw a fox with stable-diffusion-xl-base-1.0")) == 5


def test_flow_steps_reach_the_smart_model(make_step, candidates, mac):
    provider = FakeProvider(plan(make_step()))
    planner.next_plan(provider, "m", "a fox", mac, candidates, [], [], [], [], "", False, False, None,
                      ["text-to-image", "relief-3d"])
    assert '["text-to-image", "relief-3d"]' in provider.texts[0]


def test_a_black_picture_is_drawn_again_by_the_same_model(make_step, candidates, mac, monkeypatch, tmp_path):
    seeds = []

    class NoDownloads:
        def __init__(self, *args): pass
        def wait(self, *args): pass
        def stop(self): pass

    def run_step(step, candidate, inputs, voice, folder, seed, *args):
        seeds.append(seed)
        if len(seeds) == 1:
            raise runner.StepFailed("RuntimeError: The model produced a black image")
        return Output("s1", "text-to-image", "image", tmp_path / "x.png"), {"load": 1, "run": 1}

    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner.WORKERS, "warm_up", lambda: None)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    monkeypatch.setattr(runs.Director, "_units", lambda *args: 1.0)
    provider = FakeProvider(plan(make_step()))
    run = runs.create("a fox", [], "fast", "m")
    runs.Director(run, lambda: None).direct(provider, mac, candidates, False, False)
    assert run.state == "done"
    assert len(seeds) == 2 and seeds[0] != seeds[1]
    assert len(provider.texts) == 1  # the smart model was not asked again
