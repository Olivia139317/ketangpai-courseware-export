#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
课堂派课件导出 · 后处理脚本（确定性部分）

输入：浏览器侧收集得到的每页图片签名 URL JSON（结构 {"页码": "signedUrl"}），
     由 --manifest 指定一份清单（JSON 数组）。
输出：每讲一个合并 PDF；默认同时把逐页原图保存到主目录下的子文件夹。

用法示例：
  python export_courseware.py \
    --manifest manifest.json \
    --collected-dir ./collected \
    --outdir "./output/某课程" \
    --keep-originals --verify

manifest.json 示例：
[
  {"seq": 1, "pages": 26, "json": "cw_01.json",
   "title_en": "Part I The Anglo-Saxon Period", "title_cn": "古英语时期"},
  {"seq": 2, "pages": 16, "json": "cw_02.json",
   "title_en": "Part II The Anglo-Norman Period", "title_cn": "诺曼时期"}
]
说明：
- json 字段相对 --collected-dir 解析；也可填绝对路径（json_abs）。
- title_en / title_cn 用于文件名；脚本会清洗 Windows 非法字符并去掉“-副本/（副本）”后缀。
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

try:
    from PIL import Image
except ImportError:
    print("缺少依赖 Pillow，请先执行：python -m pip install Pillow")
    sys.exit(2)

ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|]')
FALLBACK_SUFFIX = re.compile(r'[-_\s]*[（(]?\s*副本\s*[）)]?\s*$')
WIN_RESERVED = ({"CON", "PRN", "AUX", "NUL"}
                | {"COM%d" % i for i in range(1, 10)}
                | {"LPT%d" % i for i in range(1, 10)})

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://w.ketangpai.com/",
    "Accept": "image/avif,image/webp,image/png,image/*,*/*;q=0.8",
}


def clean_name(name: str) -> str:
    name = ILLEGAL_CHARS.sub(" ", name or "")
    name = re.sub(r"\s+", " ", name).strip()
    name = name.strip(" .")
    if name.split(".")[0].upper() in WIN_RESERVED:   # Windows 保留名不能作文件名
        name = "_" + name
    return name or "未命名"


def clean_en(title_en: str) -> str:
    return clean_name(FALLBACK_SUFFIX.sub("", title_en or "").strip())


def valid_image(path: str) -> bool:
    try:
        if not os.path.exists(path) or os.path.getsize(path) < 300:
            return False
        with Image.open(path) as im:
            im.verify()
        return True
    except Exception:
        return False


def fetch_one(job):
    """下载单页；已存在且有效的原图直接跳过。返回 (seq, page, bytes, error)。"""
    seq, page, url, dest, keep = job
    if keep and valid_image(dest):
        return seq, page, os.path.getsize(dest), None
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = resp.read()
            if len(data) < 300:
                raise RuntimeError(f"响应过小 {len(data)} 字节，疑似错误页")
            if keep:
                with open(dest, "wb") as f:
                    f.write(data)
                if not valid_image(dest):
                    raise RuntimeError("下载内容不是有效图片")
            return seq, page, len(data), None
        except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError, OSError) as e:
            last = str(e)
            time.sleep(1.2 * (attempt + 1))
    return seq, page, 0, last


def count_pdf_pages(path: str) -> int:
    with open(path, "rb") as f:
        data = f.read()
    return len(re.findall(rb"/Type\s*/Page(?!s)", data))


def resolve_json_path(item, collected_dir):
    if item.get("json_abs"):
        return item["json_abs"]
    return os.path.join(collected_dir, item["json"])


