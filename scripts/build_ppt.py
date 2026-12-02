# -*- coding: utf-8 -*-
"""生成第一阶段汇报 PPT（12 页，含讲稿备注）。

图片取自 docs/ 下由 draw_er.py / draw_state.py 生成的图，以及 docs/shots/ 的原型截图。
用法：python scripts/build_ppt.py [输出目录]
"""
import os
import sys

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

NAVY = RGBColor(0x1F, 0x4E, 0x79)
NAVY_D = RGBColor(0x15, 0x39, 0x59)
LIGHT = RGBColor(0xEC, 0xF3, 0xFA)
LIGHT2 = RGBColor(0xF6, 0xF8, 0xFA)
GREY = RGBColor(0x57, 0x60, 0x6A)
INK = RGBColor(0x1F, 0x23, 0x28)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
GOLD = RGBColor(0x9A, 0x67, 0x00)

FONT = "Microsoft YaHei"
W, H = 13.333, 7.5


def set_run(run, size, bold=False, color=INK, font=FONT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = font
    rPr = run.font._rPr
    for tag in ("a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", font)


def textbox(slide, x, y, w, h, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    tf.paragraphs[0].alignment = align
    return tf


def para(tf, text, size, bold=False, color=INK, space_before=0, space_after=4,
         align=PP_ALIGN.LEFT, first=False, line=1.25):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.alignment = align
    p.space_before = Pt(space_before)
    p.space_after = Pt(space_after)
    p.line_spacing = line
    r = p.add_run()
    r.text = text
    set_run(r, size, bold, color)
    return p


def rect(slide, x, y, w, h, fill, line=None):
    from pptx.enum.shapes import MSO_SHAPE
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(1)
    shp.shadow.inherit = False
    return shp


def slide_title(slide, title, kicker=None):
    """标题 + 顶部细线，统一版式。"""
    rect(slide, 0, 0, W, 0.09, NAVY)
    if kicker:
        tf = textbox(slide, 0.62, 0.30, 11.8, 0.3)
        para(tf, kicker, 12, color=GREY, first=True, space_after=0)
        tf2 = textbox(slide, 0.62, 0.60, 12.1, 0.62)
        para(tf2, title, 27, True, NAVY, first=True, space_after=0, line=1.0)
        y = 1.28
    else:
        tf2 = textbox(slide, 0.62, 0.34, 12.1, 0.62)
        para(tf2, title, 27, True, NAVY, first=True, space_after=0, line=1.0)
        y = 1.02
    rect(slide, 0.62, y, 12.1, 0.022, NAVY)
    return y + 0.18


def foot(slide, idx):
    tf = textbox(slide, 0.62, 7.02, 8.0, 0.26)
    para(tf, "科研论文原始数据汇交管理平台 · 第一阶段", 9.5, color=GREY, first=True, space_after=0)
    tf = textbox(slide, 11.9, 7.02, 0.8, 0.26)
    para(tf, str(idx), 9.5, color=GREY, first=True, align=PP_ALIGN.RIGHT, space_after=0)


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def add_table(slide, data, x, y, w, col_ratios, row_h, font=12.5,
              header_fill=NAVY, header_color=WHITE, zebra=True, bold_first_col=False):
    rows, cols = len(data), len(data[0])
    shape = slide.shapes.add_table(rows, cols, Inches(x), Inches(y),
                                   Inches(w), Inches(row_h * rows))
    table = shape.table
    table.first_row = False
    table.horz_banding = False
    total = sum(col_ratios)
    for i, ratio in enumerate(col_ratios):
        table.columns[i].width = Inches(w * ratio / total)
    for r in range(rows):
        table.rows[r].height = Inches(row_h)
        for c in range(cols):
            cell = table.cell(r, c)
            cell.text = ""
            cell.margin_left = Inches(0.09)
            cell.margin_right = Inches(0.07)
            cell.margin_top = Inches(0.03)
            cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if r == 0:
                cell.fill.fore_color.rgb = header_fill
            else:
                cell.fill.fore_color.rgb = LIGHT2 if (zebra and r % 2 == 0) else WHITE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.space_before = Pt(0)
            p.space_after = Pt(0)
            p.line_spacing = 1.1
            run = p.add_run()
            run.text = str(data[r][c])
            set_run(run, font,
                    bold=(r == 0) or (bold_first_col and c == 0),
                    color=header_color if r == 0 else INK)
    return table


def picture(slide, path, x, y, w=None, h=None, crop_bottom=0.0):
    kw = {}
    if w:
        kw["width"] = Inches(w)
    if h:
        kw["height"] = Inches(h)
    pic = slide.shapes.add_picture(path, Inches(x), Inches(y), **kw)
    if crop_bottom:
        pic.crop_bottom = crop_bottom
    return pic


def caption(slide, text, x, y, w):
    tf = textbox(slide, x, y, w, 0.3)
    para(tf, text, 11, color=GREY, first=True, align=PP_ALIGN.CENTER, space_after=0)


# ---------------------------------------------------------------- 各页
def s_cover(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, W, H, NAVY)
    rect(slide, 0, 5.05, W, 0.03, RGBColor(0x4A, 0x7E, 0xB0))

    tf = textbox(slide, 1.0, 2.05, 11.3, 0.5)
    para(tf, "数据库应用开发课程综合项目", 16, color=RGBColor(0xB8, 0xD0, 0xE8), first=True, space_after=0)

    tf = textbox(slide, 1.0, 2.55, 11.3, 1.1)
    para(tf, "科研论文原始数据汇交管理平台", 40, True, WHITE, first=True, space_after=0, line=1.1)

    tf = textbox(slide, 1.0, 3.55, 11.3, 0.55)
    para(tf, "第一阶段汇报：项目任务书 · E-R 图 · 逻辑结构 · 界面原型", 17,
         color=RGBColor(0xDC, 0xE8, 0xF4), first=True, space_after=0)

    tf = textbox(slide, 1.0, 5.35, 11.3, 1.3)
    para(tf, "第 ____ 组", 14, color=RGBColor(0xB8, 0xD0, 0xE8), first=True, space_after=5)
    para(tf, "成员：____________________________________", 14, color=RGBColor(0xB8, 0xD0, 0xE8))
    para(tf, "指导教师：____________　　　　2026 年 11 月", 14, color=RGBColor(0xB8, 0xD0, 0xE8))

    notes(slide, "老师好，我们组做的是科研论文原始数据汇交管理平台。"
                 "这次汇报第一阶段完成情况：项目任务书、E-R 图、逻辑结构设计、界面原型。"
                 "（组号、成员、教师请在正式汇报前填上。）")
    return slide


def s_agenda(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "汇报提纲", "CONTENTS")
    items = [
        ("01", "项目与范围", "目标、边界、技术选型"),
        ("02", "业务主线与权限", "状态机、五类角色"),
        ("03", "概念结构设计", "15 个实体、22 条联系"),
        ("04", "逻辑结构设计", "23 张表、三个设计亮点"),
        ("05", "功能界面原型", "8 个页面、可交互演示"),
        ("06", "分工与进度", "5 人按业务域认领"),
    ]
    for i, (num, name, desc) in enumerate(items):
        col, row = i % 2, i // 2
        x = 0.62 + col * 6.15
        yy = y + 0.30 + row * 1.62
        rect(slide, x, yy, 5.75, 1.28, LIGHT2)
        rect(slide, x, yy, 0.06, 1.28, NAVY)
        tf = textbox(slide, x + 0.30, yy + 0.20, 1.0, 0.6)
        para(tf, num, 26, True, RGBColor(0x9D, 0xBC, 0xD8), first=True, space_after=0)
        tf = textbox(slide, x + 1.05, yy + 0.20, 4.5, 0.4)
        para(tf, name, 17, True, INK, first=True, space_after=0)
        tf = textbox(slide, x + 1.05, yy + 0.66, 4.5, 0.4)
        para(tf, desc, 12, color=GREY, first=True, space_after=0)
    foot(slide, idx)
    notes(slide, "我按六块讲：项目与范围、业务主线与权限、E-R 图、表设计、界面原型，最后是分工和进度。"
                 "时间有限，我会把重点放在状态机、E-R 图和三个表设计亮点上。")
    return slide


def s_goal(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "项目背景、目标与范围", "一、项目任务书")

    # 一句话总述
    tf = textbox(slide, 0.62, y + 0.06, 12.1, 0.4)
    para(tf, "论文结论要能被复现，前提是“当时用了哪一版”说得清 —— 本项目把这件事固化成一条可追溯的业务链。",
         11.5, color=GREY, first=True, space_after=0, line=1.1)

    blocks = [
        ("项目背景", RGBColor(0xC0, 0x39, 0x2B), [
            "论文可复现的前提：代码、原始数据、配置、日志与结果文件完整可查",
            "材料散落在个人电脑与网盘，版本混乱、责任不清",
            "投稿或结题检查时，说不清“当时用的是哪一版数据”",
            "数据一旦脱离版本，就答不出“这条结论出自哪次实验”",
            "现有共享方式（邮件、网盘）无冻结、无逐人确认、无授权边界",
        ]),
        ("建设目标", NAVY, [
            "以「汇交批次」为单元：一次送审即冻结论文信息、作者名单、材料版本与实验信息",
            "材料版本化：只增不改，历史版本可查，SHA-256 校验完整性",
            "全流程状态机：草稿→逐人确认→提交→受理→通过/退回→归档，迁移由服务端校验",
            "按版本授权：授权精确到材料版本，新增版本不自动继承",
            "最终可验证：任一历史批次都能重现“送审了什么、谁确认的、谁审的”",
        ]),
        ("项目范围", RGBColor(0x1A, 0x7F, 0x37), [
            "基础版面向一个研究所，支持内部成员与外部共同作者",
            "本地部署；大文件存文件系统，库内只存元数据与存储标识",
            "覆盖任务书五类功能：组织、论文与材料、确认与审核、实验追溯、共享授权",
            "提高项（多研究所、断点续传、邮件提醒、授权有效期）本期不做，表结构预留扩展位",
            "演示口径：1 个研究所、1 篇 4 作者论文（含 1 位外部作者）、1 名非作者数据使用者",
        ]),
    ]
    for i, (name, color, items) in enumerate(blocks):
        x = 0.62 + i * 4.07
        rect(slide, x, y + 0.52, 3.95, 3.62, LIGHT2)
        rect(slide, x, y + 0.52, 3.95, 0.05, color)
        tf = textbox(slide, x + 0.24, y + 0.70, 3.45, 0.34)
        para(tf, name, 13.5, True, color, first=True, space_after=0)
        tf = textbox(slide, x + 0.24, y + 1.12, 3.48, 2.90)
        for j, t in enumerate(items):
            para(tf, "· " + t, 10.2, color=INK, first=(j == 0), space_after=7, line=1.32)

    # 底部：技术选型 + 阶段边界
    rect(slide, 0.62, 5.92, 12.1, 0.02, RGBColor(0xD0, 0xD7, 0xDE))
    tf = textbox(slide, 0.62, 6.06, 5.9, 0.8)
    para(tf, "技术选型", 9.5, True, GREY, first=True, space_after=2)
    para(tf, "MySQL 8.0.16+（InnoDB）　Python + Flask（拟）　原生 JS 原型", 10.5, color=INK,
         space_after=0, line=1.2)
    tf = textbox(slide, 6.85, 6.06, 5.9, 0.8)
    para(tf, "阶段边界", 9.5, True, GREY, first=True, space_after=2)
    para(tf, "第一阶段只做设计（任务书 / E-R / 逻辑结构 / 原型）；数据库编程与接口在第二阶段", 10.5,
         color=INK, space_after=0, line=1.2)
    foot(slide, idx)
    notes(slide, "背景一句话：论文要能被复现，前提是代码、数据、配置、日志、结果都在，而且说得清当时用的是哪一版。"
                 "现实中这些材料散在个人电脑和网盘，投稿或结题时根本讲不清，现有共享方式也没有冻结和授权边界。"
                 "所以目标是三件事：以批次为单元冻结内容、材料版本只增不改、全流程状态机加按版本授权，"
                 "最终让任一历史批次都能原样重现。"
                 "范围上只做一个研究所、支持外部作者；提高项这期不做，但表结构留了位置。")
    return slide


def s_modules(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "功能模块划分", "一、项目任务书")
    mods = [
        ("M1", "组织与账号", "研究所、人员、账号停用"),
        ("M2", "论文与作者", "作者顺序、通讯作者"),
        ("M3", "材料与版本", "上传、版本递增、摘要值"),
        ("M4", "批次与确认", "冻结、逐人确认、异议"),
        ("M5", "审核与归档", "受理、通过、退回、档案"),
        ("M6", "实验与追溯", "运行登记、结果反查"),
        ("M7", "共享与授权", "按版本申请、审批、下载"),
        ("M8", "操作日志", "关键变更审计"),
    ]
    for i, (code, name, desc) in enumerate(mods):
        col, row = i % 4, i // 4
        x = 0.62 + col * 3.09
        yy = y + 0.18 + row * 1.86
        hot = code in ("M4", "M5")
        rect(slide, x, yy, 2.92, 1.62, LIGHT if hot else LIGHT2)
        if hot:
            rect(slide, x, yy, 2.92, 0.05, NAVY)
        tf = textbox(slide, x + 0.22, yy + 0.20, 2.5, 0.32)
        para(tf, code, 12, True, GOLD if hot else GREY, first=True, space_after=0)
        tf = textbox(slide, x + 0.22, yy + 0.52, 2.5, 0.35)
        para(tf, name, 14.5, True, INK, first=True, space_after=0)
        tf = textbox(slide, x + 0.22, yy + 0.95, 2.55, 0.5)
        para(tf, desc, 10.5, color=GREY, first=True, space_after=0, line=1.15)

    tf = textbox(slide, 0.62, 6.18, 12.1, 0.4)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    r = p.add_run()
    r.text = "▶ 难点集中在 M4、M5：这两块承载整个状态机，也是验收主流程的必经环节。"
    set_run(r, 12.5, True, NAVY)
    foot(slide, idx)
    notes(slide, "功能拆成 8 个模块，跟任务书的功能要求一一对应。"
                 "真正的难点在 M4 和 M5——确认和审核这两个环节承载整个状态机，后面重点讲。")
    return slide


def s_roles(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "五类角色与权限边界", "一、项目任务书")
    data = [
        ["角色", "能做什么", "不能做什么"],
        ["研究所管理员", "维护研究所/人员/账号；受理并审核批次；审批共享申请", "不能替作者确认；未全员确认不能受理"],
        ["论文负责人", "维护本人论文、作者、材料；发起确认、提交审核", "本人也在名单时仍须以作者身份确认"],
        ["共同作者", "看本批次内容；确认 / 撤回 / 提异议", "不能提交审核、不能受理"],
        ["授权维护成员", "在授权范围内传材料、登记实验", "不能代确认、不能代审核"],
        ["数据使用者", "申请受限材料、按授权下载", "获批不产生作者或维护成员身份"],
    ]
    add_table(slide, data, 0.62, y + 0.10, 12.1, [2.3, 5.6, 4.4], 0.62, font=12)
    rect(slide, 0.62, 6.15, 12.1, 0.55, RGBColor(0xFF, 0xF4, 0xE0))
    tf = textbox(slide, 0.85, 6.24, 11.6, 0.4)
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = "★ 关键设计：项目维护权限与作者确认身份分别判断 —— 有账号、有角色，也不等于有确认资格。"
    set_run(r, 12.5, True, GOLD)
    foot(slide, idx)
    notes(slide, "五类角色对应任务书的五类人。这里有个容易被忽略的点：权限和作者身份是两套判断。"
                 "一个外部作者即使有账号、有作者角色，也只有当他出现在本批次作者名单里，才能点确认。"
                 "这个规则最后是用数据库的复合外键实现的，第 8 页会讲。")
    return slide


def s_state(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "业务主线：批次状态流转", "二、业务流程")
    # 图内自带脚注，PPT 上裁掉，改由页面正文说明
    picture(slide, os.path.join(DOCS, "state-flow.png"), 0.62, y + 0.04,
            w=11.9, crop_bottom=0.095)
    caption(slide, "图 1-1　汇交批次状态流转（9 种状态，只允许沿箭头方向迁移）",
            0.62, 4.86, 11.9)

    tf = textbox(slide, 0.62, 5.26, 12.1, 1.6)
    para(tf, "三条硬约束（均由服务端在事务内校验，不依赖按钮禁用）", 12.5, True, NAVY,
         first=True, space_after=5)
    for s in ["每篇论文同一时间只允许一个未结束批次（生成列 + 唯一索引）",
              "必须全部作者确认才能提交，3/4 时提交与受理均不可用并说明差谁",
              "进入“审核中”后不接受撤回，只能由管理员退回"]:
        para(tf, "· " + s, 11.5, color=INK, space_after=3)
    foot(slide, idx)
    notes(slide, "这是整个系统的骨架。批次的九个状态只能按箭头走。"
                 "关键约束有三条：第一，每篇论文同一时间只能有一个未结束批次；"
                 "第二，必须全部作者确认才能提交，3/4 的时候提交和受理都是灰的，而且会告诉你差谁；"
                 "第三，进入审核中之后不能撤回，只能由管理员退回。"
                 "这些都不是前端按钮控制，是服务端在事务里校验。")
    return slide


def s_er(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "概念结构设计：15 个实体、22 条联系", "三、E-R 图")
    # 总览图底部是图内脚注，PPT 上裁掉
    picture(slide, os.path.join(DOCS, "er-0-overview.png"), 0.62, y + 0.04,
            w=6.30, crop_bottom=0.105)
    caption(slide, "图 2-1　业务域与概念对象总览", 0.62, 4.05, 6.30)
    picture(slide, os.path.join(DOCS, "er-2-flow.png"), 7.25, y + 0.04, w=5.45)
    caption(slide, "图 2-3　汇交批次、确认、审核与归档", 7.25, 4.62, 5.45)

    data = [["15", "实体"], ["22", "联系"], ["7", "其中 M:N 联系"]]
    for i, (num, label) in enumerate(data):
        xx = 0.62 + i * 2.15
        tf = textbox(slide, xx, 5.30, 2.6, 0.5)
        para(tf, num, 26, True, NAVY, first=True, space_after=0)
        tf = textbox(slide, xx, 5.82, 2.6, 0.3)
        para(tf, label, 10.5, color=GREY, first=True, space_after=0)
    tf = textbox(slide, 7.25, 5.42, 5.45, 1.2)
    para(tf, "概念层只有实体、属性与联系。联系本身带属性（“组成”带作者顺序），逻辑设计时这些联系才转成表；"
             "图中为放下“确认”“审核”的属性把它们画成了矩形，本质仍是联系。",
         11, color=INK, first=True, space_after=6, line=1.25)
    para(tf, "转成哪些表、主外键怎么加，是下一节逻辑设计的事。",
         10.5, color=GREY, space_after=0, line=1.2)
    foot(slide, idx)
    notes(slide, "概念设计识别了 15 个实体、22 条联系，分五张图。这里要强调一点：概念层只有实体、属性和联系，"
                 "没有表。联系本身就带属性——比如“组成”带作者顺序和内外部身份，“授权”带是否获准和有效期，"
                 "这些属性在 E-R 图里挂在菱形上。到了逻辑设计，M:N 的联系因为属性没地方放，才转成独立的表。"
                 "画法上有个妥协：“确认”“审核”这类联系属性多，画成菱形会挤成一条线，所以图中把它们画成了矩形，"
                 "但它们本质上是联系，不是实体。右边这张是核心图：批次一旦发起确认，"
                 "作者名单、材料版本、实验信息就全部冻结。")
    return slide


def s_tables(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "逻辑结构：23 张表与三个设计亮点", "四、逻辑结构设计")

    data = [["业务域", "表数", "代表表"],
            ["组织与权限", "6", "person / account_role"],
            ["论文与材料", "4", "paper / material_version"],
            ["批次与确认", "6", "batch / confirmation"],
            ["审核·实验", "5", "review / experiment_run"],
            ["共享授权", "2", "access_request_item"]]
    add_table(slide, data, 0.62, y + 0.10, 5.55, [2.0, 0.9, 3.1], 0.55, font=10.5)

    tf = textbox(slide, 0.62, y + 3.55, 5.55, 0.5)
    para(tf, "23 张表 = 15 张实体表 + 8 张联系表（6 条 M:N + 2 条 1:1）；179 个字段随建表脚本自动生成",
         10.5, color=GREY, first=True, space_after=0, line=1.2)

    highs = [
        ("批次即快照",
         "标题、公开级别、作者总数写进 batch，此后永不更新 —— 历史批次能原样重现"),
        ("复合外键防越权",
         "confirmation(batch_id, person_id) → batch_author(batch_id, person_id)，两个独立外键做不到"),
        ("生成列保证唯一",
         "batch.open_key（未结束取 paper_id，否则 NULL）+ 唯一索引 = 每篇论文只有一个未结束批次"),
    ]
    for i, (name, desc) in enumerate(highs):
        yy = y + 0.10 + i * 1.48
        rect(slide, 6.50, yy, 6.22, 1.30, LIGHT2)
        rect(slide, 6.50, yy, 0.055, 1.30, NAVY)
        tf = textbox(slide, 6.78, yy + 0.15, 5.75, 0.36)
        para(tf, f"{i + 1}. {name}", 14, True, NAVY, first=True, space_after=0)
        tf = textbox(slide, 6.78, yy + 0.55, 5.75, 0.68)
        para(tf, desc, 11, color=INK, first=True, space_after=0, line=1.2)
    foot(slide, idx)
    notes(slide, "23 张表按五个业务域分工，每人认领一域。时间关系我只讲三个设计："
                 "第一，批次的快照字段一次写入、此后永不更新，所以历史批次能完整重现；"
                 "第二，确认表用的是复合外键指向批次作者表，不是两个独立外键——"
                 "这样数据库层就排除了“给不在名单里的人确认”；"
                 "第三，“每篇论文只能有一个未结束批次”用生成列加唯一索引实现，不靠应用层判断。")
    return slide


def s_constraints(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "完整性约束与索引", "四、逻辑结构设计")

    layers = [
        ("声明式约束（已生效）", "C1—C20",
         "主键、外键、UNIQUE、非空、CHECK\n• 退回必须写意见\n• 已结束批次必有结束时间\n• operated_by = person_id 防代确认", NAVY),
        ("触发器（第二阶段）", "C21—C23",
         "需要跨表查询才能判断\n• 批次材料版本属于同一论文\n• 归档论文与批次一致\n• 版本只增不改", RGBColor(0x1F, 0x7C, 0x83)),
        ("存储过程 + 事务", "业务前置",
         "状态迁移的条件校验\n• 全员确认才可提交\n• 受理前校验批次状态\n• 提交审核原子完成", RGBColor(0x82, 0x50, 0xDF)),
    ]
    for i, (name, code, body, color) in enumerate(layers):
        x = 0.62 + i * 4.11
        rect(slide, x, y + 0.10, 3.88, 2.10, LIGHT2)
        rect(slide, x, y + 0.10, 3.88, 0.06, color)
        tf = textbox(slide, x + 0.24, y + 0.30, 3.4, 0.34)
        para(tf, name, 14, True, color, first=True, space_after=0)
        tf = textbox(slide, x + 0.24, y + 0.66, 3.4, 0.3)
        para(tf, code, 11, True, GREY, first=True, space_after=0)
        tf = textbox(slide, x + 0.24, y + 1.00, 3.45, 1.15)
        para(tf, body, 10.5, color=INK, first=True, space_after=0, line=1.32)

    tf = textbox(slide, 0.62, y + 2.45, 12.1, 1.4)
    para(tf, "索引围绕任务书点名的四类查询设计", 13, True, NAVY, first=True, space_after=6)
    for s in ["论文列表：paper_author(paper_id, author_order)　　"
              "作者待办：confirmation(person_id, status)",
              "批次进度：batch(open_key) 唯一索引　　"
              "实验追溯：experiment_result(result_version_id)、experiment_run(code_version_id)"]:
        para(tf, "· " + s, 11.5, color=INK, space_after=4)

    rect(slide, 0.62, 5.72, 12.1, 0.78, RGBColor(0xFF, 0xF4, 0xE0))
    tf = textbox(slide, 0.88, 5.84, 11.6, 0.56)
    para(tf, "★ 约束不是写在报告里的清单：C1—C20 已随建表脚本生效，任何一条都可以用 INSERT 语句当场验证它拒绝。",
         11.5, True, GOLD, first=True, space_after=0, line=1.25)
    foot(slide, idx)
    notes(slide, "约束分三层实现：能用 CHECK、唯一、外键表达的 20 条已经落到表结构，今天就能用 INSERT 验证它拒绝；"
                 "剩下 3 条要跨表判断，留到第二阶段用触发器，脚本里列了清单，没有写成假约束。"
                 "索引围绕任务书点名的四类查询设计。")
    return slide


def s_ui(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "功能界面：8 个页面的可交互原型", "五、界面设计")
    shots = [
        ("proto-03-confirm-3of4.png", "作者确认：冻结内容 + 3/4 进度", "确认 / 撤回 / 填写理由提异议"),
        ("proto-04-review-admin.png", "管理员审核：未达 4/4 不可受理", "受理 / 通过 / 退回（必填意见）"),
        ("proto-05-trace.png", "实验追溯：结果 → 运行 → 实际版本", "不取最新版，锁定运行时的 V1"),
    ]
    for i, (fn, title, sub) in enumerate(shots):
        x = 0.62 + i * 4.11
        picture(slide, os.path.join(DOCS, "shots", fn), x, y + 0.10, w=3.88)
        tf = textbox(slide, x, y + 3.10, 3.88, 0.32)
        para(tf, title, 11.5, True, NAVY, first=True, space_after=0)
        tf = textbox(slide, x, y + 3.42, 3.88, 0.3)
        para(tf, sub, 10.5, color=GREY, first=True, space_after=0)

    rect(slide, 0.62, 6.28, 12.1, 0.52, LIGHT)
    tf = textbox(slide, 0.85, 6.36, 11.6, 0.38)
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = "▶ 单文件离线原型：双击 index.html 即可演示 3/4 → 4/4 → 提交 → 受理 → 归档"
    set_run(r, 11.5, True, NAVY)
    foot(slide, idx)
    notes(slide, "原型是 8 个页面的可离线单文件，覆盖任务书要求的全部界面。三张关键页："
                 "确认页看得到冻结内容和 3/4 进度；审核页在未全员确认时，受理和通过是灰的并写明原因；"
                 "追溯页从结果文件反查运行，固定展示运行时实际使用的版本——"
                 "即使材料库已经有 V2，这里也不跟。"
                 "如果时间允许，我可以现场点开演示 20 秒：3/4 → 确认 → 4/4 → 提交。")
    return slide


def s_plan(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    y = slide_title(slide, "分工与进度", "六、组织保障")

    data = [["成员", "主责业务域", "负责的表"],
            ["A", "组织与权限、总体设计", "6 张"],
            ["B", "论文与材料", "4 张"],
            ["C", "批次与确认、状态机", "6 张"],
            ["D", "审核归档、实验追溯", "5 张"],
            ["E", "共享授权、视图与前端", "2 张"]]
    add_table(slide, data, 0.62, y + 0.12, 5.9, [1.0, 3.6, 1.3], 0.52, font=11)

    tf = textbox(slide, 0.62, y + 3.55, 5.9, 0.9)
    para(tf, "按业务域认领，而非按“设计/编程/前端/测试”切分：", 10.5, True, NAVY,
         first=True, space_after=3)
    para(tf, "每人对本域的表结构、SQL 和业务规则负责，答辩可逐人对上。", 10.5, color=GREY,
         space_after=0, line=1.2)

    tf = textbox(slide, 6.95, y + 0.10, 5.8, 0.4)
    para(tf, "当前进度", 13, True, NAVY, first=True, space_after=0)
    done = ["任务书、角色权限矩阵、状态流转图",
            "15 个实体、22 条联系",
            "23 张表 + 179 字段完整数据字典",
            "8 个页面的可交互原型"]
    tf = textbox(slide, 6.95, y + 0.50, 5.8, 1.7)
    for s in done:
        para(tf, "✓ " + s, 11, color=RGBColor(0x1A, 0x7F, 0x37),
             first=(s == done[0]), space_after=5)

    tf = textbox(slide, 6.95, y + 2.35, 5.8, 0.4)
    para(tf, "第二阶段（12 月）", 13, True, NAVY, first=True, space_after=0)
    todo = ["初始化与测试数据脚本",
            "汇交总览视图 + 三类查询",
            "提交审核存储过程（事务与并发）",
            "审计触发器 + 索引执行计划分析"]
    tf = textbox(slide, 6.95, y + 2.75, 5.8, 1.7)
    for s in todo:
        para(tf, "→ " + s, 11, color=INK, first=(s == todo[0]), space_after=5)
    foot(slide, idx)
    notes(slide, "分工不按“设计、编程、前端”切，而是按业务域切，每人负责一组的表、SQL 和业务规则，"
                 "这样每个人都能讲清自己那部分。左边是当前完成情况，右边是 12 月要做的数据库编程部分——"
                 "视图、三类查询、存储过程、触发器和执行计划分析。")
    return slide


def s_end(prs, idx):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, W, H, NAVY)
    tf = textbox(slide, 1.0, 1.15, 11.3, 0.9)
    para(tf, "小结", 30, True, WHITE, first=True, space_after=0)

    lines = [
        ("一条可追溯的业务链",
         "冻结 → 逐人确认 → 审核 → 归档 → 按版本授权"),
        ("关键规则落在数据库层",
         "批次快照、复合外键、生成列唯一约束、23 条完整性约束"),
        ("下一步",
         "视图、三类查询、提交审核存储过程、审计触发器"),
    ]
    for i, (head, sub) in enumerate(lines):
        yy = 2.30 + i * 1.42
        rect(slide, 1.0, yy, 0.05, 0.95, RGBColor(0x4A, 0x7E, 0xB0))
        tf = textbox(slide, 1.30, yy + 0.02, 10.6, 0.42)
        para(tf, head, 19, True, WHITE, first=True, space_after=0)
        tf = textbox(slide, 1.30, yy + 0.48, 10.6, 0.4)
        para(tf, sub, 13, color=RGBColor(0xC8, 0xDA, 0xEB), first=True, space_after=0)

    tf = textbox(slide, 1.0, 6.55, 11.3, 0.4)
    para(tf, "谢谢，请老师批评指正", 14, color=RGBColor(0xB8, 0xD0, 0xE8), first=True, space_after=0)
    notes(slide, "一句话总结：我们把“论文当时用了哪一版”这件事，变成了一条有状态机、有快照、有约束的业务链，"
                 "并且把关键规则落在了数据库层。以上就是第一阶段的汇报，谢谢老师。")
    return slide


def build(out_dir):
    prs = Presentation()
    prs.slide_width = Inches(W)
    prs.slide_height = Inches(H)
    builders = [s_cover, s_agenda, s_goal, s_modules, s_roles, s_state,
                s_er, s_tables, s_constraints, s_ui, s_plan, s_end]
    for i, fn in enumerate(builders, 1):
        fn(prs, i)
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "科研数据汇交平台-第一阶段汇报.pptx")
    prs.save(out)
    return out


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else DOCS
    print(build(out))
