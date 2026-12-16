# -*- coding: utf-8 -*-
"""绘制课程大作业 E-R 图（总览 + 四个业务域），并合成完整图册。
纯 Pillow 绘制，输出 PNG 到 docs/ 目录；带简单的重叠自检。
"""
import math
import os
from PIL import Image, ImageDraw, ImageFont

F_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
F_REG = r"C:\Windows\Fonts\msyh.ttc"

INK = (31, 35, 40)
BORDER = (140, 149, 160)
HEADER = (232, 240, 254)
DIAMOND_FILL = (255, 244, 228)
DIAMOND_EDGE = (200, 145, 60)
LINE = (110, 119, 129)

F_ENT, F_ATTR, F_REL, F_CARD = 32, 26, 26, 24
HEAD_H, LINE_H, PAD = 64, 33, 14
DW, DH = 112, 74


def fnt(path, size):
    return ImageFont.truetype(path, size, index=0)


class ER:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.img = Image.new("RGB", (w, h), "white")
        self.d = ImageDraw.Draw(self.img)
        self.entities = {}
        self.marks = []
        self.warnings = []

    def entity(self, key, cx, cy, name, attrs, width=330):
        h = HEAD_H + LINE_H * len(attrs) + PAD
        x0, y0 = cx - width / 2, cy - h / 2
        self.entities[key] = dict(cx=cx, cy=cy, w=width, h=h,
                                  x0=x0, y0=y0, x1=x0 + width, y1=y0 + h,
                                  name=name, attrs=attrs)
        return key

    @staticmethod
    def clip(cx, cy, w, h, tx, ty):
        dx, dy = tx - cx, ty - cy
        if dx == 0 and dy == 0:
            return cx, cy
        sx = (w / 2) / abs(dx) if dx else float("inf")
        sy = (h / 2) / abs(dy) if dy else float("inf")
        s = min(sx, sy)
        return cx + dx * s, cy + dy * s

    def draw_entity(self, key):
        e = self.entities[key]
        x0, y0, x1, y1 = e["x0"], e["y0"], e["x1"], e["y1"]
        self.d.rounded_rectangle([x0, y0, x1, y1], radius=10, fill="white",
                                 outline=BORDER, width=3)
        self.d.rounded_rectangle([x0, y0, x1, y0 + HEAD_H], radius=10, fill=HEADER,
                                 outline=BORDER, width=3)
        self.d.rectangle([x0 + 2, y0 + HEAD_H - 16, x1 - 2, y0 + HEAD_H], fill=HEADER)
        f = fnt(F_BOLD, F_ENT)
        tw = self.d.textbbox((0, 0), e["name"], font=f)[2]
        self.d.text((e["cx"] - tw / 2, y0 + 9), e["name"], font=f, fill=INK)
        fa = fnt(F_REG, F_ATTR)
        ty = y0 + HEAD_H + 10
        for a in e["attrs"]:
            self.d.text((x0 + 20, ty), a, font=fa, fill=INK)
            ty += LINE_H

    def diamond(self, cx, cy, label, w=DW, h=DH):
        pts = [(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)]
        self.d.polygon(pts, fill=DIAMOND_FILL, outline=DIAMOND_EDGE, width=3)
        f = fnt(F_BOLD, F_REL)
        tw = self.d.textbbox((0, 0), label, font=f)[2]
        th = self.d.textbbox((0, 0), label, font=f)[3]
        self.d.text((cx - tw / 2, cy - th / 2 - 2), label, font=f, fill=INK)
        self.marks.append((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, label))

    def card(self, x, y, txt):
        f = fnt(F_BOLD, F_CARD)
        bb = self.d.textbbox((0, 0), txt, font=f)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        self.d.rounded_rectangle([x - tw / 2 - 5, y - th / 2 - 4,
                                  x + tw / 2 + 5, y + th / 2 + 4],
                                 radius=4, fill="white")
        self.d.text((x - tw / 2, y - th / 2 - bb[1] / 2 - 1), txt, font=f, fill=(150, 90, 20))

    def relation(self, a, b, label, at, cards=("1", "N"), waypoints=(), dw=DW, dh=DH):
        ax, ay = self.entities[a]["cx"], self.entities[a]["cy"]
        bx, by = self.entities[b]["cx"], self.entities[b]["cy"]
        ea, eb = self.entities[a], self.entities[b]
        sx, sy = self.clip(ax, ay, ea["w"], ea["h"], bx, by)
        ex, ey = self.clip(bx, by, eb["w"], eb["h"], ax, ay)
        pts = [(sx, sy)] + list(waypoints) + [(ex, ey)]
        self.d.line(pts, fill=LINE, width=3, joint="curve")
        self.diamond(at[0], at[1], label, dw, dh)

        def place(p, q, txt):
            if not txt:
                return
            dx, dy = q[0] - p[0], q[1] - p[1]
            L = math.hypot(dx, dy) or 1
            ux, uy = dx / L, dy / L
            # 沿连线 30px，再沿法线偏移 24px，避开连线与菱形
            self.card(p[0] + ux * 30 - uy * 24, p[1] + uy * 30 + ux * 24, txt)

        place(pts[0], pts[1], cards[0])
        place(pts[-1], pts[-2], cards[1])

    def check(self):
        boxes = [(e["x0"], e["y0"], e["x1"], e["y1"], k) for k, e in self.entities.items()]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    self.warnings.append(f"entity overlap: {a[4]} <-> {b[4]}")
        for (x0, y0, x1, y1, lab) in self.marks:
            for b in boxes:
                if x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1:
                    self.warnings.append(f"diamond [{lab}] hits {b[4]}")
        return self.warnings

    def save(self, path):
        for k in list(self.entities):
            self.draw_entity(k)
        for w in self.check():
            print("  ! " + w)
        # 按内容外接矩形裁掉四周空白
        xs0 = [e["x0"] for e in self.entities.values()] + [m[0] for m in self.marks]
        ys0 = [e["y0"] for e in self.entities.values()] + [m[1] for m in self.marks]
        xs1 = [e["x1"] for e in self.entities.values()] + [m[2] for m in self.marks]
        ys1 = [e["y1"] for e in self.entities.values()] + [m[3] for m in self.marks]
        pad = 70
        box = (max(0, int(min(xs0) - pad)), max(0, int(min(ys0) - pad)),
               min(self.w, int(max(xs1) + pad)), min(self.h, int(max(ys1) + pad)))
        self.img.crop(box).save(path, dpi=(150, 150))
        return path


