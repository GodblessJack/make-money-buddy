"""审查页：剪口播的交付物——一侧放视频、一侧按时间戳逐行显示转写，被剪掉的段落划线标出。

会员逐条核查：点一行，视频跳到那一处（HTML5 video seek；拖进度条靠工作台的 Range 支持）；
拿不准的地方标「该剪没剪 / 别剪这段」，点「复制回改指令」拿到一条对应剪辑表修改命令
（amend）的文字，粘回对话，agent 照它改剪辑表、照工序重剪——页面不持有状态，会员的修改
靠这个闭环回到工程里（ADR-0011）。

行的来源是**原片的转写**（带着词级时间戳）：留着的行能点、跳到成片时间线上的位置；
剪掉的行划线、标着剪掉的原因。成片是内联不了的大件，照契约放在同一个交付物目录里
（write 的 files）。转写与剪辑表里的每一个字都转义过才进页面。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from . import brain, deliverable, edl, qa, theme

SKILL = "mmb-jianji-koubo"

# 这一类交付物的名字：工作台按它分菜单。
TYPE = "审查页"

# 随页的大件：视频成片、纯音频预览、用于试听已剪段落的原片音频。文件名照 ADR-0011 的约定可以有汉字。
VIDEO_NAME = "成片.mp4"
AUDIO_NAME = "剪后音频.m4a"
SOURCE_AUDIO_NAME = "原片音频.m4a"

# 工作台同源本地接口：会员在审查页点「提交给 AI 补剪」时把标记直接写入工程目录的 review-marks.json。
LOCAL_API = "/api/shencha/marks"
LOCAL_APIS = (LOCAL_API,)


@dataclass(frozen=True)
class Row:
    """审查页上的一行：一段留着或剪掉的话。时间一律原片时间线；out 是留着时在成片时间线上的位置。"""

    kept: bool
    start: float
    end: float
    out: float | None
    text: str
    kind: str  # 剪掉的行：剪掉的原因（重复、长停顿……）；留着的行：空
    words: tuple[edl.Word, ...] = ()


def _kind_of(removed: Sequence[Mapping[str, object]], start: float, end: float) -> str:
    """一段被剪掉的话落在哪条 removed 里：取它的原因。"""
    for entry in removed:
        try:
            if float(entry["from"]) < end and start < float(entry["to"]):  # type: ignore[arg-type]
                return str(entry.get("kind", "剪掉"))
        except (KeyError, TypeError, ValueError):
            continue
    return "剪掉"


def rows(
    segments: Sequence[Sequence[edl.Word]],
    keeps: list[tuple[float, float]],
    removed: Sequence[Mapping[str, object]],
    speed: float,
) -> list[Row]:
    """把原片转写与剪辑表拼成审查页的行：留着的、剪掉的（划线），按原片时间排好。

    segments 是转写里的话（每段一串词）：行按话切，一句话里留着与剪掉相间的再拆开。
    剪辑表里不带字的删除（开头空白、停顿压缩、碎片）也各占一行，会员看得见「这里剪了」。
    """
    found: list[Row] = []
    wordless: list[Row] = []

    def flush(run: list[edl.Word], run_kept: bool) -> None:
        start, end = run[0].start, run[-1].end
        text = "".join(word.text for word in run).strip()
        if run_kept:
            found.append(Row(True, start, end, qa.output_position(keeps, speed, run[0].middle), text, "", tuple(run)))
        else:
            found.append(Row(False, start, end, None, text, _kind_of(removed, start, end), tuple(run)))

    for segment in segments:
        run: list[edl.Word] = []
        run_kept: bool | None = None
        for word in segment:
            kept = qa.output_position(keeps, speed, word.middle) is not None
            if run_kept is not None and kept != run_kept:
                flush(run, run_kept)
                run = []
            run.append(word)
            run_kept = kept
        if run:
            flush(run, run_kept is True)
    for entry in removed:
        try:
            start, end = float(entry["from"]), float(entry["to"])  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError):
            continue
        kind = str(entry.get("kind", "剪掉"))
        has_words = any(start <= word.middle <= end for segment in segments for word in segment)
        if not has_words:
            text = str(entry.get("text") or "").strip() or f"（{kind}，{end - start:.1f} 秒）"
            wordless.append(Row(False, start, end, None, text, kind))
    return sorted([*found, *wordless], key=lambda row: (row.start, row.end))


def clock(seconds: float) -> str:
    """秒读成 12:34 的样子。"""
    whole = max(int(round(seconds)), 0)
    return f"{whole // 60}:{whole % 60:02d}"


def num(seconds: float) -> str:
    """秒读成 4.5 的样子（毫秒精度，尾零去掉，留着一位小数）。"""
    text = f"{seconds:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


STYLE = """
body{margin:0 0 92px;background-color:var(--paper);color:var(--ink);font:15px/1.75 var(--body)}
header{padding:18px 24px 14px;background:var(--card);border-bottom:1.5px solid var(--line-strong)}
.title-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
h1{margin:0;font-size:clamp(26px,3vw,34px);line-height:1.15}
.mode-tag{font-family:var(--mono);font-size:11.5px;letter-spacing:.06em;padding:2px 10px;border-radius:999px;background:rgba(232,176,46,.2);color:#6B4B04;border:1px solid rgba(232,176,46,.55)}
.meta{margin:7px 0 0;color:var(--muted);font-size:13.5px}
.compare-bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;padding:12px 24px;background:var(--card);border-bottom:1.5px solid var(--line-strong)}
.stats{font-size:13.5px;color:var(--ink)}
.stats strong{font-family:var(--display);font-size:17px;font-weight:400;color:var(--moss-deep)}
.filters{display:flex;gap:7px;flex-wrap:wrap}
.filters button{background:var(--paper);border:1.5px solid var(--line-strong);border-radius:999px;padding:5px 12px}
.filters .flt.on{background:var(--ink);border-color:var(--ink);color:var(--cream)}
main{display:flex;gap:0;align-items:flex-start}
.stage{flex:none;width:44%;max-width:510px;padding:16px;position:sticky;top:0}
.stage video{width:100%;max-height:72vh;background:#000;border-radius:14px;border:1.5px solid rgba(232,176,46,.35);box-shadow:0 16px 36px -22px rgba(23,34,15,.6)}
.audio-card{padding:16px;background:var(--ink);color:var(--cream);border:1.5px solid rgba(232,176,46,.36);border-radius:var(--radius);box-shadow:var(--shadow-hard-lg)}
.audio-card audio,.orig-box audio{width:100%;margin-top:8px}
.audio-tag{font-size:13px;color:var(--gold-soft)}
.orig-box{margin-top:12px;padding:12px 14px;background:var(--ink);color:var(--cream);border:1.5px dashed rgba(232,176,46,.36);border-radius:14px}
.orig-head{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;color:var(--gold-soft)}
.orig-box button{background:rgba(244,239,223,.1);color:var(--cream);border-color:rgba(244,239,223,.3)}
.hint{margin:10px 2px 0;color:var(--muted);font-size:13px}
.stage .hint{color:var(--muted)}
.lines{flex:1;min-width:0;padding:14px 20px 32px}
.lines[data-filter="kept"] .row.cut{display:none}
.lines[data-filter="cut"] .row.kept{display:none}
.row{display:flex;align-items:baseline;gap:10px;padding:8px 11px;margin:0 0 4px;border-bottom:1px dashed var(--line);border-left:4px solid transparent;border-radius:0 10px 10px 0}
.row.kept,.row.cut.playable{cursor:pointer}
.row.kept:hover,.row.cut.playable:hover{background:var(--card)}
.row.playing{border-left-color:var(--jade);background:rgba(43,122,114,.1)}
.row .when{flex:none;font:12.5px/1.8 var(--mono);color:var(--muted);white-space:nowrap}
.row .text{flex:1;min-width:0;font-size:15.5px}
.row .w{border-radius:4px}
.row .w.w-marked{background:rgba(232,176,46,.34);box-shadow:inset 0 -2px 0 var(--gold)}
.row.cut .text{color:var(--muted)}
.row.cut .text del{text-decoration-color:var(--ember);text-decoration-thickness:2px}
.row .why{flex:none;font-size:12px;color:#963A16;background:rgba(212,90,44,.12);border:1px solid rgba(212,90,44,.32);border-radius:999px;padding:0 8px;white-space:nowrap}
.row.marked{background:rgba(232,176,46,.18);border-left-color:var(--gold)}
button{font:inherit;font-size:12.5px;padding:4px 11px;border:1.5px solid var(--line-strong);border-radius:9px;background:var(--paper);color:var(--ink);cursor:pointer;white-space:nowrap;box-shadow:1px 1px 0 rgba(23,34,15,.12);transition:transform .14s ease,box-shadow .14s ease,background .14s ease}
button:hover{border-color:var(--ink);background:var(--faint);transform:translate(-1px,-1px);box-shadow:2px 2px 0 rgba(23,34,15,.14)}
button:disabled{cursor:default;color:var(--muted);opacity:.6;transform:none;box-shadow:none}
button.primary{background:var(--moss);border-color:var(--moss-deep);color:var(--cream)}
button.primary:hover:not(:disabled){background:var(--moss-deep)}
.mark,.listen{flex:none;visibility:hidden}
.row:hover .mark,.row.marked .mark,.row:hover .listen,.row.playing .listen{visibility:visible}
.row.marked .mark{border-color:var(--gold);background:var(--gold);color:var(--ink)}
.selbar{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:0 0 10px;padding:10px 13px;background:rgba(232,176,46,.16);border:1.5px solid var(--gold);border-radius:12px;font-size:13px;box-shadow:var(--shadow-hard)}
.selbar[hidden]{display:none}
.selbar .sel-info{flex:1;min-width:180px}
.custom-marks{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.custom-marks:empty{display:none}
.pill{display:inline-flex;align-items:center;gap:6px;padding:2px 9px;background:rgba(232,176,46,.2);border:1px solid rgba(232,176,46,.5);border-radius:999px;font-size:12.5px}
.pill button{border:0;background:transparent;padding:0 2px;font-size:13px;line-height:1;color:var(--muted);box-shadow:none}
.dock{position:fixed;left:0;right:0;bottom:0;display:flex;align-items:center;flex-wrap:wrap;gap:10px;padding:11px 24px;background:var(--ink);color:var(--cream);border-top:2px solid var(--gold);z-index:20}
.dock .count{color:var(--gold-soft);font-size:13.5px}
.dock .status{font-size:13px;color:var(--gold-soft)}
.dock .status.err{color:#F3A787}
.dock button{background:transparent;color:var(--cream);border-color:rgba(244,239,223,.32);box-shadow:none}
.dock button:hover:not(:disabled){background:rgba(244,239,223,.12);color:var(--cream)}
.dock button.primary{background:var(--gold);border-color:var(--gold);color:var(--ink)}
.dock button.primary:hover:not(:disabled){background:var(--gold-soft)}
.sheet{margin:0 24px 18px;padding:15px 18px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
.sheet h2{margin:0 0 8px;font-size:17px}
.sheet pre{margin:0;white-space:pre-wrap;word-break:break-all;font:13px/1.7 var(--mono)}
@media (max-width:720px){
  main{flex-direction:column}
  .stage{position:static;width:100%;max-width:none}
  .stage video{max-height:50vh}
  .mark,.listen{visibility:visible}
  .dock{padding:10px 14px}
  .sheet{margin:0 12px 16px}
  header,.compare-bar{padding-left:14px;padding-right:14px}
  .lines{padding:12px 12px 28px}
}
"""

# 页面里的全部交互：点行定位、筛选对比、已剪行试听原片音频、划词精确标错、一键同源提交工作台（并保留离线复制兜底）。
# 工程与启动脚本的位置写在 <body> 的 data 属性上，指令与提交照它们拼。
SCRIPT = """(function () {
  var body = document.body;
  var player = document.querySelector(".stage video, .stage .audio-card audio");
  var orig = document.getElementById("orig-audio");
  var origLabel = document.getElementById("orig-label");
  var origStop = document.getElementById("orig-stop");
  var lines = document.getElementById("lines");
  var filters = document.getElementById("filters");
  var selbar = document.getElementById("selbar");
  var selInfo = document.getElementById("sel-info");
  var selCut = document.getElementById("sel-cut");
  var selKeep = document.getElementById("sel-keep");
  var selCancel = document.getElementById("sel-cancel");
  var customBox = document.getElementById("custom-marks");
  var count = document.getElementById("count");
  var submitBtn = document.getElementById("submit");
  var submitStatus = document.getElementById("submit-status");
  var make = document.getElementById("make");
  var outbox = document.getElementById("outbox");
  var out = document.getElementById("out");
  var origEnd = null;
  var pendingSel = null;
  var customMarks = [];
  var nextCustomId = 1;
  function clock(seconds) {
    var whole = Math.max(Math.round(seconds), 0);
    return Math.floor(whole / 60) + ":" + ("0" + (whole % 60)).slice(-2);
  }
  function fmtSec(n) {
    var s = Number(n).toFixed(3).replace(/0+$/, "");
    return s.charAt(s.length - 1) === "." ? s + "0" : s;
  }
  function markedRows() { return lines.querySelectorAll(".row.marked"); }
  function collectMarks() {
    var items = [], rows = markedRows(), index, row, from, to, text, ask;
    for (index = 0; index < rows.length; index++) {
      row = rows[index];
      from = parseFloat(row.getAttribute("data-from"));
      to = parseFloat(row.getAttribute("data-to"));
      text = row.getAttribute("data-text") || "";
      ask = row.getAttribute("data-ask") === "cut" ? "cut" : "restore";
      items.push({
        action: ask,
        from: from,
        to: to,
        out: row.getAttribute("data-out"),
        kind: row.getAttribute("data-kind") || "",
        text: text,
        source: "row"
      });
    }
    for (index = 0; index < customMarks.length; index++) {
      var m = customMarks[index];
      items.push({
        action: m.action,
        from: m.from,
        to: m.to,
        out: null,
        kind: m.action === "restore" ? "划词恢复" : "划词补剪",
        text: m.text,
        source: "selection"
      });
    }
    items.sort(function (a, b) { return a.from - b.from || a.to - b.to; });
    return items;
  }
  function renderCustomPills() {
    if (!customBox) { return; }
    customBox.textContent = "";
    var index;
    for (index = 0; index < customMarks.length; index++) {
      (function (m) {
        var pill = document.createElement("span");
        pill.className = "pill";
        var label = (m.action === "cut" ? "划词补剪 " : "划词恢复 ") + fmtSec(m.from) + "–" + fmtSec(m.to) + "s：「" + m.text + "」";
        pill.appendChild(document.createTextNode(label));
        var del = document.createElement("button");
        del.type = "button";
        del.textContent = "×";
        del.title = "取消这条划词标记";
        del.addEventListener("click", function () {
          var j;
          for (j = 0; j < m.nodes.length; j++) { m.nodes[j].classList.remove("w-marked"); }
          customMarks = customMarks.filter(function (x) { return x.id !== m.id; });
          renderCustomPills();
          refresh();
        });
        pill.appendChild(del);
        customBox.appendChild(pill);
      })(customMarks[index]);
    }
  }
  function refresh() {
    var total = collectMarks().length;
    count.textContent = total ? "标了 " + total + " 处" : "还没标记";
    make.disabled = !total;
    if (submitBtn) { submitBtn.disabled = !total; }
  }
  function clearPlaying() {
    var current = lines.querySelectorAll(".row.playing"), index;
    for (index = 0; index < current.length; index++) { current[index].classList.remove("playing"); }
  }
  function stopOrig() {
    origEnd = null;
    if (orig && !orig.paused) { orig.pause(); }
    clearPlaying();
    if (origStop) { origStop.hidden = true; }
    if (origLabel) { origLabel.textContent = "原片试听：点任意「已剪」行可试听当时剪掉的原声"; }
  }
  function playOrigSnippet(row) {
    if (!orig) { return; }
    var from = parseFloat(row.getAttribute("data-from"));
    var to = parseFloat(row.getAttribute("data-to"));
    if (isNaN(from) || isNaN(to) || to <= from) { return; }
    if (player && !player.paused) { player.pause(); }
    origEnd = null;
    clearPlaying();
    row.classList.add("playing");
    if (origLabel) {
      origLabel.textContent = "正在试听原片 " + from + "–" + to + " 秒（" + (row.getAttribute("data-kind") || "已剪") + "）";
    }
    if (origStop) { origStop.hidden = false; }
    orig.currentTime = from;
    origEnd = to;
    orig.play();
  }
  if (orig) {
    orig.addEventListener("timeupdate", function () {
      if (origEnd !== null && orig.currentTime >= origEnd) {
        stopOrig();
      }
    });
  }
  if (origStop) {
    origStop.addEventListener("click", stopOrig);
  }
  if (filters) {
    filters.addEventListener("click", function (event) {
      var btn = event.target && event.target.closest ? event.target.closest("button.flt") : null;
      if (!btn) { return; }
      var all = filters.querySelectorAll("button.flt"), index;
      for (index = 0; index < all.length; index++) { all[index].classList.remove("on"); }
      btn.classList.add("on");
      lines.setAttribute("data-filter", btn.getAttribute("data-filter") || "all");
    });
  }
  function inspectSelection() {
    if (!selbar || !window.getSelection) { return; }
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
      pendingSel = null;
      selbar.hidden = true;
      return;
    }
    var range = sel.getRangeAt(0);
    var activeFilter = lines.getAttribute("data-filter") || "all";
    var words = lines.querySelectorAll(".w[data-from][data-to]");
    var hit = [], index, node, rowEl;
    for (index = 0; index < words.length; index++) {
      node = words[index];
      rowEl = node.closest(".row");
      if (rowEl) {
        if (activeFilter === "kept" && rowEl.classList.contains("cut")) { continue; }
        if (activeFilter === "cut" && rowEl.classList.contains("kept")) { continue; }
      }
      try {
        if (range.intersectsNode(node)) { hit.push(node); }
      } catch (e) {}
    }
    if (!hit.length) {
      pendingSel = null;
      selbar.hidden = true;
      return;
    }
    var minFrom = Infinity, maxTo = -Infinity, parts = [], hasKept = false, hasCut = false;
    for (index = 0; index < hit.length; index++) {
      node = hit[index];
      var f = parseFloat(node.getAttribute("data-from"));
      var t = parseFloat(node.getAttribute("data-to"));
      if (!isNaN(f) && f < minFrom) { minFrom = f; }
      if (!isNaN(t) && t > maxTo) { maxTo = t; }
      parts.push(node.textContent || "");
      var parentRow = node.closest(".row");
      if (parentRow && parentRow.classList.contains("cut")) { hasCut = true; } else { hasKept = true; }
    }
    if (!isFinite(minFrom) || !isFinite(maxTo) || maxTo <= minFrom) {
      pendingSel = null;
      selbar.hidden = true;
      return;
    }
    pendingSel = { from: minFrom, to: maxTo, text: parts.join("").trim(), nodes: hit };
    selInfo.textContent = "已划选原片 " + fmtSec(minFrom) + "–" + fmtSec(maxTo) + " 秒：「" + pendingSel.text + "」";
    if (selCut) { selCut.hidden = !hasKept && hasCut; }
    if (selKeep) { selKeep.hidden = !hasCut && hasKept; }
    selbar.hidden = false;
  }
  function addSelectionMark(action) {
    if (!pendingSel) { return; }
    var index;
    for (index = 0; index < pendingSel.nodes.length; index++) {
      pendingSel.nodes[index].classList.add("w-marked");
    }
    customMarks.push({
      id: nextCustomId++,
      action: action,
      from: pendingSel.from,
      to: pendingSel.to,
      text: pendingSel.text,
      nodes: pendingSel.nodes
    });
    pendingSel = null;
    if (selbar) { selbar.hidden = true; }
    if (window.getSelection) { try { window.getSelection().removeAllRanges(); } catch (e) {} }
    renderCustomPills();
    refresh();
  }
  lines.addEventListener("mouseup", inspectSelection);
  if (selCut) { selCut.addEventListener("click", function () { addSelectionMark("cut"); }); }
  if (selKeep) { selKeep.addEventListener("click", function () { addSelectionMark("restore"); }); }
  if (selCancel) {
    selCancel.addEventListener("click", function () {
      pendingSel = null;
      selbar.hidden = true;
      if (window.getSelection) { try { window.getSelection().removeAllRanges(); } catch (e) {} }
    });
  }
  function instruction() {
    var items = collectMarks(), parts = [], cuts = [], restores = [], index, item, from, to;
    for (index = 0; index < items.length; index++) {
      item = items[index];
      from = fmtSec(item.from);
      to = fmtSec(item.to);
      if (item.action === "cut") {
        var at = item.out !== null && item.out !== undefined && item.out !== "" ? "成片 " + clock(parseFloat(item.out)) + " 处（原片 " + from + "–" + to + " 秒）" : "原片 " + from + "–" + to + " 秒（划词）";
        parts.push("【该剪没剪】" + at + "：「" + item.text + "」");
        cuts.push("--剪 " + from + "-" + to);
      } else {
        parts.push("【别剪这段】原片 " + from + "–" + to + " 秒（" + (item.kind || "剪掉") + "）：「" + item.text + "」");
        restores.push("--恢复 " + from + "-" + to);
      }
    }
    var command = "python3 \\"" + body.getAttribute("data-script") + "\\" amend \\"" + body.getAttribute("data-project") + "\\" " + cuts.concat(restores).join(" ");
    return "剪口播回改（我在审查里标了 " + items.length + " 处）：\\n\\n" + parts.join("\\n") +
      "\\n\\n请运行：\\n" + command +
      "\\n（在 Windows 上把 python3 换成 py；时间都是原片时间线上的秒。）" +
      "\\n改完先跑 cut-audio → preview 看音频版，确认后再跑 cut → verify → qa → preview 出最终视频。";
  }
  function legacy(value) {
    var area = document.createElement("textarea"), ok = false;
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(area);
    return ok;
  }
  function copy(value, button) {
    var done = function () {
      var old = button.textContent;
      button.textContent = "已复制";
      button.disabled = true;
      setTimeout(function () { button.textContent = old; button.disabled = false; refresh(); }, 1500);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(value).then(done, function () { if (legacy(value)) { done(); } });
      return;
    }
    if (legacy(value)) { done(); }
  }
  function setStatus(text, isErr) {
    if (!submitStatus) { return; }
    submitStatus.textContent = text;
    submitStatus.className = isErr ? "status err" : "status";
  }
  if (submitBtn) {
    submitBtn.addEventListener("click", function () {
      var items = collectMarks();
      if (!items.length) { return; }
      var payload = {
        project: body.getAttribute("data-project"),
        marks: items.map(function (item) {
          return { action: item.action, from: item.from, to: item.to, text: item.text, kind: item.kind, source: item.source };
        })
      };
      if (window.location.protocol === "file:") {
        var offlineText = instruction();
        out.textContent = offlineText;
        outbox.hidden = false;
        setStatus("这里不是在工作台里打开的——已展开指令，点「复制回改指令」粘回对话即可。", true);
        return;
      }
      submitBtn.disabled = true;
      setStatus("正在提交…", false);
      fetch("/api/shencha/marks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (resp) {
        return resp.json().then(function (data) { return { ok: resp.ok, data: data }; });
      }).then(function (res) {
        submitBtn.disabled = false;
        if (res.ok && res.data && res.data.ok) {
          setStatus(res.data["提示"] || ("已提交 " + items.length + " 处，回到 AI 对话里说「按我标出的继续剪」就行。"), false);
        } else {
          var msg = (res.data && res.data["错误"]) || "提交失败";
          setStatus(msg + "——也可点「复制回改指令」粘回对话。", true);
          out.textContent = instruction();
          outbox.hidden = false;
        }
      }, function () {
        submitBtn.disabled = false;
        setStatus("连不上工作台接口——已展开指令，点「复制回改指令」粘回对话即可。", true);
        out.textContent = instruction();
        outbox.hidden = false;
      });
    });
  }
  lines.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var mark = target.closest("button.mark");
    if (mark) {
      mark.closest(".row").classList.toggle("marked");
      refresh();
      return;
    }
    var listen = target.closest("button.listen");
    if (listen) {
      playOrigSnippet(listen.closest(".row"));
      return;
    }
    var sel = window.getSelection ? window.getSelection().toString().trim() : "";
    if (sel) { return; }
    var keptRow = target.closest(".row.kept");
    if (keptRow && player) {
      stopOrig();
      clearPlaying();
      keptRow.classList.add("playing");
      player.currentTime = parseFloat(keptRow.getAttribute("data-t"));
      player.play();
      return;
    }
    var cutRow = target.closest(".row.cut");
    if (cutRow && orig) {
      playOrigSnippet(cutRow);
    }
  });
  make.addEventListener("click", function () {
    var text = instruction();
    out.textContent = text;
    outbox.hidden = false;
    copy(text, make);
  });
  refresh();
})();
"""


def _render_words(row: Row) -> str:
    """把一行的词渲染成带精确词边界 data-from/data-to 的片段；已剪行逐词套 <del>。"""
    if not row.words:
        return escape(row.text) if row.kept else f"<del>{escape(row.text)}</del>"
    parts: list[str] = []
    for word in row.words:
        inner = escape(word.text) if row.kept else f"<del>{escape(word.text)}</del>"
        parts.append(f'<span class="w" data-from="{num(word.start)}" data-to="{num(word.end)}">{inner}</span>')
    return "".join(parts)


def render(
    *,
    title: str,
    serial: str,
    version: int,
    source_name: str,
    source_duration: float,
    cut_duration: float,
    removed_summary: Sequence[str],
    page_rows: Sequence[Row],
    project: Path,
    script: Path,
    media_mode: str = "video",
    source_audio_name: str | None = None,
    removed_count: int | None = None,
    removed_seconds: float | None = None,
) -> str:
    """把审查页渲染成一页自包含的 HTML（支持音频预览版与视频成片版）。会员与 agent 写的每一个字都转义过。"""
    today = brain.today()
    kept_count = sum(1 for row in page_rows if row.kept)
    cut_count = len(page_rows) - kept_count
    del_count = removed_count if removed_count is not None else cut_count
    del_seconds = (
        removed_seconds
        if removed_seconds is not None
        else sum(max(0.0, row.end - row.start) for row in page_rows if not row.kept)
    )
    lines: list[str] = []
    for row in page_rows:
        text_attr = escape(row.text, quote=True)
        out = row.out if row.out is not None else 0.0
        when = clock(row.out) if row.kept and row.out is not None else f"原片 {clock(row.start)}"
        body_html = _render_words(row)
        if row.kept:
            lines.append(
                f'<div class="row kept" data-ask="cut" data-t="{num(out)}" data-out="{num(out)}"'
                f' data-from="{num(row.start)}" data-to="{num(row.end)}" data-text="{text_attr}">'
                f'<span class="when">{escape(when)}</span><span class="text">{body_html}</span>'
                f'<button type="button" class="mark">该剪没剪</button></div>'
            )
        else:
            playable_cls = " playable" if source_audio_name else ""
            listen_btn = '<button type="button" class="listen">试听原片</button>' if source_audio_name else ""
            lines.append(
                f'<div class="row cut{playable_cls}" data-ask="keep" data-from="{num(row.start)}" data-to="{num(row.end)}"'
                f' data-kind="{escape(row.kind, quote=True)}" data-text="{text_attr}">'
                f'<span class="when">{escape(when)}</span><span class="text">{body_html}</span>'
                f'<span class="why">剪·{escape(row.kind)}</span>'
                f'{listen_btn}'
                f'<button type="button" class="mark">别剪这段</button></div>'
            )
    removed_line = "、".join(removed_summary) if removed_summary else "一段也没剪"
    is_audio = media_mode == "audio"
    mode_badge = "音频预览版" if is_audio else "视频成片版"
    if is_audio:
        stage_player = (
            '<div class="audio-card">\n'
            '<div class="audio-tag">纯音频快剪预览（无需等视频渲染，确认满意后再一次性出最终视频）</div>\n'
            f'<audio controls preload="metadata" src="{AUDIO_NAME}"></audio>\n'
            '</div>'
        )
        stage_hint = "点右侧保留行跳到剪后音频对应位置；点已剪行可直接试听当时剪掉的原片声音。"
    else:
        stage_player = f'<video controls preload="metadata" src="{VIDEO_NAME}"></video>'
        stage_hint = "视频就是这一版的成片；在工作台里拖着看也行（按段取，不用等它下完）。"
    orig_block = ""
    if source_audio_name:
        orig_block = (
            '\n<div class="orig-box" id="orig-box">\n'
            '<div class="orig-head"><span id="orig-label">原片试听：点任意「已剪」行可试听当时剪掉的原声</span>'
            '<button type="button" id="orig-stop" hidden>停止试听</button></div>\n'
            f'<audio id="orig-audio" controls preload="metadata" src="{escape(source_audio_name, quote=True)}"></audio>\n'
            '</div>'
        )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)}</title>
<style>
{theme.css(True)}{STYLE}</style>
</head>
<body data-project="{escape(str(project), quote=True)}" data-script="{escape(str(script), quote=True)}" data-mode="{escape(media_mode, quote=True)}">
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt=""><b>Make Money Buddy</b><em>剪口播</em></div><div class="spacer"></div><span class="meta">第 {version} 版 · {today}</span></header>
<header>
<div class="title-line"><h1>{escape(title)}</h1><span class="mode-tag">{mode_badge}</span></div>
<p class="meta">编号 {escape(serial)} · 第 {version} 版 · {today} · 原片 {source_duration:.1f} 秒 → 成片 {cut_duration:.1f} 秒 · 剪掉：{escape(removed_line)}</p>
<p class="meta">逐条核对：点保留行跳到剪后位置，点已剪行试听原片片段；拿不准的点「该剪没剪 / 别剪这段」，再点下面按钮交给 AI 补剪。</p>
</header>
<div class="compare-bar">
<div class="stats">原片 <strong>{source_duration:.1f} 秒</strong> → 剪后 <strong>{cut_duration:.1f} 秒</strong> · <strong>共剪掉 {del_count} 处</strong>，共 <strong>{del_seconds:.1f} 秒</strong></div>
<div class="filters" id="filters">
<button type="button" class="flt on" data-filter="all">全部对比（{len(page_rows)}）</button>
<button type="button" class="flt" data-filter="kept">只看保留（{kept_count}）</button>
<button type="button" class="flt" data-filter="cut">只看已剪（{cut_count}）</button>
</div>
</div>
<main>
<section class="stage">
{stage_player}{orig_block}
<p class="hint">{stage_hint}</p>
</section>
<section class="lines" id="lines" data-filter="all">
<div class="selbar" id="selbar" hidden>
<span class="sel-info" id="sel-info"></span>
<button type="button" id="sel-cut" class="primary">标为「该剪没剪」</button>
<button type="button" id="sel-keep">标为「别剪这段」</button>
<button type="button" id="sel-cancel">取消</button>
</div>
<div class="custom-marks" id="custom-marks"></div>
{chr(10).join(lines)}
</section>
</main>
<div class="sheet" id="outbox" hidden>
<h2>回改指令（已复制，粘回你正在用的 AI 对话里就行）</h2>
<pre id="out"></pre>
</div>
<footer class="dock">
<span class="count" id="count">还没标记</span>
<button type="button" id="submit" class="primary" disabled>提交给 AI 补剪</button>
<button type="button" id="make" disabled>复制回改指令</button>
<span class="status" id="submit-status"></span>
</footer>
<script>
{SCRIPT}</script>
</body>
</html>
"""


# ---- 写成交付物：同一份审查（同一个工程）的各版归在一起 ----


def existing(home: Path) -> dict[str, list[tuple[int, str]]]:
    """已经出过的审查页：工程的位置 → 各版（版本号，编号）。"""
    found: dict[str, list[tuple[int, str]]] = {}
    root = deliverable.folder(home) / SKILL
    if not root.is_dir():
        return found
    for manifest_path in sorted(root.glob("*/manifest.json")):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("工程"), str) and isinstance(data.get("版本"), int):
            found.setdefault(data["工程"], []).append((data["版本"], str(data.get("编号", ""))))
    return found


