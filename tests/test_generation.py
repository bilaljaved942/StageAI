"""Generation pieces that don't need a GPU or an API key."""

from stageai.generation.comfy_engine import sdxl_size
from stageai.generation.comfy_workflow import SDXLSettings, build_workflow
from stageai.generation.gemini_engine import closest_ratio
from stageai.generation.prompts import available_styles, gemini_prompt, load_style, sdxl_prompts


def test_styles_load():
    assert {"modern", "scandinavian", "luxury"} <= set(available_styles())
    s = load_style("modern")
    assert s.name == "Modern" and s.palette


def test_prompts_mention_room_and_rules():
    s = load_style("scandinavian")
    pos, neg = sdxl_prompts(s, "bedroom")
    assert "bed" in pos and "light oak" in pos and "watermark" in neg
    g = gemini_prompt(s, "bedroom", has_reference=True)
    assert "Do not change the walls" in g and "second image" in g


def test_sizes():
    assert closest_ratio(1500, 1000) == "3:2"
    w, h = sdxl_size(1024, 680)
    assert w % 64 == 0 and h % 64 == 0 and 0.85e6 < w * h < 1.15e6


def test_workflow_graph_is_wired():
    g = build_workflow(room_image="r.png", depth_image="d.png", lines_image="l.png", mask_image="m.png",
                       positive="p", negative="n", seed=1, settings=SDXLSettings(),
                       lora={"file": "x.safetensors", "weight": 0.6})
    # every link points at a node that exists
    for node in g.values():
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, v
    assert g["sample"]["inputs"]["model"] == ["lora", 0]
    assert g["cn_lines"]["inputs"]["type"] == "canny/lineart/anime_lineart/mlsd"


def test_main_piece_is_weighted_and_first():
    s = load_style("modern")
    pos, _ = sdxl_prompts(s, "home office")
    assert "(a large wooden writing desk" in pos and ":1.3)" in pos
    assert pos.index("desk") < pos.index("bookshelf")


def test_plain_room_called_kitchen_gets_an_island():
    s = load_style("modern")
    fitted, _ = sdxl_prompts(s, "kitchen", has_fixtures=True)
    plain, _ = sdxl_prompts(s, "kitchen", has_fixtures=False)
    assert "island" not in fitted and "island" in plain


def test_controlnet_guides_stay_light():
    # strong guides from an empty room erase tall furniture (see SDXLSettings)
    st = SDXLSettings()
    assert st.depth_strength <= 0.2 and st.depth_end <= 0.4 and st.lines_end <= 0.4
