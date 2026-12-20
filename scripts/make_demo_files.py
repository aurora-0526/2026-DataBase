# -*- coding: utf-8 -*-
"""生成演示用的材料文件（占位内容）。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe scripts\\make_demo_files.py

说明：
- 仅为本仓库演示数据生成“形状正确、内容为合成示例”的小文件，便于演示真实下载；
- 不覆盖已存在的文件（除非加 --force），避免冲掉用户真实上传的材料；
- 保留原始演示元数据，仅处理初始化的 11 个占位文件。
- DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME/UPLOAD_DIR 环境变量可覆盖 .env，
  供测试隔离模式把占位文件生成到临时库与临时上传目录。
"""
import argparse
import os
import sys
import zipfile
from datetime import datetime

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import importlib.util

spec = importlib.util.spec_from_file_location("envfile", os.path.join(ROOT, "app", "__init__.py"))


def load_config():
    """读取 .env（不依赖 Flask 工厂，避免循环导入）。"""
    cfg = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "db": "paper_hj",
           "upload_dir": os.path.join(ROOT, "uploads")}
    env_path = os.path.join(ROOT, ".env")
    if os.path.exists(env_path):
        for line in open(env_path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if key == "DB_HOST":
                cfg["host"] = value
            elif key == "DB_PORT":
                cfg["port"] = int(value)
            elif key == "DB_USER":
                cfg["user"] = value
            elif key == "DB_PASSWORD":
                cfg["password"] = value
            elif key == "DB_NAME":
                cfg["db"] = value
            elif key == "UPLOAD_DIR":
                cfg["upload_dir"] = value if os.path.isabs(value) else os.path.join(ROOT, value)
    for env_key, key in (("DB_HOST", "host"), ("DB_PORT", "port"), ("DB_USER", "user"),
                         ("DB_PASSWORD", "password"), ("DB_NAME", "db"),
                         ("UPLOAD_DIR", "upload_dir")):
        value = os.environ.get(env_key)
        if value:
            cfg[key] = int(value) if key == "port" else value
    if not os.path.isabs(cfg["upload_dir"]):
        cfg["upload_dir"] = os.path.join(ROOT, cfg["upload_dir"])
    cfg["upload_dir"] = os.path.abspath(cfg["upload_dir"])
    return cfg


def pdf_bytes(title, lines):
    """用 reportlab 不可用时，写一个最小可读的 PDF（单页，多行文本）。"""
    def esc(text):
        return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    content = ["BT", "/F1 16 Tf", "60 760 Td", "(%s) Tj" % esc(title), "/F1 10 Tf"]
    for line in lines:
        content.append("0 -20 Td")
        content.append("(%s) Tj" % esc(line))
    content.append("ET")
    stream = "\n".join(content).encode("latin-1", "replace")

    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                   b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_at))
    return bytes(out)