def next_serial(home: Path) -> str:
    """下一份审查页的编号：现有最大的加一，至少从 001 起。"""
    numbers: list[int] = []
    root = deliverable.folder(home) / SKILL
    if root.is_dir():
        for one in root.glob("*-v*"):
            head = one.name.split("-v", 1)[0]
            if head.isdigit():
                numbers.append(int(head))
    return f"{max(numbers, default=0) + 1:03d}"


def write(
    home: Path,
    *,
    project: Path,
    script: Path,
    title: str,
    source_name: str,
    source_duration: float,
    cut_duration: float,
    removed_summary: Sequence[str],
    page_rows: Sequence[Row],
    cut_file: Path,
    brain_pages: Sequence[str] | None,
    qa_note: str,
    media_mode: str = "video",
    source_audio: Path | None = None,
    removed_count: int | None = None,
    removed_seconds: float | None = None,
    project_serial: str = "",
) -> tuple[Path, str, int]:
    """把审查页写成交付物（成片或剪后音频随页复制进目录，可选带上原片音频试听），返回（交付物的目录，编号，版本）。

    同一个工程的各版归在同一个编号下，旧的一版一个字节不动（确认前不覆盖旧版本）。
    brain_pages 不写时关联这条视频的内容记录（brain/shipin/<编号>.md，同一个编号）。
    """
    known = existing(home)
    given = str(project)
    serial = max(known[given], key=lambda item: item[0])[1] if given in known else next_serial(home)
    versions = [version for version, _ in known.get(given, [])]
    version = max(versions, default=0) + 1
    pages = list(brain_pages) if brain_pages is not None else [f"brain/shipin/{serial}.md"]
    is_audio = media_mode == "audio"
    media_name = AUDIO_NAME if is_audio else VIDEO_NAME
    files: dict[str, Path] = {media_name: cut_file}
    source_audio_name: str | None = None
    if source_audio is not None and source_audio.is_file():
        source_audio_name = SOURCE_AUDIO_NAME
        files[source_audio_name] = source_audio
    html = render(
        title=title,
        serial=serial,
        version=version,
        source_name=source_name,
        source_duration=source_duration,
        cut_duration=cut_duration,
        removed_summary=removed_summary,
        page_rows=page_rows,
        project=project,
        script=script,
        media_mode=media_mode,
        source_audio_name=source_audio_name,
        removed_count=removed_count,
        removed_seconds=removed_seconds,
    )
    prefix = "音频预览 · " if is_audio else ""
    manifest: dict[str, object] = {
        "标题": title,
        "类型": TYPE,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": pages,
        "摘要": f"{prefix}原片 {source_duration:.0f} 秒 → 剪后 {cut_duration:.0f} 秒；{removed_summary[0] if removed_summary else '一段也没剪'}",
        "工程": given,
        "素材": source_name,
        "模式": "音频" if is_audio else "视频",
        "本地接口": list(LOCAL_APIS),
        "QA": qa_note,
    }
    if project_serial:
        manifest["项目"] = project_serial
    placed = deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html, files=files)
    return placed, serial, version
