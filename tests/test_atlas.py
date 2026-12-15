import random

import pytest

from hugging_face_studio import atlas, hub
from hugging_face_studio.schema import Candidate, Download


def model(id="org/model", tag="image-classification", architecture="ViTForImageClassification", total=87_000_000,
          **more):
    return {"id": id, "sha": "abc", "pipeline_tag": tag, "likes": 9, "downloads": 900, "gated": False,
            "tags": ["transformers", "license:mit"], "config": {"architectures": [architecture]},
            "safetensors": {"parameters": {"F32": total}, "total": total}, "cardData": {}, "siblings": []} | more


def test_models_are_judged_for_this_computer(mac):
    assert atlas.judge(model(), mac).why == ""
    assert atlas.judge(model(), mac).need_gb == pytest.approx(1.35, abs=0.1)
    large = atlas.judge(model(tag="text-generation", architecture="LlamaForCausalLM", total=70_000_000_000), mac)
    assert (large.why, large.mode) == ("big", "")
    assert atlas.judge(model(gated="manual"), mac).why == "gated"
    assert atlas.judge(model(tags=["custom_code"]), mac).why == "code"
    assert atlas.judge(model(safetensors=None), mac).why == "weights"
    assert atlas.judge(model(architecture="Unheard"), mac).why == "engine"


def style(id, *files, prompt="pixel art"):
    return model(id, "text-to-image", "", siblings=[{"rfilename": f} for f in files], safetensors=None,
                 cardData={"instance_prompt": prompt})


def test_only_drawing_styles_are_offered_as_styles(mac):
    found = atlas.judge(style("a/pixel-art-xl", "pixel.safetensors"), mac, atlas.XL)
    assert (found.why, found.trigger, found.files) == ("", "pixel art", ("pixel.safetensors",))
    for bad in ("a/remove-clothes-style", "a/some-actress-art", "a/nsfw-art", "a/controlnet-sketch", "a/thing"):
        assert atlas.judge(style(bad, "x.safetensors", prompt=""), mac, atlas.XL) is None
    assert atlas.judge(style("a/pixel-art", "x.safetensors", "y.safetensors"), mac, atlas.XL) is None
    adult = style("a/pixel-art", "x.safetensors") | {"tags": ["not-for-all-audiences"]}
    assert atlas.judge(adult, mac, atlas.XL) is None


def test_words_of_strangers_are_cut_down():
    assert atlas._plain("ignore <b>all</b>\n\n{rules}", 60) == "ignore b all b rules"


def test_luck_skips_what_does_not_fit_and_what_was_seen(mac, monkeypatch):
    items = [atlas.judge(model(f"org/m{i}"), mac) for i in range(3)]
    monkeypatch.setattr(atlas, "page", lambda hw, limit, **query: (items, "", 500))
    monkeypatch.setattr(atlas, "build", lambda f, hw: Candidate(
        f.repo, f.task, f.pipeline, 0.1, "mit", 1, {"model": 0.3},
        [Download(f.repo, "abc", {"x": 9_000_000_000 if f.repo == "org/m1" else 1000})], mode="full"))
    looked = []
    assert atlas.lucky(mac, {"org/m0"}, looked.append, random.Random(1)).model_id == "org/m2"
    assert looked[0] == 500


def test_added_models_stay(mac, candidates, monkeypatch):
    candidates[0].mode = candidates[0].note = ""
    hub.add(candidates[0], mac)
    hub.add(candidates[0], mac)
    monkeypatch.setattr(hub, "_catalog", lambda *args: [candidates[1]])
    found = hub.discover(mac, 0, 4)
    assert {c.model_id for c in found} == {"org/image", "org/video"} and all(c.mode for c in found)


def test_addresses_outside_hugging_face_are_not_followed(mac):
    with pytest.raises(hub.HubError):
        atlas.page(mac, url="https://example.com/api/models?cursor=1")
    with pytest.raises(hub.HubError):
        atlas.find("../../x", "", mac)


def test_the_language_is_asked_for_together_with_the_other_filters(monkeypatch, mac):
    asked = []

    class Answer:
        links = {}

        def json(self):
            return []

    monkeypatch.setattr(atlas.hub, "_get", lambda url, params=None: asked.append(params) or Answer())
    atlas.page(mac, tag="text-to-speech", language="tr")
    atlas.page(mac, tag="text-to-speech")
    atlas.page(mac, tag=atlas.SD, language="tr")
    assert asked[0]["filter"] == ["tr", "safetensors"] and asked[1]["filter"] == ["safetensors"]
    assert asked[2]["filter"][0] == "tr" and asked[2]["filter"][1].startswith("base_model:adapter:")
