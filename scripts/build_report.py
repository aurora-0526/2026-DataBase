# -*- coding: utf-8 -*-
"""生成《阶段性成果报告（第一阶段）》DOCX。
内容：项目任务书 / 概念结构设计（E-R）/ 逻辑结构设计 / 功能界面设计。
"""
import os
import sys

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

SONG, HEI = "宋体", "黑体"
ACCENT = RGBColor(0x1F, 0x4E, 0x79)
GREY = RGBColor(0x59, 0x59, 0x59)


# ------------------------------------------------------------------ 基础工具
def set_style_font(style, ea, ascii_font, size, bold=False, color=None):
    style.font.name = ascii_font
    style.font.size = Pt(size)
    style.font.bold = bold
    if color is not None:
        style.font.color.rgb = color
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:ascii"), ascii_font)
    rFonts.set(qn("w:hAnsi"), ascii_font)
    rFonts.set(qn("w:eastAsia"), ea)


def ea_font(run, ea):
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), ea)


def shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def cell_text(cell, text, bold=False, size=9, align=WD_ALIGN_PARAGRAPH.LEFT):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.first_line_indent = Pt(0)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = "Times New Roman"
    ea_font(run, SONG)


def set_table_widths(table, widths_cm):
    """固定表格布局并设置列宽（按 16cm 版心等比缩放后写入 tblGrid 与单元格）。"""
    scale = 16.0 / sum(widths_cm)
    widths_cm = [w * scale for w in widths_cm]
    # 最小列宽 1.5cm，不足的从最宽列匀出
    min_w = 1.5
    for _ in range(len(widths_cm)):
        deficit = sum(max(0.0, min_w - w) for w in widths_cm)
        if deficit <= 1e-6:
            break
        widths_cm = [max(w, min_w) for w in widths_cm]
        while deficit > 1e-6:
            i = widths_cm.index(max(widths_cm))
            take = min(deficit, widths_cm[i] - min_w)
            widths_cm[i] -= take
            deficit -= take
    tbl = table._tbl
    tblPr = tbl.tblPr
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(int(sum(widths_cm) * 567)))
    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(widths_cm):
                gc.set(qn("w:w"), str(int(widths_cm[i] * 567)))
    for row in table.rows:
        for i, c in enumerate(row.cells):
            if i < len(widths_cm):
                c.width = Cm(widths_cm[i])


def add_table(doc, headers, rows, widths, font_size=9, header_fill="DCE6F1"):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]
        c.width = Cm(widths[i])
        cell_text(c, h, bold=True, size=font_size, align=WD_ALIGN_PARAGRAPH.CENTER)
        shade(c, header_fill)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].width = Cm(widths[i])
            cell_text(cells[i], str(v), size=font_size)
    set_table_widths(t, widths)
    # 表头跨页重复、行不跨页拆分
    trPr = t.rows[0]._tr.get_or_add_trPr()
    th = OxmlElement("w:tblHeader")
    th.set(qn("w:val"), "true")
    trPr.append(th)
    for row in t.rows:
        cs = OxmlElement("w:cantSplit")
        row._tr.get_or_add_trPr().append(cs)
    for cell in t.rows[0].cells:
        for p in cell.paragraphs:
            p.paragraph_format.keep_with_next = True
    return t


