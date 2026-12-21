# ketangpai-courseware-export

把**自己账号、自己选的课**里的课堂派课件与资料，导出成本地 PDF（可选保留逐页原图），方便期末复习时离线看、按讲归档。

> ⚠️ **先读这一段**
> 本工具只应处理**你本人账号、你本人已选课程、教师已发布到学习页**的材料，用途是**个人学习留存**。
> 请勿用于批量搬运他人课程、转售、公开分发或任何形式的二次传播。
> 部分课件/资料被教师标记为「不允许下载」，本仓库的分支 C 能够取出**阅读器本身就会渲染并发送给浏览器的页面位图**——它不破解加密、不伪造鉴权，但它确实绕开了“下载按钮”这一层限制。**是否使用、用在哪里，由使用者自行判断并承担后果**；若教师明确禁止留存或外传，请停止使用。详见 [`references/compliance-and-troubleshooting.md`](references/compliance-and-troubleshooting.md)。

## 它解决什么问题

课堂派的课件形态不止一种，用同一种抓法必然有一部分会失败。本工具先判定形态，再走对应分支：

| 分支 | 形态特征 | 做法 | 脚本 |
|---|---|---|---|
| **A** | 阅读页里每页都是一张带签名的图片（`img[src*="Download"]` 数量 > 0） | 收集每页签名 URL → 并发下载 | `scripts/export_courseware.py` |
| **B** | HTML 阅读器，幻灯片由 DOM/形状拼装，没有整页位图 | 无头 Chrome 逐页渲染截图，**每页点完分步动画** | `scripts/render_html_reader.py` |
| **C** | PDF 资料，页面标「不允许下载」或无下载按钮，但阅读器能逐页显示 | `PW/GetPage` 取令牌 → `/img` 取每页 PNG | `scripts/fetch_pdf_pages.py` |
| **D** | 页面有「下载」按钮 | 浏览器里直接下载即可 | 无需脚本 |

一门课里常常混着多种形态，按条目分别处理。

## 为什么需要它（而不是简单抓图）

两个真问题，踩过才知道：

1. **幻灯片是分步动画的**。一页英文原文，中文译文、注释是点一次才出一条。只截第一帧，导出的 PDF 看着“成功”，实际丢了大半内容，而且肉眼翻 PDF 很难发现。本工具每页循环点「下一个动画」，直到页码跳转，取跳转前的最后一帧。
2. **没有整页位图**。这类课件的文字是 DOM、排版是 CSS，抓不到一张完整图，只能靠渲染截图。

## 安装

```bash
python -m pip install websocket-client Pillow pypdf
```

- `websocket-client`：分支 B 用 raw CDP 驱动 Chrome，不需要 Selenium/Playwright
- `Pillow`：裁边、合成 PDF
- `pypdf`：交付前体检
- 分支 B 需要本机安装 **Chrome**（脚本会自动找常见安装路径，找不到用 `--chrome` 指定）

## 快速开始

### 分支 B：HTML 阅读器课件（最常用）

1. 拿到每个课件的 `furl`：阅读器地址里 `?furl=` 后面那段（url-decode 后用），或从课件插件页 HTML 里的 `furl=...` 摘出。**不要自己拼**。
2. 写 `manifest.json`：

```json
[
  {"seq": 1, "title": "第1讲 翻译概述", "furl": "http://.../xxx.pptx?...", "pages": 27, "W": 1219, "H": 686}
]
```

`pages`、`W`、`H` 可留空，脚本会自己从播放器读；一门课里 16:9 与 4:3 混排时务必逐讲写准（16:9 常见 1219×686，4:3 常见 914×686）。

3. 先单讲跑通、抽检几页，再全量：

```bash
python scripts/render_html_reader.py --manifest manifest.json --outdir "<输出目录>" --only 第1讲
python scripts/render_html_reader.py --manifest manifest.json --outdir "<输出目录>"
```

产出：`<输出目录>/<标题>.pdf`；保留原图时在 `<输出目录>/逐页原图/<标题>/slide_001.png`。截图与报告默认写系统临时目录，不会污染输出目录。

