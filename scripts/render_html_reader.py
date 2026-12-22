# -*- coding: utf-8 -*-
"""分支 B：课堂派 HTML 阅读器课件逐页截图导出为 PDF。

适用：课件走 https://document.ketangpai.com/?furl=<furl> 渲染，页面里没有整页位图
（img[src*="Download"] 数量为 0），只能靠渲染截图。

核心规则（踩坑换来的，别改）：
1. 每张幻灯片可能有分步动画。必须循环点「下一个动画」(.btmRight)，直到 #PageIndex 页码变化；
   页码变化前的最后一帧才是该页完整态。只截第一帧会丢掉译文、注释等后续内容。
2. 每次点击后不要立刻截图，用 stable_shot() 连拍两帧一致才采用，否则会漏最后一行。
3. 裁剪不要用固定像素，用 detect_box() 按亮度识别幻灯片边界，否则边上会留深色竖条。
4. 浏览器窗口尺寸 != 页面视口尺寸（headless 有滚动条/边框），必须用
   Emulation.setDeviceMetricsOverride 把视口锁死为 W x H，否则成品宽度会少几十像素。
5. 一门课内可能混有 16:9 与 4:3 课件，W/H 必须逐讲来自实际视口，不要套统一值。

依赖：websocket-client、Pillow。安装：
    python -m pip install websocket-client Pillow

用法：
    python render_html_reader.py --manifest manifest.json --outdir "<PDF 输出目录>"
    python render_html_reader.py --manifest manifest.json --outdir "<目录>" --only 第4讲
"""
import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from PIL import Image

try:
    import websocket
except ImportError:  # pragma: no cover
    sys.exit("缺少依赖 websocket-client，请先执行：python -m pip install websocket-client Pillow")

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]

DEFAULT_W, DEFAULT_H = 1219, 686     # 16:9 课件常见视口；4:3 请按实际改写
PORTS = list(range(9400, 9500))
MAX_CLICKS = 40                      # 单页最多点多少次「下一个动画」
SIDE_1X, BOTTOM_1X = 15, 35          # 仅在自动识别失败时兜底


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


def format_name(tpl, seq, title):
    """支持 {title} / {seq} / {seq:02d}；标题含花括号时也不会炸。"""
    s = tpl.replace("{seq:02d}", "%02d" % seq).replace("{seq}", str(seq))
    return s.replace("{title}", title)

READY_JS = """(() => {
  const i = document.getElementById('PageIndex');
  const c = document.getElementById('PageCount');
  const wait = document.querySelector('.waitmsg');
  return {idx: i ? parseInt(i.textContent, 10) : null,
          cnt: c ? parseInt(c.textContent, 10) : null,
          loading: wait ? getComputedStyle(wait).display !== 'none' : false};
})()"""

CLICK_NEXT = """(() => {
  const e = document.querySelector('.btmRight') || document.querySelector('#pageNext');
  if (!e) return false;
  e.click();
  return true;
})()"""


class CDP:
    """最小 CDP 客户端：不需要 Selenium/Playwright，raw websocket 即可。"""

    def __init__(self, port, tmp):
        self.port = port
        self.tmp = tmp
        self.nid = 0
        self.ws = None
        self.proc = None

    def _http(self, path, method="GET"):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method)
        return json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8"))

    def start(self, chrome, w, h, scale):
        profile = os.path.join(self.tmp, "profile_%d_%d" % (self.port, int(time.time())))
        os.makedirs(profile, exist_ok=True)
        self.profiles = [profile]
        self.proc = subprocess.Popen([
            chrome, "--headless=new", "--remote-debugging-port=%d" % self.port,
            "--window-size=%d,%d" % (w, h), "--force-device-scale-factor=%d" % scale,
            "--hide-scrollbars", "--disable-gpu", "--mute-audio", "--no-first-run",
            "--disable-extensions", "--user-data-dir=%s" % profile, "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(80):
            try:
                self._http("/json/version")
                break
            except Exception:
                time.sleep(0.25)
        tgt = self._http("/json/new?about:blank", method="PUT")
        self.ws = websocket.create_connection(tgt["webSocketDebuggerUrl"], timeout=60,
                                              suppress_origin=True)
        self.send("Page.enable")
        self.send("Runtime.enable")

    def send(self, method, params=None):
        self.nid += 1
        mid = self.nid
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s -> %s" % (method, msg["error"]))
                return msg.get("result", {})

    def js(self, expr):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                           "awaitPromise": True})
        return r.get("result", {}).get("value")

    def shot(self):
        data = self.send("Page.captureScreenshot", {"format": "png"})["data"]
        return base64.b64decode(data)

    def stable_shot(self, tries=4):
        """连拍两帧完全一致才返回，避免动画/图片还没渲染完就截图。"""
        prev = self.shot()
        for _ in range(tries):
            time.sleep(0.28)
            cur = self.shot()
            if cur == prev:
                return cur
            prev = cur
        return prev

    def stop(self):
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=8)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        for p in getattr(self, "profiles", []):
            shutil.rmtree(p, ignore_errors=True)   # 不留临时用户目录


