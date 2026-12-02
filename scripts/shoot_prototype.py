# -*- coding: utf-8 -*-
"""为静态原型生成演示截图。

做法：读取 prototype/index.html，在 </body> 前注入一段设置当前身份与页面的脚本，
生成临时 HTML，再由 headless Edge 截图。仅用于产出报告插图，不修改原型本体。

用法：python scripts/shoot_prototype.py            # 生成 _tmp/shot-*.html
      （随后由 build 脚本或命令行调用 Edge 截图）
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "prototype", "index.html")
TMP = os.path.join(ROOT, "_tmp")

# 每张截图：文件名、身份（None 表示登录页）、页面、Tab、结果文件
SHOTS = [
    {"name": "01-login", "user": None, "page": None},
    {"name": "02-todo-lead", "user": "lead", "page": "todo"},
    {"name": "03-confirm-3of4", "user": "zhao", "page": "confirm"},
    {"name": "04-review-admin", "user": "admin", "page": "review"},
    {"name": "05-trace", "user": "admin", "page": "trace", "traceFile": "fig3_curve.png"},
    {"name": "06-sharing", "user": "viewer", "page": "sharing"},
    {"name": "07-paper-materials", "user": "lead", "page": "paper", "tab": "materials"},
]


def build_html(spec, html):
    # 关掉入场动画：.content 上有 fadeUp 动画，无头截图可能截在 opacity:0 的中间态
    no_anim = "<style>*{animation:none!important;transition:none!important}</style>\n"
    html = html.replace("</body>", no_anim + "</body>")
    if spec["user"] is None:
        return html
    cs = json.dumps(spec, ensure_ascii=False)
    inject = (
        "<script>\n"
        "(function () {\n"
        "  var spec = %s;\n"
        "  state.currentUserId = spec.user;\n"
        "  state.page = spec.page;\n"
        "  state.modal = null;\n"
        "  state.expandedBatch = null;\n"
        "  if (spec.tab) state.paperTab = spec.tab;\n"
        "  if (spec.traceFile) state.traceFile = spec.traceFile;\n"
        "  render();\n"
        "  window.scrollTo(0, 0);\n"
        "})();\n"
        "</script>\n" % cs
    )
    return html.replace("</body>", inject + "</body>")


def main():
    os.makedirs(TMP, exist_ok=True)
    with open(SRC, encoding="utf-8") as fh:
        html = fh.read()
    out = []
    for spec in SHOTS:
        path = os.path.join(TMP, "shot-" + spec["name"] + ".html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(build_html(spec, html))
        out.append(path)
        print(path)
    return out


if __name__ == "__main__":
    main()
