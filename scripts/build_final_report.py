# -*- coding: utf-8 -*-
"""生成最终报告：第一阶段报告（含目录）+ 第二阶段新增章节 + 附录 B。

处理三件事：
1. 封面从“阶段性成果报告（第一阶段）”改为“项目报告（完整版）”；
2. 把目录补上第六～十章与附录 B，并把附录 A 的目录项移到新章节之后；
3. 把第一阶段报告末尾的附录 A 整段摘出，追加新增章节后再放回，保证章节顺序正确。

用法：python scripts/build_final_report.py
"""
import copy
import os
import sys

from docx import Document
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from md_to_docx import append_markdown  # noqa: E402

ROOT = os.path.dirname(HERE)
BASE = os.path.join(ROOT, "docs", "阶段性成果报告-第一阶段.docx")
MD = os.path.join(ROOT, "docs", "最终报告-新增章节.md")
OUT = os.path.join(ROOT, "docs", "科研论文原始数据汇交管理平台-最终报告.docx")

NEW_TOC = [
    "六、数据库实现与编程",
    "七、应用系统实现",
    "八、测试",
    "九、部署与运行",
    "十、第二阶段完成情况与提高项说明",
]
NEW_TOC_AFTER_APPENDIX = "附录 B　第二阶段新增/变更的数据结构"


def paragraph_text(p):
    return "".join(node.text or "" for node in p.iter() if node.tag.endswith("}t")).strip()


def element_is_heading(element):
    ppr = element.find(qn("w:pPr"))
    if ppr is None:
        return False
    style = ppr.find(qn("w:pStyle"))
    if style is None:
        return False
    return style.get(qn("w:val"), "").startswith("Heading")


def set_text(paragraph, text):
    """保留第一个 run 的格式，替换整段文字。"""
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def clone_paragraph_after(template_p, text, anchor_p):
    """按模板段落格式新建一段文字，插到 anchor 之前。"""
    new_p = copy.deepcopy(template_p)
    for run in new_p.findall(qn("w:r")):
        new_p.remove(run)
    template_run = template_p.find(qn("w:r"))
    if template_run is not None:
        new_run = copy.deepcopy(template_run)
        for node in list(new_run):
            if node.tag in (qn("w:t"), qn("w:br"), qn("w:tab")):
                new_run.remove(node)
        from docx.oxml import OxmlElement

        text_el = OxmlElement("w:t")
        text_el.text = text
        text_el.set(qn("xml:space"), "preserve")
        new_run.append(text_el)
        new_p.append(new_run)
    anchor_p.addprevious(new_p)
    return new_p


def set_cell_text(cell, text):
    paragraph = cell.paragraphs[0]
    if paragraph.runs:
        paragraph.runs[0].text = text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(text)
    for extra in cell.paragraphs[1:]:
        extra._element.getparent().remove(extra._element)


PHASE1_TABLE_UPDATES = {
    "组织管理": "已完成基础；第二阶段实现多研究所隔离与对照演示（见第十章）",
    "文件与版本": "已完成基础；文件存本地目录，库中存存储标识与 SHA-256（见 7.3）",
    "确认与提醒": "已完成基础；提醒以站内待办与看板呈现，未实现邮件提醒",
    "实验追溯": "已完成基础；结果到运行的反向追溯 + 可视化链路图（见 7.7）",
    "共享授权": "已完成基础；授权有效期、撤销与下载统计（见 7.6）",
}


def update_phase1_tables(doc):
    """把第一阶段报告里“预留/拟”的表述更新为第二阶段的完成情况，避免前后矛盾。"""
    for table in doc.tables:
        header = [cell.text.strip() for cell in table.rows[0].cells]
        if header[:2] == ["能力项", "基础要求"]:
            for row in table.rows[1:]:
                key = row.cells[0].text.strip()
                if key in PHASE1_TABLE_UPDATES:
                    set_cell_text(row.cells[3], PHASE1_TABLE_UPDATES[key])
            break

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if "Flask（拟）" in cell.text:
                    set_cell_text(cell, cell.text.replace("Flask（拟）", "Flask（已实现）"))


def update_er_images_and_text(doc):
    """用当前 docs/er-*.png 替换第一阶段报告模板中的旧 E-R 图片，并补充口径说明。"""
    from PIL import Image
    names = ["er-0-overview.png", "er-1-org.png", "er-2-flow.png",
             "er-3-exp.png", "er-4-share.png"]
    shapes = doc.inline_shapes
    if len(shapes) < 1 + len(names):
        raise SystemExit("报告模板中的图片数量不足，无法替换 E-R 图")
    er_shapes = [shapes[i] for i in range(1, 1 + len(names))]
    for shape, name in zip(er_shapes, names):
        path = os.path.join(ROOT, "docs", name)
        with open(path, "rb") as fp:
            blob = fp.read()
        rid = shape._inline.graphic.graphicData.pic.blipFill.blip.embed
        doc.part.related_parts[rid]._blob = blob
        with Image.open(path) as img:
            width_px, height_px = img.size
        shape.height = int(shape.width * height_px / width_px)

    for p in doc.paragraphs:
        text = p.text.strip()
        if "识别结果：15 个实体、22 条联系" in text:
            suffix = "第一阶段识别 15 个实体、22 条联系；第二阶段实现新增论文维护成员、稿件结果引用、批次结果引用、下载日志 4 张表后，当前数据库共 27 张表，本章 E-R 图已按当前 27 张表更新，第二阶段新增表及其联系见第六章与附录 B。"
            if "当前数据库共 27 张表" not in p.text:
                set_text(p, p.text.rstrip() + suffix)
        elif text.startswith("图 2-1 是按业务域划分的概念对象总览"):
            suffix = "当前仓库的 E-R 图已补充第二阶段新增表；表 2-1 的 15 个实体保留第一阶段概念设计口径。"
            if "第二阶段新增表" not in p.text:
                set_text(p, p.text.rstrip() + suffix)