def detect_box(png_path, fallback):
    """按亮度识别幻灯片包围盒，排除四周深色留白与底部工具栏。"""
    im = Image.open(png_path).convert("L")
    full_w, full_h = im.size
    tw = 120
    th = max(20, int(tw * full_h / full_w))
    px = im.resize((tw, th)).load()
    cols = [sum(1 for y in range(th) if px[x, y] > 190) / th for x in range(tw)]
    rows = [sum(1 for x in range(tw) if px[x, y] > 190) / tw for y in range(th)]
    xs = [i for i, v in enumerate(cols) if v > 0.5]
    ys = [i for i, v in enumerate(rows) if v > 0.5]
    if not xs or not ys or len(xs) < tw * 0.3 or len(ys) < th * 0.3:
        return fallback
    sx, sy = full_w / tw, full_h / th
    return (int(xs[0] * sx), int(ys[0] * sy),
            int((xs[-1] + 1) * sx), int((ys[-1] + 1) * sy))


def render_one(course, port, args, chrome):
    title = course["title"]
    furl = course["furl"]
    expect = int(course.get("pages") or 0)
    want_pages = expect
    W = int(course.get("W") or DEFAULT_W)
    H = int(course.get("H") or DEFAULT_H)

    name = safe_filename(format_name(args.name_template, course["seq"], title))
    outp = os.path.join(args.outdir, name + ".pdf")
    if os.path.exists(outp) and not args.overwrite:
        # 同名时静默覆盖会让两讲互相顶掉，宁可中止也不猜
        raise RuntimeError("目标已存在且未加 --overwrite，已中止：%s" % outp)

    slug = "%02d" % course["seq"]
    png_dir = os.path.join(args.tmp, "png", slug)
    if os.path.isdir(png_dir):
        shutil.rmtree(png_dir)
    os.makedirs(png_dir, exist_ok=True)

    cdp = CDP(port, args.tmp)
    cdp.start(chrome, W, H, args.scale)
    try:
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": W, "height": H, "deviceScaleFactor": args.scale, "mobile": False})
        url = "https://document.ketangpai.com/?furl=%s&sn=0" % urllib.parse.quote(furl, safe="")
        cdp.send("Page.navigate", {"url": url})

        total = 0
        t0 = time.time()
        while time.time() - t0 < 40:
            st = cdp.js(READY_JS)
            if st and st.get("idx") == 1 and st.get("cnt"):
                total = int(st["cnt"])
                break
            time.sleep(0.4)
        if not total:
            # 播放器没就绪就继续，会安静地产出一堆空白页，必须当场失败
            body = (cdp.js("document.body ? document.body.innerText.slice(0,120) : ''") or "").strip()
            raise RuntimeError("播放器 40 秒内未就绪（#PageIndex/#PageCount 为空）。"
                               "常见原因：网络不稳定、furl 签名失效、需要登录。页面文字：%s" % body[:80])
        time.sleep(1.2)
        if not want_pages:
            want_pages = total
        if want_pages != total:
            print("  ! 播放器总页数 %d 与 manifest %d 不一致，按播放器 %d 走" % (total, want_pages, total))
            want_pages = total
        if not expect:
            expect = total

        idx = 1
        saved = 0
        while idx <= want_pages:
            shot = cdp.stable_shot()
            stall, clicks = 0, 0
            while True:
                before = idx
                cdp.js(CLICK_NEXT)
                clicks += 1
                if clicks > MAX_CLICKS:          # 兜底：页内动画异常时不要死循环
                    print("  ! %s 第%d页点击 %d 次仍未翻页，按当前帧收尾"
                          % (title, saved + 1, clicks), flush=True)
                    break
                time.sleep(0.55)
                st = cdp.js(READY_JS) or {}
                now = st.get("idx")
                if now is None:
                    time.sleep(0.4)
                    continue
                if now != before:      # 页码跳了：上一帧即该页完整态
                    idx = now
                    break
                new = cdp.stable_shot()
                if new == shot:
                    stall += 1
                    if stall >= 3:                   # 连续多帧不变 = 动画已到末帧
                        break
                else:
                    shot = new
                    stall = 0
            open(os.path.join(png_dir, "%03d.png" % (saved + 1)), "wb").write(shot)
            saved += 1
            print("  %s 第%02d/%d页 (%d次动画)" % (title, saved, want_pages, clicks), flush=True)
            if saved >= want_pages:
                break
        if not saved:
            raise RuntimeError("没有截到任何页面")

        # 统一裁剪框：逐页识别后取并集，保证任何一页的内容都不会被裁掉
        probe = os.path.join(png_dir, "001.png")
        pw, ph = Image.open(probe).size
        fallback = (SIDE_1X * args.scale, 0,
                    pw - SIDE_1X * args.scale, ph - BOTTOM_1X * args.scale)
        boxes = []
        for n in range(1, saved + 1):
            b = detect_box(os.path.join(png_dir, "%03d.png" % n), None)
            if b:
                boxes.append(b)
        if boxes:
            box = (max(0, min(b[0] for b in boxes)), max(0, min(b[1] for b in boxes)),
                   min(pw, max(b[2] for b in boxes)), min(ph, max(b[3] for b in boxes)))
        else:
            box = fallback

        imgs = []
        for n in range(1, saved + 1):
            im = Image.open(os.path.join(png_dir, "%03d.png" % n)).convert("RGB")
            imgs.append(im.crop(box))

        imgs[0].save(outp, "PDF", save_all=True, append_images=imgs[1:], resolution=200.0)

        if args.keep_originals:
            keep_dir = os.path.join(args.outdir, args.original_subdir, name)
            os.makedirs(keep_dir, exist_ok=True)
            for n, im in enumerate(imgs, 1):
                im.save(os.path.join(keep_dir, "slide_%03d.png" % n))

        size_kb = round(os.path.getsize(outp) / 1024, 1)
        print("PDF -> %s.pdf | %d页 | %sKB | %sx%s"
              % (name, saved, size_kb, imgs[0].size[0], imgs[0].size[1]), flush=True)
        return {"title": title, "pages": saved, "expect": expect, "size_kb": size_kb,
                "wh": [imgs[0].size[0], imgs[0].size[1]], "path": outp}
    finally:
        cdp.stop()


