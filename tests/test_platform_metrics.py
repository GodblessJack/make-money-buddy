from __future__ import annotations

from pathlib import Path

from mmb import chaijie, platform_metrics


def test_parse_douyin_share_html_extracts_four_metrics_and_date():
    html = (
        '{"aweme_id":"7678631787996886966","digg_count":28793,'
        '"comment_count":766,"share_count":1571,"collect_count":2370,'
        '"create_time":1787976000}'
    )
    snapshot = platform_metrics.parse_douyin_share_html(html, "7678631787996886966")

    assert snapshot.published_at == "2026-08-29"
    assert snapshot.metrics == {
        "likes": 28793,
        "comments": 766,
        "shares": 1571,
        "collects": 2370,
    }


def test_parse_wechat_preview_dom_maps_icons_in_page_order():
    html = """
    <html><body>
      <p>搞 AI 项目、创业甚至是人生</p>
      <p>2026年12月3日</p><p>瑶瑶agent</p>
      <div><span>50</span><span>117</span><span>8</span><span>3</span></div>
      <p>可前往微信观看此内容</p>
    </body></html>
    """
    snapshot = platform_metrics.parse_wechat_preview_dom(html)

    assert snapshot.published_at == "2026-12-03"
    assert snapshot.metrics == {
        "likes": "50",
        "shares": "117",
        "collects": "8",
        "comments": "3",
    }


def test_enrich_metadata_fills_missing_without_overwriting_existing():
    metadata = {
        "platform": "douyin",
        "content_id": "1",
        "published_at": "",
        "metrics": {"likes": 99},
    }

    def fake_collector(platform: str, content_id: str, **kwargs):
        assert platform == "douyin"
        assert content_id == "1"
        return platform_metrics.Snapshot(
            published_at="2026-10-22",
            metrics={"likes": 10, "collects": 20, "shares": 30, "comments": 40},
            source="测试公开页",
            captured_at="2026-12-19",
        )

    enriched = platform_metrics.enrich_metadata(metadata, collector=fake_collector)

    assert enriched["published_at"] == "2026-10-22"
    assert enriched["metrics"] == {
        "likes": 99,
        "collects": 20,
        "shares": 30,
        "comments": 40,
    }
    assert enriched["metrics_source"] == "测试公开页"


def test_enrich_metadata_is_best_effort_on_fetch_failure():
    metadata = {"platform": "douyin", "content_id": "1", "metrics": {}, "published_at": ""}

    def fail(*args, **kwargs):
        raise platform_metrics.EnrichmentError("被验证码拦住")

    assert platform_metrics.enrich_metadata(metadata, collector=fail) == metadata


def test_merge_report_model_replaces_unknown_cards_and_meta_date():
    model = {
        "metrics": [
            {"label": "点赞", "value": "未获取"},
            {"label": "收藏", "value": "未获取"},
            {"label": "转发", "value": "未获取"},
            {"label": "评论", "value": "未获取"},
        ],
        "meta": [{"label": "发布日期", "value": "未获取"}],
    }
    metadata = {
        "published_at": "2026-10-22",
        "metrics": {"likes": 3181, "collects": 1782, "shares": 567, "comments": 94},
        "metrics_snapshot_at": "2026-12-19",
        "metrics_source": "抖音公开分享页",
    }

    merged = platform_metrics.merge_report_model(model, metadata)

    assert merged["发布日期"] == "2026-10-22"
    assert merged["meta"][0]["value"] == "2026-10-22"
    assert [card["value"] for card in merged["metrics"]] == [
        "3,181",
        "1,782",
        "567",
        "94",
    ]
    assert merged["互动数据"]["采集时间"] == "2026-12-19"


def test_xhs_date_from_note_id_rejects_non_object_id():
    assert platform_metrics.xhs_date_from_note_id("6acb84370000000012037192") == "2026-10-11"
    assert platform_metrics.xhs_date_from_note_id("not-a-note-id") == ""


def test_chaijie_enrich_is_a_valid_cli_mode():
    args = chaijie.parse_args(["--enrich", "/tmp/project", "--chrome", "/tmp/chrome"])
    assert args.enrich == "/tmp/project"
    assert args.chrome == "/tmp/chrome"
