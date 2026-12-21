# 阶段一：浏览器收集课件图片签名地址（参考）

本文件只负责**阶段一：在浏览器里把每页幻灯片图片的真实地址收集成 JSON**。
阶段二（并发下载、合成 PDF、保留原图、页数对账）统一由 `../scripts/export_courseware.py` 完成。

## 前置约束

- 先遵循 `browser-use-automation` Skill 的规则：页面操作一律用 `computer_use_tool`、`plane="bu"`、`import aha_browser_use as bu`；不要用 shell 发请求替代浏览器操作。
- 只处理**当前登录账号本人选课**、用于个人学习留存的课件；合规边界见 `compliance-and-troubleshooting.md`。
- 浏览器收集与 Python 后处理解耦：浏览器只产出 `cw_NN.json` 和 `manifest.json`，不直接写最终交付目录。

## 0. 先对齐参数（未明确先问，不擅自决定）

向用户确认后再动手，缺什么问什么：

1. 输出主目录（PDF 平铺位置）；
2. 编号起点（已有编号时顺延，否则从 01 起）；
3. 命名格式（默认：`序号_英文原标题_中文概括名`；是否要中文概括名）；
4. 是否保留逐页原图（默认保留，放 `逐页原图\序号_中文名\`）；
5. 多讲顺序：是否需要先读各讲标题、核对是否符合教材逻辑顺序后再编号。

## 1. 登录拦截处理

- 导航后若跳到 `w.ketangpai.com/login`、出现"账号登陆已过期/请重新登录"、或内容被登录弹窗挡住：
  **立即调用 `interaction.request_action`，`type="browserControl"`**，请用户本人完成扫码/短信/账号登录；不得代填账号密码、不得读取或转存 cookie/密码。
- 用户交回控制权后，重新 `bu.snapshot()` / `bu.get_page_text()` 确认拦截消失，再继续。
- 过期提示弹窗若遮挡表单，仅做最小操作（点"确认"）露出登录界面后交接；不要关闭其他界面。

## 2. 逐讲收集流程（每个链接循环一次）

链接形态：`https://w.ketangpai.com/courseware/startLearning?id=<ID>&courseId=<COURSE_ID>&courseRole=0`

1. `bu.navigate(url)` → `bu.wait_for_load(timeout=12)` → 等待约 2 秒。
2. **进入学习态**：`bu.get_page_text()` 若含"不允许下载"即已进入；否则查找并点击文本为"开始学习"的元素，再等待 2.5 秒。
3. **读预期页数**：进度栏 `li.study-progress i` 的文本形如 `9/26`，分母即 `expected`。同时记录页面顶部课件标题文本（用于 manifest 的 `title_en`）。
4. **回到第 1 页**：连续点左箭头 `i.van-icon-arrow-left`，直到当前文件名为 `1.png`。
5. **逐页前进收集**：记录当前主图地址 → 点右箭头 `i.van-icon-arrow` → 轮询直到文件名页码变化，再记录下一页；直到收满 `expected` 页。
6. **落盘**：写 `cw_NN.json`（`N` 为两位数讲序号），结构 `{"页码": "签名图片URL"}`，按数字页码。

### 关键选择器（经验值，若失效先重新观察再调整，不要写死臆测）

| 用途 | 选择器 / 文本 |
|---|---|
| 当前主幻灯片图 | `img[src*="Download"]`，取 `src` |
| 前进箭头 | `i.van-icon-arrow` |
| 后退箭头 | `i.van-icon-arrow-left` |
| 当前进度 `当前/总页` | `li.study-progress i` 的 `textContent` |
| 进入学习态按钮 | 文本恰为"开始学习"的 `div/span/button/a/p` |

### 可复用收集代码模板（在 `plane="bu"` 的 Python cell 内）

