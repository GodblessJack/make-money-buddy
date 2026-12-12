#!/usr/bin/env node
// 动画·OpenFilm 版（mmb-donghua-openfilm）的页面冒烟：不开浏览器，把一页的脚本真跑一遍。
//
// 从标准输入读一段 JSON：{ "script": 页面 <script> 里的源码, "tree": 页面 <body> 的元素树 }。
// 在一个最小的 DOM 桩里执行脚本，再把 frame(t) 按几个时刻各画一遍（最后回到 0，看它是不是只依赖 t）。
// 结果以 JSON 写到标准输出：{ "ok": true } 或 { "ok": false, "error": "…" }。退出码 0 / 1。
//
// 抓的是静态语法检查看不出来的那类错：引用了数据里没有的键、调了不存在的方法、frame 里抛异常——
// 这些只有真跑才暴露，而 OpenFilm 看帧只会说「the page threw: …」，不给行号。

import { readFileSync } from "node:fs";
import vm from "node:vm";

function readInput() {
  try {
    return JSON.parse(readFileSync(0, "utf8"));
  } catch (error) {
    return { script: "", tree: null, error: `输入不是合法的 JSON：${error.message}` };
  }
}

// 元素节点：脚本用得到的那几个成员（children、textContent、style、appendChild、className）。
function element(tag) {
  const node = {
    tagName: tag,
    className: "",
    children: [],
    style: {
      setProperty(name, value) {
        this[name] = String(value);
      },
    },
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
  Object.defineProperty(node, "textContent", {
    get() {
      return this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join("");
    },
    set(value) {
      const text = String(value);
      // 浏览器里 children 只数元素节点：赋空串等于把子节点清空，不留一个空文字节点
      this.children = text ? [text] : [];
    },
  });
  return node;
}

// 把 Python 交来的元素树长成节点：{ "tag": "div", "attrs": { "id": "k1" }, "children": [ … , "文字" ] }
function grow(spec, byId) {
  if (typeof spec === "string") {
    return spec;
  }
  const node = element(String(spec.tag || "div"));
  for (const [name, value] of Object.entries(spec.attrs || {})) {
    if (name === "style") {
      // 内联样式是给浏览器看的；桩里脚本只写不读，别让它把 style 对象盖成字符串
      continue;
    }
    if (name === "id") {
      node.id = String(value);
      byId[String(value)] = node;
    } else if (name === "class") {
      node.className = String(value);
    } else {
      node[name] = String(value);
    }
  }
  for (const child of spec.children || []) {
    node.children.push(grow(child, byId));
  }
  return node;
}

const input = readInput();
const byId = {};
const sandbox = {
  console,
  Intl,
  Math,
  JSON,
  document: {
    getElementById(id) {
      return byId[String(id)] || null;
    },
    createElement: element,
  },
};
sandbox.window = sandbox;
// 有宿主（OpenFilm）在时页面不许自己起播放循环：这里冒充宿主，页面真起了循环就当场报错。
sandbox.filmHost = { version: "0.1", name: "mmb-page-smoke" };
sandbox.requestAnimationFrame = () => {
  throw new Error("页面自己起了播放循环（requestAnimationFrame）——画面要由宿主调 frame(t) 来画");
};

let failure = input.error || null;
if (!failure) {
  try {
    grow(input.tree, byId);
    vm.runInContext(String(input.script || ""), vm.createContext(sandbox), { filename: "page.js", timeout: 2000 });
    const film = sandbox.film;
    if (!film || typeof film.frame !== "function") {
      failure = "脚本跑完了，可 window.film 没有 frame(t)——多半是脚本中途抛了错";
    } else if (!(typeof film.duration === "number" && film.duration > 0)) {
      failure = `window.film.duration 不是正数（${film.duration}）`;
    } else {
      const span = film.duration;
      for (const t of [0, span * 0.25, span * 0.5, span * 0.999, 0]) {
        try {
          film.frame(t);
        } catch (error) {
          failure = `frame(${t.toFixed(3)}) 抛了错：${error.message}`;
          break;
        }
      }
    }
  } catch (error) {
    const where = typeof error.stack === "string" ? (error.stack.split("\n").find((line) => line.includes("page.js:")) || "").trim() : "";
    failure = `脚本抛了错：${error.message}${where ? `（${where.replace(/^at\s+/, "at ")}）` : ""}`;
  }
}

process.stdout.write(JSON.stringify(failure ? { ok: false, error: failure } : { ok: true }));
process.exit(failure ? 1 : 0);