def export_one(item, args, failures):
    seq = int(item["seq"])
    expected = int(item.get("pages", 0))
    en = clean_en(item.get("title_en", f"课件{seq}"))
    cn = clean_name(item.get("title_cn", ""))
    book_name = f"{seq:02d}_{en}" + (f"_{cn}" if cn else "")

    json_path = resolve_json_path(item, args.collected_dir)
    if not os.path.exists(json_path):
        failures.append(f"讲{seq} 收集文件不存在: {json_path}")
        return
    with open(json_path, "r", encoding="utf-8") as f:
        pages = {int(k): v for k, v in json.load(f).items()}
    if expected and len(pages) != expected:
        failures.append(f"讲{seq} 地址数 {len(pages)} != 预期 {expected}: {json_path}")

    img_dir = None
    if args.keep_originals:
        img_dir = os.path.join(args.outdir, args.original_subdir,
                               f"{seq:02d}_{cn or en}")
    work_dir = img_dir or os.path.join(tempfile.gettempdir(), "ketangpai_export",
                                       f"{seq:02d}_{os.getpid()}")
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)

    jobs = []
    for p in sorted(pages):
        dest = os.path.join(work_dir, f"slide_{p:02d}.png")
        jobs.append((seq, p, pages[p], dest, True))

    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        for r in ex.map(fetch_one, jobs):
            if r[3]:
                failures.append(f"讲{seq} 第{r[1]}页下载失败: {r[3]}")

    # 合成 PDF：统一从落盘的原图读，避免 --no-originals 时二次请求
    imgs = []
    try:
        for p in sorted(pages):
            path = os.path.join(work_dir, f"slide_{p:02d}.png")
            if not valid_image(path):
                raise RuntimeError(f"讲{seq} 第{p}页原图缺失或无效，无法合成：{path}")
            im = Image.open(path)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            imgs.append(im)
        if not imgs:
            raise RuntimeError(f"讲{seq} 没有可用的页面")
        pdf_path = os.path.join(args.outdir, book_name + ".pdf")
        os.makedirs(args.outdir, exist_ok=True)
        if os.path.exists(pdf_path) and not args.overwrite:
            raise RuntimeError(f"讲{seq} 目标已存在且未加 --overwrite：{pdf_path}")
        imgs[0].save(pdf_path, "PDF", resolution=110.0,
                     save_all=True, append_images=imgs[1:])
        pdf_pages = count_pdf_pages(pdf_path) if args.verify else len(imgs)
        flag = "" if (not expected or pdf_pages == expected) else "  ⚠页数不符"
        print(f"讲{seq:02d} PDF {len(imgs):3d} 页 | {os.path.getsize(pdf_path)//1024:5d} KB | "
              f"{os.path.basename(pdf_path)}{flag}")
        if args.verify and expected and pdf_pages != expected:
            failures.append(f"讲{seq} PDF页数 {pdf_pages} != {expected}")
    finally:
        for im in imgs:
            im.close()
        if not args.keep_originals:
            shutil.rmtree(work_dir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="课堂派课件收集结果 -> PDF（可选保留原图）")
    ap.add_argument("--manifest", required=True, help="清单 JSON 文件路径")
    ap.add_argument("--collected-dir", default=".", help="收集 JSON 所在目录")
    ap.add_argument("--outdir", required=True, help="PDF 输出主目录（原图默认存其下子文件夹）")
    ap.add_argument("--original-subdir", default="逐页原图", help="原图父文件夹名")
    ap.add_argument("--keep-originals", dest="keep_originals", action="store_true", default=True)
    ap.add_argument("--no-originals", dest="keep_originals", action="store_false",
                    help="只合成 PDF，不保存逐页原图")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--verify", action="store_true", help="生成后正则核对 PDF 页数")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的同名 PDF")
    args = ap.parse_args()

    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    manifest = sorted(manifest, key=lambda x: int(x["seq"]))

    failures = []
    for item in manifest:
        export_one(item, args, failures)

    print("-" * 60)
    print(f"完成 {len(manifest)} 讲。")
    if failures:
        print("存在问题：")
        for msg in failures:
            print(" -", msg)
        sys.exit(1)
    print("全部页数与下载校验通过。")


if __name__ == "__main__":
    main()
