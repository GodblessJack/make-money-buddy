"""创作台：从大脑对标档案现算的对标账号表与对标视频表（只读、自包含、不联网）。

所有数据都来自 ``~/.mmb/brain/duibiao/`` 的真实页面；页面不持有状态，筛选、搜索、排序都在本页内完成。
对标视频表列齐飞书要求的 14 项数据列（标题另作首列），点一行打开那条视频的拆解报告。
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import brain, brainview, deliverable, fupan, theme, xiangmu, xuanti, zhuizigao

# 对标视频表的 14 项数据列（发布日期与距今合在同一列显示）；视频标题另作首列。
VIDEO_COLUMNS: tuple[str, ...] = (
    "对标视频链接",
    "作者",
    "点赞",
    "收藏",
    "转发",
    "评论",
    "发布日期",
    "赛道",
    "核心观点",
    "开头第一句话",
    "金句",
    "使用案例",
    "名人名言",
    "标签",
)

# 数值交集筛选的五个指标：数据属性键、列名。
VIDEO_METRICS: tuple[tuple[str, str], ...] = (
    ("plays", "播放量"),
    ("likes", "点赞"),
    ("collects", "收藏"),
    ("shares", "转发"),
    ("comments", "评论"),
)

PLATFORM_LABELS: dict[str, str] = {
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "shipinhao": "视频号",
    "wechat_channels": "微信视频号",
    "other": "其他平台",
}

CREATION_STYLE_LEGACY = """
.creation-tools{display:flex;flex-direction:column;align-items:stretch;gap:10px}
.creation-tools input#q{width:100%;flex:none}
.metric-filters{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
.metric-filters label{font-size:12.5px;color:var(--muted);display:inline-flex;align-items:center;gap:5px;flex:0 0 auto;white-space:nowrap}
.metric-filters input{flex:0 0 auto;width:72px;min-width:0;padding:5px 8px;font-size:12.5px}
.creation .table-wrap{max-width:100%;overflow-x:auto}
.creation-table table{min-width:1520px;font-size:13px}
.creation-table th,.creation-table td{padding:9px 10px}
.creation-table th{font-size:10.5px;letter-spacing:.02em}
.creation-table td{max-width:220px;overflow-wrap:anywhere}
.creation-table td.title{position:sticky;left:0;z-index:1;background:var(--card);min-width:170px;max-width:200px}
.creation-table th:first-child{position:sticky;left:0;z-index:2;background:var(--card)}
.creation-table td.title a{color:var(--ink);text-decoration:none}
.creation-table td.title a:hover{text-decoration:underline}
.creation-table td .sub{display:block;font-size:11.5px;color:var(--muted);font-weight:400;margin-top:2px}
.creation-table td.link{min-width:170px;max-width:200px}
.creation-table td.link a{color:var(--moss-deep);display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-decoration:underline}
.creation-table td.num{white-space:nowrap;font-variant-numeric:tabular-nums;min-width:64px}
.creation-table td.date{white-space:nowrap;min-width:114px}
.creation-table td.author{white-space:nowrap;min-width:72px}
.creation-table th[data-key]{cursor:pointer}
.creation-table th .arrow{font-size:10px;margin-left:4px}
.creation-table tr.row-link{cursor:pointer}
.creation-table .date-main{display:block;font-weight:600}
.creation-table .ago{display:block;font-size:11.5px;color:var(--muted);margin-top:2px}
.creation-table td.cell-wrap{white-space:normal;line-height:1.5;min-width:140px}
.account-table td.title a{color:var(--ink);text-decoration:none}
.account-table td.title a:hover{text-decoration:underline}
.creation .stats b{color:var(--ink);font-family:var(--mono);font-weight:600}
.scroll-hint{color:var(--muted);font-size:12.5px;margin-left:6px}
.creation-list table{width:100%;font-size:13.5px}
.creation-list-topics table{min-width:980px}
.creation-list-scripts table{min-width:760px}
.creation-list td.title{min-width:170px}
.creation-list td.title a{color:var(--ink);text-decoration:none}
.creation-list td.title a:hover{text-decoration:underline}
.creation-list td.num{white-space:nowrap;font-variant-numeric:tabular-nums}
.creation-list td.wrap-text{max-width:360px;line-height:1.55}
.creation-list td.nowrap{white-space:nowrap}
.creation-list .sub{display:block;font-size:12px;color:var(--muted);margin-top:2px}
.creation-list .ref-list{display:flex;flex-direction:column;gap:3px}
.creation-list .ref-link,.creation-list .plain-link{color:var(--moss-deep);text-decoration:underline}
.creation-list .ver-links{display:flex;flex-wrap:wrap;gap:6px}
.ver-link{display:inline-block;font-size:12px;border:1.5px solid var(--line-strong);border-radius:999px;padding:2px 9px;background:var(--card);color:var(--ink);text-decoration:none;white-space:nowrap;box-shadow:1px 1px 0 rgba(23,34,15,.08)}
.ver-link:hover{border-color:var(--ink);background:var(--faint)}
.status-pill{display:inline-block;font-size:12px;border-radius:999px;padding:1px 9px;border:1.5px solid var(--line-strong);background:var(--paper);white-space:nowrap}
.status-pill.s-adopt{color:var(--moss-deep);border-color:rgba(78,106,28,.45);background:rgba(78,106,28,.12)}
.status-pill.s-shot{color:#6B4B04;border-color:rgba(232,176,46,.6);background:rgba(232,176,46,.18)}
.status-pill.s-reject{color:#8A3B1C;border-color:rgba(212,90,44,.45);background:rgba(212,90,44,.12)}
.inline-filters{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.inline-filters label{font-size:12.5px;color:var(--muted);display:inline-flex;align-items:center;gap:6px;white-space:nowrap;flex:0 0 auto}
.inline-filters input{flex:0 0 auto;width:300px;min-width:0;padding:7px 11px;font-size:13.5px}
.inline-filters select{font:inherit;font-size:13px;padding:6px 9px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink)}
.ledger-table table{min-width:1860px}
.ledger-table td.peer-cell{min-width:210px;max-width:280px;line-height:1.5;white-space:normal}
.ledger-table td.day-cell{min-width:150px;max-width:220px;line-height:1.5;white-space:normal}
.ledger-table td.tag-cell{min-width:200px;max-width:270px;white-space:normal;vertical-align:top}
.tag-chips{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:5px}
.tag-chip,.tag-edit{font:inherit;font-size:12px;border:1.5px solid var(--line-strong);border-radius:999px;padding:1px 8px;background:var(--paper);color:var(--ink);cursor:pointer;line-height:1.5}
.tag-chip:hover,.tag-edit:hover{border-color:var(--ink);background:var(--faint)}
.tag-edit{color:var(--moss-deep);border-style:dashed}
.tag-form{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:4px}
.tag-form[hidden]{display:none}
.tag-input{font:inherit;font-size:12px;padding:4px 7px;width:150px;border:1.5px solid var(--line-strong);border-radius:8px;background:var(--paper);color:var(--ink)}
.tag-save,.tag-cancel{font:inherit;font-size:11.5px;border:1.5px solid var(--line-strong);border-radius:8px;padding:3px 8px;background:var(--card);color:var(--ink);cursor:pointer}
.tag-save{background:var(--moss);border-color:var(--moss-deep);color:#fff}
.tag-msg{font-size:11.5px;color:var(--moss-deep);white-space:nowrap}
.quiet{font-size:12px;color:var(--muted)}
@media (max-width:680px){.metric-filters{gap:6px 10px}.metric-filters input{width:58px}.creation-table table{min-width:1400px}.ledger-table table{min-width:1760px}.inline-filters input{width:220px}.inline-filters{width:100%}}
"""

CREATION_STYLE = """
.creation-desk{--desk-line:rgba(23,34,15,.14);--desk-line-strong:rgba(23,34,15,.25);--desk-muted:#727866;--desk-card:#FBF8ED;--desk-night:#111B0C;max-width:1280px;margin:0 auto;padding:26px 30px 72px;color:var(--ink)}
.desk-mast{position:relative;isolation:isolate;overflow:hidden;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:24px;align-items:end;min-height:188px;padding:30px 32px 40px;color:var(--cream);background-color:var(--desk-night);background-image:radial-gradient(circle at 86% 16%,rgba(232,176,46,.22),transparent 24rem),linear-gradient(128deg,#10190B 0%,#1B2B12 68%,#273917 100%);border:1px solid rgba(232,176,46,.34);border-radius:24px;box-shadow:0 28px 60px -42px rgba(23,34,15,.72)}
.desk-mast::before{content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;opacity:.16;background-image:radial-gradient(rgba(244,239,223,.45) .65px,transparent .8px);background-size:26px 26px;mask-image:linear-gradient(90deg,transparent,black 55%,transparent)}
.desk-mast::after{content:"";position:absolute;right:-38px;top:-64px;z-index:-1;width:220px;height:220px;border:1px solid rgba(232,176,46,.24);border-radius:50%;box-shadow:0 0 0 38px rgba(232,176,46,.04),0 0 0 78px rgba(232,176,46,.025);pointer-events:none}
.desk-kicker{display:inline-flex;align-items:center;gap:9px;font:600 10.5px/1 var(--mono);letter-spacing:.16em;text-transform:uppercase;color:var(--gold-soft)}
.desk-kicker::before{content:"";width:24px;height:2px;border-radius:2px;background:var(--gold)}
.desk-mast h1{margin:12px 0 7px;color:var(--cream);font-size:clamp(34px,4vw,48px);line-height:1.04}
.desk-lede{margin:0;max-width:680px;color:rgba(253,248,233,.7);font-size:14.5px;line-height:1.75}
.desk-stat{min-width:150px;padding-left:24px;border-left:1px solid rgba(232,176,46,.28);display:grid;justify-items:end;align-content:end}
.desk-stat strong{font:400 56px/.9 var(--display);color:var(--gold);letter-spacing:-.02em}
.desk-stat span{margin-top:9px;font:600 10.5px/1 var(--mono);letter-spacing:.12em;color:rgba(253,248,233,.52)}
.desk-stat small{margin-top:4px;font-size:12px;color:rgba(253,248,233,.68)}
.desk-controls{position:relative;z-index:2;margin:-18px 20px 0;padding:14px 16px;display:flex;flex-direction:column;gap:11px;background:var(--desk-card);border:1px solid var(--desk-line);border-radius:18px;box-shadow:0 18px 40px -32px rgba(23,34,15,.58),0 2px 0 rgba(23,34,15,.04)}
.desk-controls-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.desk-search{position:relative;flex:1;min-width:220px}
.desk-search svg{position:absolute;left:14px;top:50%;width:16px;height:16px;transform:translateY(-50%);color:var(--desk-muted);pointer-events:none}
.desk-search input{width:100%;height:44px;padding:0 14px 0 40px;font-size:14px;border:1px solid var(--desk-line);border-radius:12px;background:#FFFDF7;color:var(--ink);transition:border-color .15s ease,box-shadow .15s ease}
.desk-search input::placeholder{color:#969986}
.desk-search input:focus{outline:0;border-color:rgba(78,106,28,.65);box-shadow:0 0 0 3px rgba(78,106,28,.11)}
.desk-count{font:500 11px/1.4 var(--mono);color:var(--desk-muted);letter-spacing:.02em;white-space:nowrap}
.desk-count b{color:var(--ink);font-weight:700}
.desk-select-wrap{display:inline-flex;align-items:center;gap:7px;font-size:12px;color:var(--desk-muted);white-space:nowrap}
.desk-select{height:38px;padding:0 30px 0 11px;border:1px solid var(--desk-line);border-radius:10px;background:#FFFDF7;color:var(--ink);font:600 12px/1 var(--mono)}
.desk-select:focus{outline:0;border-color:rgba(78,106,28,.65);box-shadow:0 0 0 3px rgba(78,106,28,.10)}
.desk-filter-details{border-top:1px solid var(--desk-line);padding-top:10px}
.desk-filter-details summary{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:8px;color:var(--moss-deep);font-size:12.5px;font-weight:700}
.desk-filter-details summary::-webkit-details-marker{display:none}
.desk-filter-details summary::after{content:"＋";display:grid;place-items:center;width:19px;height:19px;border:1px solid rgba(78,106,28,.35);border-radius:50%;font:700 11px/1 var(--mono)}
.desk-filter-details[open] summary::after{content:"−"}
.desk-metric-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:9px;margin-top:12px}
.desk-metric{padding:9px 10px;background:rgba(23,34,15,.035);border:1px solid rgba(23,34,15,.09);border-radius:12px}
.desk-metric label{display:block;margin-bottom:6px;font-size:10.5px;font-weight:700;letter-spacing:.05em;color:var(--desk-muted)}
.desk-metric-pair{display:flex;align-items:center;gap:4px}
.desk-metric input{width:100%;height:31px;min-width:0;padding:0 7px;font:500 11.5px/1 var(--mono);border:1px solid var(--desk-line);border-radius:8px;background:#FFFDF7;color:var(--ink)}
.desk-metric input:focus{outline:0;border-color:rgba(78,106,28,.65)}
.desk-metric-pair i{font-style:normal;color:#A0A391;font-size:10px}
.desk-section-head{display:flex;align-items:end;justify-content:space-between;gap:16px;margin:27px 4px 13px}
.desk-section-head h2{margin:0;font-size:22px;line-height:1.15}
.desk-section-head span{font:600 10px/1 var(--mono);letter-spacing:.1em;text-transform:uppercase;color:var(--desk-muted)}
.desk-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;align-items:stretch}
.desk-grid.desk-grid-wide{grid-template-columns:repeat(2,minmax(0,1fr))}
.desk-item{position:relative;display:flex;flex-direction:column;min-height:176px;padding:18px 19px 16px;background:rgba(251,248,237,.95);border:1px solid var(--desk-line);border-radius:18px;box-shadow:0 1px 0 rgba(23,34,15,.04);transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease}
.desk-item[data-href]{cursor:pointer}
.desk-item:hover{transform:translateY(-2px);border-color:rgba(78,106,28,.42);box-shadow:0 18px 34px -28px rgba(23,34,15,.48)}
.desk-item:focus-visible{outline:2px solid var(--jade);outline-offset:3px}
.desk-item[hidden]{display:none!important}
.desk-item-top{display:flex;align-items:center;justify-content:space-between;gap:12px}
.desk-index{display:inline-flex;align-items:center;height:25px;padding:0 8px;border:1px solid rgba(78,106,28,.25);border-radius:7px;background:rgba(78,106,28,.08);color:var(--moss-deep);font:700 10px/1 var(--mono);letter-spacing:.08em}
.desk-date{font:500 10.5px/1.4 var(--mono);color:var(--desk-muted);letter-spacing:.01em}
.desk-item h3{margin:16px 0 0;font-size:clamp(19px,1.55vw,22px);line-height:1.3;letter-spacing:0;color:var(--ink)}
.desk-item h3 a{color:inherit;text-decoration:none}
.desk-item h3 a:hover{color:var(--moss-deep)}
.desk-clamp-2{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.desk-clamp-3{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.desk-foot{margin-top:auto;padding-top:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;border-top:1px solid var(--desk-line)}
.desk-meta{display:inline-flex;align-items:center;gap:6px;min-width:0;color:var(--desk-muted);font-size:12px;line-height:1.4}
.desk-meta b{color:var(--ink-soft);font-weight:600}
.desk-open{display:inline-flex;align-items:center;gap:6px;flex:none;color:var(--moss-deep);font-size:12px;font-weight:700;text-decoration:none;white-space:nowrap}
.desk-open::after{content:"→";transition:transform .16s ease}
.desk-item:hover .desk-open::after{transform:translateX(3px)}
.desk-platform{display:inline-flex;align-items:center;gap:5px;height:24px;padding:0 9px;border-radius:999px;background:rgba(78,106,28,.10);border:1px solid rgba(78,106,28,.26);color:var(--moss-deep);font-size:11px;font-weight:700;white-space:nowrap}
.desk-platform.jade{background:rgba(43,122,114,.10);border-color:rgba(43,122,114,.25);color:#1B625C}
.desk-platform.gold{background:rgba(232,176,46,.16);border-color:rgba(232,176,46,.38);color:#6B4B04}
.desk-platform.ember{background:rgba(212,90,44,.10);border-color:rgba(212,90,44,.26);color:#8A3B1C}
.desk-avatar{width:44px;height:44px;flex:none;display:grid;place-items:center;border-radius:50%;background:var(--desk-night);border:1px solid rgba(232,176,46,.45);color:var(--gold);font:400 22px/1 var(--display);box-shadow:inset 0 0 0 3px rgba(232,176,46,.06)}
.account-head{display:flex;align-items:center;gap:12px}
.account-head h3{margin:0;font-size:24px}
.account-head .desk-platform{margin-top:5px}
.account-count{margin-left:auto;align-self:flex-start;font:600 10.5px/1.4 var(--mono);color:var(--moss-deep);white-space:nowrap}
.account-body{display:grid;gap:15px;margin-top:20px}
.account-brief>span,.desk-detail-label{display:block;margin-bottom:4px;font:600 9.5px/1 var(--mono);letter-spacing:.11em;text-transform:uppercase;color:var(--desk-muted)}
.account-brief p{margin:0;color:var(--ink-soft);font-size:13px;line-height:1.65}
.video-head{display:flex;align-items:center;justify-content:space-between;gap:10px}
.video-head h3{margin:0;font-size:24px;line-height:1.25}
.video-author{display:flex;align-items:center;gap:9px;margin-top:14px;min-width:0}
.mini-avatar{width:28px;height:28px;flex:none;display:grid;place-items:center;border-radius:50%;background:var(--desk-night);color:var(--gold);font:400 14px/1 var(--display)}
.video-author b{font-size:13px;color:var(--ink-soft);white-space:nowrap}
.video-source{margin-left:auto;font-size:11.5px;font-weight:700;color:var(--moss-deep);text-decoration:none;white-space:nowrap}
.video-source:hover{text-decoration:underline}
.video-viewpoint{margin:17px 0 0;color:var(--ink-soft);font-size:13.5px;line-height:1.72}
.video-opening{margin:13px 0 0;padding:9px 11px;border-left:2px solid var(--gold);background:rgba(232,176,46,.07);color:#47513A;font-size:12px;line-height:1.58}
.video-opening b{font-weight:700;color:var(--ink)}
.video-metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin-top:18px}
.video-metrics div{min-width:0;padding:9px 7px;border-radius:10px;background:rgba(23,34,15,.035)}
.video-metrics span{display:block;margin-bottom:2px;color:var(--desk-muted);font-size:9.5px;line-height:1.2}
.video-metrics strong{display:block;overflow:hidden;text-overflow:ellipsis;color:var(--ink);font:700 12px/1.25 var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.video-metrics strong.is-missing,.ledger-metrics strong.is-missing{color:#A5A896;font-weight:500}
.desk-tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:12px}
.desk-tag{padding:2px 7px;border:1px solid rgba(23,34,15,.12);border-radius:6px;background:rgba(23,34,15,.035);color:var(--desk-muted);font:500 10px/1.5 var(--mono)}
.topic-status{display:inline-flex;align-items:center;height:25px;padding:0 9px;border-radius:999px;border:1px solid var(--desk-line);color:var(--ink-soft);font-size:11px;font-weight:700;white-space:nowrap}
.topic-status.s-adopt{color:var(--moss-deep);border-color:rgba(78,106,28,.35);background:rgba(78,106,28,.09)}
.topic-status.s-shot{color:#6B4B04;border-color:rgba(232,176,46,.48);background:rgba(232,176,46,.14)}
.topic-status.s-reject{color:#8A3B1C;border-color:rgba(212,90,44,.38);background:rgba(212,90,44,.10)}
.topic-copy{display:grid;gap:11px;margin-top:16px}
.topic-copy p{margin:0;color:var(--ink-soft);font-size:13px;line-height:1.62}
.topic-copy p b{display:inline;margin-right:6px;color:var(--ink);font-size:11px}
.topic-links{display:flex;flex-wrap:wrap;gap:6px 12px;margin-top:15px}
.topic-links a,.topic-links span{font-size:11.5px;color:var(--desk-muted)}
.topic-links a{color:var(--moss-deep);font-weight:700;text-decoration:none}
.topic-links a:hover{text-decoration:underline}
.desk-foot .desk-meta{flex-wrap:wrap}
.desk-foot .desk-meta a{color:var(--moss-deep);font-weight:700;text-decoration:none}
.desk-foot .desk-meta a:hover{text-decoration:underline}
.desk-version-links{display:flex;flex-wrap:wrap;gap:5px;margin-top:10px}
.desk-version{display:inline-flex;align-items:center;height:23px;padding:0 8px;border:1px solid var(--desk-line);border-radius:7px;background:#FFFDF7;color:var(--moss-deep);font:600 10px/1 var(--mono);text-decoration:none}
.desk-version:hover{border-color:rgba(78,106,28,.45);background:rgba(78,106,28,.06)}
.desk-filter-empty{display:none;margin-top:16px;padding:24px;text-align:center;border:1px dashed var(--desk-line-strong);border-radius:16px;background:rgba(251,248,237,.6);color:var(--desk-muted);font-size:13px}
.desk-empty{display:grid;grid-template-columns:74px minmax(0,1fr) minmax(230px,.55fr);gap:26px;align-items:start;margin-top:24px;padding:30px 32px;background:var(--desk-card);border:1px solid var(--desk-line);border-radius:22px;box-shadow:0 18px 40px -36px rgba(23,34,15,.42)}
.desk-empty-number{font:400 64px/.9 var(--display);color:rgba(78,106,28,.2)}
.desk-empty h2{margin:7px 0 8px;font-size:30px;line-height:1.15}
.desk-empty p{margin:0;max-width:36em;color:var(--desk-muted);font-size:14px;line-height:1.72}
.desk-prompt{display:inline-flex;align-items:center;gap:9px;margin-top:18px;padding:9px 13px;border-radius:11px;background:var(--ink);color:var(--cream);font-size:12.5px;box-shadow:2px 2px 0 rgba(23,34,15,.12)}
.desk-prompt::before{content:"说";display:grid;place-items:center;width:20px;height:20px;border-radius:6px;background:var(--gold);color:var(--ink);font:700 10px/1 var(--mono)}
.desk-steps{padding-left:25px;border-left:1px solid var(--desk-line)}
.desk-steps strong{display:block;font:600 10px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:var(--moss-deep)}
.desk-steps ol{list-style:none;counter-reset:desk-step;margin:13px 0 0;padding:0;display:grid;gap:11px}
.desk-steps li{counter-increment:desk-step;position:relative;padding-left:30px;color:var(--ink-soft);font-size:12.5px;line-height:1.55}
.desk-steps li::before{content:counter(desk-step,decimal-leading-zero);position:absolute;left:0;top:1px;font:700 9.5px/1 var(--mono);color:var(--moss-deep)}
.ledger-card h3{font-size:23px}
.ledger-metrics{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:6px;margin-top:17px}
.ledger-metrics div{min-width:0;padding:9px 7px;border-radius:10px;background:rgba(23,34,15,.035)}
.ledger-metrics span{display:block;margin-bottom:2px;color:var(--desk-muted);font-size:9.5px}
.ledger-metrics strong{display:block;overflow:hidden;text-overflow:ellipsis;font:700 12px/1.25 var(--mono);white-space:nowrap}
.ledger-notes{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:16px}
.ledger-note{padding-left:11px;border-left:2px solid rgba(78,106,28,.28)}
.ledger-note span{display:block;margin-bottom:3px;color:var(--desk-muted);font:600 9.5px/1 var(--mono);letter-spacing:.08em}
.ledger-note p{margin:0;color:var(--ink-soft);font-size:12px;line-height:1.55}
.tag-chips{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:7px}
.tag-chip,.tag-edit{font:inherit;font-size:11px;line-height:1.45;padding:2px 8px;border:1px solid var(--desk-line);border-radius:999px;background:#FFFDF7;color:var(--ink-soft);box-shadow:none;cursor:pointer}
.tag-chip:hover,.tag-edit:hover{border-color:rgba(78,106,28,.42);background:rgba(78,106,28,.06);transform:none}
.tag-edit{color:var(--moss-deep);border-style:dashed}
.tag-form{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:4px}
.tag-form[hidden]{display:none}
.tag-input{font:inherit;font-size:11.5px;padding:4px 7px;width:150px;border:1px solid var(--desk-line);border-radius:8px;background:#FFFDF7;color:var(--ink)}
.tag-save,.tag-cancel{font:inherit;font-size:10.5px;border:1px solid var(--desk-line);border-radius:8px;padding:3px 8px;background:#FFFDF7;color:var(--ink);box-shadow:none}
.tag-save{background:var(--moss);border-color:var(--moss-deep);color:#fff}
.tag-msg{font-size:10.5px;color:var(--moss-deep)}
.quiet{font-size:11.5px;color:var(--desk-muted)}
.desk-ago{display:block;margin-top:2px;font-size:10px;color:var(--desk-muted)}
@media (max-width:1100px){.desk-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.desk-metric-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:820px){.creation-desk{padding:20px 20px 58px}.desk-mast{padding:27px 26px 38px}.desk-grid.desk-grid-wide{grid-template-columns:1fr}.desk-empty{grid-template-columns:58px minmax(0,1fr)}.desk-steps{grid-column:1/-1;padding:18px 0 0;border-left:0;border-top:1px solid var(--desk-line)}.desk-empty-number{font-size:52px}}
@media (max-width:640px){.creation-desk{padding:16px 14px 52px}.desk-mast{grid-template-columns:1fr;min-height:0;padding:26px 22px 34px}.desk-stat{min-width:0;padding:16px 0 0;border-left:0;border-top:1px solid rgba(232,176,46,.25);justify-items:start}.desk-stat strong{font-size:42px}.desk-controls{margin:-14px 8px 0;padding:12px}.desk-grid{grid-template-columns:1fr}.desk-metric-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.desk-empty{grid-template-columns:1fr;padding:24px 22px}.desk-empty-number{display:none}.video-metrics{grid-template-columns:repeat(3,minmax(0,1fr))}.ledger-metrics{grid-template-columns:repeat(3,minmax(0,1fr))}.ledger-notes{grid-template-columns:1fr}.desk-section-head span{display:none}.desk-search{min-width:100%}}
@media (prefers-reduced-motion:reduce){.desk-item,.desk-open::after,.desk-search input{transition:none}.desk-item:hover{transform:none}}
"""

DESK_SCRIPT = """(function () {
  var cards = Array.prototype.slice.call(document.querySelectorAll("[data-desk-card]"));
  var q = document.getElementById("desk-q");
  var shown = document.getElementById("desk-shown");
  var empty = document.getElementById("desk-empty");
  var selects = Array.prototype.slice.call(document.querySelectorAll("[data-desk-select]"));
  var metrics = Array.prototype.slice.call(document.querySelectorAll("[data-desk-metric]"));
  function monthsSince(iso) {
    var match = /^(\\d{4})-(\\d{2})-(\\d{2})/.exec(iso || "");
    if (!match) { return ""; }
    var now = new Date();
    var months = (now.getFullYear() - Number(match[1])) * 12 + (now.getMonth() + 1 - Number(match[2]));
    if (now.getDate() < Number(match[3])) { months -= 1; }
    if (months < 0) { months = 0; }
    return "距今 " + months + " 个月";
  }
  Array.prototype.forEach.call(document.querySelectorAll(".desk-ago[data-date]"), function (node) {
    var text = monthsSince(node.getAttribute("data-date") || "");
    if (text) { node.textContent = text; } else { node.style.display = "none"; }
  });
  function numeric(field) {
    var raw = String(field.value || "").trim();
    if (!raw) { return null; }
    var value = Number(raw.replace(/,/g, ""));
    return isFinite(value) ? value : null;
  }
  function apply() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var terms = needle ? needle.split(/\\s+/) : [];
    var lim = {};
    metrics.forEach(function (field) {
      var key = field.getAttribute("data-key") || "";
      var side = field.getAttribute("data-bound") || "";
      if (!key || !side) { return; }
      if (!lim[key]) { lim[key] = { min: null, max: null }; }
      lim[key][side] = numeric(field);
    });
    var visible = 0;
    cards.forEach(function (card) {
      var hay = String(card.getAttribute("data-search") || "").toLowerCase();
      var ok = terms.every(function (term) { return hay.indexOf(term) >= 0; });
      selects.forEach(function (select) {
        var key = select.getAttribute("data-key") || "";
        var wanted = String(select.value || "");
        if (ok && wanted && key && String(card.getAttribute("data-" + key) || "") !== wanted) { ok = false; }
      });
      if (ok) {
        Object.keys(lim).forEach(function (key) {
          if (!ok) { return; }
          var low = lim[key].min;
          var high = lim[key].max;
          if (low === null && high === null) { return; }
          var raw = String(card.getAttribute("data-" + key) || "");
          var value = raw === "" ? NaN : Number(raw);
          if (!isFinite(value) || (low !== null && value < low) || (high !== null && value > high)) { ok = false; }
        });
      }
      card.hidden = !ok;
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "block" : "none"; }
  }
  if (q) { q.addEventListener("input", apply); }
  selects.forEach(function (select) { select.addEventListener("change", apply); });
  metrics.forEach(function (field) { field.addEventListener("input", apply); });
  cards.forEach(function (card) {
    function go(event) {
      if (event.target && event.target.closest && event.target.closest("a,input,button,select,label,textarea,form")) { return; }
      var href = card.getAttribute("data-href");
      if (href) { window.location.href = href; }
    }
    card.addEventListener("click", go);
    card.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); go(event); }
    });
  });
  apply();
})();
"""

VIDEO_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#rows tr"));
  var tbody = document.getElementById("rows");
  var q = document.getElementById("q");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  var metrics = ["plays", "likes", "collects", "shares", "comments", "ratio"];
  var headers = Array.prototype.slice.call(document.querySelectorAll("th[data-key]"));
  var sortState = { key: "", dir: 1 };

  function monthsSince(iso) {
    var match = /^(\\d{4})-(\\d{2})-(\\d{2})/.exec(iso || "");
    if (!match) { return ""; }
    var now = new Date();
    var months = (now.getFullYear() - Number(match[1])) * 12 + (now.getMonth() + 1 - Number(match[2]));
    if (now.getDate() < Number(match[3])) { months -= 1; }
    if (months < 0) { months = 0; }
    return "至今 " + months + " 个月";
  }

  Array.prototype.forEach.call(document.querySelectorAll(".ago[data-date]"), function (node) {
    var text = monthsSince(node.getAttribute("data-date") || "");
    if (text) { node.textContent = text; } else { node.style.display = "none"; }
  });

  function bound(id) {
    var field = document.getElementById(id);
    if (!field) { return null; }
    var raw = String(field.value || "").trim();
    if (!raw) { return null; }
    var value = Number(raw.replace(/,/g, ""));
    return isFinite(value) ? value : null;
  }

  function applyFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var terms = needle ? needle.split(/\\s+/) : [];
    var bounds = {};
    metrics.forEach(function (key) {
      bounds[key] = [bound("min-" + key), bound("max-" + key)];
    });
    var visible = 0;
    rows.forEach(function (row) {
      var hay = (String(row.getAttribute("data-search") || "") + " " + String(row.getAttribute("data-tags") || "")).toLowerCase();
      var ok = terms.every(function (term) { return hay.indexOf(term) >= 0; });
      if (ok) {
        for (var i = 0; i < metrics.length; i++) {
          var key = metrics[i];
          var low = bounds[key][0];
          var high = bounds[key][1];
          if (low === null && high === null) { continue; }
          var raw = String(row.getAttribute("data-" + key) || "");
          if (raw === "") { ok = false; break; }
          var value = Number(raw);
          if (!isFinite(value)) { ok = false; break; }
          if (low !== null && value < low) { ok = false; break; }
          if (high !== null && value > high) { ok = false; break; }
        }
      }
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }

  function sortRows(key, kind) {
    var dir = sortState.key === key ? -sortState.dir : 1;
    sortState = { key: key, dir: dir };
    rows.sort(function (a, b) {
      var av = String(a.getAttribute("data-" + key) || "");
      var bv = String(b.getAttribute("data-" + key) || "");
      if (av === "" && bv === "") { return 0; }
      if (av === "") { return 1; }
      if (bv === "") { return -1; }
      if (kind === "num") {
        return (Number(av) - Number(bv)) * dir;
      }
      if (kind === "date") {
        if (av === bv) { return 0; }
        return (av < bv ? -1 : 1) * dir;
      }
      return av.localeCompare(bv, "zh-CN") * dir;
    });
    rows.forEach(function (row) { tbody.appendChild(row); });
    headers.forEach(function (th) {
      var arrow = th.querySelector(".arrow");
      if (!arrow) { return; }
      if (th.getAttribute("data-key") === key) {
        th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
        arrow.textContent = dir > 0 ? "▲" : "▼";
      } else {
        th.setAttribute("aria-sort", "none");
        arrow.textContent = "";
      }
    });
  }

  if (q) { q.addEventListener("input", applyFilters); }
  metrics.forEach(function (key) {
    ["min-", "max-"].forEach(function (prefix) {
      var field = document.getElementById(prefix + key);
      if (field) { field.addEventListener("input", applyFilters); }
    });
  });
  headers.forEach(function (th) {
    th.addEventListener("click", function () {
      sortRows(String(th.getAttribute("data-key") || ""), String(th.getAttribute("data-kind") || "text"));
    });
  });
  rows.forEach(function (row) {
    row.addEventListener("click", function (event) {
      if (event.target && event.target.closest && event.target.closest("a,input,button,select,label")) { return; }
      var href = row.getAttribute("data-href");
      if (href) { window.location.href = href; }
    });
    row.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") { return; }
      var href = row.getAttribute("data-href");
      if (href) { window.location.href = href; }
    });
  });
})();
"""


@dataclass(frozen=True)
class AccountRecord:
    relpath: str
    author: str
    platform: str
    count: int
    recent: str
    positioning: str
    mainline: str
    hooks: str
    structure: str
    report: str = ""
    diagnosis: str = ""
    account_url: str = ""


@dataclass(frozen=True)
class VideoRecord:
    relpath: str
    title: str
    author: str
    platform: str
    link: str
    published: str
    published_iso: str
    metrics_text: dict[str, str]
    metrics_number: dict[str, str]
    track: str
    viewpoint: str
    opening: str
    quotes: str
    cases: str
    famous: str
    tags: str
    report: str
    date_key: str
    search: str


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _clean(value: object) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _missing(value: object) -> str:
    text = _clean(value)
    return text if text and text != "未获取" else "未获取"


def _metric_number(text: str) -> str:
    """把 1,200 / 1.2万 / 12k 这样的公开数字规整成纯数字；认不得的留空，不估算。"""
    raw = text.strip().replace(",", "").replace("，", "")
    if not raw or raw == "未获取":
        return ""
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(万|亿|w|k)?$", raw, re.I)
    if not match:
        return ""
    value = float(match.group(1))
    unit = (match.group(2) or "").lower()
    if unit in ("万", "w"):
        value *= 10000
    elif unit == "亿":
        value *= 100000000
    elif unit == "k":
        value *= 1000
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _iso_date(text: str) -> str:
    match = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text.strip())
    if not match:
        return ""
    return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _artifact_href(path: str) -> str:
    text = path.strip()
    if not text or text == "未获取":
        return ""
    if text.startswith("/d/"):
        return text
    if text.startswith("deliverables/"):
        rest = text[len("deliverables/") :]
    else:
        return ""
    parts = [part for part in rest.split("/") if part]
    if len(parts) < 2 or any(part in (".", "..") for part in parts):
        return ""
    return "/d/" + brainview.encode_path("/".join(parts))


def _body_value(body: str, key: str) -> str:
    for line in body.splitlines():
        match = re.match(rf"^\s*-\s*{re.escape(key)}\s*[：:]\s*(.+)$", line)
        if match:
            return match.group(1).strip()
    return ""


def _fields_of(detail: Mapping[str, object]) -> dict[str, str]:
    raw = detail.get("字段")
    if not isinstance(raw, Mapping):
        return {}
    return {str(key): _clean(value) for key, value in raw.items()}


def _load(home: Path) -> tuple[list[AccountRecord], list[VideoRecord]]:
    try:
        pages = brainview.list_pages(home, "duibiao")
    except brainview.BrainViewError:
        return [], []
    raw_accounts: list[tuple[str, dict[str, str], str]] = []
    raw_videos: list[tuple[str, dict[str, str]]] = []
    for record in pages:
        relpath = _clean(record.get("文件"))
        if not relpath:
            continue
        try:
            detail = brainview.read_page(home, "duibiao", relpath)
        except brainview.BrainViewError:
            continue
        fields = _fields_of(detail)
        if fields.get("占位") == "是":
            continue
        kind = fields.get("页面", "")
        name = relpath.rsplit("/", 1)[-1]
        if kind == "对标账号" or (not kind and name.startswith("账号-")):
            body = detail.get("正文")
            raw_accounts.append((relpath, fields, body if isinstance(body, str) else ""))
        elif kind == "对标视频" or (not kind and name.startswith("视频-")):
            raw_videos.append((relpath, fields))

    videos: list[VideoRecord] = []
    for relpath, fields in raw_videos:
        title = _clean(fields.get("标题")) or relpath.rsplit("/", 1)[-1].removesuffix(".md")
        author = _missing(fields.get("作者"))
        platform_key = _clean(fields.get("平台"))
        platform = _clean(fields.get("平台名")) or PLATFORM_LABELS.get(platform_key, platform_key or "未获取")
        link = _missing(fields.get("原视频链接") or fields.get("来源链接"))
        published = _missing(fields.get("发布日期"))
        published_iso = _iso_date(published)
        metrics_text: dict[str, str] = {}
        metrics_number: dict[str, str] = {}
        for key, label in VIDEO_METRICS:
            text = _missing(fields.get(label))
            metrics_text[key] = text
            metrics_number[key] = _metric_number(text)
        track = _missing(fields.get("赛道"))
        viewpoint = _missing(fields.get("核心观点"))
        opening = _missing(fields.get("开头第一句话"))
        quotes = _missing(fields.get("金句"))
        cases = _missing(fields.get("使用案例"))
        famous = _missing(fields.get("名人名言"))
        tags = _missing(fields.get("标签"))
        report = _artifact_href(fields.get("报告", ""))
        date_key = _clean(fields.get("拆解日期")) or _clean(fields.get("更新"))
        search = " ".join(
            [title, author, platform, link, track, viewpoint, opening, quotes, cases, famous, tags, metrics_text.get("plays", "")]
        ).lower()
        videos.append(
            VideoRecord(
                relpath=relpath,
                title=title,
                author=author,
                platform=platform,
                link=link,
                published=published,
                published_iso=published_iso,
                metrics_text=metrics_text,
                metrics_number=metrics_number,
                track=track,
                viewpoint=viewpoint,
                opening=opening,
                quotes=quotes,
                cases=cases,
                famous=famous,
                tags=tags,
                report=report,
                date_key=date_key,
                search=search,
            )
        )
    videos.sort(key=lambda item: (item.date_key, item.title), reverse=True)

    accounts: list[AccountRecord] = []
    for relpath, fields, body in raw_accounts:
        author = _missing(fields.get("作者"))
        platform_key = _clean(fields.get("平台"))
        platform = _clean(fields.get("平台名")) or PLATFORM_LABELS.get(platform_key, platform_key or "未获取")
        matching = [video for video in videos if _video_matches(video, author, platform_key, platform)]
        try:
            recorded = int(fields.get("拆解视频数", ""))
        except ValueError:
            recorded = 0
        count = len(matching) if matching else recorded
        recent = _clean(fields.get("最近拆解")) or max((video.date_key for video in matching), default="")
        positioning = _missing(fields.get("定位") or _body_value(body, "定位"))
        mainline = _missing(fields.get("内容主线") or _body_value(body, "内容主线"))
        hooks = _missing(fields.get("钩子习惯") or _body_value(body, "钩子习惯"))
        structure = _missing(fields.get("结构习惯") or _body_value(body, "结构习惯"))
        report = _artifact_href(fields.get("报告", ""))
        diagnosis = _clean(fields.get("完整度"))
        account_url = _clean(fields.get("账号链接"))
        accounts.append(
            AccountRecord(
                relpath=relpath,
                author=author,
                platform=platform,
                count=count,
                recent=recent or "未获取",
                positioning=positioning,
                mainline=mainline,
                hooks=hooks,
                structure=structure,
                report=report,
                diagnosis=diagnosis,
                account_url="" if account_url == "未获取" else account_url,
            )
        )
    accounts.sort(key=lambda item: (item.recent, item.author), reverse=True)
    return accounts, videos


def _video_matches(video: VideoRecord, author: str, platform_key: str, platform: str) -> bool:
    if video.author != author:
        return False
    return not platform_key or _platform_family(video.platform) == _platform_family(platform or platform_key)


def _platform_family(value: str) -> str:
    """把同一平台的旧称和显示名归到一组；只用于关联，不改变展示文字。"""
    text = str(value or "").strip().lower()
    if text in ("shipinhao", "wechat_channels", "wxchannels") or "视频号" in text:
        return "shipinhao"
    if text in ("xiaohongshu", "xhs") or "红书" in text:
        return "xiaohongshu"
    if text in ("douyin", "dy") or "抖音" in text:
        return "douyin"
    return text


def _shell(title: str, body: str, script: str = "") -> str:
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(title)}</title>",
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<style>{theme.css(False)}{brainview.STYLE}{CREATION_STYLE}</style>",
        "</head>",
        "<body>",
        body,
    ]
    if script:
        parts.append(f"<script>{script}</script>")
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


SEARCH_ICON = (
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">'
    '<circle cx="8.5" cy="8.5" r="5.25" stroke="currentColor" stroke-width="1.6"/>'
    '<path d="M12.5 12.5L17 17" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
    "</svg>"
)


def _desk_mast(title: str, lede: str, count: int, unit: str) -> str:
    return (
        '<header class="desk-mast">'
        '<div><span class="desk-kicker">创作台 / Make Money Buddy</span>'
        f"<h1>{_e(title)}</h1><p class=\"desk-lede\">{_e(lede)}</p></div>"
        f'<div class="desk-stat"><strong>{count}</strong><span>IN THIS LIBRARY</span><small>{_e(unit)}</small></div>'
        "</header>"
    )


def _desk_search(placeholder: str, shown: int, total: int, unit: str = "条") -> str:
    return (
        '<div class="desk-controls">'
        '<div class="desk-controls-row">'
        f'<label class="desk-search">{SEARCH_ICON}'
        f'<input id="desk-q" type="search" placeholder="{_e(placeholder)}" aria-label="{_e(placeholder)}"></label>'
        f'<span class="desk-count">显示 <b id="desk-shown">{shown}</b> / {total} {_e(unit)}</span>'
        "</div>"
        "</div>"
    )


def _desk_empty(title: str, lede: str, prompt: str, steps: tuple[str, ...]) -> str:
    items = "".join(f"<li>{_e(step)}</li>" for step in steps)
    return (
        '<section class="desk-empty">'
        '<div class="desk-empty-number">01</div>'
        '<div><span class="desk-kicker">开始第一项</span>'
        f"<h2>{_e(title)}</h2><p>{_e(lede)}</p>"
        f'<div class="desk-prompt">{_e(prompt)}</div></div>'
        '<aside class="desk-steps"><strong>从这里开始</strong>'
        f"<ol>{items}</ol></aside>"
        "</section>"
    )


def _desk_metric_filter(metrics: tuple[tuple[str, str], ...], label: str = "按互动数据筛选") -> str:
    groups: list[str] = []
    for key, name in metrics:
        groups.append(
            '<div class="desk-metric">'
            f"<label>{_e(name)}</label>"
            '<div class="desk-metric-pair">'
            f'<input type="number" min="0" inputmode="numeric" placeholder="最小" aria-label="{_e(name)}最小值" '
            f'data-desk-metric data-key="{_e(key)}" data-bound="min">'
            "<i>—</i>"
            f'<input type="number" min="0" inputmode="numeric" placeholder="最大" aria-label="{_e(name)}最大值" '
            f'data-desk-metric data-key="{_e(key)}" data-bound="max">'
            "</div></div>"
        )
    return (
        f'<details class="desk-filter-details"><summary>{_e(label)} <span class="desk-meta">· {len(metrics)} 项</span></summary>'
        f'<div class="desk-metric-grid">{"".join(groups)}</div></details>'
    )


def _initial(name: str) -> str:
    clean = _clean(name)
    return clean[:1].upper() if clean else "·"


def _usable(value: object) -> str:
    text = _clean(value)
    return "" if text in ("", "未获取", "—", "-") else text


def _platform_class(platform: str) -> str:
    if "微信" in platform or "视频号" in platform:
        return "leaf"
    if "红书" in platform:
        return "ember"
    if "抖音" in platform:
        return "jade"
    return ""


def menu_items(home: Path) -> list[dict[str, object]]:
    """创作台二级固定摆齐；没有数据时由页面说明下一步，不让功能入口凭空消失。"""
    accounts, videos = _load(home)
    topics, _ = _load_topics(home)
    ledger, _ = _load_ledger(home)
    scripts, _ = _load_scripts(home)
    return [
        {
            "标题": "对标账号",
            "说明": f"{len(accounts)} 个账号" if accounts else "还没有，拆解后会放进来",
            "地址": "/chuangzuotai/duibiao-zhanghao",
            "条数": len(accounts),
        },
        {
            "标题": "对标视频",
            "说明": f"{len(videos)} 条视频" if videos else "还没有，拆解后会放进来",
            "地址": "/chuangzuotai/duibiao-shipin",
            "条数": len(videos),
        },
        {
            "标题": "选题",
            "说明": f"{len(topics)} 条选题" if topics else "还没有，生成后会放进来",
            "地址": "/chuangzuotai/xuanti",
            "条数": len(topics),
        },
        {
            "标题": "复盘",
            "说明": f"{len(ledger)} 条台账" if ledger else "还没有，录入后会放进来",
            "地址": "/chuangzuotai/fupan",
            "条数": len(ledger),
        },
        {
            "标题": "逐字稿",
            "说明": f"{len(scripts)} 份逐字稿" if scripts else "还没有，可导入已有原稿",
            "地址": "/chuangzuotai/zhuizigao",
            "条数": len(scripts),
        },
    ]


def _render_accounts_legacy(home: Path) -> str:
    accounts, _ = _load(home)
    head = '<div class="head"><h1>对标账号</h1><span class="crumb">创作台</span></div>'
    if not accounts:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有对标账号</h2>'
            "<p>在对话里说「拆解这条视频」并贴链接，拆完会在这里出现。</p></div></div>"
        )
        return _shell("对标账号 · MMB 工作台", body)
    rows: list[str] = []
    for account in accounts:
        href = f"/brain/page/duibiao/{brainview.encode_path(account.relpath)}"
        rows.append(
            "<tr>"
            f'<td class="title"><a href="{_e(href)}">{_e(account.author)}</a></td>'
            f"<td>{_e(account.platform)}</td>"
            f"<td>{account.count}</td>"
            f"<td>{_e(account.recent)}</td>"
            f"<td>{_e(account.positioning)}</td>"
            f"<td>{_e(account.mainline)}</td>"
            f"<td>{_e(account.hooks)}<span class=\"sub\">{_e(account.structure)}</span></td>"
            "</tr>"
        )
    table = (
        '<div class="table-wrap account-table"><table><thead><tr>'
        "<th>作者</th><th>平台</th><th>拆解数</th><th>最近拆解</th><th>定位</th><th>内容主线</th><th>钩子与结构习惯</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(accounts)}</b> 个账号。</p>{table}</div>'
    )
    return _shell("对标账号 · MMB 工作台", body)


def render_accounts(home: Path) -> str:
    accounts, _ = _load(home)
    mast = _desk_mast(
        "对标账号",
        "每条对标视频的作者，都会归成一个账号。先看账号的内容主线，再回到它下面的视频和拆解报告。",
        len(accounts),
        "个对标账号",
    )
    if not accounts:
        body = (
            f'<div class="creation-desk">{mast}'
            + _desk_empty(
                "还没有对标账号",
                "拆解一条对标视频后，系统会按视频作者自动建立对应账号；同一个作者的几条视频会归在一起。",
                "拆解这条视频：粘贴分享链接",
                ("贴一条想研究的对标视频链接", "系统拆完视频后自动识别作者", "视频和作者账号一起出现在这里"),
            )
            + "</div>"
        )
        return _shell("对标账号 · MMB 工作台", body)
    cards: list[str] = []
    for account in accounts:
        href = f"/brain/page/duibiao/{brainview.encode_path(account.relpath)}"
        briefs: list[str] = []
        positioning = _usable(account.positioning)
        mainline = _usable(account.mainline)
        hooks = _usable(account.hooks)
        if positioning:
            briefs.append(
                '<div class="account-brief"><span>账号定位</span>'
                f'<p class="desk-clamp-2">{_e(positioning)}</p></div>'
            )
        if mainline:
            briefs.append(
                '<div class="account-brief"><span>内容主线</span>'
                f'<p class="desk-clamp-2">{_e(mainline)}</p></div>'
            )
        if hooks:
            briefs.append(
                '<div class="account-brief"><span>钩子习惯</span>'
                f'<p class="desk-clamp-2">{_e(hooks)}</p></div>'
            )
        if account.diagnosis:
            briefs.append(
                '<div class="account-brief"><span>诊断完整度</span>'
                f'<p class="desk-clamp-2">{_e(account.diagnosis)}</p></div>'
            )
        cards.append(
            '<article class="desk-item">'
            '<div class="account-head">'
            f'<span class="desk-avatar" aria-hidden="true">{_e(_initial(account.author))}</span>'
            f'<div><h3><a href="{_e(href)}">{_e(account.author)}</a></h3>'
            f'<span class="desk-platform {_platform_class(account.platform)}">{_e(account.platform)}</span></div>'
            f'<span class="account-count">{account.count} 条视频</span>'
            "</div>"
            '<div class="account-body">'
            + "".join(briefs)
            + '<div class="account-brief"><span>最近拆解</span>'
            + f'<p class="desk-clamp-2">{_e(account.recent)}</p></div>'
            + "</div>"
            + '<div class="desk-foot">'
            + f'<span class="desk-meta">已拆 <b>{account.count}</b> 条视频'
            + (
                f' · <a href="{_e(account.report)}">诊断报告</a>'
                if account.report
                else ""
            )
            + "</span>"
            + f'<a class="desk-open" href="{_e(href)}">查看账号档案</a>'
            + "</div></article>"
        )
    body = (
        f'<div class="creation-desk">{mast}'
        '<div class="desk-section-head"><h2>账号档案</h2><span>按最近拆解排序</span></div>'
        f'<div class="desk-grid desk-grid-wide">{"".join(cards)}</div></div>'
    )
    return _shell("对标账号 · MMB 工作台", body)


def _video_row(video: VideoRecord) -> str:
    title_html = _e(video.title)
    if video.report:
        title_html = f'<a href="{_e(video.report)}">{title_html}</a>'
    else:
        title_html = f"<span>{title_html}</span>"
    link_html = _e(video.link)
    if video.link.startswith(("http://", "https://")):
        link_html = f'<a href="{_e(video.link)}" target="_blank" rel="noopener" title="{_e(video.link)}">{_e(video.link)}</a>'
    published_html = _e(video.published)
    if video.published_iso:
        ago = f'<span class="ago" data-date="{_e(video.published_iso)}"></span>'
        published_html = f'<span class="date-main">{_e(video.published)}</span>{ago}'
    cells = [
        f'<td class="title">{title_html}<span class="sub">{_e(video.platform)}</span></td>',
        f'<td class="link">{link_html}</td>',
        f'<td class="author">{_e(video.author)}</td>',
        f'<td class="num">{_e(video.metrics_text["likes"])}</td>',
        f'<td class="num">{_e(video.metrics_text["collects"])}</td>',
        f'<td class="num">{_e(video.metrics_text["shares"])}</td>',
        f'<td class="num">{_e(video.metrics_text["comments"])}</td>',
        f'<td class="date">{published_html}</td>',
        f"<td>{_e(video.track)}</td>",
        f"<td>{_e(video.viewpoint)}</td>",
        f"<td>{_e(video.opening)}</td>",
        f'<td class="cell-wrap">{_e(video.quotes)}</td>',
        f'<td class="cell-wrap">{_e(video.cases)}</td>',
        f'<td class="cell-wrap">{_e(video.famous)}</td>',
        f"<td>{_e(video.tags)}</td>",
    ]
    attrs = {
        "data-href": video.report,
        "data-search": video.search,
        "data-title": video.title,
        "data-link": video.link,
        "data-author": video.author,
        "data-likes": video.metrics_number["likes"],
        "data-collects": video.metrics_number["collects"],
        "data-shares": video.metrics_number["shares"],
        "data-comments": video.metrics_number["comments"],
        "data-plays": video.metrics_number["plays"],
        "data-published": video.published_iso,
        "data-track": video.track,
        "data-viewpoint": video.viewpoint,
        "data-opening": video.opening,
        "data-quotes": video.quotes,
        "data-cases": video.cases,
        "data-famous": video.famous,
        "data-tags": video.tags,
    }
    attr_text = " ".join(f'{name}="{_e(value)}"' for name, value in attrs.items())
    css = "row-link" if video.report else ""
    return f'<tr class="{css}" tabindex="0" {attr_text}>{"".join(cells)}</tr>'


def _render_videos_legacy(home: Path) -> str:
    _, videos = _load(home)
    head = '<div class="head"><h1>对标视频</h1><span class="crumb">创作台</span></div>'
    if not videos:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有拆解过对标视频</h2>'
            "<p>在对话里说「拆解这条视频」并贴链接，拆完会在这里出现。</p></div></div>"
        )
        return _shell("对标视频 · MMB 工作台", body)
    headers = [
        '<th data-key="title" data-kind="text">视频标题<span class="arrow"></span></th>',
        '<th data-key="link" data-kind="text">对标视频链接<span class="arrow"></span></th>',
        '<th data-key="author" data-kind="text">作者<span class="arrow"></span></th>',
        '<th data-key="likes" data-kind="num">点赞<span class="arrow"></span></th>',
        '<th data-key="collects" data-kind="num">收藏<span class="arrow"></span></th>',
        '<th data-key="shares" data-kind="num">转发<span class="arrow"></span></th>',
        '<th data-key="comments" data-kind="num">评论<span class="arrow"></span></th>',
        '<th data-key="published" data-kind="date">发布日期<span class="arrow"></span></th>',
        '<th data-key="track" data-kind="text">赛道<span class="arrow"></span></th>',
        '<th data-key="viewpoint" data-kind="text">核心观点<span class="arrow"></span></th>',
        '<th data-key="opening" data-kind="text">开头第一句话<span class="arrow"></span></th>',
        '<th data-key="quotes" data-kind="text">金句<span class="arrow"></span></th>',
        '<th data-key="cases" data-kind="text">使用案例<span class="arrow"></span></th>',
        '<th data-key="famous" data-kind="text">名人名言<span class="arrow"></span></th>',
        '<th data-key="tags" data-kind="text">标签<span class="arrow"></span></th>',
    ]
    metric_inputs: list[str] = []
    for key, label in VIDEO_METRICS:
        metric_inputs.append(
            f'<label>{_e(label)}'
            f'<input id="min-{key}" type="number" min="0" placeholder="最小" aria-label="{_e(label)}最小值">'
            "–"
            f'<input id="max-{key}" type="number" min="0" placeholder="最大" aria-label="{_e(label)}最大值">'
            "</label>"
        )
    table = (
        '<div class="table-wrap creation-table"><table><thead><tr>'
        + "".join(headers)
        + '</tr></thead><tbody id="rows">'
        + "".join(_video_row(video) for video in videos)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(videos)}</b> 条视频，当前显示 <b id="shown-count">{len(videos)}</b> 条。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools">'
        '<input id="q" type="search" placeholder="搜索标题、作者、核心观点、金句或标签" aria-label="搜索对标视频">'
        f'<div class="metric-filters">{"".join(metric_inputs)}</div>'
        "</div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的视频。</p>'
        "</div>"
    )
    return _shell("对标视频 · MMB 工作台", body, VIDEO_SCRIPT)


def render_videos(home: Path) -> str:
    _, videos = _load(home)
    mast = _desk_mast(
        "对标视频",
        "拆过的视频都在这里。先读核心判断和开头，再打开完整报告。没拿到的公开数据，如实留空，不猜。",
        len(videos),
        "条对标视频",
    )
    if not videos:
        body = (
            f'<div class="creation-desk">{mast}'
            + _desk_empty(
                "还没有对标视频",
                "贴一条想研究的视频链接，拆完后这里会出现视频的钩子、结构、核心观点和完整报告。",
                "拆解这条视频：粘贴分享链接",
                ("先选一条值得研究的对标视频", "让系统下载、转写并拆解", "结果会同时放进对标视频和作者账号"),
            )
            + "</div>"
        )
        return _shell("对标视频 · MMB 工作台", body)

    controls = (
        '<div class="desk-controls">'
        '<div class="desk-controls-row">'
        f'<label class="desk-search">{SEARCH_ICON}'
        f'<input id="desk-q" type="search" placeholder="搜索标题、作者、核心观点、开头或标签" aria-label="搜索对标视频"></label>'
        f'<span class="desk-count">显示 <b id="desk-shown">{len(videos)}</b> / {len(videos)} 条</span>'
        "</div>"
        + _desk_metric_filter(VIDEO_METRICS)
        + "</div>"
    )
    cards: list[str] = []
    metric_items = (
        ("plays", "播放"),
        ("likes", "点赞"),
        ("collects", "收藏"),
        ("shares", "转发"),
        ("comments", "评论"),
    )
    for video in videos:
        href = video.report or f"/brain/page/duibiao/{brainview.encode_path(video.relpath)}"
        title = f'<a href="{_e(href)}">{_e(video.title)}</a>'
        date = _usable(video.published)
        ago = f'<span class="desk-ago" data-date="{_e(video.published_iso)}"></span>' if video.published_iso else ""
        metric_cells: list[str] = []
        for key, label in metric_items:
            value = _usable(video.metrics_text[key])
            missing = ' class="is-missing" title="未获取"' if not value else ""
            metric_cells.append(
                f'<div><span>{_e(label)}</span>'
                f'<strong{missing}>{_e(value or "—")}</strong></div>'
            )
        metrics = "".join(metric_cells)
        source = ""
        if video.link.startswith(("http://", "https://")):
            source = (
                f'<a class="video-source" href="{_e(video.link)}" target="_blank" rel="noopener" '
                'title="打开原视频">原视频 ↗</a>'
            )
        viewpoint = _usable(video.viewpoint)
        opening = _usable(video.opening)
        opening_html = (
            f'<p class="video-opening desk-clamp-2"><b>开头</b>　{_e(opening)}</p>'
            if opening
            else ""
        )
        tags_html = ""
        raw_tags = _usable(video.tags)
        if raw_tags:
            pieces = [piece for piece in re.split(r"[、,，;；\s]+", raw_tags) if piece][:5]
            tags_html = '<div class="desk-tags">' + "".join(
                f'<span class="desk-tag">{_e(piece)}</span>' for piece in pieces
            ) + "</div>"
        cards.append(
            '<article class="desk-item desk-video" data-desk-card tabindex="0" '
            f'data-href="{_e(href)}" data-search="{_e(video.search)}" data-tags="{_e(video.tags)}" '
            f'data-plays="{_e(video.metrics_number["plays"])}" data-likes="{_e(video.metrics_number["likes"])}" '
            f'data-collects="{_e(video.metrics_number["collects"])}" data-shares="{_e(video.metrics_number["shares"])}" '
            f'data-comments="{_e(video.metrics_number["comments"])}">'
            '<div class="video-head">'
            f'<span class="desk-platform {_platform_class(video.platform)}">{_e(video.platform)}</span>'
            f'<span class="desk-date">{_e(date or "日期未获取")}</span>'
            "</div>"
            f'<h3>{title}</h3>'
            '<div class="video-author">'
            f'<span class="mini-avatar" aria-hidden="true">{_e(_initial(video.author))}</span>'
            f"<b>{_e(video.author)}</b>{source}"
            "</div>"
            f'<p class="video-viewpoint desk-clamp-3">{_e(viewpoint or "这份拆解还没有提炼核心观点。")}</p>'
            f"{opening_html}{tags_html}"
            f'<div class="video-metrics">{metrics}</div>'
            '<div class="desk-foot">'
            f'<span class="desk-meta">{ago}</span>'
            f'<a class="desk-open" href="{_e(href)}">打开拆解报告</a>'
            "</div></article>"
        )
    body = (
        f'<div class="creation-desk">{mast}{controls}'
        '<div class="desk-section-head"><h2>视频拆解</h2><span>点击卡片打开完整报告</span></div>'
        f'<div class="desk-grid desk-grid-wide" id="rows">{"".join(cards)}</div>'
        '<p class="desk-filter-empty" id="desk-empty">没有符合条件的视频，换个关键词或清空筛选再试。</p>'
        "</div>"
    )
    return _shell("对标视频 · MMB 工作台", body, DESK_SCRIPT)


TOPIC_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#topic-rows tr"));
  var q = document.getElementById("search");
  var status = document.getElementById("status-filter");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  function applyTopicFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var wanted = status ? String(status.value || "") : "";
    var visible = 0;
    rows.forEach(function (row) {
      var hay = String(row.getAttribute("data-search") || "").toLowerCase();
      var ok = (!needle || hay.indexOf(needle) >= 0) && (!wanted || row.getAttribute("data-status") === wanted);
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }
  if (q) { q.addEventListener("input", applyTopicFilters); }
  if (status) { status.addEventListener("change", applyTopicFilters); }
})();
"""

SCRIPT_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#script-rows tr"));
  var q = document.getElementById("search");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  function applyScriptFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var visible = 0;
    rows.forEach(function (row) {
      var hay = String(row.getAttribute("data-search") || "").toLowerCase();
      var ok = !needle || hay.indexOf(needle) >= 0;
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }
  if (q) { q.addEventListener("input", applyScriptFilters); }
})();
"""


@dataclass(frozen=True)
class TopicRow:
    serial: str
    title: str
    status: str
    track: str
    angle: str
    reason: str
    references: tuple[tuple[str, str], ...]
    title_href: str
    project_title: str
    project_href: str
    list_href: str
    date: str
    search: str


@dataclass(frozen=True)
class ScriptVersionRow:
    version: int
    label: str
    href: str


@dataclass(frozen=True)
class ScriptRow:
    serial: str
    title: str
    date: str
    project_title: str
    project_href: str
    versions: tuple[ScriptVersionRow, ...]
    title_href: str
    search: str


def _project_maps(home: Path) -> tuple[dict[str, xiangmu.Project], dict[str, xiangmu.Project]]:
    try:
        projects = xiangmu.find(home)
    except (xiangmu.XiangmuError, OSError):
        return {}, {}
    by_serial = {project.serial: project for project in projects}
    by_topic: dict[str, xiangmu.Project] = {}
    for project in projects:
        if project.topic:
            raw = project.topic.strip()
            matched = re.search(r"xuanti/([^/]+)\.md$", raw)
            key = matched.group(1) if matched else raw.removesuffix(".md")
            if not re.fullmatch(r"\d+", key):
                digits = re.findall(r"\d+", key)
                if len(digits) == 1:
                    key = digits[0]
            if key:
                by_topic.setdefault(key, project)
        for link in project.links:
            matched = re.search(r"xuanti/([^/]+)\.md$", link)
            if matched:
                by_topic.setdefault(matched.group(1), project)
    return by_serial, by_topic


def _topic_list_href(home: Path) -> str:
    root = deliverable.folder(home) / xuanti.SKILL
    if not root.is_dir():
        return ""
    best_version = 0
    best_href = ""
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != xuanti.KIND or data.get("skill") != xuanti.SKILL:
            continue
        version = data.get("版本")
        entry = data.get("入口文件")
        serial = data.get("编号")
        if not isinstance(version, int) or not isinstance(entry, str) or not isinstance(serial, str):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        if version > best_version:
            best_version = version
            best_href = f"/d/{xuanti.SKILL}/{manifest_path.parent.name}/{entry}"
    return best_href


def _reference_href(reference: xuanti.Reference) -> str:
    if reference.report:
        href = _artifact_href(reference.report)
        if href:
            return href
    page = reference.page
    if page.startswith("brain/"):
        page = page[len("brain/") :]
    if page.startswith("duibiao/"):
        return f"/brain/page/duibiao/{brainview.encode_path(page[len('duibiao/') :])}"
    return ""


def _load_topics(home: Path) -> tuple[list[TopicRow], str]:
    try:
        topics = xuanti.load_topics(home)
    except (xuanti.XuantiError, OSError):
        topics = ()
    by_serial, by_topic = _project_maps(home)
    list_href = _topic_list_href(home)
    rows: list[TopicRow] = []
    for topic in topics:
        field_project = brain.read_field(topic.path, "项目") or ""
        project = by_serial.get(field_project) or by_topic.get(topic.serial)
        project_title = project.title if project is not None else ""
        project_href = f"/projects/{project.serial}" if project is not None else ""
        references: list[tuple[str, str]] = []
        for reference in topic.references:
            label = reference.title or reference.file_name
            references.append((label, _reference_href(reference)))
        brain_href = f"/brain/page/xuanti/{brainview.encode_path(topic.serial + '.md')}"
        title_href = project_href or list_href or brain_href
        search = " ".join(
            [topic.title, topic.angle, topic.reason, topic.track, topic.status, project_title, *[label for label, _ in references]]
        ).lower()
        rows.append(
            TopicRow(
                serial=topic.serial,
                title=topic.title,
                status=topic.status,
                track=topic.track,
                angle=topic.angle,
                reason=topic.reason,
                references=tuple(references),
                title_href=title_href,
                project_title=project_title,
                project_href=project_href,
                list_href=list_href,
                date=topic.date or topic.updated,
                search=search,
            )
        )
    rows.sort(key=lambda item: (int(item.serial) if item.serial.isdigit() else 0, item.serial))
    return rows, list_href


def _script_deliverables(home: Path) -> dict[tuple[str, int], tuple[str, str]]:
    root = deliverable.folder(home) / zhuizigao.SKILL
    if not root.is_dir():
        return {}
    found: dict[tuple[str, int], tuple[str, str]] = {}
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != "逐字稿":
            continue
        serial = data.get("编号")
        version = data.get("版本")
        entry = data.get("入口文件")
        if not isinstance(serial, str) or not isinstance(version, int) or not isinstance(entry, str):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        raw_project = data.get("项目")
        project = raw_project if isinstance(raw_project, str) else ""
        found[(serial, version)] = (f"/d/{zhuizigao.SKILL}/{manifest_path.parent.name}/{entry}", project)
    return found


def _load_scripts(home: Path) -> tuple[list[ScriptRow], str]:
    try:
        found = zhuizigao.versions(brain.folder(home))
    except OSError:
        found = {}
    deliverables = _script_deliverables(home)
    by_serial, by_topic = _project_maps(home)
    rows: list[ScriptRow] = []
    for serial in sorted(found, key=lambda item: int(item) if item.isdigit() else 0):
        versions = sorted(found[serial], key=lambda item: item[0])
        if not versions:
            continue
        latest_version, latest_path = versions[-1]
        title = brain.read_field(latest_path, "标题") or latest_path.stem
        date = brain.read_field(latest_path, "更新") or brain.read_field(latest_path, "日期") or ""
        project_serial = brain.read_field(latest_path, "项目") or deliverables.get((serial, latest_version), ("", ""))[1]
        project = by_serial.get(project_serial)
        if project is None:
            topic_ref = brain.read_field(latest_path, "关联选题") or ""
            matched = re.search(r"xuanti/([^/]+)\.md$", topic_ref)
            topic_serial = matched.group(1) if matched else topic_ref.removesuffix(".md")
            if topic_serial:
                project = by_topic.get(topic_serial)
        project_title = project.title if project is not None else ""
        project_href = f"/projects/{project.serial}" if project is not None else ""
        version_rows: list[ScriptVersionRow] = []
        titles: list[str] = []
        for version, path in versions:
            href = deliverables.get((serial, version), ("", ""))[0]
            if not href:
                domain = path.parent.name
                href = f"/brain/page/{brainview.encode_path(domain)}/{brainview.encode_path(path.name)}"
            version_rows.append(ScriptVersionRow(version=version, label=f"第 {version} 版", href=href))
            titles.append(brain.read_field(path, "标题") or "")
        latest_href = version_rows[-1].href
        search = " ".join([serial, title, project_title, *titles, *[row.label for row in version_rows]]).lower()
        rows.append(
            ScriptRow(
                serial=serial,
                title=title,
                date=date,
                project_title=project_title,
                project_href=project_href,
                versions=tuple(version_rows),
                title_href=latest_href,
                search=search,
            )
        )
    return rows, ""


def _status_class(status: str) -> str:
    return {"待定": "s-draft", "采纳": "s-adopt", "已拍": "s-shot", "否决": "s-reject"}.get(status, "s-draft")


def _render_topics_legacy(home: Path) -> str:
    rows, _ = _load_topics(home)
    head = '<div class="head"><h1>选题</h1><span class="crumb">创作台</span></div>'
    if not rows:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有选题</h2>'
            "<p>在对话里说「给我几个选题」并告诉我你的账号定位，这里就会出现候选选题。</p></div></div>"
        )
        return _shell("选题 · MMB 工作台", body)
    options = ['<option value="">全部</option>'] + [
        f'<option value="{_e(state)}">{_e(state)}</option>' for state in xuanti.STATES
    ]
    table_rows: list[str] = []
    for row in rows:
        references_html = (
            '<div class="ref-list">'
            + "".join(
                (
                    f'<a class="ref-link" href="{_e(href)}">{_e(label)}</a>'
                    if href
                    else f"<span>{_e(label)}</span>"
                )
                for label, href in row.references
            )
            + "</div>"
            if row.references
            else "未获取"
        )
        project_html = (
            f'<a class="plain-link" href="{_e(row.project_href)}">{_e(row.project_title)}</a>'
            if row.project_href
            else "还没有项目"
        )
        list_html = (
            f'<a class="plain-link" href="{_e(row.list_href)}">打开选题清单</a>'
            if row.list_href
            else "还没有生成"
        )
        table_rows.append(
            f'<tr data-status="{_e(row.status)}" data-search="{_e(row.search)}">'
            f'<td class="num">{_e(row.serial)}</td>'
            f'<td class="title"><a href="{_e(row.title_href)}">{_e(row.title)}</a></td>'
            f'<td><span class="status-pill {_status_class(row.status)}">{_e(row.status)}</span></td>'
            f'<td class="nowrap">{_e(row.track or "未获取")}</td>'
            f'<td class="wrap-text">{_e(row.angle)}<span class="sub">{_e(row.reason)}</span></td>'
            f"<td>{references_html}</td>"
            f"<td>{project_html}</td>"
            f"<td>{list_html}</td>"
            f'<td class="nowrap">{_e(row.date or "未获取")}</td>'
            "</tr>"
        )
    table = (
        '<div class="table-wrap creation-list creation-list-topics"><table><thead><tr>'
        "<th>编号</th><th>标题</th><th>状态</th><th>赛道</th><th>角度与理由</th><th>参考对标</th>"
        "<th>项目</th><th>选题清单</th><th>日期</th>"
        '</tr></thead><tbody id="topic-rows">'
        + "".join(table_rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(rows)}</b> 条选题，当前显示 <b id="shown-count">{len(rows)}</b> 条。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools"><div class="inline-filters">'
        f'<label>状态 <select id="status-filter" aria-label="按状态筛选">{"".join(options)}</select></label>'
        '<label>搜索 <input id="search" type="search" placeholder="搜索标题、角度、理由或赛道" aria-label="搜索选题"></label>'
        "</div></div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的选题。</p>'
        "</div>"
    )
    return _shell("选题 · MMB 工作台", body, TOPIC_SCRIPT)


def render_topics(home: Path) -> str:
    rows, _ = _load_topics(home)
    mast = _desk_mast(
        "选题",
        "候选选题都从你的账号定位和对标拆解里长出来。看角度、理由和参考资料，再决定哪一条值得拍。",
        len(rows),
        "条候选选题",
    )
    if not rows:
        body = (
            f'<div class="creation-desk">{mast}'
            + _desk_empty(
                "还没有选题",
                "告诉系统你想服务谁、最近在解决什么问题，它会结合定位和对标档案给出候选，而不是泛泛的标题。",
                "给我几个选题，围绕我最近的对标和客户问题",
                ("先确认账号定位和目标客户", "把最近在想的业务问题告诉助手", "候选、理由和参考对标会一起出现在这里"),
            )
            + "</div>"
        )
        return _shell("选题 · MMB 工作台", body)

    options = ['<option value="">全部状态</option>'] + [
        f'<option value="{_e(state)}">{_e(state)}</option>' for state in xuanti.STATES
    ]
    controls = (
        '<div class="desk-controls">'
        '<div class="desk-controls-row">'
        f'<label class="desk-search">{SEARCH_ICON}'
        f'<input id="desk-q" type="search" placeholder="搜索标题、角度、理由、赛道或参考对标" aria-label="搜索选题"></label>'
        f'<label class="desk-select-wrap">状态 <select class="desk-select" data-desk-select data-key="status">{"".join(options)}</select></label>'
        f'<span class="desk-count">显示 <b id="desk-shown">{len(rows)}</b> / {len(rows)} 条</span>'
        "</div></div>"
    )
    cards: list[str] = []
    for row in rows:
        references_html = ""
        if row.references:
            pieces: list[str] = []
            for label, href in row.references[:3]:
                if href:
                    pieces.append(f'<a href="{_e(href)}">{_e(label)}</a>')
                else:
                    pieces.append(f"<span>{_e(label)}</span>")
            references_html = '<div class="topic-links"><span>参考对标</span>' + "".join(pieces) + "</div>"
        angle = _usable(row.angle)
        reason = _usable(row.reason)
        copy_html = ""
        if angle or reason:
            copy_html = '<div class="topic-copy">'
            if angle:
                copy_html += f'<p class="desk-clamp-2"><b>角度</b>{_e(angle)}</p>'
            if reason:
                copy_html += f'<p class="desk-clamp-3"><b>为什么</b>{_e(reason)}</p>'
            copy_html += "</div>"
        project_html = ""
        if row.project_href:
            project_html = f'<a href="{_e(row.project_href)}">项目：{_e(row.project_title)}</a>'
        list_html = f'<a href="{_e(row.list_href)}">打开选题清单</a>' if row.list_href else ""
        footer_links = " · ".join(part for part in (project_html, list_html) if part)
        cards.append(
            '<article class="desk-item desk-topic" data-desk-card tabindex="0" '
            f'data-href="{_e(row.title_href)}" data-search="{_e(row.search)}" data-status="{_e(row.status)}">'
            '<div class="desk-item-top">'
            f'<span class="desk-index">{_e(row.serial)}</span>'
            f'<span class="topic-status {_status_class(row.status)}">{_e(row.status)}</span>'
            "</div>"
            f'<h3><a href="{_e(row.title_href)}">{_e(row.title)}</a></h3>'
            f"{copy_html}{references_html}"
            '<div class="desk-foot">'
            f'<span class="desk-meta">{_e(_usable(row.track) or "赛道未标注")} · {_e(row.date or "日期未获取")}</span>'
            f'<span class="desk-meta">{footer_links}</span>'
            "</div></article>"
        )
    body = (
        f'<div class="creation-desk">{mast}{controls}'
        '<div class="desk-section-head"><h2>候选选题</h2><span>先判断，再决定拍哪一条</span></div>'
        f'<div class="desk-grid desk-grid-wide" id="rows">{"".join(cards)}</div>'
        '<p class="desk-filter-empty" id="desk-empty">没有符合条件的选题，换个关键词或状态再试。</p>'
        "</div>"
    )
    return _shell("选题 · MMB 工作台", body, DESK_SCRIPT)


def _render_scripts_legacy(home: Path) -> str:
    rows, _ = _load_scripts(home)
    head = '<div class="head"><h1>逐字稿</h1><span class="crumb">创作台</span></div>'
    if not rows:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有逐字稿</h2>'
            "<p>在对话里说「写一条逐字稿」并给我选题，这里就会把写过的稿子攒起来。</p></div></div>"
        )
        return _shell("逐字稿 · MMB 工作台", body)
    table_rows: list[str] = []
    for row in rows:
        project_html = (
            f'<a class="plain-link" href="{_e(row.project_href)}">{_e(row.project_title)}</a>'
            if row.project_href
            else "还没有项目"
        )
        versions_html = '<div class="ver-links">' + "".join(
            f'<a class="ver-link" href="{_e(version.href)}">{_e(version.label)}</a>' for version in row.versions
        ) + "</div>"
        table_rows.append(
            f'<tr data-search="{_e(row.search)}">'
            f'<td class="num">{_e(row.serial)}</td>'
            f'<td class="title"><a href="{_e(row.title_href)}">{_e(row.title)}</a></td>'
            f'<td class="nowrap">{_e(row.date or "未获取")}</td>'
            f"<td>{project_html}</td>"
            f'<td class="num">{len(row.versions)}</td>'
            f"<td>{versions_html}</td>"
            "</tr>"
        )
    table = (
        '<div class="table-wrap creation-list creation-list-scripts"><table><thead><tr>'
        "<th>稿号</th><th>标题</th><th>日期</th><th>项目</th><th>版本数</th><th>版本</th>"
        '</tr></thead><tbody id="script-rows">'
        + "".join(table_rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(rows)}</b> 份逐字稿，当前显示 <b id="shown-count">{len(rows)}</b> 份。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools"><div class="inline-filters">'
        '<label>搜索 <input id="search" type="search" placeholder="搜索标题、项目或稿号" aria-label="搜索逐字稿"></label>'
        "</div></div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的逐字稿。</p>'
        "</div>"
    )
    return _shell("逐字稿 · MMB 工作台", body, SCRIPT_SCRIPT)


def render_scripts(home: Path) -> str:
    rows, _ = _load_scripts(home)
    mast = _desk_mast(
        "逐字稿",
        "已经写好的、后来导入的稿子都在这里。按标题或项目找到它，从任意一版继续往下改。",
        len(rows),
        "份逐字稿",
    )
    if not rows:
        body = (
            f'<div class="creation-desk">{mast}'
            + _desk_empty(
                "还没有逐字稿",
                "可以从一个选题开始写，也可以把电脑里已经写过的稿子导进来；系统会保留原文和来源。",
                "帮我写一条逐字稿，选题是……",
                ("给我一个想讲的选题或问题", "先出结构和口播稿", "每一版都会保存在这里，旧版不丢"),
            )
            + "</div>"
        )
        return _shell("逐字稿 · MMB 工作台", body)

    controls = _desk_search("搜索标题、项目或稿号", len(rows), len(rows), "份")
    cards: list[str] = []
    for row in rows:
        project = _usable(row.project_title) or "未归项目"
        versions = "".join(
            f'<a class="desk-version" href="{_e(version.href)}">{_e(version.label)}</a>'
            for version in row.versions
        )
        versions_html = (
            f'<div class="desk-version-links">{versions}</div>' if len(row.versions) > 1 else ""
        )
        cards.append(
            '<article class="desk-item desk-script" data-desk-card tabindex="0" '
            f'data-href="{_e(row.title_href)}" data-search="{_e(row.search)}">'
            '<div class="desk-item-top">'
            f'<span class="desk-index">稿 {_e(row.serial)}</span>'
            f'<span class="desk-date">{_e(row.date or "日期未获取")}</span>'
            "</div>"
            f'<h3 class="desk-clamp-2"><a href="{_e(row.title_href)}">{_e(row.title)}</a></h3>'
            f"{versions_html}"
            '<div class="desk-foot">'
            f'<span class="desk-meta"><b>{len(row.versions)}</b> 个版本 · {_e(project)}</span>'
            f'<a class="desk-open" href="{_e(row.title_href)}">打开稿件</a>'
            "</div></article>"
        )
    body = (
        f'<div class="creation-desk">{mast}{controls}'
        '<div class="desk-section-head"><h2>稿件库</h2><span>最新版本优先打开</span></div>'
        f'<div class="desk-grid" id="rows">{"".join(cards)}</div>'
        '<p class="desk-filter-empty" id="desk-empty">没有符合条件的逐字稿，换个关键词再试。</p>'
        "</div>"
    )
    return _shell("逐字稿 · MMB 工作台", body, DESK_SCRIPT)


LEDGER_METRICS: tuple[tuple[str, str], ...] = (
    ("plays", "播放"),
    ("likes", "点赞"),
    ("collects", "收藏"),
    ("shares", "转发"),
    ("comments", "评论"),
    ("ratio", "赞藏比"),
)



@dataclass(frozen=True)
class LedgerRow:
    serial: str
    relpath: str
    title: str
    platform: str
    link: str
    published: str
    metrics_text: dict[str, str]
    metrics_number: dict[str, str]
    ratio: str
    ratio_number: str
    peer: str
    tags: tuple[str, ...]
    day1: str
    day3: str
    review_status: str
    report_href: str
    brain_href: str
    search: str


def _report_hrefs(home: Path) -> dict[str, str]:
    root = deliverable.folder(home) / "mmb-baogao"
    if not root.is_dir():
        return {}
    best: dict[str, tuple[int, str]] = {}
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != "报告":
            continue
        version = data.get("版本")
        serial = data.get("编号")
        entry = data.get("入口文件")
        pages = data.get("大脑页面")
        if not isinstance(version, int) or not isinstance(serial, str) or not isinstance(entry, str):
            continue
        if not isinstance(pages, list):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        target = f"brain/shipin/{serial}.md"
        if target not in [str(page) for page in pages]:
            continue
        href = f"/d/mmb-baogao/{manifest_path.parent.name}/{entry}"
        current = best.get(serial)
        if current is None or version > current[0]:
            best[serial] = (version, href)
    return {serial: href for serial, (_, href) in best.items()}


def _ledger_tags(path: Path, fields: Mapping[str, str]) -> tuple[str, ...]:
    tags = tuple(brain.read_list(path, "标签"))
    if tags:
        return tags
    raw = _clean(fields.get("标签"))
    if raw and raw != "未获取":
        return tuple(part.strip() for part in re.split(r"[、,，;；|]", raw) if part.strip())
    return ()


def _load_ledger(home: Path) -> tuple[list[LedgerRow], str]:
    try:
        pages = brainview.list_pages(home, "shipin")
    except brainview.BrainViewError:
        return [], ""
    reports = _report_hrefs(home)
    rows: list[LedgerRow] = []
    ledger_keys = ("播放量", "点赞量", "收藏量", "转发量", "评论量", "发布日期", "点赞收藏比", "同类对比", "取数日期")
    for record in pages:
        relpath = _clean(record.get("文件"))
        if not relpath:
            continue
        try:
            detail = brainview.read_page(home, "shipin", relpath)
        except brainview.BrainViewError:
            continue
        fields = _fields_of(detail)
        if fields.get("占位") == "是":
            continue
        if not any(key in fields for key in ledger_keys):
            continue
        path = brain.folder(home) / "shipin" / relpath
        serial = path.stem
        title = _clean(fields.get("标题")) or _clean(record.get("标题")) or serial
        platform = _missing(fields.get("平台"))
        link = _missing(fields.get("发布链接"))
        published = _missing(fields.get("发布日期"))
        metrics_text: dict[str, str] = {}
        metrics_number: dict[str, str] = {}
        for key, label in (("plays", "播放量"), ("likes", "点赞量"), ("collects", "收藏量"), ("shares", "转发量"), ("comments", "评论量")):
            raw = _missing(fields.get(label))
            metrics_text[key] = raw
            metrics_number[key] = "" if raw == "未获取" else _metric_number(raw)
        ratio = _clean(fields.get("点赞收藏比"))
        if not ratio:
            ratio = fupan.like_collect_ratio(fields.get("点赞量", ""), fields.get("收藏量", ""))
        ratio_number = "" if ratio in ("未获取", "数据不足") else _metric_number(ratio)
        peer = _missing(fields.get("同类对比"))
        tags = _ledger_tags(path, fields)
        day1 = _missing(fields.get("首日要点"))
        day3 = _missing(fields.get("三日要点"))
        report_href = reports.get(serial, "")
        brain_href = f"/brain/page/shipin/{brainview.encode_path(relpath)}"
        review_status = "已出报告" if report_href else "待出报告"
        search = " ".join(
            [
                serial,
                title,
                platform,
                link,
                peer,
                " ".join(tags),
                day1,
                day3,
                _clean(fields.get("数据来源")),
            ]
        ).lower()
        rows.append(
            LedgerRow(
                serial=serial,
                relpath=relpath,
                title=title,
                platform=platform,
                link=link,
                published=published,
                metrics_text=metrics_text,
                metrics_number=metrics_number,
                ratio=ratio,
                ratio_number=ratio_number,
                peer=peer,
                tags=tags,
                day1=day1,
                day3=day3,
                review_status=review_status,
                report_href=report_href,
                brain_href=brain_href,
                search=search,
            )
        )
    rows.sort(key=lambda item: (int(item.serial) if item.serial.isdigit() else 0, item.serial))
    return rows, ""




def _ledger_card_html(row: LedgerRow) -> str:
    title_href = row.report_href or row.brain_href
    source = ""
    if row.link.startswith(("http://", "https://")):
        source = (
            f'<a class="video-source" href="{_e(row.link)}" target="_blank" rel="noopener">发布链接 ↗</a>'
        )
    metric_cells: list[str] = []
    for key, label in (
        ("plays", "播放"),
        ("likes", "点赞"),
        ("collects", "收藏"),
        ("shares", "转发"),
        ("comments", "评论"),
    ):
        value = _usable(row.metrics_text[key])
        missing = ' class="is-missing" title="未获取"' if not value else ""
        metric_cells.append(
            f'<div><span>{_e(label)}</span>'
            f'<strong{missing}>{_e(value or "—")}</strong></div>'
        )
    ratio = _usable(row.ratio)
    missing = ' class="is-missing" title="数据不足"' if not ratio else ""
    metric_cells.append(
        f'<div><span>赞藏比</span>'
        f'<strong{missing}>{_e(ratio or "—")}</strong></div>'
    )
    metrics = "".join(metric_cells)
    chips = "".join(
        f'<span class="tag-chip" data-tag="{_e(tag)}">{_e(tag)}</span>'
        for tag in row.tags
    ) or '<span class="quiet">未标注</span>'
    tags_joined = "、".join(row.tags)
    status_class = "s-adopt" if row.report_href else "s-draft"
    attrs = {
        "data-desk-card": "1",
        "data-href": title_href,
        "data-search": row.search,
        "data-title": row.title,
        "data-link": row.link,
        "data-tags": tags_joined,
        "data-peer": row.peer,
        "data-day": f"{row.day1} {row.day3}",
        "data-plays": row.metrics_number["plays"],
        "data-likes": row.metrics_number["likes"],
        "data-collects": row.metrics_number["collects"],
        "data-shares": row.metrics_number["shares"],
        "data-comments": row.metrics_number["comments"],
        "data-ratio": row.ratio_number,
        "data-status": row.review_status,
    }
    attr_text = " ".join(f'{name}="{_e(value)}"' for name, value in attrs.items())
    return (
        f'<article class="desk-item desk-ledger" tabindex="0" {attr_text}>'
        '<div class="desk-item-top">'
        f'<span class="desk-index">作品 {_e(row.serial)}</span>'
        f'<span class="topic-status {status_class}">{_e(row.review_status)}</span>'
        "</div>"
        f'<h3 class="desk-clamp-2"><a href="{_e(title_href)}">{_e(row.title)}</a></h3>'
        '<div class="video-author">'
        f'<span class="desk-platform {_platform_class(row.platform)}">{_e(row.platform)}</span>'
        f'<span class="desk-meta">{_e(_usable(row.published) or "日期未获取")}</span>{source}'
        "</div>"
        f'<div class="ledger-metrics">{metrics}</div>'
        '<div class="ledger-notes">'
        f'<div class="ledger-note"><span>同类对比</span><p class="desk-clamp-3">{_e(_usable(row.peer) or "未获取")}</p></div>'
        f'<div class="ledger-note"><span>首日 / 三日</span><p class="desk-clamp-3">{_e(_usable(row.day1) or "未获取")}<br>{_e(_usable(row.day3) or "未获取")}</p></div>'
        "</div>"
        f'<div class="tag-cell" data-serial="{_e(row.serial)}" data-tags="{_e(tags_joined)}">'
        f'<div class="tag-chips">{chips}</div>'
        "</div>"
        '<div class="desk-foot">'
        '<span class="desk-meta">从大脑里的作品记录现算</span>'
        f'<a class="desk-open" href="{_e(title_href)}">{"查看复盘报告" if row.report_href else "查看作品记录"}</a>'
        "</div></article>"
    )


def render_fupan(home: Path) -> str:
    rows, _ = _load_ledger(home)
    mast = _desk_mast(
        "复盘台账",
        "每一次发布后的数据都留在这里。把首日、三日和同类对比放在同一张卡上，下一次调整才有依据。",
        len(rows),
        "条作品台账",
    )
    if not rows:
        body = (
            f'<div class="creation-desk">{mast}'
            + _desk_empty(
                "还没有复盘台账",
                "把账号后台的作品数据读进来，或者导出表格交给我，系统会把发布、互动和复盘要点收成同一份台账。",
                "刷新复盘，把我账号里的作品数据读进来",
                ("先发布作品，或准备平台后台导出的数据", "让系统读取作品和互动数据", "首日、三日对比和后续结论会累积在这里"),
            )
            + "</div>"
        )
        return _shell("复盘台账 · MMB 工作台", body)
    controls = (
        '<div class="desk-controls">'
        '<div class="desk-controls-row">'
        f'<label class="desk-search">{SEARCH_ICON}'
        f'<input id="desk-q" type="search" placeholder="搜索标题、标签、同类对比或复盘要点" aria-label="搜索复盘台账"></label>'
        f'<span class="desk-count">显示 <b id="desk-shown">{len(rows)}</b> / {len(rows)} 条</span>'
        "</div>"
        + _desk_metric_filter(LEDGER_METRICS)
        + "</div>"
    )
    body = (
        f'<div class="creation-desk">{mast}{controls}'
        '<div class="desk-section-head"><h2>作品台账</h2><span>数据不是结论，趋势才是</span></div>'
        f'<div class="desk-grid desk-grid-wide" id="rows">{"".join(_ledger_card_html(row) for row in rows)}</div>'
        '<p class="desk-filter-empty" id="desk-empty">没有符合条件的作品，换个关键词或清空筛选再试。</p>'
        "</div>"
    )
    return _shell("复盘台账 · MMB 工作台", body, DESK_SCRIPT)
