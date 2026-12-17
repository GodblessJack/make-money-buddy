"""工作台共享设计系统：命名色、字体角色、logo、金线/深色舞台样式与基础组件。

服务端页面与交付物渲染时从这里取同一套 token 与组件 CSS：
- 工作台里的页面按同源地址 /assets/mmb-theme/ 取字体；logo 用 data URI 内联。
- 交付物需要完全自包含时用 ``css(inline_font=True)``，把字体内联成 data URI。
所有样式都不引用外网；只用 Python 标准库。
"""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

# 包内的主题资产目录：字体、logo 与图谱库都随包走。
ASSETS = Path(__file__).resolve().parent / "assets"

# 六个命名色（与原型一致）。
TOKENS: dict[str, str] = {
    "ink": "#17220F",
    "moss": "#4E6A1C",
    "gold": "#E8B02E",
    "ember": "#D45A2C",
    "jade": "#2B7A72",
    "paper": "#F4EFDF",
}

# 字体角色：展示标题 / 正文 / 数据与眉标。
FONT_ROLES: dict[str, str] = {
    "display": '"Smiley Sans", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif',
    "body": '"Noto Sans CJK SC", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
    "mono": '"Noto Sans Mono CJK SC", "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
}

# 工作台同源白名单用的名字与文件（见 mmb/workbench.py 的 ASSET_DIRS）。
THEME_ASSET = "mmb-theme"
THEME_FILES = frozenset({"smiley-oblique.woff2", "logo.png"})
GRAPH_ASSET = "mmb-graph"
GRAPH_FILES = frozenset({"3d-force-graph.min.js"})
THREE_ASSET = "mmb-three"
THREE_FILES = frozenset(
    {
        "three.module.min.js",
        "three.core.min.js",
        "THREE-LICENSE.txt",
        "brand-earcup.png",
        "brand-mining.png",
        "GLTFLoader.js",
        "BufferGeometryUtils.js",
        "SkeletonUtils.js",
        "Buddy-Matte.glb",
    }
)
FONT_URL = f"/assets/{THEME_ASSET}/smiley-oblique.woff2"


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


@lru_cache(maxsize=1)
def logo_data_uri() -> str:
    """品牌 logo 的 data URI（不请求外部资源）。"""
    return _data_uri(ASSETS / "logo.png", "image/png")


@lru_cache(maxsize=1)
def font_data_uri() -> str:
    """展示字体的 data URI（交付物自包含时用）。"""
    return _data_uri(ASSETS / "smiley-oblique.woff2", "font/woff2")


@lru_cache(maxsize=2)
def css(inline_font: bool = False) -> str:
    """共享设计系统 CSS：token、字体角色、基础组件、深色舞台与交付物顶栏。"""
    text = (ASSETS / "design-system.css").read_text(encoding="utf-8")
    font = font_data_uri() if inline_font else FONT_URL
    return text.replace("__FONT_URL__", font)


@lru_cache(maxsize=1)
def shell_css() -> str:
    """工作台壳的样式：共享设计系统 + 墨绿侧栏、顶栏、内容区与移动抽屉。"""
    return css(False) + "\n" + (ASSETS / "shell.css").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def legacy_css() -> str:
    """给还在用旧类名的服务端页面与交付物用的兼容层：套上同一套命名色与字体。"""
    return """
:root{--paper:#F4EFDF;--ink:#17220F;--muted:#6F7560;--line:rgba(23,34,15,.15);--soft:#FBF8ED;--accent:#4E6A1C;--button:#FBF8ED;--button-ink:#17220F;--mark:rgba(232,176,46,.28);--cut:#9A5B00;--badge:#EAF1DE}
body{background-color:#F4EFDF;background-image:radial-gradient(circle at 10% -5%,rgba(232,176,46,.14),transparent 34rem),radial-gradient(circle at 96% 2%,rgba(78,106,28,.10),transparent 30rem);color:#17220F;font-family:"Noto Sans CJK SC","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
h1,h2,h3{font-family:"Smiley Sans","Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif;font-weight:400;letter-spacing:.01em}
button,.btn{background:#FBF8ED;color:#17220F;border:1.5px solid rgba(23,34,15,.28);border-radius:11px;box-shadow:2px 2px 0 rgba(23,34,15,.14)}
button:hover,.btn:hover{border-color:#17220F}
article,.detail-block,.detail-preview,.fields div,.timeline,.next,.stage,.asset,.thumb,.card{background:#FBF8ED;border:1.5px solid rgba(23,34,15,.28);border-radius:16px;box-shadow:3px 4px 0 rgba(23,34,15,.10)}
.wrap{max-width:1200px;padding:30px 32px 64px}
.head h1{font-size:clamp(34px,4vw,48px);line-height:1.04}
"""


def style_tag(inline_font: bool = False) -> str:
    """可以直接放进 <head> 的 <style> 标签。"""
    return f"<style>{css(inline_font)}</style>"
