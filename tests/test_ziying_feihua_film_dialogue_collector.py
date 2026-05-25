import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ziying_feihua_film_dialogue_collector.py"


def load_collector():
    sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("ziying_feihua_film_dialogue_collector", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_acfun_search_parser_keeps_only_video_results():
    collector = load_collector()
    html = """
    <div data-click-log='{"cont_type":"article","content_id":10001,"title":"电影台词文章"}'></div>
    <div data-click-log='{"cont_type":"douga","content_id":12345,"title":"《英雄》电影台词片段"}'></div>
    <div data-click-log='{"cont_type":"douga","content_id":12345,"title":"重复结果"}'></div>
    """

    rows = collector.parse_acfun_search_html(html, query="酒 电影 台词", max_results=5)

    assert rows == [
        {
            "provider": "acfun",
            "url": "https://www.acfun.cn/v/ac12345",
            "id": "ac12345",
            "title": "《英雄》电影台词片段",
            "channel": "",
            "category": "acfun_video",
            "duration": 0.0,
            "query": "酒 电影 台词",
            "raw": {"cont_type": "douga", "content_id": 12345, "title": "《英雄》电影台词片段"},
        }
    ]


def test_strict_filter_rejects_non_film_and_accepts_direct_domestic_url():
    collector = load_collector()

    assert collector.candidate_reject_reason(
        {"title": "酒 电影 解说 10分钟看完", "category": "影视杂谈", "duration": 120},
        strict=True,
        max_source_duration=240,
    ).startswith("blocked_non_film_or_non_dialogue_term")
    assert collector.candidate_reject_reason(
        {"title": "有哪句影视台词是你至今难忘的？", "category": "影视剪辑", "duration": 120},
        strict=True,
        max_source_duration=240,
    ).startswith("blocked_non_film_or_non_dialogue_term")
    assert collector.candidate_reject_reason(
        {"title": "", "category": "direct_url", "duration": 0},
        strict=True,
        max_source_duration=240,
    ) == ""