def zip_bytes(entries):
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def build_content(row):
    """按材料类型生成占位内容。"""
    fmt = (row["file_format"] or "").lower()
    name = row["file_name"]
    title = row["paper_title"] or "科研数据汇交演示材料"
    base = name.rsplit(".", 1)[0]

    if fmt == "pdf":
        lines = [
            "Demo placeholder generated for the course project.",
            "Material type: %s" % (row["material_type"] or ""),
            "Version: V%s" % row["version_no"],
            "File: %s" % name.encode("ascii", "ignore").decode("ascii") or "material",
            "Generated at: %s" % datetime.now().strftime("%Y-%m-%d %H:%M"),
        ]
        return pdf_bytes("Material V%s (%s)" % (row["version_no"], row["material_type"] or "FILE"), lines)

    if fmt in ("zip", "tar") or name.lower().endswith((".zip", ".tar", ".gz")):
        readme = (
            "%s\n\n材料类型：%s\n版本：V%s\n论文：%s\n\n"
            "本文件由 scripts/make_demo_files.py 生成，仅用于演示下载与版本追溯，"
            "内容为合成示例，不代表真实科研数据。\n"
            % (name, row["material_type"], row["version_no"], title)
        )
        code = (
            "# -*- coding: utf-8 -*-\n"
            '"""演示代码版本：弱监督分割训练入口（示例）"""\n\n'
            "def main():\n"
            "    print('demo training script')\n\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
        )
        csv = "case_id,dice,hd95\n" + "".join(
            "%d,%.4f,%.2f\n" % (i, 0.86 + i * 0.001, 5.8 - i * 0.01) for i in range(1, 21)
        )
        return zip_bytes([("README.txt", readme.encode("utf-8")),
                          ("src/train.py", code.encode("utf-8")),
                          ("data/sample_metrics.csv", csv.encode("utf-8"))])

    if fmt in ("csv",):
        return ("case_id,dice,hd95,note\n" + "".join(
            "%d,%.4f,%.2f,demo\n" % (i, 0.86 + i * 0.001, 5.8 - i * 0.01) for i in range(1, 31)
        )).encode("utf-8")

    if fmt in ("yaml", "yml"):
        return (
            "# %s\n"
            "model: unet3d\n"
            "batch_size: 8\n"
            "lr: 0.0001\n"
            "epochs: 100\n"
            "seed: 2026\n"
            "note: demo config generated by scripts/make_demo_files.py\n" % name
        ).encode("utf-8")

    if fmt in ("log",):
        stamp = row["uploaded_at"] or "2026-11-08 09:12:00"
        lines = ["[%s] start training run (demo log)" % stamp, "epoch=1 loss=0.812 dice=0.741",
                 "epoch=50 loss=0.314 dice=0.852", "epoch=100 loss=0.271 dice=0.8712",
                 "[%s] finished" % stamp]
        return ("\n".join(lines) + "\n").encode("utf-8")

    return ("演示占位文件：%s\n材料类型 %s，版本 V%s\n"
            % (name, row["material_type"], row["version_no"])).encode("utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="覆盖已存在的同名文件")
    args = parser.parse_args()

    cfg = load_config()
    conn = pymysql.connect(host=cfg["host"], port=cfg["port"], user=cfg["user"],
                           password=cfg["password"], database=cfg["db"],
                           charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                           autocommit=True)
    os.makedirs(cfg["upload_dir"], exist_ok=True)

    with conn.cursor() as cur:
        cur.execute("""
            SELECT mv.version_id, mv.version_no, mv.file_name, mv.file_format,
                   mv.storage_key, mv.file_size, m.material_type, p.title AS paper_title,
                   mv.uploaded_at
            FROM material_version mv
            JOIN material m ON m.material_id = mv.material_id
            JOIN paper p ON p.paper_id = m.paper_id
            WHERE mv.version_id BETWEEN 1 AND 11 AND mv.storage_key=mv.file_name
            ORDER BY mv.version_id
        """)
        rows = cur.fetchall()

    created = skipped = 0
    size_mismatch = []
    for row in rows:
        filename = os.path.basename(row["storage_key"])
        target = os.path.join(cfg["upload_dir"], filename)
        if os.path.exists(target) and not args.force:
            skipped += 1
            payload = open(target, "rb").read()
        else:
            payload = build_content(row)
            with open(target, "wb") as out:
                out.write(payload)
            created += 1
        if row["file_size"] != len(payload):
            size_mismatch.append((row["version_id"], row["file_size"], len(payload)))

    print("生成 %d 个、跳过 %d 个" % (created, skipped))
    print("目录：%s" % cfg["upload_dir"])
    if size_mismatch:
        print("\n注意：以下版本的 file_size 是汇交时的原始字节数，与占位文件体积不同。")
        print("      材料版本按“只增不改”原则不可回写，故保留原始元数据。")
        for vid, meta_size, real_size in size_mismatch:
            print("      version_id=%-3d 元数据 %-12d 占位文件 %d" % (vid, meta_size, real_size))


if __name__ == "__main__":
    main()