def fig_org(path):
    er = ER(2000, 1300)
    er.entity("inst", 310, 200, "研究所", ["研究所ID (PK)", "名称", "简介", "负责人 (FK)"])
    er.entity("person", 310, 600, "人员", ["人员ID (PK)", "姓名", "工号/学号", "内部/外部", "在所状态"])
    er.entity("account", 310, 980, "账号", ["账号ID (PK)", "登录名", "启用状态"])
    er.entity("role", 860, 1030, "角色", ["角色ID (PK)", "角色编码", "角色名称"])
    er.entity("oplog", 1700, 1080, "操作日志", ["日志ID (PK)", "对象类型", "动作", "操作时间"], width=330)
    er.entity("paper", 1120, 480, "论文", ["论文ID (PK)", "标题", "投稿期刊/会议", "公开级别", "负责人 (FK)"])
    er.entity("material", 1680, 200, "材料", ["材料ID (PK)", "材料类型", "名称", "所属论文 (FK)"])
    er.entity("mv", 1680, 600, "材料版本", ["版本ID (PK)", "版本号", "文件名", "SHA-256", "上传人 (FK)"], width=340)
    er.entity("pm", 1300, 1000, "论文维护成员", ["论文ID (PK,FK)", "人员ID (PK,FK)"], width=350)

    er.relation("inst", "person", "所属", (310, 400))
    er.relation("person", "account", "拥有", (310, 798), ("1", "1"))
    er.relation("account", "role", "担任", (600, 1000), ("M", "N"))
    er.relation("inst", "paper", "主管", (720, 320))
    er.relation("person", "paper", "撰写", (720, 560), ("M", "N"))
    er.relation("person", "oplog", "记录", (1100, 873))
    er.relation("paper", "material", "包含", (1400, 330))
    er.relation("material", "mv", "版本", (1680, 400))
    er.relation("paper", "pm", "授权维护", (1210, 760))
    er.relation("person", "pm", "列入", (800, 810))
    return er.save(path)


def fig_flow(path):
    er = ER(2100, 1250)
    er.entity("paper", 800, 230, "论文", ["论文ID (PK)", "标题", "公开级别", "当前归档 (FK)"])
    er.entity("batch", 800, 680, "汇交批次", ["批次ID (PK)", "轮次", "状态", "发起人 (FK)", "作者数快照"], width=340)
    er.entity("ba", 1350, 350, "批次作者快照", ["批次ID (PK,FK)", "人员ID (PK,FK)", "作者顺序", "内部/外部"], width=350)
    er.entity("conf", 1880, 350, "作者确认", ["确认ID (PK)", "状态", "确认时间", "意见"], width=310)
    er.entity("review", 1350, 850, "审核记录", ["审核ID (PK)", "受理时间", "结论", "意见"], width=310)
    er.entity("archive", 1850, 1050, "归档档案", ["归档ID (PK)", "档案编号", "归档时间"], width=310)
    er.entity("mv", 250, 500, "材料版本", ["版本ID (PK)", "版本号", "SHA-256"], width=310)
    er.entity("bres", 250, 900, "批次结果引用", ["批次ID (PK,FK)", "稿件版本ID (FK)", "结果ID (PK,FK)"], width=350)

    er.relation("paper", "batch", "送审", (800, 447))
    er.relation("batch", "ba", "组成", (1080, 505))
    er.relation("ba", "conf", "确认", (1625, 350), ("1", "1"))
    er.relation("batch", "review", "审核", (1075, 765), ("1", "1"))
    er.relation("batch", "archive", "归档", (1347, 1079), ("", ""),
                waypoints=[(880, 1048)])
    er.card(908, 918, "1")
    er.card(1618, 1022, "1")
    er.relation("batch", "mv", "引用", (530, 600), ("M", "N"))
    er.relation("mv", "bres", "稿件版本", (250, 700), ("1", "N"))
    er.relation("batch", "bres", "冻结结果引用", (525, 810), ("1", "N"))
    return er.save(path)


