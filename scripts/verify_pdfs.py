# -*- coding: utf-8 -*-
"""交付前体检：逐页核对页数、尺寸一致性和疑似空白页。

查三类硬伤（查不出"少一句话"这种细微缺失，细节仍需人工抽检）：
1. 页数与预期不符 —— 漏页/多页；
2. 同一批 PDF 内某页尺寸突变 —— 视口或裁剪用错；
3. 嵌入图体积过小 —— 截图时页面没渲染出来（空白页）。

依赖：pypdf。安装：python -m pip install pypdf

用法：
    # 有预期页数（推荐，预期来自导出用的 manifest）
    python verify_pdfs.py --dir "<PDF 目录>" --manifest "<导出用 manifest.json>"
    # 没有 manifest 时只查尺寸一致性与空白页
    python verify_pdfs.py --dir "<PDF 目录>"

退出码 0 = 无异常；1 = 有异常，stdout 会逐条列出。
"""
import argparse
import glob
import json
import os
import re
import sys

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    sys.exit("缺少依赖 pypdf，请先执行：python -m pip install pypdf")


def load_expect(manifest_path):
    """预期页数：兼容导出使用的两种 manifest 写法（title/name 字段）。"""
    expect = {}
    for it in json.load(open(manifest_path, encoding="utf-8")):
        name = it.get("title") or it.get("name") or ""
        pages = it.get("pages")
        if name and pages:
            expect[os.path.splitext(os.path.basename(name))[0]] = int(pages)
    return expect


def check_one(path, expect_pages, blank_bytes):
    r = PdfReader(path)
    n = len(r.pages)
    sizes, tiny, noimg = set(), [], []
    for i, pg in enumerate(r.pages, 1):
        imgs = pg.images
        if not imgs:
            noimg.append(i)
            continue
        im = imgs[0]
        sizes.add((im.image.size[0], im.image.size[1]))
        if len(im.data) < blank_bytes:
            tiny.append(i)
    problems = []
    if expect_pages and n != expect_pages:
        problems.append("页数不符（应有 %d）" % expect_pages)
    if len(sizes) > 1:
        problems.append("页面尺寸不一致：%s" % " / ".join("%dx%d" % s for s in sorted(sizes)))
    if tiny:
        problems.append("疑似空白页：%s" % tiny[:10])
    if noimg:
        problems.append("无嵌入图页：%s" % noimg[:10])
    return {"pages": n, "sizes": sorted(sizes), "tiny": tiny, "noimg": noimg,
            "problems": problems}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="PDF 所在目录")
    ap.add_argument("--manifest", default="", help="导出用 manifest.json，用于取预期页数")
    ap.add_argument("--blank-kb", type=int, default=40, help="低于该体积判为疑似空白页，默认 40")
    args = ap.parse_args()

    expect = load_expect(args.manifest) if args.manifest else {}
    files = sorted(glob.glob(os.path.join(args.dir, "*.pdf")))
    if not files:
        print("目录里没有 PDF：%s" % args.dir)
        return 1

    rows, bad = [], []
    matched = set()
    for f in files:
        name = os.path.splitext(os.path.basename(f))[0]
        exp = expect.get(name)
        if exp is None:
            # 允许文件名带 "01_" 这类序号前缀
            stem = re.sub(r"^\d+[_\-\s]*", "", name)
            for k in expect:
                if k == stem or name.endswith(k):
                    exp, matched = expect[k], matched | {k}
                    break
        else:
            matched.add(name)
        r = check_one(f, exp, args.blank_kb * 1024)
        rows.append((name, r, exp))
        if r["problems"]:
            bad.append((name, r["problems"]))

    unmatched = [k for k in expect if k not in matched]
    print("文件名 | 页数 | 应有 | 页面尺寸 | 异常")
    for name, r, exp in rows:
        print("%s | %d | %s | %s | %s"
              % (name, r["pages"], exp or "-",
                 " / ".join("%dx%d" % s for s in r["sizes"]), "；".join(r["problems"]) or "无"))
    print("-" * 56)
    print("共 %d 个文件、%d 页；异常 %d 个" % (len(rows), sum(r["pages"] for _, r, _ in rows), len(bad)))
    if unmatched:
        # 清单条目找不到对应文件时，页数其实没被校验，必须说出来
        print("清单中未匹配到文件（这些条目未做页数校验）：")
        for k in unmatched:
            print("  - %s（应有 %d 页）" % (k, expect[k]))
    if bad:
        print("存在问题：")
        for name, probs in bad:
            print("  - %s：%s" % (name, "；".join(probs)))
        return 1
    return 0 if not unmatched else 1


if __name__ == "__main__":
    sys.exit(main())
