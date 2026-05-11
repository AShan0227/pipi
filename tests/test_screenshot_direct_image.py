from io import BytesIO

from PIL import Image

from core.state import PipiState, Shot, Storyboard
from expression.visual import screenshot


def test_screenshot_renderer_downloads_direct_image_urls(tmp_path, monkeypatch):
    image = Image.new("RGB", (320, 180), (20, 40, 80))
    buf = BytesIO()
    image.save(buf, format="JPEG")
    image_bytes = buf.getvalue()
    out_path = tmp_path / "shot.mp4"

    class FakeResponse:
        status_code = 200
        content = image_bytes

    def fake_direct_visual(image_path, shot, out_path, state, url):
        assert image_path.exists()
        assert image_path.suffix == ".png"
        assert url.endswith(".jpg")
        image_path.parent.mkdir(parents=True, exist_ok=True)
        open(out_path, "wb").write(b"mp4")
        return out_path

    monkeypatch.setattr(screenshot.httpx, "get", lambda *args, **kwargs: FakeResponse())
    monkeypatch.setattr(screenshot, "_render_direct_image_visual", fake_direct_visual)

    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="screenshot",
        visual_prompt="https://upload.wikimedia.org/example.jpg 开放许可素材",
    )

    assert screenshot.render(shot, str(out_path), state) == str(out_path)


def test_source_card_text_cleaner_removes_raw_html_links():
    raw = '<p>Article URL: <a href="https://unsloth.ai/blog/demo">https://unsloth.ai/blog/demo</a> Comments URL: <a href="https://news.ycombinator.com/item?id=1">HN</a></p>'

    cleaned = screenshot._clean_source_text(raw)

    assert "<a" not in cleaned
    assert "href" not in cleaned
    assert "https://" not in cleaned
    assert "Article URL" not in cleaned


def test_screenshot_fallback_uses_no_text_visual_instead_of_source_card(tmp_path, monkeypatch):
    out_path = tmp_path / "shot.mp4"

    def fake_image_motion_render(shot, out_path_arg, state):
        assert "no readable text" in shot.visual_prompt
        out_path.write_bytes(b"mp4")
        shot.asset_status = "ready_fallback_image_motion"
        return str(out_path)

    monkeypatch.setattr(screenshot, "_capture_screenshot", lambda *args, **kwargs: False)
    from expression.visual import image_motion

    monkeypatch.setattr(image_motion, "render", fake_image_motion_render)

    state = PipiState(
        config={"cache_dir": str(tmp_path / "cache")},
        storyboard=Storyboard(script_id="script_1", shots=[]),
    )
    shot = Shot(
        segment_id="seg_1",
        order=1,
        duration=3,
        visual_engine="screenshot",
        visual_prompt="https://example.com/news source title",
    )

    assert screenshot.render(shot, str(out_path), state) == str(out_path)
    assert shot.asset_status == "ready_fallback_image_motion"
    assert "source title" not in shot.visual_prompt


def test_screenshot_layout_visible_box_matches_pipi_crop_window():
    state = PipiState(
        config={
            "output": {
                "layout": {
                    "enabled": True,
                    "main_x": 46,
                    "main_height": 1060,
                }
            }
        },
        target_aspect="portrait",
    )

    x0, y0, x1, y1 = screenshot._layout_visible_source_box(state, 1080, 1920, x_margin=44, y_margin=48)

    assert x0 == 44
    assert x1 == 1036
    assert 400 <= y0 <= 460
    assert 1460 <= y1 <= 1520


def test_long_webpage_screenshot_should_scroll_inside_source_box():
    state = PipiState(
        config={"output": {"screenshot": {"scroll_enabled": True}}},
        storyboard=Storyboard(script_id="script_1", shots=[]),
    )
    page = Image.new("RGB", (1280, 3200), "white")
    shot_box = (60, 220, 1020, 1240)

    assert screenshot._should_scroll_screenshot(page, shot_box, state, duration=3.0)


def test_scroll_progress_expression_has_title_and_bottom_holds():
    expr = screenshot._scroll_progress_expr(5.0, start_hold_ratio=0.2, end_hold_ratio=0.2)

    assert "lt(t,1.000)" in expr
    assert "gt(t,4.000)" in expr
    assert "cos(PI*" in expr


def test_short_screenshot_does_not_scroll():
    state = PipiState(
        config={"output": {"screenshot": {"scroll_enabled": True}}},
        storyboard=Storyboard(script_id="script_1", shots=[]),
    )
    page = Image.new("RGB", (1280, 900), "white")
    shot_box = (60, 220, 1020, 1240)

    assert not screenshot._should_scroll_screenshot(page, shot_box, state, duration=3.0)