```python
import aha_browser_use as bu, time, json, re, os
COLLECT_DIR = r"<收集JSON工作目录>"   # 例如 工作区/courseware
COURSE = "<courseId>"

def cur():
    r = bu.js("JSON.stringify((document.querySelector('img[src*=\"Download\"]')||{}).src||'')")
    src = json.loads(r)
    m = re.search(r'/(\d+)\.png', src)
    return (int(m.group(1)) if m else 0), src

def ensure_open():
    if "不允许下载" in bu.get_page_text(max_chars=400): return
    bu.js("const e=[...document.querySelectorAll('div,span,button,a,p')].find(x=>x.textContent.trim()==='开始学习'); e&&e.click();'ok'")
    time.sleep(2.5)

def collect(no, eid, expected):
    out = os.path.join(COLLECT_DIR, f"cw_{no:02d}.json")
    if os.path.exists(out):
        old = json.load(open(out, encoding="utf-8"))
        if len(old) == expected:
            print(f"讲{no} 已缓存 {expected} 页，跳过"); return
    bu.navigate(f"https://w.ketangpai.com/courseware/startLearning?id={eid}&courseId={COURSE}&courseRole=0")
    try: bu.wait_for_load(timeout=12)
    except Exception: pass
    time.sleep(2.0); ensure_open(); ensure_open()
    for _ in range(expected + 3):
        if cur()[0] == 1: break
        bu.js("const e=document.querySelector('i.van-icon-arrow-left'); e&&e.click();'ok'"); time.sleep(0.7)
    pages = {}
    for i in range(expected):
        n, u = cur(); pages[n] = u
        if i < expected - 1:
            bu.js("const e=document.querySelector('i.van-icon-arrow'); e&&e.click();'ok'")
            for _ in range(14):           # 0.4s x 14 ≈ 5.6s 轮询上限
                time.sleep(0.4)
                if cur()[0] != n: break
    json.dump(pages, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"讲{no}: {len(pages)}/{expected} 页", "OK" if len(pages) == expected else "缺页")
```

- 单讲页数多（如 50–70 页）时，把每个 `computer_use_tool` cell 的 `timeout_ms` 设到 300000，并按讲分批执行；已缓存的讲自动跳过，支持断点续跑。
- 多个讲共用同一浏览器 tab，必须**串行**处理，不要并行多个浏览器任务。

## 3. 渲染形式自适应探测（默认分支不命中时）

若 `document.querySelectorAll('li img')` 或 `img[src*="Download"]` 数量为 0：

1. 先在只读 JS 里排查：计算样式 `background-image`、`canvas`、`iframe[src]`、`video`；
2. 背景图形式：解析 `background-image: url("...")` 收集地址；
3. iframe 形式：切换到对应 frame 再取主图；
4. 若是 canvas/视频流且无法稳定取到逐页图片地址：**停止自动抓取并如实告知用户**，给出可执行的人工替代（如逐页截图另存），不要伪造或拼凑地址。

## 4. 产出文件：cw_NN.json 与 manifest.json

`cw_NN.json`（阶段一产物，一页一条）：

```json
{ "1": "https://img.ketangpai.com/.../1.png?OSSAccessKeyId=...&Expires=...&Signature=...",
  "2": "https://img.ketangpai.com/.../2.png?...Signature=..." }
```

`manifest.json`（阶段二输入，供 `export_courseware.py` 消费；`json` 相对 `--collected-dir`）：

```json
[
  {"seq": 1, "pages": 26, "json": "cw_01.json",
   "title_en": "Part I The Anglo-Saxon Period", "title_cn": "古英语时期"},
  {"seq": 2, "pages": 16, "json": "cw_02.json",
   "title_en": "Part II The Anglo-Norman Period", "title_cn": "诺曼时期（中世纪早期）"}
]
```

- `title_en`：把页面顶部无空格连写标题规范化为可读英文（如 `PartI.TheAnglo-SaxonPeriod` → `Part I The Anglo-Saxon Period`）；若页面名含 `-副本`/`（副本）`，由脚本自动清洗，manifest 里可写原名。
- `title_cn`：据内容概括；用户另有指定名时以用户为准。

## 5. 收集后的质量检查（再进入阶段二）

- 每个 `cw_NN.json` 条数 == 进度栏分母 `pages`；
- 页码集合连续、无缺号；URL 均含签名参数（`OSSAccessKeyId`、`Expires`、`Signature`）；
- 签名 URL 带时效，**收集完成后尽快进入下载**，不要长期保存旧签名链接；重新运行时先收集再下载。