def fig_exp(path):
    er = ER(2000, 1420)
    er.entity("paper", 270, 400, "论文", ["论文ID (PK)", "标题", "负责人 (FK)"], width=320)
    er.entity("task", 800, 400, "实验任务", ["任务ID (PK)", "目的", "方案", "评价指标"], width=340)
    er.entity("run", 1330, 400, "实验运行", ["运行ID (PK)", "参数", "软硬件环境", "起止时间"], width=350)
    er.entity("result", 1330, 850, "实验结果", ["结果ID (PK)", "指标值", "图 表编号", "结论说明"], width=340)
    er.entity("mv", 800, 850, "材料版本", ["版本ID (PK)", "版本号", "所属材料 (FK)", "SHA-256"], width=340)
    er.entity("pvr", 1330, 1180, "稿件结果引用", ["稿件版本ID (PK,FK)", "结果ID (PK,FK)", "图表编号", "结论"], width=360)

    er.relation("paper", "task", "登记", (535, 400))
    er.relation("task", "run", "执行", (1065, 400))
    er.relation("run", "result", "产生", (1330, 625))
    er.relation("run", "mv", "使用", (1065, 625), ("M", "N"))
    er.relation("result", "mv", "结果文件", (1065, 850), ("N", "1"))
    er.relation("result", "pvr", "稿件引用", (1330, 1015), ("1", "N"))
    er.relation("mv", "pvr", "稿件版本", (1065, 1030), ("1", "N"))
    return er.save(path)


def fig_share(path):
    er = ER(1950, 1100)
    er.entity("person", 220, 320, "人员", ["人员ID (PK)", "姓名", "类型"], width=280)
    er.entity("req", 700, 320, "访问申请", ["申请ID (PK)", "理由", "状态", "审批人 (FK)", "审批时间"], width=330)
    er.entity("item", 1200, 320, "申请明细", ["申请ID (PK,FK)", "版本ID (PK,FK)", "是否获准", "有效期"], width=340)
    er.entity("mv", 1700, 320, "材料版本", ["版本ID (PK)", "版本号", "SHA-256"], width=310)
    er.entity("paper", 700, 820, "论文", ["论文ID (PK)", "标题", "公开级别"], width=320)
    er.entity("dl", 1700, 820, "下载日志", ["下载ID (PK)", "版本ID (FK)", "下载人 (FK)", "来源申请 (FK)", "下载时间"], width=360)

    er.relation("person", "req", "提出", (455, 320))
    er.relation("req", "item", "包含", (945, 320))
    er.relation("item", "mv", "授权", (1455, 320), ("N", "1"))
    er.relation("paper", "req", "关联", (700, 575))
    er.relation("mv", "dl", "下载", (1700, 570), ("1", "N"))
    er.relation("req", "dl", "下载来源", (1200, 570), ("1", "N"))
    return er.save(path)


# --------------------------------------------------------------------------
# 业务域总览图：把 27 张表按业务域分组，标出域间主要联系（详细联系见分域图）
# --------------------------------------------------------------------------
DOMAIN_FILL = {
    "org": (232, 240, 254),
    "paper": (233, 248, 236),
    "flow": (255, 244, 228),
    "exp": (240, 233, 255),
    "share": (255, 238, 238),
}


def domain_box(d, x0, y0, x1, y1, title, note, items, fill):
    d.rounded_rectangle([x0, y0, x1, y1], radius=14, fill=fill, outline=BORDER, width=3)
    f_title = fnt(F_BOLD, 34)
    d.text((x0 + 22, y0 + 16), title, font=f_title, fill=INK)
    f_note = fnt(F_REG, 22)
    d.text((x0 + 22, y0 + 62), note, font=f_note, fill=(90, 96, 104))
    f_item = fnt(F_REG, 25)
    ty = y0 + 104
    for it in items:
        d.text((x0 + 26, ty), "· " + it, font=f_item, fill=INK)
        ty += 38