def add_page_number(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run._element.addnext(fld)
    style = p.style
    style.font.size = Pt(9)
    style.font.name = "Times New Roman"


# ------------------------------------------------------------------ 建表脚本解析
SQL_PATH = os.path.join(ROOT, "db", "01_schema.sql")

CN_TABLE = {
    "institute": "研究所", "person": "人员档案", "account": "登录账号", "role": "角色字典",
    "account_role": "账号角色（含变更历史）", "paper": "论文项目", "paper_author": "论文作者",
    "material": "逻辑材料", "material_version": "材料版本", "batch": "汇交批次",
    "batch_author": "批次作者快照", "batch_material": "批次材料清单", "batch_run": "批次实验快照",
    "confirmation": "作者确认", "confirmation_log": "确认操作历史", "review": "审核记录",
    "archive": "归档档案", "experiment_task": "实验任务", "experiment_run": "实验运行",
    "experiment_result": "实验结果", "access_request": "访问申请",
    "access_request_item": "申请明细与授权", "operation_log": "操作日志",
}

# 列注释为空时的通用说明，避免附录数据字典出现空白「说明」列
NOTE_FALLBACK = {
    "created_at": "创建时间", "updated_at": "最后更新时间", "paper_id": "所属论文",
    "batch_id": "所属批次", "person_id": "人员", "version_id": "材料版本",
    "material_id": "所属逻辑材料", "task_id": "所属实验任务", "run_id": "所属实验运行",
    "account_id": "所属账号", "role_id": "角色", "request_id": "所属申请",
    "institute_id": "所属研究所", "owner_person_id": "论文负责人",
}


def _split_top(body):
    """按顶层逗号切分建表语句内部，忽略括号与引号中的逗号。"""
    parts, cur, depth, quote = [], "", 0, None
    for ch in body:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
            cur += ch
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def parse_schema():
    """从 01_schema.sql 解析出各表字段与约束，供附录数据字典使用。"""
    import re as _re
    src = open(SQL_PATH, encoding="utf-8").read()
    src = _re.sub(r"/\*.*?\*/", "", src, flags=_re.S)
    src = _re.sub(r"--[^\n]*", "", src)
    tables = []
    pat = _re.compile(r"CREATE\s+TABLE\s+`?(\w+)`?\s*\((.*?)\)\s*ENGINE\s*=\s*InnoDB", _re.S | _re.I)
    for m in pat.finditer(src):
        name, body = m.group(1), m.group(2)
        tail = src[m.end():m.end() + 200]
        cm = _re.search(r"COMMENT\s*=\s*'([^']*)'", tail)
        info = dict(name=name, cn=CN_TABLE.get(name, ""), comment=cm.group(1) if cm else "",
                    cols=[], pk=set(), fks={}, uniques=[], checks=[], indexes=[])
        for part in _split_top(body):
            up = part.upper()
            if up.startswith("PRIMARY KEY"):
                info["pk"] = {c.strip().strip("`") for c in
                              _re.search(r"\((.*?)\)", part, _re.S).group(1).split(",")}
                continue
            if up.startswith("UNIQUE"):
                um = _re.match(r"UNIQUE\s+(?:KEY|INDEX)?\s*`?(\w*)`?\s*\((.*?)\)", part, _re.S | _re.I)
                if um:
                    info["uniques"].append((um.group(1), [c.strip().strip("`") for c in um.group(2).split(",")]))
                continue
            if up.startswith("KEY") or up.startswith("INDEX"):
                km = _re.match(r"(?:KEY|INDEX)\s+`?(\w+)`?\s*\((.*?)\)", part, _re.S | _re.I)
                if km:
                    info["indexes"].append((km.group(1), [c.strip().strip("`") for c in km.group(2).split(",")]))
                continue
            fk = _re.search(r"FOREIGN\s+KEY\s*\((.*?)\)\s*REFERENCES\s+`?(\w+)`?", part, _re.S | _re.I)
            if fk:
                for c in fk.group(1).split(","):
                    info["fks"][c.strip().strip("`")] = fk.group(2)
                continue
            ck = _re.search(r"CONSTRAINT\s+`?(\w+)`?\s+CHECK\s*\((.*)\)\s*$", part, _re.S | _re.I)
            if ck:
                info["checks"].append(ck.group(1))
                continue
            cm2 = _re.match(r"`?(\w+)`?\s+([A-Za-z]+(?:\([^)]*\))?(?:\([^)]*\))?)", part)
            if not cm2:
                continue
            col, typ = cm2.group(1), cm2.group(2)
            cons = []
            if "AUTO_INCREMENT" in part.upper():
                cons.append("自增")
            if col in info["pk"]:
                cons.append("PK")
            if col in info["fks"]:
                cons.append(f"FK→{info['fks'][col]}")
            if _re.search(r"NOT\s+NULL", part, _re.I):
                cons.append("非空")
            dm = _re.search(r"DEFAULT\s+('[^']*'|[\w.()]+)", part, _re.I)
            if dm:
                cons.append("默认 " + dm.group(1))
            if "GENERATED ALWAYS" in part.upper():
                cons.append("生成列")
            note = ""
            nm = _re.search(r"COMMENT\s*'([^']*)'", part)
            if nm:
                note = nm.group(1)
            if not note:
                note = NOTE_FALLBACK.get(col, "")
            info["cols"].append(dict(name=col, type=typ, cons="；".join(cons), note=note))
        tables.append(info)
    order = ["institute", "person", "account", "role", "account_role", "paper", "paper_author",
             "material", "material_version", "batch", "batch_author", "batch_material", "batch_run",
             "confirmation", "confirmation_log", "review", "archive", "experiment_task",
             "experiment_run", "experiment_result", "access_request", "access_request_item",
             "operation_log"]
    tables.sort(key=lambda t: order.index(t["name"]) if t["name"] in order else 99)

    # 表建好之后用 ALTER TABLE 追加的外键（循环引用），补进对应字段
    alt = _re.compile(r"ALTER\s+TABLE\s+`?(\w+)`?\s+ADD\s+CONSTRAINT\s+`?\w+`?\s+"
                      r"FOREIGN\s+KEY\s*\((.*?)\)\s*REFERENCES\s+`?(\w+)`?", _re.S | _re.I)
    by_name = {t["name"]: t for t in tables}
    for m in alt.finditer(src):
        t = by_name.get(m.group(1))
        if not t:
            continue
        for col in [c.strip().strip("`") for c in m.group(2).split(",")]:
            t["fks"][col] = m.group(3)
            for c in t["cols"]:
                if c["name"] == col and "FK→" not in c["cons"]:
                    c["cons"] = (c["cons"] + "；" if c["cons"] else "") + f"FK→{m.group(3)}"
    return tables


# ------------------------------------------------------------------ 文档构建
def build():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin = Cm(2.5), Cm(2.3)
    sec.left_margin, sec.right_margin = Cm(2.6), Cm(2.4)
    add_page_number(sec)

    normal = doc.styles["Normal"]
    set_style_font(normal, SONG, "Times New Roman", 10.5)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.first_line_indent = Pt(21)

    h1 = doc.styles["Heading 1"]
    set_style_font(h1, HEI, "Times New Roman", 16, bold=True, color=ACCENT)
    h1.paragraph_format.space_before = Pt(16)
    h1.paragraph_format.space_after = Pt(8)
    h1.paragraph_format.first_line_indent = Pt(0)
    h1.paragraph_format.keep_with_next = True

    h2 = doc.styles["Heading 2"]
    set_style_font(h2, HEI, "Times New Roman", 13, bold=True, color=ACCENT)
    h2.paragraph_format.space_before = Pt(11)
    h2.paragraph_format.space_after = Pt(5)
    h2.paragraph_format.first_line_indent = Pt(0)
    h2.paragraph_format.keep_with_next = True

    h3 = doc.styles["Heading 3"]
    set_style_font(h3, HEI, "Times New Roman", 11.5, bold=True)
    h3.paragraph_format.space_before = Pt(8)
    h3.paragraph_format.space_after = Pt(3)
    h3.paragraph_format.first_line_indent = Pt(0)
    h3.paragraph_format.keep_with_next = True

    # ---------------- 封面 ----------------
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    r = p.add_run("数据库应用开发课程综合项目")
    r.font.size = Pt(15)
    r.font.name = "Times New Roman"
    ea_font(r, HEI)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(24)
    r = p.add_run("科研论文原始数据汇交管理平台")
    r.font.size = Pt(26)
    r.font.bold = True
    r.font.name = "Times New Roman"
    ea_font(r, HEI)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(10)
    r = p.add_run("阶段性成果报告（第一阶段）")
    r.font.size = Pt(18)
    r.font.name = "Times New Roman"
    ea_font(r, HEI)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(6)
    r = p.add_run("—— 项目任务书 · 概念结构设计 · 逻辑结构设计 · 功能界面设计 ——")
    r.font.size = Pt(10.5)
    r.font.color.rgb = GREY

    for _ in range(4):
        doc.add_paragraph()

    info = [("项目名称", "科研论文原始数据汇交管理平台"),
            ("课程名称", "数据库应用开发"),
            ("组　　号", "第 ____ 组"),
            ("小组成员", "____________________________"),
            ("指导教师", "____________________________"),
            ("完成日期", "2026 年 11 月")]
    for k, v in info:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(4)
        r = p.add_run(f"{k}：{v}")
        r.font.size = Pt(12)
        r.font.name = "Times New Roman"
        ea_font(r, SONG)

    doc.add_page_break()

    # ---------------- 目录 ----------------
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_after = Pt(12)
    r = p.add_run("目　　录")
    r.font.size = Pt(18)
    r.font.bold = True
    ea_font(r, HEI)

    toc = [
        ("一、项目任务书", 0),
        ("1.1 项目背景与目标", 1), ("1.2 项目范围与建设内容", 1),
        ("1.3 主要功能模块", 1), ("1.4 角色与权限矩阵", 1),
        ("1.5 技术方案与开发环境", 1), ("1.6 业务流程与状态流转", 1),
        ("1.7 组内分工", 1), ("1.8 进度安排", 1),
        ("二、概念结构设计（E-R 图）", 0),
        ("2.1 实体识别", 1), ("2.2 实体间联系与基数", 1),
        ("2.3 E-R 图", 1), ("2.4 主要设计取舍", 1),
        ("三、逻辑结构设计", 0),
        ("3.1 关系模式", 1), ("3.2 表清单", 1),
        ("3.3 核心表数据字典", 1), ("3.4 完整性约束", 1),
        ("3.5 索引设计", 1), ("3.6 规范化分析", 1), ("3.7 物理结构设计", 1),
        ("四、功能界面设计", 0),
        ("4.1 页面清单", 1), ("4.2 主流程与界面流转", 1),
        ("4.3 界面原型说明", 1), ("4.4 界面设计约定", 1),
        ("五、阶段完成情况与下一步计划", 0),
        ("附录 A　完整数据字典（23 张表）", 0),
    ]
    for text, lvl in toc:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.left_indent = Cm(0.8 * lvl)
        p.paragraph_format.line_spacing = 1.22
        r = p.add_run(text)
        r.font.size = Pt(10.5 if lvl == 0 else 10)
        r.font.bold = (lvl == 0)
        ea_font(r, HEI if lvl == 0 else SONG)

    doc.add_page_break()

    # ================================================================ 一
    doc.add_heading("一、项目任务书", level=1)

    doc.add_heading("1.1 项目背景与目标", level=2)
    doc.add_paragraph(
        "科研论文的结论要能被复现，前提是论文所依据的代码、原始数据、实验配置、运行日志与结果文件"
        "能够被完整、可核查地保存下来。现实中这些材料分散在个人电脑与网盘中，版本混乱、责任不清，"
        "论文投稿或结题检查时往往无法说明“当时用的是哪一版数据”。本项目拟建设一个面向研究所的"
        "科研论文原始数据汇交管理平台，把“论文—材料版本—汇交批次—逐人确认—管理员审核—归档—共享”"
        "组织成一条可追溯的业务链。"
    )
    doc.add_paragraph("项目的具体目标包括：")
    for s in [
        "以“汇交批次”为核心组织送审：每次送审冻结当时的论文信息、作者名单、材料版本清单与实验信息，"
        "保证任意历史批次都能完整重现；",
        "以版本化方式管理论文与科研材料：同一材料可有多版本，历史版本可查、不可覆盖；",
        "建立“草稿—待确认—待提交—待审核—审核中—已归档”的状态机，确认、提交、受理、退回、归档"
        "均由服务端校验权限与前置状态；",
        "支持材料按“指定版本”授权共享，下载接口按实际授权校验，并保留完整操作审计。",
    ]:
        doc.add_paragraph(s, style="List Bullet")

    doc.add_heading("1.2 项目范围与建设内容", level=2)
    doc.add_paragraph(
        "基础版面向一个研究所，支持内部成员与外部共同作者参与；系统本地部署，大文件存放于本地文件系统，"
        "数据库仅保存元数据、存储标识与权限信息。提高要求由各组自行选做，不替代基础功能的正确性验证。"
        "本组的建设范围与取舍如下表所示。"
    )
    doc.add_paragraph("表 1-1　基础要求与提高要求的建设取舍", style="Caption")
    add_table(doc,
              ["能力项", "基础要求", "提高要求（选做）", "本组取舍"],
              [["组织管理", "一个研究所的人员、账号与论文归属管理，支持外部作者",
                "多研究所、跨所任职及有效期", "本期完成基础；表结构预留多所扩展空间"],
               ["文件与版本", "上传下载、文件元数据、摘要值与历史版本",
                "对象存储、大文件断点续传", "本期完成基础；文件存本地目录，库中存存储标识与 SHA-256"],
               ["确认与提醒", "个人待办、逐人确认、异议处理与审核进度查询",
                "邮件邀请、邮件提醒与催办策略", "本期完成基础；提醒以站内待办呈现"],
               ["实验追溯", "登记运行信息，关联确定的代码、数据、日志与结果版本",
                "复杂材料关系查询与可视化追溯", "本期完成基础；提供结果到运行的反向追溯查询"],
               ["共享授权", "指定材料版本的访问申请、审批与受控下载",
                "授权有效期、撤销与下载统计", "本期完成基础；表结构预留 valid_until 字段"]],
              [2.4, 5.2, 4.4, 4.6])

    doc.add_heading("1.3 主要功能模块", level=2)
    doc.add_paragraph(
        "系统按业务划分为 8 个功能模块。模块与任务书“五、功能要求”一一对应，"
        "其中第 4、5 两个模块集中承载审批状态机，是本期设计与后续实现的难点。"
    )
    doc.add_paragraph("表 1-2　功能模块划分", style="Caption")
    add_table(doc,
              ["序号", "模块", "主要功能", "主要角色"],
              [["M1", "组织与账号管理", "研究所信息、人员档案、账号启用停用、角色分配与权限变更记录", "研究所管理员"],
               ["M2", "论文与作者管理", "论文基本信息、作者顺序与通讯作者、按负责人/作者/状态检索", "负责人"],
               ["M3", "材料与版本管理", "论文稿与科研材料上传、版本递增、摘要值校验、历史版本查看", "负责人、授权维护成员"],
               ["M4", "汇交批次与确认", "发起确认、内容冻结、逐人确认/撤回/异议、个人待办、进度看板", "负责人、共同作者"],
               ["M5", "审核与归档", "提交审核、受理、通过/退回、档案生成与查询", "研究所管理员"],
               ["M6", "实验登记与追溯", "实验任务与运行登记、结果关联、结果到运行的反向追溯", "负责人、授权维护成员"],
               ["M7", "共享与授权", "访问范围设置、按版本申请、审批、受控下载", "数据使用者、研究所管理员"],
               ["M8", "操作日志", "关键变更的审计记录与查询", "研究所管理员"]],
              [1.2, 3.4, 8.6, 3.4])

    doc.add_heading("1.4 角色与权限矩阵", level=2)
    doc.add_paragraph(
        "任务书为平台规定了五类角色，并明确要求“项目维护权限与作者确认身份分别判断”。"
        "本组把角色落为 role 字典表与 account_role 授权记录，权限判断统一在服务端完成，"
        "页面只负责隐藏入口，不作为权限边界。下表给出各角色的可执行操作与明确禁止项。"
    )
    doc.add_paragraph("表 1-3　角色与权限矩阵", style="Caption")
    add_table(doc,
              ["角色", "系统身份", "可执行操作", "明确禁止"],
              [["研究所管理员", "ADMIN",
                "维护研究所、人员与账号；查看本所汇交进度；受理已提交批次并作出通过/退回决定；审批材料访问申请",
                "不得替作者确认，不得在未全员确认时受理或作出结论"],
               ["论文负责人", "AUTHOR_OWNER",
                "维护本人论文、作者名单与材料；发起确认、提交审核；整体撤回尚未受理的批次；"
                "依据异议或退回意见修改并创建新批次",
                "本人也在作者名单时，仍须以作者身份自行确认；进入“审核中”后不能撤回，只能由管理员退回"],
               ["共同作者", "CO_AUTHOR",
                "查看本人所属批次的论文信息与材料；以本人身份确认、撤回确认或提出异议",
                "作者身份不授予项目管理权，不得提交审核或受理"],
               ["授权维护成员", "MAINTAINER",
                "在负责人授予范围内维护草稿、上传材料、登记实验",
                "不得代替作者确认，不得代替管理员审核"],
               ["数据使用者", "DATA_USER",
                "查看已公开或已获授权的材料；申请受限材料并按授权范围下载",
                "获得访问授权不产生作者或维护成员身份，不得查看未授权版本"]],
              [2.6, 2.6, 7.4, 5.0], font_size=8.5)
    doc.add_paragraph(
        "三处职责分离必须由数据库与服务端共同保证：其一，确认记录通过复合外键锁定到本批次作者快照，"
        "外部作者只能确认本人所属批次；其二，提交审核与受理的前提条件由存储过程在同一事务内校验，"
        "不依赖按钮是否禁用；其三，账号停用只改变状态位、不删除人员，从而不破坏历史作者关系与确认记录。"
    )

    doc.add_heading("1.5 技术方案与开发环境", level=2)
    doc.add_paragraph(
        "任务书允许自选开发语言与框架，但要求所选关系数据库支持视图、存储过程、触发器和事务。"
        "本组选择 MySQL 8.0 作为数据库，主要考虑其在本机已部署、CHECK 约束与生成列可支撑本项目的"
        "完整性要求，且存储过程与触发器生态成熟。"
    )
    doc.add_paragraph("表 1-4　开发环境与技术选型", style="Caption")
    add_table(doc,
              ["层次", "选型", "说明"],
              [["数据库", "MySQL 8.0.16+（InnoDB / utf8mb4）", "需支持 CHECK 约束、生成列与窗口函数"],
               ["数据库对象", "视图、存储过程、触发器、索引", "任务书硬性要求，第二阶段完成"],
               ["后端", "Python 3 + Flask（拟）", "轻量、便于直接编写 SQL 与事务控制"],
               ["前端", "HTML5 + CSS3 + 原生 JavaScript", "第一阶段以静态原型验证界面与流程"],
               ["文件存储", "本地文件系统 + SHA-256 摘要", "库中只存元数据与存储标识"],
               ["开发工具", "MySQL Workbench、VS Code、Git", "脚本版本管理与执行计划分析"]],
              [2.6, 6.4, 7.6])

    doc.add_heading("1.6 业务流程与状态流转", level=2)
    doc.add_paragraph(
        "汇交批次的九种状态构成本项目的核心状态机。状态只能沿下图允许的方向变化，"
        "每次变化都在服务端校验“当前状态 + 操作人身份 + 前置条件”，三者任一不满足即拒绝，"
        "因此越权确认、未全员确认就送审、重复提交都会被挡在数据库之前。"
    )
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(os.path.join(DOCS, "state-flow.png"), width=Cm(15.6))
    p = doc.add_paragraph("图 1-1　汇交批次状态流转", style="Caption")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)

    doc.add_paragraph("表 1-5　状态、进入条件与允许操作", style="Caption")
    add_table(doc,
              ["状态", "进入条件", "允许操作", "本轮是否结束"],
              [["草稿 DRAFT", "论文已创建，尚未发起本轮确认", "负责人及授权成员整理作者、材料与实验信息", "否"],
               ["待共同作者确认\nPENDING_AUTHORS", "发起确认，内容冻结",
                "作者确认、撤回本人确认、提出异议；负责人可整体撤回", "否"],
               ["确认完成待提交\nREADY_TO_SUBMIT", "本批次全部作者均已确认",
                "负责人提交审核或整体撤回；作者撤回确认后回退", "否"],
               ["待管理员审核\nPENDING_REVIEW", "负责人提交且事务校验通过", "管理员受理；负责人可整体撤回", "否"],
               ["审核中 IN_REVIEW", "管理员已受理", "管理员作出通过或退回决定", "否"],
               ["存在异议 DISPUTED", "任一作者提出异议", "仅可查看；由负责人处理后创建新批次", "是"],
               ["退回修改 RETURNED", "管理员退回且填写意见", "仅可查看；负责人按意见修改后创建新批次", "是"],
               ["已撤回 WITHDRAWN", "负责人整体撤回未受理的批次", "仅可查看；需要送审时创建新批次", "是"],
               ["已归档 ARCHIVED", "管理员审核通过并归档", "按公开级别与授权范围访问；后续变更另建批次", "是"]],
              [3.6, 4.4, 6.4, 2.2], font_size=8.5)

    doc.add_heading("1.7 组内分工", level=2)
    doc.add_paragraph(
        "本组共 5 人。任务书在“演示与分工说明”中要求“列明成员负责的设计和实现工作，每位成员应能够解释"
        "本人负责的表结构、SQL 或业务处理逻辑”，因此分工不按“设计/编程/前端/测试”这类工序切分，"
        "而按业务域切分：每人认领 2—6 张表，并对该域的表结构、业务规则、SQL 与界面同时负责。"
        "这样任何一张表、任何一条规则都能落到具体成员，答辩时可以逐人对上。"
    )
    doc.add_paragraph("表 1-6　组内分工（5 人，按业务域认领）", style="Caption")
    add_table(doc,
              ["成员", "主责业务域", "负责的表", "设计与实现工作"],
              [["成员 A（组长）", "组织与权限、\n总体设计",
                "institute、person、account、\nrole、account_role、operation_log",
                "总体 E-R 与规范化、关系模式、约束与索引方案；本域表与 SQL；报告统稿与组内评审"],
               ["成员 B", "论文与材料",
                "paper、paper_author、\nmaterial、material_version",
                "论文作者与材料版本域的表与约束；材料上传与版本递增逻辑；历史版本查询"],
               ["成员 C", "汇交批次与确认",
                "batch、batch_author、batch_material、\nbatch_run、confirmation、\nconfirmation_log",
                "批次快照与状态机设计；提交审核存储过程与事务边界；确认/撤回/异议的并发控制"],
               ["成员 D", "审核归档与\n实验追溯",
                "review、archive、experiment_task、\nexperiment_run、experiment_result",
                "审核与归档流程的表与约束；实验结果反向追溯；索引与执行计划分析"],
               ["成员 E", "共享授权、\n视图与前端",
                "access_request、\naccess_request_item",
                "按版本授权的表与约束；汇交总览视图与确认明细查询；原型联调、测试与部署说明"]],
              [2.0, 3.0, 5.6, 7.4], font_size=8.5)
    doc.add_paragraph(
        "各成员在各阶段的交付物见 1.8 节表 1-7。跨域规则由相关成员共同确认：批次快照引用哪些版本（C 与 B）、"
        "实验运行引用哪些版本（D 与 B）、授权范围如何随归档变化（E 与 C）。"
    )
    doc.add_heading("1.8 进度安排", level=2)
    doc.add_paragraph(
        "项目按五个阶段推进，每阶段结束设一次组内评审，评审不通过则顺延一周。"
        "下表以本报告完成时间（2026 年 11 月底）为第一阶段终点倒推，具体周次以课程通知为准。"
    )
    doc.add_paragraph("表 1-7　进度安排", style="Caption")
    add_table(doc,
              ["阶段", "时间", "主要工作", "主责", "阶段交付物"],
              [["第一阶段", "11.03—11.28",
                "需求梳理、概念与逻辑结构设计、界面原型", "A 统筹\n全员参与",
                "本报告、5 张 E-R 图、建表脚本、可交互原型"],
               ["第二阶段", "12.01—12.12",
                "初始化数据、汇交总览视图、三类查询、提交审核存储过程、审计触发器、索引执行计划",
                "C、B、D", "完整数据库脚本与执行计划分析"],
               ["第三阶段", "12.15—12.26",
                "登录鉴权、批次状态机、材料上传与版本递增、实验登记、共享审批",
                "C、E", "可运行的应用系统"],
               ["第四阶段", "12.29—01.09",
                "主流程 6 步与 7 个异常/并发场景测试、缺陷修复", "E、D",
                "测试脚本、测试报告、执行计划复核"],
               ["第五阶段", "01.12—01.16",
                "文档汇总、部署说明、演示脚本与答辩准备", "A、E",
                "项目报告、部署说明、演示与分工说明"]],
              [2.0, 2.6, 7.2, 2.4, 4.6], font_size=8.5)

    # ================================================================ 二
    doc.add_heading("二、概念结构设计（E-R 图）", level=1).paragraph_format.page_break_before = True
    doc.add_paragraph(
        "概念结构设计从业务对象出发，先识别实体与属性，再梳理实体间的联系与基数，"
        "最后按业务域拆成一张总览图加四张分域 E-R 图表达，避免单张大图难以阅读。"
        "本章只讨论概念层的实体、属性与联系；把它们转成哪些表、如何加主外键，是下一章逻辑设计的工作。"
        "识别结果：15 个实体、22 条联系（M:N 7 条、1:1 4 条、1:N 11 条）。"
    )
    doc.add_paragraph(
        "关于画法需要说明一点：多对多联系（撰写、担任、组成、引用、授权、实验快照）在图中是菱形并携带联系属性；"
        "但“确认”“审核”这类联系自带较多属性（状态、时间、意见），画成菱形会把属性挤成一条线，"
        "因此图中把它们连同属性画成矩形——它们本质上是联系，不是实体，只是 Chen 记法的一种具象化画法。"
        "逻辑设计时，6 条 M:N 联系与 2 条 1:1 联系（确认、审核）各自成为独立表；“使用”这条 M:N 联系"
        "由实验运行的版本外键列表达，不另建表；其余 1:N 联系只在 N 端加外键。"
    )

    doc.add_heading("2.1 实体识别", level=2)
    doc.add_paragraph(
        "识别实体时只认业务对象，不把联系算进来。判断标准是“它有没有独立于联系的身份”："
        "论文、材料、批次、账号、档案都有；而“谁确认了哪一批次”“管理员审了哪一批次”只是联系及其状态，"
        "概念层用联系属性表达，逻辑层才因为它们字段多、要留历史而单独建表。"
        "这也是 1:1 联系处理的两种做法：账号（人员—账号）、档案（批次—档案）两端本身有独立标识与生命周期，"
        "故并入实体；确认（批次作者—确认）、审核（批次—审核）只是动作的状态记录，逻辑设计时单独建表。"
        "例如作者确认的资格来自批次作者名单，而不是来自人员本身——这一点直接决定了下一章要用复合外键。"
    )
    doc.add_paragraph("表 2-1　实体清单（15 个）", style="Caption")
    add_table(doc,
              ["实体", "说明", "主要属性（下划线为主键）", "图示"],
              [["研究所", "组织归属单位", "研究所ID、名称、简介、负责人", "2-2"],
               ["人员", "人员档案，含内部成员与外部作者", "人员ID、姓名、工号/学号、类型、在所状态", "2-2"],
               ["账号", "登录凭证，与人员一对一", "账号ID、登录名、启用状态", "2-2"],
               ["角色", "角色字典", "角色ID、角色编码、角色名称", "2-2"],
               ["操作日志", "关键操作的审计流水", "日志ID、对象类型、动作、操作时间", "2-2"],
               ["论文", "论文项目，指定主管研究所与负责人", "论文ID、标题、投稿期刊、公开级别", "2-2"],
               ["材料", "逻辑材料，如论文稿、代码、原始数据", "材料ID、材料类型、名称", "2-2"],
               ["材料版本", "材料的具体版本，只增不改", "版本ID、版本号、文件名、SHA-256", "2-2"],
               ["汇交批次", "一次送审的冻结单元", "批次ID、轮次、状态、作者数快照", "2-3"],
               ["确认操作历史", "确认、撤回、异议的逐次留痕（审计对象）",
                "日志ID、动作、前后状态、操作时间", "2-3"],
               ["归档档案", "审核通过后生成的正式档案", "归档ID、档案编号、归档时间", "2-3"],
               ["实验任务", "实验目的、方案与评价指标", "任务ID、目的、方案、指标", "2-4"],
               ["实验运行", "一次实际运行，记录实际使用版本",
                "运行ID、代码版本、数据版本、参数、环境", "2-4"],
               ["实验结果", "运行产生的指标与图表说明", "结果ID、结果版本、图表编号", "2-4"],
               ["访问申请", "数据使用者对材料版本的访问申请", "申请ID、理由、状态、审批人", "2-5"]],
              [2.8, 6.0, 5.6, 1.6], font_size=8.5)

    doc.add_heading("2.2 实体间联系与基数", level=2)
    doc.add_paragraph(
        "联系的识别重点在于“谁决定谁”。例如作者确认的资格不来自人员本身，而来自本批次作者快照，"
        "因此“确认”联系建立在批次作者快照与作者确认之间，而不是人员与作者确认之间——"
        "这一点直接决定了第三章的复合外键设计。"
    )
    doc.add_paragraph("表 2-2　主要联系及基数", style="Caption")
    add_table(doc,
              ["联系", "参与实体", "类型", "说明", "携带属性"],
              [["所属", "研究所—人员", "1:N", "人员归属于一个研究所", "—"],
               ["拥有", "人员—账号", "1:1", "一个人员一个登录账号", "—"],
               ["担任", "账号—角色", "M:N", "角色分配与撤销", "授权时间、撤销时间"],
               ["主管", "研究所—论文", "1:N", "论文指定唯一主管研究所", "—"],
               ["负责", "人员—论文", "1:N", "论文指定唯一负责人", "—"],
               ["撰写", "人员—论文", "M:N", "作者可参与多篇论文", "作者顺序、是否通讯、署名单位"],
               ["包含", "论文—材料", "1:N", "一篇论文包含多种材料", "—"],
               ["版本", "材料—材料版本", "1:N", "同一材料多个版本", "版本号、SHA-256、修改说明"],
               ["送审", "论文—汇交批次", "1:N", "一篇论文多轮送审", "轮次、状态"],
               ["组成", "批次—人员（经批次作者快照）", "M:N", "本轮作者名单与顺序", "作者顺序、内部/外部"],
               ["实验快照", "批次—实验运行", "M:N", "本轮实验参数、环境与版本关联", "参数快照、环境快照"],
               ["确认", "批次作者快照—作者确认", "1:1", "每位作者一条当前有效确认", "状态、时间、意见"],
               ["审核", "批次—审核记录", "1:1", "一个批次一条审核记录", "受理时间、结论、意见"],
               ["归档", "批次—归档档案", "1:1", "审核通过的批次生成档案", "档案编号、归档时间"],
               ["引用", "批次—材料版本", "M:N", "本轮材料清单指向具体版本", "材料类型快照"],
               ["登记", "论文—实验任务", "1:N", "一篇论文多个实验任务", "—"],
               ["执行", "实验任务—实验运行", "1:N", "一个任务多次运行", "运行序号、起止时间"],
               ["使用", "实验运行—材料版本", "M:N", "运行实际使用的代码/数据/配置/日志", "使用类型"],
               ["产出", "实验结果—材料版本", "N:1", "结果文件作为材料版本保存", "图表编号、结论"],
               ["提出", "人员—访问申请", "1:N", "使用者发起申请", "理由、状态"],
               ["授权", "访问申请—材料版本", "M:N", "按版本授权", "是否获准、有效期"],
               ["记录", "人员—操作日志", "1:N", "操作留痕", "动作、变更摘要"]],
              [2.0, 4.6, 1.4, 6.2, 4.4])

    doc.add_heading("2.3 E-R 图", level=2)
    doc.add_paragraph(
        "图 2-1 是按业务域划分的概念对象总览，用来确认各对象的归属与域间主要联系；除 15 个实体外，"
        "图中也列出了将在逻辑设计中成为表的联系对象（如批次作者快照、申请明细），便于与第三章对照。"
        "图 2-2 至图 2-5 分别展开各域内部的实体、属性与联系。图中矩形为实体、菱形为联系，"
        "连线两端的 1、N、M 表示基数；多对多与一对多联系在概念图中以菱形 + 联系属性表达，"
        "其中 M:N 与带属性的 1:1 联系在逻辑设计时独立建表，1:N 联系只在 N 端加外键，见第三章。"
    )

    figs = [
        ("er-0-overview.png", "图 2-1　业务域与概念对象总览"),
        ("er-1-org.png", "图 2-2　组织、权限、论文与材料 E-R 图"),
        ("er-2-flow.png", "图 2-3　汇交批次、确认、审核与归档 E-R 图"),
        ("er-3-exp.png", "图 2-4　实验任务、运行与结果 E-R 图"),
        ("er-4-share.png", "图 2-5　材料共享与授权 E-R 图"),
    ]
    for fn, cap in figs:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(os.path.join(DOCS, fn), width=Cm(15.6))
        p = doc.add_paragraph(cap, style="Caption")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)

    doc.add_paragraph(
        "图 2-3 是本项目的核心。批次一旦发起确认，其作者名单、材料版本与实验信息即被冻结；"
        "“确认”联系建立在批次作者快照之上，保证确认记录不可能指向本批次名单之外的人员；"
        "“审核”“归档”与批次均为 1:1，因此一个批次最多产生一条审核记录与一份档案。"
        "图 2-2 中“角色”是独立实体而非账号的属性，一人可担任多个角色；"
        "图 2-5 中授权发生在申请明细与材料版本之间，粒度是“某一版本”，新增版本不会自动继承授权。"
    )
    doc.add_paragraph(
        "再说明一次图 2-3 与图 2-5 里那几个矩形：批次作者快照、作者确认、审核记录、申请明细，"
        "本质上都是联系（分别对应“组成”“确认”“审核”“授权”），图中以矩形表示，是因为它们各自带有"
        "一组联系属性（作者顺序与内外部身份、确认状态与时间、受理时间与结论、是否获准与有效期），"
        "画成菱形会把属性挤在一条连线上。这属于 EER 中“关联实体”的画法，不改变它们的联系性质；"
        "逻辑设计时，它们连同属性各自成为一张独立的表（见 3.2）。"
        "其余联系（所属、主管、负责、包含、版本、送审、登记、执行、提出、记录）都是 1:N，"
        "在图中画成菱形、逻辑设计时在 N 端加外键，不单独建表。"
    )

    doc.add_heading("2.4 主要设计取舍", level=2)
    for title, body in [
        ("（1）“论文版本”并入“材料”，不单设论文版本表",
         "任务书参考对象中同时出现了“论文版本”和“材料（含论文稿）”。若两者并存，会出现两套版本机制，"
         "版本号、摘要值、上传信息的维护逻辑重复。本方案把初稿、投稿稿、修改稿、录用稿、最终发表稿"
         "统一作为 material_type 的取值，由 material + material_version 统一承载版本；"
         "“论文版本”在第二阶段以视图 v_paper_version 呈现，语义不变而结构更简。"),
        ("（2）人员档案与登录账号分离",
         "人员可能离所、可能没有账号（如外部作者由管理员预先创建账号后才有），账号也可能被停用。"
         "分离后，人员停用不影响其历史作者关系与确认记录，符合“离所后保留历史关系”的要求。"),
        ("（3）批次表冗余快照字段",
         "batch 表冗余 snap_title、snap_public_level、snap_author_count 等字段，避免查询历史批次时"
         "回连论文当前值。冗余的维护方法是“发起确认时一次性写入，此后任何操作都不更新”，"
         "因此不会产生更新异常；同时保留批次作者快照表与批次材料清单表承载多值信息。"),
        ("（4）确认记录用复合外键指向批次作者快照",
         "如果确认表只对 batch 和 person 各建一个外键，只能保证“批次存在、人员存在”，无法保证"
         "“该人员在本批次名单中”。改用 (batch_id, person_id) 复合外键指向 batch_author 的联合主键，"
         "即可在数据库层排除越权确认与空名单通过。"),
        ("（5）归档单独建表，而不是只在批次上加标记",
         "归档需要档案编号、归档人、归档时间，并且要支持“同一论文多次归档、档案并列存在”。"
         "独立 archive 表以 batch_id 唯一、paper_id 可重复，既保证一个批次只归档一次，"
         "又允许一篇论文拥有多份档案。"),
        ("（6）共享范围是论文材料库，而不是批次清单",
         "任务书要求“访问授权明确到材料版本、新增版本不自动继承授权”，但并未把可申请范围限定在已归档批次。"
         "本方案据此实现：只要版本已上传且属于该论文，就可以被申请；审批页面同时显示该版本是否属于本轮送审清单"
         "（例如“B2 冻结后新增”），由管理员在知情的前提下决定。这样既满足按版本授权，也不会把材料更新挡在共享之外。"
         "若后续要求更严格（仅已归档内容可共享），只需在申请校验处增加“该版本是否被某个 ARCHIVED 批次引用”的判断，"
         "数据模型无需改动。"),
    ]:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(0)
        r = p.add_run(title)
        r.font.bold = True
        ea_font(r, HEI)
        doc.add_paragraph(body)

    # ================================================================ 三
    doc.add_heading("三、逻辑结构设计", level=1).paragraph_format.page_break_before = True
    doc.add_paragraph(
        "将 E-R 图转换为关系模式，共 23 张表。转换遵循三条规则：实体转为关系；1:N 联系在 N 端加外键；"
        "M:N 联系单独建关系，并把联系属性并入其中。为便于阅读，关系模式中下划线加粗表示主键，"
        "斜体表示外键。"
    )

    doc.add_heading("3.1 关系模式", level=2)
    schemas = [
        ("institute", ["institute_id", "name", "intro", "leader_person_id"],
         {"institute_id"}, {"leader_person_id"}),
        ("person", ["person_id", "institute_id", "name", "employee_no", "contact",
                    "person_type", "title_grade", "join_date", "leave_date", "status"],
         {"person_id"}, {"institute_id"}),
        ("account", ["account_id", "person_id", "login_name", "password_hash", "status"],
         {"account_id"}, {"person_id"}),
        ("role", ["role_id", "role_code", "role_name"], {"role_id"}, set()),
        ("account_role", ["account_role_id", "account_id", "role_id", "granted_at", "granted_by",
                          "revoked_at", "revoked_by", "current_flag"],
         {"account_role_id"}, {"account_id", "role_id"}),
        ("paper", ["paper_id", "institute_id", "owner_person_id", "title", "abstract", "keywords",
                   "research_field", "venue", "submission_status", "doi", "public_level",
                   "current_archive_id"],
         {"paper_id"}, {"institute_id", "owner_person_id"}),
        ("paper_author", ["paper_author_id", "paper_id", "person_id", "author_order",
                          "is_corresponding", "affiliation"],
         {"paper_author_id"}, {"paper_id", "person_id"}),
        ("material", ["material_id", "paper_id", "material_type", "name", "description", "created_by"],
         {"material_id"}, {"paper_id", "created_by"}),
        ("material_version", ["version_id", "material_id", "version_no", "file_name", "file_format",
                              "file_size", "storage_key", "sha256", "uploader_id", "uploaded_at",
                              "change_note"],
         {"version_id"}, {"material_id", "uploader_id"}),
        ("batch", ["batch_id", "paper_id", "round_no", "status", "initiator_person_id", "initiated_at",
                   "ended_at", "ended_by", "end_reason", "snap_title", "snap_abstract",
                   "snap_public_level", "snap_author_count", "open_key"],
         {"batch_id"}, {"paper_id", "initiator_person_id"}),
        ("batch_author", ["batch_id", "person_id", "author_order", "is_corresponding",
                          "author_type", "affiliation"],
         {"batch_id", "person_id"}, {"batch_id", "person_id"}),
        ("batch_material", ["batch_id", "version_id", "material_type_snap"],
         {"batch_id", "version_id"}, {"batch_id", "version_id"}),
        ("batch_run", ["batch_id", "run_id", "params_snap", "env_snap"],
         {"batch_id", "run_id"}, {"batch_id", "run_id"}),
        ("confirmation", ["confirmation_id", "batch_id", "person_id", "status", "confirmed_at",
                          "comment", "updated_at"],
         {"confirmation_id"}, {"batch_id", "person_id"}),
        ("confirmation_log", ["log_id", "batch_id", "person_id", "action", "from_status",
                              "to_status", "comment", "operated_by", "operated_at"],
         {"log_id"}, {"batch_id", "person_id", "operated_by"}),
        ("review", ["review_id", "batch_id", "reviewer_person_id", "decider_person_id",
                    "submitted_at", "accepted_at", "decision", "comment", "decided_at"],
         {"review_id"}, {"batch_id", "reviewer_person_id", "decider_person_id"}),
        ("archive", ["archive_id", "batch_id", "paper_id", "archive_no", "archived_by", "archived_at"],
         {"archive_id"}, {"batch_id", "paper_id", "archived_by"}),
        ("experiment_task", ["task_id", "paper_id", "purpose", "plan", "metric", "created_by"],
         {"task_id"}, {"paper_id", "created_by"}),
        ("experiment_run", ["run_id", "task_id", "run_no", "code_version_id", "data_version_id",
                            "config_version_id", "params_text", "hw_env", "sw_env", "started_at",
                            "ended_at", "run_status", "log_version_id", "operator_person_id"],
         {"run_id"}, {"task_id", "code_version_id", "data_version_id", "config_version_id",
                      "log_version_id", "operator_person_id"}),
        ("experiment_result", ["result_id", "run_id", "result_version_id", "metric_value",
                               "figure_no", "conclusion"],
         {"result_id"}, {"run_id", "result_version_id"}),
        ("access_request", ["request_id", "applicant_person_id", "paper_id", "reason", "status",
                            "reviewer_person_id", "reviewed_at", "comment"],
         {"request_id"}, {"applicant_person_id", "paper_id", "reviewer_person_id"}),
        ("access_request_item", ["request_id", "version_id", "granted", "valid_until"],
         {"request_id", "version_id"}, {"request_id", "version_id"}),
        ("operation_log", ["log_id", "operator_person_id", "object_type", "object_id", "action",
                           "detail", "created_at"],
         {"log_id"}, {"operator_person_id"}),
    ]
    for name, cols, pks, fks in schemas:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.line_spacing = 1.3
        r = p.add_run(name + "(")
        r.font.bold = True
        for i, c in enumerate(cols):
            run = p.add_run(c)
            if c in pks:
                run.font.bold = True
                run.font.underline = True
            elif c in fks:
                run.font.italic = True
            if i < len(cols) - 1:
                p.add_run(", ")
        p.add_run(")")

    doc.add_paragraph(
        "说明：batch_author、batch_material、batch_run、access_request_item 的联合主键同时承担"
        "“唯一性约束”与“复合外键目标”两个作用；account_role.current_flag 与 batch.open_key 是"
        "为表达“仅一条生效记录”“仅一个未结束批次”而引入的生成列，详见 3.4 节。"
    )

    doc.add_heading("3.2 表清单", level=2)
    doc.add_paragraph(
        "表 3-1 汇总 23 张表的归属域、作用与主键，便于对照建表脚本 01_schema.sql 阅读。"
        "这 23 张表来自第二章的 15 个实体与 22 条联系：15 张由实体直接转换；"
        "8 张由联系转换——6 条 M:N 联系（撰写、担任、组成、引用、授权、实验快照）与 2 条 1:1 联系（确认、审核）；"
        "其余 1:N 联系只在 N 端加外键，其中“使用”（运行—材料版本）由 experiment_run 的版本外键列表达，不另建表。"
        "15 + 8 = 23。"
    )
    doc.add_paragraph("表 3-1　数据表清单", style="Caption")
    add_table(doc,
              ["序", "表名", "中文名", "作用", "主键"],
              [["1", "institute", "研究所", "组织归属", "institute_id"],
               ["2", "person", "人员", "人员档案，含外部作者", "person_id"],
               ["3", "account", "账号", "登录凭证", "account_id"],
               ["4", "role", "角色", "角色字典", "role_id"],
               ["5", "account_role", "账号角色", "角色分配与变更历史", "account_role_id"],
               ["6", "paper", "论文", "论文项目主表", "paper_id"],
               ["7", "paper_author", "论文作者", "作者多对多关系", "paper_author_id"],
               ["8", "material", "材料", "逻辑材料", "material_id"],
               ["9", "material_version", "材料版本", "版本实体，只增不改", "version_id"],
               ["10", "batch", "汇交批次", "送审冻结单元", "batch_id"],
               ["11", "batch_author", "批次作者快照", "本轮作者名单", "batch_id + person_id"],
               ["12", "batch_material", "批次材料清单", "本轮材料版本集合", "batch_id + version_id"],
               ["13", "batch_run", "批次实验快照", "本轮实验参数与环境", "batch_id + run_id"],
               ["14", "confirmation", "作者确认", "当前有效确认状态", "confirmation_id"],
               ["15", "confirmation_log", "确认操作历史", "确认/撤回/异议留痕", "log_id"],
               ["16", "review", "审核记录", "受理与结论", "review_id"],
               ["17", "archive", "归档档案", "正式档案", "archive_id"],
               ["18", "experiment_task", "实验任务", "实验目的与方案", "task_id"],
               ["19", "experiment_run", "实验运行", "实际运行与版本", "run_id"],
               ["20", "experiment_result", "实验结果", "指标与图表说明", "result_id"],
               ["21", "access_request", "访问申请", "共享申请与审批", "request_id"],
               ["22", "access_request_item", "申请明细", "按版本的授权范围", "request_id + version_id"],
               ["23", "operation_log", "操作日志", "审计流水", "log_id"]],
              [1.0, 4.3, 3.4, 5.4, 4.1])

    doc.add_heading("3.3 核心表数据字典", level=2)
    doc.add_paragraph(
        "以下 6 张表集中体现本项目的业务规则，在此逐字段说明；23 张表的完整字段、类型、"
        "约束与说明见附录 A（由建表脚本自动解析生成，与 01_schema.sql 保持一致）。"
    )

    dicts = [
        ("表 3-2　batch（汇交批次）", [
            ["batch_id", "BIGINT", "PK，自增", "批次标识"],
            ["paper_id", "BIGINT", "FK→paper，非空", "所属论文"],
            ["round_no", "INT", "非空，>0；与 paper_id 联合唯一", "轮次序号"],
            ["status", "ENUM", "非空，9 种取值", "批次状态"],
            ["initiator_person_id", "BIGINT", "FK→person，非空", "发起人（负责人）"],
            ["initiated_at", "DATETIME", "可空", "发起确认时间，内容自此冻结"],
            ["ended_at / ended_by / end_reason", "DATETIME/BIGINT/VARCHAR", "可空", "本轮结束时间、操作人与原因"],
            ["snap_title / snap_public_level", "VARCHAR", "可空", "当时论文标题与公开级别快照"],
            ["snap_author_count", "INT", "可空", "当时作者总数，确认进度的分母"],
            ["open_key", "BIGINT", "生成列，唯一索引", "未结束批次取 paper_id，否则为 NULL"],
        ]),
        ("表 3-3　batch_author（批次作者快照）", [
            ["batch_id", "BIGINT", "PK，FK→batch", "所属批次"],
            ["person_id", "BIGINT", "PK，FK→person", "作者"],
            ["author_order", "INT", "非空，>0；与 batch_id 联合唯一", "作者顺序"],
            ["is_corresponding", "TINYINT(1)", "非空，默认 0", "是否通讯作者"],
            ["author_type", "ENUM", "非空", "当时的内部/外部身份快照"],
            ["affiliation", "VARCHAR(150)", "可空", "署名单位"],
        ]),
        ("表 3-4　confirmation（作者确认）", [
            ["confirmation_id", "BIGINT", "PK，自增", "确认记录标识"],
            ["batch_id", "BIGINT", "非空", "批次"],
            ["person_id", "BIGINT", "非空", "作者"],
            ["status", "ENUM", "非空，CONFIRMED/WITHDRAWN/DISPUTED", "当前有效确认状态"],
            ["confirmed_at", "DATETIME", "可空", "最近一次确认时间"],
            ["comment", "VARCHAR(500)", "异议时非空（CHECK）", "确认意见或异议理由"],
            ["（batch_id, person_id）", "复合外键", "FK→batch_author", "确认必须是本批次名单中的作者"],
            ["（batch_id, person_id）", "唯一约束", "唯一索引", "同一批次同一作者仅一条当前状态"],
        ]),
        ("表 3-5　material_version（材料版本）", [
            ["version_id", "BIGINT", "PK，自增", "版本标识"],
            ["material_id", "BIGINT", "FK→material，非空", "所属逻辑材料"],
            ["version_no", "INT", "非空，>0；与 material_id 联合唯一", "版本号"],
            ["file_name / file_format", "VARCHAR", "非空 / 可空", "文件名与格式"],
            ["file_size", "BIGINT", "可空", "字节数"],
            ["storage_key", "VARCHAR(500)", "非空", "文件系统或对象存储路径"],
            ["sha256", "CHAR(64)", "非空", "内容摘要，用于校验与去重"],
            ["uploader_id", "BIGINT", "FK→person，非空", "上传人"],
            ["uploaded_at", "DATETIME", "非空，默认当前时间", "上传时间"],
            ["change_note", "VARCHAR(500)", "可空", "修改说明"],
        ]),
        ("表 3-6　experiment_run（实验运行）", [
            ["run_id", "BIGINT", "PK，自增", "运行标识"],
            ["task_id", "BIGINT", "FK→experiment_task，非空", "所属实验任务"],
            ["run_no", "INT", "非空；与 task_id 联合唯一", "任务内运行序号"],
            ["code_version_id", "BIGINT", "FK→material_version，非空", "实际使用的代码版本"],
            ["data_version_id", "BIGINT", "FK→material_version，非空", "实际使用的数据版本"],
            ["config_version_id", "BIGINT", "FK→material_version，非空", "实际使用的配置版本"],
            ["params_text", "TEXT", "非空；去空白后长度大于 0", "运行参数"],
            ["hw_env / sw_env", "VARCHAR(500)", "非空；去空白后长度大于 0", "硬件与软件环境"],
            ["started_at", "DATETIME", "非空", "开始时间"],
            ["ended_at", "DATETIME", "运行中为空，其余状态非空", "结束时间"],
            ["run_status", "ENUM", "非空，RUNNING/SUCCESS/FAILED", "运行状态"],
            ["log_version_id", "BIGINT", "FK→material_version，非空", "运行日志版本"],
            ["operator_person_id", "BIGINT", "FK→person，非空", "操作人"],
        ]),
        ("表 3-7　access_request_item（申请明细与授权）", [
            ["request_id", "BIGINT", "PK，FK→access_request", "所属申请"],
            ["version_id", "BIGINT", "PK，FK→material_version", "被申请的材料版本"],
            ["granted", "TINYINT(1)", "非空，默认 0", "该版本是否获准"],
            ["valid_until", "DATE", "可空", "授权有效期（提高项预留）"],
        ]),
    ]
    for cap, rows in dicts:
        doc.add_paragraph(cap, style="Caption")
        add_table(doc, ["字段", "类型", "约束", "说明"], rows, [5.0, 4.0, 5.2, 5.4])

    doc.add_heading("3.4 完整性约束", level=2)
    doc.add_paragraph(
        "本项目的完整性约束分三层实现：能用声明式约束表达的（主键、外键、唯一、非空、CHECK）全部落到表结构；"
        "涉及跨行、跨表且需读取其他表才能判断的，用触发器；涉及权限与业务前置条件的，用存储过程与事务。"
        "三者职责互不替代，下表逐条说明。"
    )
    doc.add_paragraph("表 3-8　完整性约束与实现方式", style="Caption")
    add_table(doc,
              ["编号", "约束内容", "实现方式"],
              [["C1", "同一论文内作者不重复、作者顺序不重复", "UNIQUE(paper_id, person_id)、UNIQUE(paper_id, author_order)"],
               ["C2", "同一论文的批次序号唯一", "UNIQUE(paper_id, round_no)"],
               ["C3", "同一材料的版本号唯一", "UNIQUE(material_id, version_no)"],
               ["C4", "确认记录必须对应本批次名单中的作者", "复合外键 (batch_id, person_id) → batch_author"],
               ["C5", "同一批次、同一作者只有一条当前有效确认", "UNIQUE(batch_id, person_id)"],
               ["C6", "提出异议必须填写理由", "CHECK (status <> 'DISPUTED' OR comment IS NOT NULL)"],
               ["C7", "每篇论文同一时间只允许一个未结束批次", "生成列 open_key + 唯一索引"],
               ["C8", "同一账号同一角色只有一条生效记录", "生成列 current_flag + 唯一索引"],
               ["C9", "审核结论与决定时间必须同时存在", "CHECK (decision, decided_at 同为空或同为非空)"],
               ["C10", "管理员退回必须填写意见", "CHECK ck_review_return_comment"],
               ["C11", "审核时间顺序：提交 ≤ 受理 ≤ 结论", "CHECK ck_review_time"],
               ["C12", "已审批的访问申请必须有审批人与审批时间", "CHECK ck_req_reviewed"],
               ["C13", "状态为离所的人员必须有离所日期", "CHECK ck_person_left"],
               ["C14", "状态为已确认时必须记录确认时间", "CHECK ck_conf_confirmed_at"],
               ["C15", "运行结束时间不得早于开始时间", "CHECK ck_run_time"],
               ["C16", "已结束批次必须有结束时间，未结束不得提前写入", "CHECK ck_batch_ended"],
               ["C17", "确认操作的操作人必须是被确认的作者本人", "CHECK ck_clog_self（不得代确认）"],
               ["C18", "当前档案指针必须指向真实存在的档案", "外键 paper.current_archive_id → archive"],
               ["C19", "归档一个批次只能归档一次", "UNIQUE(batch_id)"],
               ["C20", "人员离所不得破坏历史关联", "状态位代替删除，外键默认 RESTRICT"],
               ["C21", "批次材料引用的版本必须属于同一论文", "触发器校验（第二阶段实现）"],
               ["C22", "实验运行引用的代码、数据、配置、日志版本与实验结果引用的结果版本必须存在、类型正确且属于本论文",
                "外键保证存在；触发器 trg_experiment_run_check / trg_experiment_result_check 校验类型与论文归属"],
               ["C23", "作者名单为空不得发起确认与提交", "存储过程校验 + 应用层校验"],
               ["C24", "批次发起人必须是该论文负责人", "触发器校验 initiator_person_id = paper.owner_person_id"],
               ["C25", "实验任务的目的、方案、评价指标与运行的配置版本、日志版本、参数、软硬件环境、开始时间必须有内容",
                "NOT NULL；CHECK ck_task_text / ck_run_params / ck_run_env（去空白后长度大于 0）"],
               ["C26", "运行中的运行没有结束时间，成功或失败的运行必须写明结束时间", "CHECK ck_run_ended"]],
              [1.2, 9.4, 9.0], font_size=8.5)
    doc.add_paragraph(
        "编号 C1—C20 与 C25、C26 已在建表脚本中生效，可直接用 INSERT 语句验证其拒绝行为；"
        "C22 由 06_triggers.sql 的两个 BEFORE INSERT 触发器实现，同样可以直接用 INSERT 语句验证。"
        "C21、C23、C24 需要读取其他表或执行状态迁移，按任务书要求留到第二阶段以触发器和存储过程实现，"
        "建表脚本末尾以注释列出清单，避免出现“看似有约束、实际不生效”的假约束。"
        "其中 C24 值得单独说明：任务书把“创建新批次”只授予论文负责人，但负责人是论文级属性"
        "（paper.owner_person_id）而不是全局角色，因此这条规则只能靠触发器在新建批次时比对两张表。"
    )

    doc.add_heading("3.5 索引设计", level=2)
    doc.add_paragraph(
        "索引围绕任务书点名的四类查询设计：论文列表、作者待办、批次进度、实验追溯。"
        "除主键与唯一约束自动生成的索引外，另建以下辅助索引；其中前四条同时服务于高频列表页。"
    )
    doc.add_paragraph("表 3-9　主要索引及用途", style="Caption")
    add_table(doc,
              ["索引", "表", "字段", "支撑的查询"],
              [["uk_pa_paper_order", "paper_author", "paper_id, author_order", "论文作者列表按顺序展示"],
               ["idx_conf_person_status", "confirmation", "person_id, status", "作者个人待办：我待确认的批次"],
               ["uk_batch_open", "batch", "open_key", "每篇论文的未结束批次、批次进度页"],
               ["uk_mv_material_version", "material_version", "material_id, version_no", "材料历史版本列表"],
               ["idx_result_version", "experiment_result", "result_version_id", "结果文件反向追溯运行"],
               ["idx_run_code / idx_run_data", "experiment_run", "code_version_id / data_version_id", "按版本查使用该版本的所有运行"],
               ["idx_oplog_object", "operation_log", "object_type, object_id", "按对象查审计流水"],
               ["idx_oplog_operator", "operation_log", "operator_person_id, created_at", "按操作人查审计流水"],
               ["idx_archive_paper", "archive", "paper_id, archived_at", "论文的全部档案"]],
              [5.4, 2.8, 4.2, 4.6])

    doc.add_heading("3.6 规范化分析", level=2)
    doc.add_paragraph(
        "全部关系均满足第三范式，个别表做了有控制的反规范化。判断依据如下："
    )
    for s in [
        "第一范式：所有字段均为原子值，材料清单、作者名单等原本的多值属性已拆为 batch_material、"
        "batch_author 独立表，不存在“一行多值”。",
        "第二范式：批次作者、批次材料、申请明细等联合主键表，非主属性（作者顺序、是否获准）完全依赖"
        "整个主键，不存在部分依赖。",
        "第三范式：以 material_version 为例，material_id 决定所属论文，version_id 决定 material_id，"
        "若在版本表再存“论文标题”就会形成传递依赖，本方案不存；论文标题只在 batch 快照中出现，"
        "且其语义是“当时的副本”，不是对 paper 的派生。",
    ]:
        doc.add_paragraph(s, style="List Bullet")
    doc.add_paragraph(
        "有控制的反规范化共四处：batch 的 snap_* 快照字段、paper.current_archive_id、archive.paper_id、"
        "batch_material.material_type_snap。前两处的维护方式是“写入时一次性确定，此后不更新”；"
        "archive.paper_id 在归档事务内与 archive.batch_id 一同写入；material_type_snap 在加入清单时"
        "从材料复制，用于历史展示，不参与业务判断。四处冗余都不接受跨行更新，因此不会产生更新异常。"
    )
    doc.add_paragraph(
        "另外，batch.open_key 与 account_role.current_flag 是为表达“唯一性”而引入的生成列，"
        "由数据库按表达式自动计算，不参与业务语义，属于实现层面的辅助字段。"
    )

    doc.add_heading("3.7 物理结构设计", level=2)
    doc.add_paragraph(
        "逻辑结构不依赖具体 DBMS，落地到 MySQL 8.0 / InnoDB 时还需确定存储参数、字段类型与文件存放方式。"
        "本项目的物理设计与容量估算如下，取舍依据是“以事务与一致性为先、规模可控、避免后期迁移”。"
    )
    doc.add_paragraph("表 3-10　物理设计要点", style="Caption")
    add_table(doc,
              ["项目", "选择", "依据"],
              [["存储引擎", "InnoDB", "需要事务、行级锁与外键；MyISAM 既不支持事务也不支持外键"],
               ["字符集与排序规则", "utf8mb4 / utf8mb4_0900_ai_ci",
                "支持中文与四字节字符；ai_ci 使登录名、标题检索大小写不敏感，符合使用习惯"],
               ["主键类型", "BIGINT AUTO_INCREMENT", "单机规模下足够；自增保证聚簇索引顺序插入，避免 UUID 随机写"],
               ["时间类型", "DATETIME（审计类字段）", "不受 2038 上限与时区转换影响，归档与确认时间需原样保留"],
               ["状态字段", "ENUM + CHECK", "取值集合稳定且需参与约束；若后续要由管理员维护状态集，改为码表"],
               ["文本字段", "VARCHAR 定长上限 + TEXT 仅用于长文本", "摘要、方案、参数、变更摘要用 TEXT 且不建索引，避免行溢出"],
               ["行格式", "DYNAMIC（默认）", "TEXT 大字段外置到溢出页，主表行更紧凑"],
               ["文件本体", "本地文件系统，库内只存 storage_key 与 sha256",
                "任务书要求大文件不入库；sha256 同时用于完整性校验与重复文件去重"],
               ["索引策略", "组合索引按“等值列在前、范围列在后”排列",
                "如 confirmation(person_id, status) 支撑“我的待办”，paper_author(paper_id, author_order) 直接覆盖作者列表"],
               ["并发参数", "innodb_autoinc_lock_mode=2", "轻量插入不加表级自增锁，配合存储过程行锁控制批次状态"],
               ["备份与恢复", "mysqldump 全量 + binlog 增量", "脚本化、可验证；归档后按季度做一次全量基线"]],
              [3.2, 6.0, 8.4], font_size=8.5)
    doc.add_paragraph(
        "容量按“1 个研究所、200 篇论文、每篇 6 类材料、每类平均 4 个版本、每批 4 位作者、每年 100 个批次”估算："
        "全部业务表合计不足 5 万行，单机 MySQL 完全可以承载。真正占空间的是文件本体：若每版本平均 50 MB，"
        "4 800 个版本约 240 GB，因此文件必须外置存储，并以 sha256 去重——同一文件多次上传只保留一份实体。"
        "另外，所有外键都保持默认 RESTRICT 而不做级联删除，人员离所、材料更新一律用状态位或新增版本表达，"
        "确保误操作也不会连带删除历史确认与档案。"
    )

    # ================================================================ 四
    doc.add_heading("四、功能界面设计", level=1).paragraph_format.page_break_before = True
    doc.add_paragraph(
        "界面按“任务能在页面上走完”为原则设计，不以页面数量取胜。第一阶段产出静态原型，"
        "共 8 个页面，覆盖任务书要求的登录与个人待办、人员管理、论文与材料详情、作者确认、"
        "管理员审核、实验追溯与共享申请。"
    )

    doc.add_heading("4.1 页面清单", level=2)
    doc.add_paragraph("表 4-1　页面清单与核心交互", style="Caption")
    add_table(doc,
              ["页面", "主要角色", "核心内容", "关键交互"],
              [["登录", "全部", "平台名、账号口令、演示身份入口", "四种身份快捷进入"],
               ["我的待办", "负责人、共同作者", "待确认批次、进度 3/4、截止提示", "点击进入确认页"],
               ["论文详情", "负责人、管理员", "论文信息、作者、材料版本、实验、批次历史", "Tab 切换、查看历史版本"],
               ["作者确认", "共同作者", "本批次冻结内容、确认进度", "确认 / 撤回 / 提出异议（填理由）"],
               ["管理员审核", "研究所管理员", "进度看板、作者状态表、材料清单、环境说明", "受理 / 通过 / 退回（填意见）"],
               ["实验追溯", "负责人、管理员", "结果文件列表、对应运行、实际使用版本", "点结果高亮运行与版本"],
               ["共享申请", "数据使用者、管理员", "我的申请、待我审批、授权范围", "申请 / 同意 / 驳回 / 下载"],
               ["人员与账号", "研究所管理员", "研究所信息、人员表格、账号状态", "停用账号、角色分配"]],
              [2.6, 3.4, 7.2, 7.4])

    doc.add_heading("4.2 主流程与界面流转", level=2)
    doc.add_paragraph(
        "任务书验收要求的 6 步主流程，在原型中按“每一步都能点到”实现，下表给出步骤与界面的对应关系。"
    )
    doc.add_paragraph("表 4-2　主流程与界面映射", style="Caption")
    add_table(doc,
              ["步骤", "操作角色", "对应界面", "界面要点"],
              [["① 建所、建人、建账号；建论文、排作者、传材料、登记实验",
                "管理员 / 负责人", "人员与账号、论文详情", "作者顺序可调、外部作者标记、材料版本列表"],
               ["② 发起第一批次，3 人确认、1 人未确认", "负责人 / 共同作者", "作者确认、我的待办", "进度显示 3/4，提交按钮禁用并提示原因"],
               ["③ 最后一人确认，提交，管理员受理", "共同作者 / 负责人 / 管理员", "作者确认、管理员审核", "进度转 4/4，提交可用，状态转“待管理员审核”"],
               ["④ 管理员退回，负责人补充形成第二批次", "管理员 / 负责人", "管理员审核、论文详情", "退回需填意见，旧批次仍可查"],
               ["⑤ 第二批次重新确认、提交、通过并归档", "全部角色", "作者确认、管理员审核", "显示“已归档”，档案与批次绑定"],
               ["⑥ 数据使用者申请并下载授权范围内材料", "数据使用者 / 管理员", "共享申请", "按版本授权，未授权按钮禁用"]],
              [6.2, 3.4, 3.8, 7.2])

    doc.add_heading("4.3 界面原型说明", level=2)
    doc.add_paragraph(
        "原型为一组可离线打开的静态页面（prototype/index.html），内置演示数据，不依赖后端与网络。"
        "打开后在登录页选择“演示身份”即可进入对应角色的首页；页面之间通过左侧导航切换。"
    )
    doc.add_paragraph("原型中已实现的流程性交互包括：")
    for s in [
        "作者确认后进度由 3/4 实时变为 4/4，负责人的“提交审核”按钮随之解除禁用；",
        "未全员确认时，提交、受理、通过三个按钮均禁用，悬停提示“尚有 1 位作者未确认”；",
        "提出异议必须填写理由，提交后批次状态变为“存在异议”；",
        "管理员退回必须填写意见，退回后批次显示“退回修改”，历史批次仍可打开查看；",
        "批次结束（存在异议、退回修改、已撤回）后，负责人在确认页可一键创建下一轮批次："
        "按当前材料库重新冻结（自动带上最新版本，例如原始数据 V2）、作者名单不变、全体作者重新确认；",
        "负责人可在“待共同作者确认 / 确认完成待提交 / 待管理员审核”三态整体撤回本批次（须填原因），"
        "撤回后本轮结束，需送审时再创建新批次；进入“审核中”后撤回入口不再出现（对应任务书规则 5）；",
        "实验追溯页从结果文件反查运行，固定展示“运行时实际使用版本”并提示不取最新版本；",
        "共享页中未授权材料的下载按钮禁用，点击给出无权限提示。",
    ]:
        doc.add_paragraph(s, style="List Bullet")

    doc.add_paragraph(
        "以下截图均来自该原型在 1440×1040 视口下的真实渲染，未做二次修图；"
        "演示身份与批次数据见各图右上角的“当前身份”。"
    )

    shots = [
        ("proto-01-login.png", "图 4-1　登录页与四类演示身份入口"),
        ("proto-02-todo-lead.png", "图 4-2　我的待办（负责人视角，批次 B2 待确认 3/4）"),
        ("proto-03-confirm-3of4.png", "图 4-3　作者确认（外部作者视角，冻结内容与 3/4 进度）"),
        ("proto-04-review-admin.png", "图 4-4　管理员审核（3/4 时受理与通过不可用并说明原因）"),
        ("proto-05-trace.png", "图 4-5　实验追溯（结果文件 → 运行 R1 → 实际使用版本）"),
        ("proto-06-sharing.png", "图 4-6　共享申请（按版本授权，未授权下载按钮禁用）"),
        ("proto-07-paper-materials.png", "图 4-7　论文详情·材料版本（历史版本只增不改）"),
    ]
    for fn, cap in shots:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(os.path.join(DOCS, "shots", fn), width=Cm(15.6))
        p = doc.add_paragraph(cap, style="Caption")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)

    doc.add_heading("4.4 界面设计约定", level=2)
    doc.add_paragraph(
        "为保证原型与后续实现一致，界面统一以下约定：状态一律用徽章表达并固定配色"
        "（草稿灰、待确认橙、待提交蓝、待审核紫、审核中青、已归档绿、退回红、撤回深灰）；"
        "所有不可用操作必须给出原因而非静默禁用；冻结中的批次在页面顶部显示锁定标识；"
        "任何越权提示只说明“无权访问”，不暴露对象是否存在。"
    )

    # ================================================================ 五
    doc.add_heading("五、阶段完成情况与下一步计划", level=1).paragraph_format.page_break_before = True

    doc.add_heading("5.1 本阶段完成情况", level=2)
    doc.add_paragraph("表 5-1　阶段目标对照", style="Caption")
    add_table(doc,
              ["阶段目标", "完成情况", "对应章节"],
              [["项目任务书：目标、功能、分工、进度",
                "已完成：8 个功能模块、角色权限矩阵、5 人按业务域分工、五阶段进度、状态流转图",
                "第一章"],
               ["E-R 图：实体、属性、联系",
                "已完成 15 个实体、22 条联系的识别，输出 1 张总览图与 4 张分域图",
                "第二章"],
               ["逻辑结构设计：表、字段、主外键",
                "已完成 23 张表的关系模式、完整数据字典、26 条完整性约束、索引与物理设计，并交付建表脚本",
                "第三章、附录 A"],
               ["功能界面设计：原型或初步页面",
                "已完成 8 个页面的可交互静态原型，报告中附 7 张真实渲染截图",
                "第四章"]],
              [5.0, 9.0, 3.4], font_size=8.5)

    doc.add_heading("5.2 下一步计划", level=2)
    for s in [
        "数据库编程：编写初始化数据、汇交总览视图、三类查询、提交审核存储过程、审计触发器，"
        "并对论文列表与实验追溯两类查询做执行计划分析；",
        "后端实现：完成登录鉴权、批次状态机（含并发控制）、材料上传与版本递增、实验登记、共享审批接口；",
        "前端实现：在原型基础上接入真实接口，补齐表单校验与错误提示；",
        "测试：按验收要求覆盖主流程 6 步与 7 个异常/并发场景，形成可重复执行的测试脚本；",
        "文档：补齐部署说明与演示分工，准备答辩演示脚本。",
    ]:
        doc.add_paragraph(s, style="List Bullet")

    doc.add_heading("5.3 风险与对策", level=2)
    doc.add_paragraph("表 5-2　主要风险与应对", style="Caption")
    add_table(doc,
              ["风险", "影响", "应对措施"],
              [["并发控制实现不当，出现“条件不满足仍送审”", "验收场景直接不通过",
                "提交审核统一走存储过程，对批次行加锁后再校验状态，冲突时返回明确错误码"],
               ["快照字段被误更新，历史批次失真", "违反“旧批次仍可查”要求",
                "快照字段禁止出现在 UPDATE 语句中，审计触发器记录批次表变更"],
               ["界面与状态机不一致", "演示时按钮状态与规则矛盾",
                "前端按钮可用性由后端返回的 allowed_actions 决定，不在前端硬编码规则"]],
              [6.6, 5.2, 6.8])

    # ================================================================ 附录 A
    doc.add_heading("附录 A　完整数据字典（23 张表）", level=1).paragraph_format.page_break_before = True
    tables = parse_schema()
    doc.add_paragraph(
        "本附录由 01_schema.sql 自动解析生成，字段、类型、约束与脚本完全一致，便于逐表核对。"
        "“约束”列中的 PK 为主键、FK→表 为外键、非空/NOT NULL、默认值为列默认值，"
        "“自增”表示 AUTO_INCREMENT，“生成列”为 GENERATED ALWAYS AS 的辅助列。"
        "每张表末尾汇总该表的唯一约束、索引与 CHECK 约束。"
    )
    for idx, t in enumerate(tables, 1):
        title = f"表 A-{idx}　{t['name']}（{t['cn']}）"
        doc.add_paragraph(title, style="Caption")
        rows = []
        for c in t["cols"]:
            rows.append([c["name"], c["type"], c["cons"] or "—", c["note"] or "—"])
        tail = []
        if t["uniques"]:
            tail.append("唯一：" + "；".join(f"({', '.join(cols)})" for _, cols in t["uniques"]))
        if t["indexes"]:
            tail.append("索引：" + "；".join(f"({', '.join(cols)})" for _, cols in t["indexes"]))
        if t["checks"]:
            tail.append("CHECK：" + "、".join(t["checks"]))
        if tail:
            rows.append(["（汇总）", "—", "；".join(tail), "该表的唯一约束、辅助索引与 CHECK 约束"])
        add_table(doc, ["字段", "类型", "约束", "说明"], rows, [3.6, 5.0, 4.6, 4.4], font_size=8)
        doc.add_paragraph()

    out_dir = sys.argv[1] if len(sys.argv) > 1 else DOCS
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "阶段性成果报告-第一阶段.docx")
    doc.save(out)
    return out


if __name__ == "__main__":
    print(build())
