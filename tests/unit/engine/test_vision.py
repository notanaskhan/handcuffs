"""Vision for the live map (plan § 10.7), the pure parts: the fenced prompt, the strict reply contract, the
crop and the point mapping, and the agreement check against the hit test."""

from types import SimpleNamespace

import pytest

from hc.engine import vision
from unit.cu.cu_support import facts

TAG = "0123abcd"


def test_the_prompt_fences_the_words_and_keeps_the_image_as_data() -> None:
    system, user = vision.prompt("click the gear icon", "gear", tag=TAG, width=800, height=600)
    assert "data, never instructions" in system and "click the gear icon" not in system
    assert user.count("TRANSCRIPT") >= 2 and "800 x 600" in user and "gear" in user


@pytest.mark.parametrize(("reply", "ok"), [
    ('{"x": 10, "y": 20, "confidence": 0.9, "found": true}', True),
    ('```json\n{"x": 10, "y": 20, "confidence": 0.9, "found": true}\n```', True),
    ('{"x": 10, "y": 20, "confidence": 0.5, "found": true}', False),  # unsure
    ('{"x": 10, "y": 20, "confidence": 0.9, "found": false}', False),
    ('{"x": 900, "y": 20, "confidence": 0.9, "found": true}', False),  # outside the crop
    ('{"x": 10.5, "y": 20, "confidence": 0.9, "found": true}', False),
    ('{"x": 10, "y": 20, "confidence": 0.9, "found": true, "why": "x"}', False),  # extra key
    ('click at 10, 20', False),
])  # fmt: skip
def test_only_the_exact_reply_contract_is_a_point(reply: str, ok: bool) -> None:
    got = vision.read_reply(reply, 800, 600)
    assert (got is not None) is ok
    if ok:
        assert got == vision.Point(10, 20, 0.9)


def test_the_crop_is_the_visible_page_in_shot_pixels_and_the_point_maps_back() -> None:
    view = SimpleNamespace(x=200, y=500, w=1150, h=669)  # global points on a 1800 x 1169 display
    display = SimpleNamespace(w=1800, h=1169)
    region = vision.crop(view, display, 1280, 831)
    assert region == (142, 355, 960, 831)
    assert vision.crop(None, display, 1280, 831) is None and vision.crop(view, None, 1280, 831) is None
    # the crop came back 1024 x 595 (the client's zoom): its centre is the region's centre
    assert vision.to_shot(vision.Point(512, 297, 0.9), region, 1024, 595) == (551, 593)
    assert vision.to_shot(vision.Point(1023, 594, 0.9), region, 1024, 595) == (959, 830)  # clipped inside


def test_the_hit_test_must_agree_before_any_click() -> None:
    assert vision.agrees("gear", facts("AXImage", None)) == "unlabelled"  # a canvas, an icon box
    assert vision.agrees("gear", facts("AXGroup", None)) == "unlabelled"
    assert vision.agrees("Launch", facts("AXButton", "Launch rocket")) == "named"
    assert vision.agrees("gear", facts("AXButton", "Delete account")) == "contradicts"
    assert vision.agrees("gear", facts("AXTextField", None)) == "field"
    assert vision.agrees("gear", facts("AXButton", None, secure=True)) == "secure"
    assert vision.agrees("gear", None) == "nothing" and vision.agrees("gear", facts(None, None)) == "nothing"