def fig_overview(path):
    """业务域—实体总览：只做实体清单与域划分，域间联系以图注文字给出，避免连线交叉。"""
    W, H = 1980, 990
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    domain_box(d, 70, 80, 620, 470, "① 组织与权限", "组织归属、身份与留痕", [
        "研究所 institute", "人员 person", "账号 account", "角色 role",
        "账号角色 account_role", "操作日志 operation_log"], DOMAIN_FILL["org"])
    domain_box(d, 700, 80, 1250, 430, "② 论文与材料", "论文、署名与材料版本", [
        "论文 paper", "论文作者 paper_author",
        "材料 material", "材料版本 material_version",
        "论文维护成员 paper_maintainer"], DOMAIN_FILL["paper"])
    domain_box(d, 1330, 80, 1910, 600, "③ 汇交与确认审核", "一次送审即一份冻结快照", [
        "汇交批次 batch", "批次作者快照 batch_author",
        "批次材料清单 batch_material", "批次实验快照 batch_run",
        "批次结果引用 batch_result", "作者确认 confirmation",
        "确认操作历史 confirmation_log", "审核记录 review",
        "归档档案 archive"], DOMAIN_FILL["flow"])
    domain_box(d, 70, 520, 620, 810, "④ 实验与追溯", "运行即版本绑定的证据", [
        "实验任务 experiment_task", "实验运行 experiment_run",
        "实验结果 experiment_result", "稿件结果引用 paper_version_result"], DOMAIN_FILL["exp"])
    domain_box(d, 700, 470, 1250, 720, "⑤ 共享与授权", "授权精确到材料版本", [
        "访问申请 access_request", "申请明细 access_request_item",
        "下载日志 download_log"], DOMAIN_FILL["share"])

    f_leg = fnt(F_REG, 22)
    d.text((70, 852),
           "说明：图 2-2～2-5 分别展开①与②、③、④、⑤四个业务域内部的实体与联系；矩形为实体、菱形为联系；"
           "“联系转化”者为 M:N 联系在逻辑设计中的落表。",
           font=f_leg, fill=(90, 96, 104))
    d.text((70, 894),
           "域间联系：①→② 负责/署名/授权维护成员；①→③ 发起批次；②→③ 送审引用版本；"
           "③→④ 批次实验快照引用运行；",
           font=f_leg, fill=(90, 96, 104))
    d.text((70, 934),
           "④→② 运行使用版本、稿件引用结果；①→⑤ 提出申请、下载留痕；⑤→② 申请按版本授权。",
           font=f_leg, fill=(90, 96, 104))
    img.crop((40, 40, W - 10, 972)).save(path, dpi=(150, 150))
    return path


def compose_complete(path, out_dir):
    """把总览与四个业务域 E-R 图按图册顺序合成一张完整 E-R 图。"""
    items = [
        ("er-0-overview.png", "图 2-1  业务域与概念对象总览（27 张表）"),
        ("er-1-org.png", "图 2-2  组织、权限、论文、材料与维护成员 E-R 图"),
        ("er-2-flow.png", "图 2-3  汇交批次、确认、审核、归档与结果引用 E-R 图"),
        ("er-3-exp.png", "图 2-4  实验任务、运行、结果与稿件结果引用 E-R 图"),
        ("er-4-share.png", "图 2-5  材料共享、按版本授权与下载日志 E-R 图"),
    ]
    images = [(Image.open(os.path.join(out_dir, name)).convert("RGB"), cap) for name, cap in items]
    width = max(im.width for im, _ in images) + 120
    title_h, cap_h, gap = 90, 60, 40
    height = title_h + sum(im.height + cap_h + gap for im, _ in images) + 40
    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)
    f_title = fnt(F_BOLD, 42)
    f_cap = fnt(F_BOLD, 28)
    draw.text((60, 24), "科研论文原始数据汇交管理平台 · 完整 E-R 图（27 张表）", font=f_title, fill=INK)
    y = title_h
    for im, cap in images:
        draw.text((60, y + 12), cap, font=f_cap, fill=INK)
        y += cap_h
        x = (width - im.width) // 2
        canvas.paste(im, (x, y))
        y += im.height + gap
    canvas.save(path, dpi=(150, 150))
    return path


if __name__ == "__main__":
    # 可选参数：输出目录（默认 docs/）。用于把图先写到可写目录再拷回。
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
    os.makedirs(out, exist_ok=True)
    for fn, name in ((fig_overview, "er-0-overview.png"),
                     (fig_org, "er-1-org.png"),
                     (fig_flow, "er-2-flow.png"),
                     (fig_exp, "er-3-exp.png"),
                     (fig_share, "er-4-share.png")):
        print(fn(os.path.join(out, name)))
    print(compose_complete(os.path.join(out, "完整ER图.png"), out))