### 分支 C：标了「不允许下载」的 PDF

```json
[
  {"name": "答案（第4讲）", "furl": "http://.../xxx.pdf?..."},
  {"name": "答案（第5讲）", "plugin": "<课件插件页 URL，脚本会自己从 HTML 里摘 furl>"}
]
```

```bash
python scripts/fetch_pdf_pages.py --manifest manifest.json --outdir "<输出目录>"
```

### 分支 A：逐页签名图片

先用浏览器把每页图片地址收集成 `{"页码": "签名URL"}` 的 JSON（收集流程与选择器见 [`references/browser-collect.md`](references/browser-collect.md)），再：

```bash
python scripts/export_courseware.py --manifest manifest.json --collected-dir "<JSON 目录>" \
  --outdir "<输出目录>" --keep-originals --verify
```

### 交付前体检（三条分支通用）

```bash
python scripts/verify_pdfs.py --dir "<输出目录>" --manifest manifest.json
```

它查三类硬伤：页数与预期不符、同批 PDF 内某页尺寸突变、嵌入图体积过小（空白页）。退出码 1 时按明细重导对应讲。

**注意它查不出“某页少了一句译文”**——那类细微缺失必须人工抽检，建议每讲至少看一页动画最多的幻灯片。

## 目录结构

```
.
├── SKILL.md                              面向 AI agent 的流程文档（判定表 / 硬性规则 / 工作流）
├── README.md
├── references/
│   ├── browser-collect.md                分支 A 的收集细节与选择器
│   ├── render-modes-and-pitfalls.md      分支 B/C 原理 + 全部踩坑清单（动手前必读）
│   └── compliance-and-troubleshooting.md 合规边界、故障排查、退出码
├── scripts/
│   ├── export_courseware.py              分支 A
│   ├── render_html_reader.py             分支 B
│   ├── fetch_pdf_pages.py                分支 C
│   └── verify_pdfs.py                    体检
└── examples/
    └── manifest.example.json
```

## 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 导出的 PDF 里只有英文原文 | 只截了第一帧，动画没点完 | 确认用的是 `render_html_reader.py`（它会点完动画） |
| 某页少最后一行 | 动画没渲染完就截图 | 脚本已内置双帧稳定判定，若仍出现请提 issue |
| PDF 边缘有深色竖条或工具栏 | 用了固定像素裁剪 | 脚本已按亮度自动识别幻灯片边界 |
| 整讲都是一片深灰空白页 | 端口被残留的无头 Chrome 占用，CDP 连到了旧实例 | 脚本会先探测端口并跳过占用、且要求播放器就绪，未就绪直接报错 |
| 下载报 403 / SignatureDoesNotMatch | 签名 URL 过期 | 回浏览器重新收集，不要复用旧签名 |
| 点「下一个动画」后页码长时间不变 | 选择器失效或页面未响应 | 重新观察页面结构，再调整选择器 |

更多故障处理见 [`references/compliance-and-troubleshooting.md`](references/compliance-and-troubleshooting.md)。

## 已知限制

- 产出是**图片版 PDF**，没有文字层，不能选中、不能全文搜索（需要检索得自己做 OCR）；
- 自动裁边依赖“幻灯片是浅色的”，若某页整页深色或满版图片，会退回固定裁边，边缘可能留细边；
- 动画收尾判定是“连续 3 帧不变”，若某页动画间隔特别长且中间无渐变，理论上有提前收尾风险；
- 不处理登录：遇到登录拦截必须由本人在浏览器里完成，脚本不代填、不保存任何凭证；
- 与平台改版强耦合：选择器或接口一旦变动就需要跟进。

## 合规与伦理

- 仅限本人账号、本人选课、个人学习留存；
- 不批量遍历全站、不采集无权限资源、不公开分发导出内容；
- 不写入、不读取、不留存账号密码与 cookie；
- 教师明确标注禁止转载/外传的课程，请停止使用。

## 许可证

[MIT](LICENSE)。软件按“现状”提供，作者不对使用者的行为及后果承担责任。
