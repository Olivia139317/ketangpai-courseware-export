# -*- coding: utf-8 -*-
"""分支 C：把「不允许下载」的课堂派 PDF 资料按页取图，重新合成 PDF。

适用：课程资料页里的 PDF 明确标记「不允许下载」，页面上没有下载按钮，
但阅读器仍能把每页渲染成图片。此时不去碰下载权限，只按页取已渲染的位图。

原理：
  GET https://document.ketangpai.com/PW/GetPage?f=<f>&sn=<n>... -> JSON
      {NextPage(取图令牌), PageCount, PageWidth, Width, Height}
  GET https://document.ketangpai.com/img?img=<NextPage>&tp=      -> PNG 单页
  f = base64("D:\\file2024\\<furl 域名>.80\\<furl 文件名>")，再 urlencode

furl 从阅读器地址 ?furl= 或课件插件页 HTML 里的 furl=... 取，不要臆造。

依赖：Pillow。用法：
    python fetch_pdf_pages.py --manifest manifest.json --outdir "<输出目录>"
manifest 每项：{"name": "答案（第4讲）", "furl": "http://...pdf?..."}  或  {"name": ..., "plugin": "<插件页 URL>"}
注意：plugin 方式需要浏览器登录态（cookie），纯 urllib 请求通常会跳登录；
      能拿到 furl 时优先直接给 furl，plugin 只作兜底。
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from urllib.parse import urlparse

from PIL import Image

REFERER = "https://document.ketangpai.com/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def http_get(url, ref=REFERER, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": ref})
    return urllib.request.urlopen(req, timeout=timeout).read()


def to_f(furl):
    u = urlparse(furl)
    inner = "D:\\file2024\\" + u.hostname + ".80\\" + os.path.basename(u.path)
    return base64.b64encode(inner.encode("utf-8")).decode("ascii")


def furl_from_plugin(plugin_url):
    html = http_get(plugin_url, ref="https://w.ketangpai.com/").decode("utf-8", "ignore")
    m = re.search(r'furl=(https?://[^"\'<>]+)', html)
    if not m:
        raise RuntimeError("插件页里找不到 furl")
    return m.group(1).replace("&amp;", "&")


WIN_RESERVED = ({"CON", "PRN", "AUX", "NUL"}
                | {"COM%d" % i for i in range(1, 10)}
                | {"LPT%d" % i for i in range(1, 10)})


def safe_filename(name):
    """清掉 Windows 非法字符，并处理结尾的点/空格与保留名。"""
    s = "".join(" " if ch in '\\/:*?"<>|' else ch for ch in name).strip()
    s = s.rstrip(" .")
    if not s:
        s = "未命名"
    if s.split(".")[0].upper() in WIN_RESERVED:
        s = "_" + s
    return s


def fetch_one(item, args):
    name = item["name"]
    furl = item.get("furl") or furl_from_plugin(item["plugin"])
    fq = urllib.parse.quote(to_f(furl), safe="")
    api = ("https://document.ketangpai.com/PW/GetPage?f=%s&img=&isMobile=false&hd="
           "&readLimit=&sn=%d&furl=&srv=0&revision=-1&comment=-1")

    info = json.loads(http_get(api % (fq, 0)))
    if info.get("ErrorMsg"):
        raise RuntimeError("接口报错: %s" % info["ErrorMsg"])
    pages = int(info.get("PageCount") or 1)

    d = os.path.join(args.tmp, hashlib.md5(name.encode("utf-8")).hexdigest()[:10])
    os.makedirs(d, exist_ok=True)

    imgs = []
    for n in range(pages):
        if n > 0:
            info = json.loads(http_get(api % (fq, n)))
            if info.get("ErrorMsg"):
                raise RuntimeError("第%d页接口报错: %s" % (n + 1, info["ErrorMsg"]))
        tok = info.get("NextPage")
        if not tok:
            raise RuntimeError("第%d页没有取图令牌" % (n + 1))
        data = http_get("https://document.ketangpai.com/img?img=%s&tp=" % tok)
        if not data or len(data) < 1000:
            raise RuntimeError("第%d页图片异常（%d 字节）" % (n + 1, len(data or b"")))
        p = os.path.join(d, "%03d.img" % n)
        open(p, "wb").write(data)
        imgs.append(p)
        time.sleep(0.15)

    pil = []
    for p in imgs:
        im = Image.open(io.BytesIO(open(p, "rb").read()))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        pil.append(im)

    safe = safe_filename(name)
    outp = os.path.join(args.outdir, safe + ".pdf")
    if os.path.exists(outp) and not args.overwrite:
        raise RuntimeError("目标已存在且未加 --overwrite，已中止：%s" % outp)
    pil[0].save(outp, "PDF", save_all=True, append_images=pil[1:], resolution=200.0)

    if args.keep_originals:
        keep_dir = os.path.join(args.outdir, args.original_subdir, safe)
        os.makedirs(keep_dir, exist_ok=True)
        for n, im in enumerate(pil, 1):
            im.save(os.path.join(keep_dir, "page_%03d.png" % n))

    size_kb = round(os.path.getsize(outp) / 1024, 1)
    print("OK %s | %d页 | %sKB | %sx%s"
          % (name, pages, size_kb, pil[0].size[0], pil[0].size[1]), flush=True)
    return {"name": name, "pages": pages, "size_kb": size_kb, "path": outp,
            "wh": list(pil[0].size)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--outdir", required=True, help="PDF 输出主目录（只放成品）")
    ap.add_argument("--tmp", default="", help="取图临时目录，默认系统临时目录下的 ketangpai_fetch")
    ap.add_argument("--report", default="", help="报告 JSON 路径，默认放在临时目录")
    ap.add_argument("--only", default="", help="只处理名称包含该字符串的条目")
    ap.add_argument("--keep-originals", dest="keep_originals", action="store_true", default=True)
    ap.add_argument("--no-originals", dest="keep_originals", action="store_false")
    ap.add_argument("--original-subdir", default="逐页原图")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的同名 PDF")
    args = ap.parse_args()

    args.tmp = args.tmp or os.path.join(tempfile.gettempdir(), "ketangpai_fetch")
    os.makedirs(args.outdir, exist_ok=True)
    os.makedirs(args.tmp, exist_ok=True)

    items = json.load(open(args.manifest, encoding="utf-8"))
    if args.only:
        items = [x for x in items if args.only in x.get("name", "")]
    if not items:
        print("manifest 里没有匹配的条目")
        return 1
    report, failures = [], []
    for it in items:
        try:
            report.append(fetch_one(it, args))
        except Exception as e:
            msg = "%s: %s" % (type(e).__name__, e)
            print("FAIL %s | %s" % (it.get("name"), msg), flush=True)
            failures.append({"name": it.get("name"), "error": msg})

    rep = args.report or os.path.join(args.tmp, "fetch_report.json")
    os.makedirs(os.path.dirname(os.path.abspath(rep)), exist_ok=True)
    json.dump({"results": report, "failures": failures},
              open(rep, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("完成 %d 个，失败 %d 个 | 报告 %s" % (len(report), len(failures), rep))
    if failures:
        print("存在问题：")
        for f in failures:
            print("  - %s: %s" % (f["name"], f["error"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