def main():
    doc = Document(BASE)
    body = doc.element.body
    paragraphs = doc.paragraphs

    update_phase1_tables(doc)
    update_er_images_and_text(doc)

    # ---------------- 封面 ----------------
    for p in paragraphs[:20]:
        text = p.text.strip()
        if text.startswith("阶段性成果报告"):
            set_text(p, "项目报告（完整版）")
        elif text.startswith("—— 项目任务书"):
            set_text(p, "—— 需求分析 · 数据库设计 · 系统实现 · 测试与部署 ——")
        elif text.startswith("完成日期"):
            set_text(p, "完成日期：2026 年 12 月")

    # ---------------- 目录 ----------------
    first_heading_index = next(
        (i for i, p in enumerate(paragraphs)
         if p.style is not None and p.style.name.startswith("Heading 1")), None)
    if first_heading_index is None:
        raise SystemExit("找不到正文第一个一级标题")

    toc_paragraphs = [p for p in paragraphs[:first_heading_index]
                      if p.text.strip()]
    appendix_toc = next((p for p in toc_paragraphs if p.text.strip().startswith("附录 A")), None)
    template = toc_paragraphs[-1]._p if toc_paragraphs else None

    if appendix_toc is not None:
        appendix_toc_p = appendix_toc._p
        # 附录 A 目录项之后紧跟一个带分页符的空段落；新目录项必须插在它之前，
        # 否则目录会被分页符切成两页，正文还会和目录挤在同一页。
        next_sibling = appendix_toc_p.getnext()
        appendix_toc_p.getparent().remove(appendix_toc_p)
    else:
        appendix_toc_p = None
        next_sibling = paragraphs[first_heading_index]._p

    if next_sibling is None:
        next_sibling = paragraphs[first_heading_index]._p

    inserted = []
    for title in NEW_TOC:
        inserted.append(clone_paragraph_after(template, title, next_sibling))
    if appendix_toc_p is not None:
        next_sibling.addprevious(appendix_toc_p)
    clone_paragraph_after(template, NEW_TOC_AFTER_APPENDIX, next_sibling)

    # ---------------- 摘出第一阶段附录 A ----------------
    children = list(body)
    appendix_start = None
    for index, child in enumerate(children):
        if child.tag.endswith("}p") and element_is_heading(child):
            text = paragraph_text(child)
            if text.startswith("附录 A"):
                appendix_start = index
                break
    if appendix_start is None:
        raise SystemExit("未在正文中找到“附录 A”标题")

    appendix_elements = []
    for child in children[appendix_start:]:
        if child.tag.endswith("}sectPr"):
            continue
        appendix_elements.append(child)
        body.remove(child)

    # ---------------- 追加新增章节与附录 B ----------------
    lines = open(MD, encoding="utf-8").read().splitlines()
    split_at = next((i for i, line in enumerate(lines)
                     if line.strip().startswith("# 附录 B")), None)
    head_path = os.path.join(ROOT, "docs", ".tmp_chapters.md")
    tail_path = os.path.join(ROOT, "docs", ".tmp_appendix_b.md")
    with open(head_path, "w", encoding="utf-8") as out:
        out.write("\n".join(lines[:split_at] if split_at else lines))
    if split_at is not None:
        with open(tail_path, "w", encoding="utf-8") as out:
            out.write("\n".join(lines[split_at:]))

    append_markdown(doc, head_path)
    # 注意：body 末尾已有 w:sectPr，新增段落会被插在它之前；
    # 因此放回附录 A 时也要插在 sectPr 之前，否则顺序会跑到附录 B 之后。
    sect_pr = body.find(qn("w:sectPr"))
    for element in appendix_elements:
        if sect_pr is not None:
            sect_pr.addprevious(element)
        else:
            body.append(element)
    if split_at is not None:
        append_markdown(doc, tail_path)

    sect = body.find(qn("w:sectPr"))
    if sect is not None:
        body.remove(sect)
        body.append(sect)

    doc.save(OUT)
    os.remove(head_path)
    if os.path.exists(tail_path):
        os.remove(tail_path)
    print("已生成：%s" % OUT)


if __name__ == "__main__":
    main()