def port_free(port):
    """端口是否无人监听。有残留 Chrome 占着时 CDP 会连到它，整讲截成空白页。
    用 connect 探测而不是 bind：TIME_WAIT 不会误判。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.4)
    try:
        return s.connect_ex(("127.0.0.1", port)) != 0
    finally:
        s.close()


def pick_port(start_index=0):
    for k in range(len(PORTS)):
        p = PORTS[(start_index + k) % len(PORTS)]
        if port_free(p):
            return p
    raise RuntimeError("9400-9499 端口全部被占用，请先关闭残留的无头 Chrome")


def find_chrome(explicit):
    if explicit:
        return explicit
    for p in CHROME_CANDIDATES:
        if p and os.path.exists(p):
            return p
    raise RuntimeError("找不到 Chrome，请用 --chrome 指定可执行文件路径")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, help="JSON 数组：title/furl/pages/W/H")
    ap.add_argument("--outdir", required=True, help="PDF 输出主目录（只放成品，不放中间文件）")
    ap.add_argument("--tmp", default="", help="截图临时目录，默认系统临时目录下的 ketangpai_render")
    ap.add_argument("--report", default="", help="报告 JSON 路径，默认放在临时目录")
    ap.add_argument("--only", default="", help="只跑标题包含该字符串的讲，便于单讲调试")
    ap.add_argument("--scale", type=int, default=2, help="设备像素比，2 即 2 倍清晰度")
    ap.add_argument("--chrome", default="", help="Chrome 可执行文件路径")
    ap.add_argument("--name-template", default="{title}", help="默认用老师原标题；可用 {seq:02d}_{title}")
    ap.add_argument("--keep-originals", dest="keep_originals", action="store_true", default=True)
    ap.add_argument("--no-originals", dest="keep_originals", action="store_false")
    ap.add_argument("--original-subdir", default="逐页原图")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的同名 PDF")
    args = ap.parse_args()

    args.tmp = args.tmp or os.path.join(tempfile.gettempdir(), "ketangpai_render")
    os.makedirs(args.outdir, exist_ok=True)
    os.makedirs(args.tmp, exist_ok=True)

    courses = json.load(open(args.manifest, encoding="utf-8"))
    for i, c in enumerate(courses, 1):
        c.setdefault("seq", i)
    if args.only:
        courses = [c for c in courses if args.only in c["title"]]
    if not courses:
        print("manifest 里没有匹配的讲")
        return 1

    chrome = find_chrome(args.chrome)
    results, failures = [], []
    for i, c in enumerate(courses):
        port = pick_port(i)                   # 跳过被占用的端口，避免连到别人的浏览器
        print("=== %s ===" % c["title"], flush=True)
        try:
            r = render_one(c, port, args, chrome)
            (results if r["pages"] == r["expect"] else failures).append(r)
        except Exception as e:
            print("FAIL %s: %s: %s" % (c["title"], type(e).__name__, e), flush=True)
            failures.append({"title": c["title"], "error": "%s: %s" % (type(e).__name__, e)})

    report = args.report or os.path.join(args.tmp, "render_report.json")
    os.makedirs(os.path.dirname(os.path.abspath(report)), exist_ok=True)
    json.dump({"results": results, "failures": failures},
              open(report, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("-" * 60)
    for r in results:
        print("%s | %d页 | %sKB" % (r["title"], r["pages"], r["size_kb"]))
    print("失败 %d 个 | 报告 %s" % (len(failures), report))
    if failures:
        print("存在问题：")
        for f in failures:
            print("  - %s: %s | 期望 %s 页，实际 %s 页"
                  % (f["title"], f.get("error", "页数不符"), f.get("expect"), f.get("pages")))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
