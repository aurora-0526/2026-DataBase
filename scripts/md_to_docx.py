# -*- coding: utf-8 -*-
"""把 Markdown 章节追加进 Word 文档（用于合并第一阶段报告）。

支持：#/##/### 标题、段落、- 列表、``` 代码块、Markdown 管道表格、**加粗**、`行内代码`。

用法：
    python scripts/md_to_docx.py --base docs/阶段性成果报告-第一阶段.docx \
        --md docs/最终报告-新增章节.md --out docs/科研论文原始数据汇交管理平台-最终报告.docx

不带 --base 时新建文档。
"""
import argparse
import os
import re
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

BOLD_RE = re.compile(r"(\*\*.+?\*\*|`.+?`)")


def add_runs(paragraph, text):
    """把 **加粗** 与 `等宽` 转成 run，其余按普通文本。"""
    for part in BOLD_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
        else:
            paragraph.add_run(part)
    return paragraph


def set_cell_shading(cell, color="F2F5F8"):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def strip_markdown(text):
    """去掉表格/标题里不便渲染的行内标记。"""
    return text.replace("**", "").replace("`", "")


def display_len(text):
    """中文/全角按 2 个宽度计算，用于按内容分配列宽。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)


def add_table(doc, rows, style="Table Grid"):
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=1, cols=len(header))
    try:
        table.style = style
    except KeyError:
        pass
    table.autofit = True
    font_size = Pt(8) if len(header) >= 4 else Pt(8.5)
    for i, text in enumerate(header):
        cell = table.rows[0].cells[i]
        cell.text = ""
        paragraph = cell.paragraphs[0]
        run = paragraph.add_run(strip_markdown(text))
        run.bold = True
        run.font.size = font_size
        set_cell_shading(cell)
    for row in body:
        cells = table.add_row().cells
        for i in range(len(header)):
            value = strip_markdown(row[i]) if i < len(row) else ""
            cells[i].text = ""
            paragraph = cells[i].paragraphs[0]
            run = paragraph.add_run(value)
            run.font.size = font_size

    # 按“显示宽度”分配列宽：中文算 2，长英文标识符也不至于被挤断
    section = doc.sections[0]
    available = section.page_width - section.left_margin - section.right_margin
    weights = []
    for index in range(len(header)):
        longest = max(
            (display_len(strip_markdown(row[index])) if index < len(row) else 0) for row in rows
        )
        weights.append(min(max(longest, 16), 30))
    total = float(sum(weights))
    widths = [int(available * weight / total) for weight in weights]
    table.autofit = False
    for index, width in enumerate(widths):
        table.columns[index].width = width
        for row in table.rows:
            row.cells[index].width = width
    return table


def split_row(line):
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return cells


def is_separator(line):
    return bool(re.match(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$", line.strip()))


def add_code_block(doc, lines):
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(12)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(8)
    run = paragraph.add_run("\n".join(lines))
    run.font.name = "Consolas"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x1F, 0x2D, 0x3D)
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), "F5F7FA")
    paragraph._p.get_or_add_pPr().append(shading)


def append_markdown(doc, md_path):
    lines = open(md_path, encoding="utf-8").read().splitlines()
    i = 0
    first_h1 = True
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            add_code_block(doc, code)
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and is_separator(lines[i + 1]):
            rows = [split_row(stripped)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            add_table(doc, rows)
            doc.add_paragraph()
            continue

        match = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if match:
            level = len(match.group(1))
            text = strip_markdown(match.group(2).strip())
            if level == 1 and not first_h1:
                doc.add_page_break()
            heading = doc.add_heading(text, level=min(level, 3))
            for run in heading.runs:
                run.font.color.rgb = RGBColor(0x0F, 0x2A, 0x4A)
            first_h1 = False
            i += 1
            continue

        if stripped.startswith(("- ", "* ", "• ")):
            paragraph = doc.add_paragraph(style="List Bullet")
            add_runs(paragraph, stripped[2:].strip())
            i += 1
            continue

        if re.match(r"^\d+\.\s+", stripped):
            paragraph = doc.add_paragraph(style="List Number")
            add_runs(paragraph, re.sub(r"^\d+\.\s+", "", stripped))
            i += 1
            continue

        if stripped.startswith(">"):
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            run = paragraph.add_run(stripped.lstrip("> ").strip())
            run.italic = True
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x55, 0x5F, 0x6B)
            i += 1
            continue

        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Pt(0)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        add_runs(paragraph, stripped)
        i += 1
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", help="已有 docx（可选）")
    parser.add_argument("--md", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-page-break-first", action="store_true",
                        help="第一个一级标题前不分页")
    args = parser.parse_args()

    if args.base:
        doc = Document(args.base)
    else:
        doc = Document()
        from docx.shared import Cm

        section = doc.sections[0]
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        doc.styles["Normal"].font.name = "宋体"
        doc.styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
        doc.styles["Normal"].font.size = Pt(10.5)

    if args.no_page_break_first:
        # 用一个临时标记骗过“第一个 H1 不分页”的逻辑：先写入空 H1 再删掉过于繁琐，
        # 这里直接把追加内容整体前置分页交给调用方控制。
        pass

    append_markdown(doc, args.md)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    doc.save(args.out)
    print("已生成：%s" % args.out)


if __name__ == "__main__":
    sys.exit(main())
