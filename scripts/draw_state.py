# -*- coding: utf-8 -*-
"""绘制汇交批次的状态流转图（第三阶段报告用图）。

纯 Pillow 绘制：圆角状态框 + 带箭头与标注的连线，输出到 docs/state-flow.png。
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

F_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
F_REG = r"C:\Windows\Fonts\msyh.ttc"

INK = (31, 35, 40)
LINE = (110, 119, 129)
ACTIVE = (240, 246, 255)
END_FILL = (240, 240, 240)
ACCENT = (31, 78, 121)

# 状态配色与报告 4.4 的徽章一致
COLORS = {
    "DRAFT": (110, 119, 129),
    "PENDING_AUTHORS": (154, 103, 0),
    "READY_TO_SUBMIT": (9, 105, 218),
    "PENDING_REVIEW": (130, 80, 223),
    "IN_REVIEW": (27, 124, 131),
    "ARCHIVED": (26, 127, 55),
    "DISPUTED": (207, 34, 46),
    "RETURNED": (207, 34, 46),
    "WITHDRAWN": (36, 41, 47),
}


def fnt(path, size):
    return ImageFont.truetype(path, size, index=0)


class Canvas:
    def __init__(self, w, h):
        self.img = Image.new("RGB", (w, h), "white")
        self.d = ImageDraw.Draw(self.img)
        self.boxes = {}

    def state(self, key, cx, cy, title, code, w=300, h=104):
        x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        color = COLORS[code]
        self.d.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=ACTIVE, outline=color, width=3)
        f1 = fnt(F_BOLD, 30)
        tw = self.d.textbbox((0, 0), title, font=f1)[2]
        self.d.text((cx - tw / 2, y0 + 18), title, font=f1, fill=INK)
        f2 = fnt(F_REG, 21)
        tw2 = self.d.textbbox((0, 0), code, font=f2)[2]
        self.d.text((cx - tw2 / 2, y0 + 62), code, font=f2, fill=color)
        self.boxes[key] = (x0, y0, x1, y1)

    @staticmethod
    def _edge_point(box, tx, ty):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        dx, dy = tx - cx, ty - cy
        if dx == 0 and dy == 0:
            return cx, cy
        sx = (box[2] - box[0]) / 2 / abs(dx) if dx else float("inf")
        sy = (box[3] - box[1]) / 2 / abs(dy) if dy else float("inf")
        s = min(sx, sy)
        return cx + dx * s, cy + dy * s

    def arrow(self, a, b, label, lx=None, ly=None, dash=False, curve=0, label2=None):
        ba, bb = self.boxes[a], self.boxes[b]
        ax, ay = self._edge_point(ba, (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        bx, by = self._edge_point(bb, (ba[0] + ba[2]) / 2, (ba[1] + ba[3]) / 2)
        self._line(ax, ay, bx, by, dash=dash, curve=curve)
        self._head(ax, ay, bx, by, curve=curve)
        if label:
            self._text(lx if lx is not None else (ax + bx) / 2,
                       ly if ly is not None else (ay + by) / 2 - 22, label)

    def _line(self, ax, ay, bx, by, dash=False, curve=0):
        if curve:
            mx, my = (ax + bx) / 2, (ay + by) / 2 + curve
            pts = []
            for i in range(41):
                t = i / 40
                x = (1 - t) ** 2 * ax + 2 * (1 - t) * t * mx + t * t * bx
                y = (1 - t) ** 2 * ay + 2 * (1 - t) * t * my + t * t * by
                pts.append((x, y))
            if dash:
                for i in range(0, 40, 2):
                    self.d.line([pts[i], pts[i + 1]], fill=LINE, width=3)
            else:
                self.d.line(pts, fill=LINE, width=3, joint="curve")
            return
        if dash:
            n = 26
            for i in range(0, n, 2):
                x0 = ax + (bx - ax) * i / n
                y0 = ay + (by - ay) * i / n
                x1 = ax + (bx - ax) * (i + 1) / n
                y1 = ay + (by - ay) * (i + 1) / n
                self.d.line([(x0, y0), (x1, y1)], fill=LINE, width=3)
        else:
            self.d.line([(ax, ay), (bx, by)], fill=LINE, width=3)

    def _head(self, ax, ay, bx, by, curve=0):
        import math
        ang = math.atan2(by - ay, bx - ax)
        if curve:
            ang = math.atan2(by - (ay + curve), bx - (ax + curve))
        for s in (0.42, -0.42):
            self.d.line([(bx, by), (bx - 24 * math.cos(ang - s), by - 24 * math.sin(ang - s))],
                        fill=LINE, width=3)

    def _text(self, x, y, txt, size=22, bold=False):
        f = fnt(F_BOLD if bold else F_REG, size)
        bb = self.d.textbbox((0, 0), txt, font=f)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        self.d.rounded_rectangle([x - w / 2 - 7, y - h / 2 - 5, x + w / 2 + 7, y + h / 2 + 6],
                                 radius=5, fill="white")
        self.d.text((x - w / 2, y - h / 2 - bb[1] / 2 - 1), txt, font=f, fill=(150, 90, 20))

    def note(self, x, y, txt, size=22):
        f = fnt(F_REG, size)
        self.d.text((x, y), txt, font=f, fill=(90, 96, 104))


def build(path):
    W, H = 2960, 980
    c = Canvas(W, H)

    y1, y2 = 210, 600
    c.state("draft", 250, y1, "草稿", "DRAFT")
    c.state("await", 760, y1, "待共同作者确认", "PENDING_AUTHORS", w=340)
    c.state("ready", 1310, y1, "确认完成待提交", "READY_TO_SUBMIT", w=340)
    c.state("pending", 1900, y1, "待管理员审核", "PENDING_REVIEW", w=340)
    c.state("reviewing", 2420, y1, "审核中", "IN_REVIEW")
    c.state("archived", 2760, 760, "已归档", "ARCHIVED", w=280)
    c.state("dispute", 760, y2, "存在异议", "DISPUTED")
    c.state("returned", 2420, y2, "退回修改", "RETURNED", w=300)
    c.state("withdrawn", 1900, 760, "已撤回", "WITHDRAWN", w=280)

    # 主链
    c.arrow("draft", "await", "发起确认\n（内容冻结）", 500, y1 - 78)
    c.arrow("await", "ready", "全部作者确认\n（4/4）", 1035, y1 - 78)
    c.arrow("ready", "pending", "负责人提交审核\n（事务内校验）", 1605, y1 - 78)
    c.arrow("pending", "reviewing", "管理员受理", 2160, y1 - 72)
    c.arrow("reviewing", "archived", "通过并归档", 2640, 430)

    # 回退：撤回本人确认（虚线弧）
    c.arrow("ready", "await", "作者撤回本人确认（回退）", 1035, 352, dash=True, curve=118)

    # 结束分支
    c.arrow("await", "dispute", "任一作者提出异议\n（本轮结束）", 860, 470)
    c.arrow("pending", "withdrawn", "负责人整体撤回\n（未受理时）", 1745, 470)
    c.arrow("reviewing", "returned", "退回决定\n（本轮结束）", 2200, 470)

    c.note(120, 880,
           "说明：处于“待共同作者确认”或“确认完成待提交”时，任一作者提出异议即结束本轮；已结束的批次（存在异议、")
    c.note(120, 918,
           "退回修改、已撤回、已归档）状态不再改变，快照与确认记录保留；再次送审时按修改后的内容创建新批次；"
           "进入“审核中”后不接受撤回，只能由管理员退回。")
    c.img.crop((60, 60, W - 40, 960)).save(path, dpi=(150, 150))
    return path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
    os.makedirs(out, exist_ok=True)
    print(build(os.path.join(out, "state-flow.png")))
