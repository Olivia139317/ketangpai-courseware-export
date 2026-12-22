---
name: ketangpai-courseware-export
description: "把本人课堂派(ketangpai / w.ketangpai.com)课件、资料导出为 PDF 并归档。触发场景：用户给出课堂派链接(w.ketangpai.com/courseware/...、courseHome、dataIndex)要求下载/保存/导出/留存课件，课件显示“不允许下载”或没有下载按钮，需要把互动课件整理成 PDF/图片，或需要按类别把一学期的课件与资料归档到本地文件夹。覆盖三种渲染形态：逐页签名图片、HTML 阅读器截图（含分步动画）、受限 PDF 逐页取图。仅用于本人账号本人选课的个人学习留存；越权采集、批量抓取全站、公开传播类需求不适用，详见 references/compliance-and-troubleshooting.md。"
---

# 课堂派课件与资料导出

把课堂派的课件/资料留存为本地 PDF。**动手前先判定走哪条分支**，三条分支的产物都是 PDF，但取图方式完全不同，走错会白干。

## 一、先判定渲染形态（决定分支，不要凭 URL 猜）

| 分支 | 判定信号 | 取图方式 | 脚本 |
|---|---|---|---|
| **A 逐页签名图片** | 阅读页里 `img[src*="Download"]` 数量 > 0，每页一张 PNG 地址 | 收集每页签名 URL → 并发下载 | `scripts/export_courseware.py` |
| **B HTML 阅读器** | 地址是 `document.ketangpai.com/?furl=...`，页面上 `img[src*="Download"]` 为 0，幻灯片由 DOM/形状拼装 | 无头 Chrome 逐页截图，**每页点完动画** | `scripts/render_html_reader.py` |
| **C 受限 PDF** | 资料是 PDF，页面标「不允许下载」或无下载按钮，但阅读器能逐页显示 | `PW/GetPage` 取令牌 → `/img` 取每页 PNG | `scripts/fetch_pdf_pages.py` |
| D 可下载文件 | 页面有「下载」按钮 | 走 UI 下载到 Downloads 再 Move | 无（浏览器操作） |

三条 PDF 分支产出后统一用 `scripts/verify_pdfs.py` 体检（见步骤 3）。

判定方法：打开一个课件，数 `img[src*="Download"]`；是 PDF 就看有没有下载按钮。**同一门课可能混着多种形态**（示例：某门课 14 个 pptx 走 B、10 份答案走 C、13 份作业与参考资料走 D）。

## 二、分支 B 的硬性规则（这一条是血泪，务必遵守）

课堂派的幻灯片普遍带**分步动画**：一页英文原文，中文译文、注释是点一次才出一条。只截第一帧 = 丢掉大半内容，且肉眼翻 PDF 很难发现。

1. **每页循环点「下一个动画」**（`.btmRight`），直到 `#PageIndex` 页码变化；页码变化前的最后一帧才是该页完整态（最后一帧再点会直接翻到下一张）。
2. 每次点击后**等画面稳定再截**（连拍两帧一致才采用），否则会漏掉最后一行。
3. **裁剪不要用固定像素**，按亮度自动识别幻灯片边界，否则成品边上留深色竖条。
4. **必须用 `Emulation.setDeviceMetricsOverride` 锁死视口**为 W×H；headless 窗口尺寸≠视口尺寸，差几十像素会让成品整体缩小。
5. W/H **逐讲取自实际视口**，16:9 与 4:3 可能混在同一门课。

以上都已实现在 `scripts/render_html_reader.py`，直接调用，不要手写截图逻辑。

## 三、使用前先对齐（未明确就询问，不擅自决定）

先把依赖备好：分支 A/C 需 Pillow，分支 B 还需 websocket-client 与本机 Chrome，体检脚本需 pypdf——
`python -m pip install websocket-client Pillow pypdf`（缺库时脚本会直接指出缺哪个包）。然后逐条确认：

1. **输出主目录**：PDF 放哪里；
2. **命名**：默认沿用**老师原标题**（不加序号）；如用户要旧约定则用 `--name-template "{seq:02d}_{title}"`；
3. **是否保留逐页原图**：默认保留到 `原图子目录/讲名/`；
4. **是否分类归档**：资料多时按「作业 / 答案 / 参考资料」等建子文件夹，完全保留老师原名；
5. **多讲顺序**：先读各讲标题判断章节逻辑，必要时给建议顺序请用户确认；
6. **是否覆盖已有文件**：同名文件先问，不静默覆盖；脚本层面已强制——目标存在且未加 `--overwrite` 会直接中止该讲（不会悄悄顶掉）。

## 四、标准工作流

### 步骤 1：列出课程资产

打开 `https://w.ketangpai.com/courseHome?courseId=<ID>&courseRole=0&tabActive=2`（tabActive=2 是「资料」页），读出全部活动条目：标题、类型（pptx/pdf）、页数、是否允许下载。这一步只读，先把清单回报用户确认要导哪些。

### 步骤 2：按分支取图

**A 分支**：按 `references/browser-collect.md` 收集 `cw_NN.json` + `manifest.json`，再跑：
```bash
python "<Skill目录>/scripts/export_courseware.py" \
  --manifest "<工作目录>/manifest.json" --collected-dir "<cw_NN.json 所在目录>" \
  --outdir "<PDF 输出目录>" --keep-originals --verify
```
常用参数：`--threads 8`（并发下载）、`--no-originals`（不留原图）、`--verify`（核对页数）。

**B 分支**：
1. 逐个课件拿到 `furl`（阅读器地址的 `?furl=` 值，或从课件插件页 HTML 里 `furl=...` 摘出，**不要臆造**）；
2. 写 `manifest.json`：`[{"seq":1,"title":"第1讲 翻译概述","furl":"http://...pptx?...","pages":27,"W":1219,"H":686}]`；页数、W/H 可从播放器 `#PageCount` 与视口读，不确定就留空由脚本读；
3. 跑脚本：
   ```bash
   python "<Skill目录>/scripts/render_html_reader.py" \
     --manifest "<工作目录>/manifest.json" --outdir "<PDF 输出目录>"
   ```
4. 先 `--only <某讲>` 单讲跑通、抽检 2–3 页（尤其页数多、动画多的一页），再全量。

**C 分支**：写 `[{"name":"答案（第4讲）","furl":"..."}]`（没有 furl 就写 `"plugin": "<插件页 URL>"` 让脚本自己摘；`plugin` 依赖浏览器登录态，纯脚本请求常被跳登录，能拿 furl 就优先给 furl），跑：
```bash
python "<Skill目录>/scripts/fetch_pdf_pages.py" --manifest "<工作目录>/manifest.json" --outdir "<PDF 输出目录>"
```

**D 分支**：UI 点「下载」→ 存到 Downloads → Move 到目标目录，文件名保持老师原名。

### 步骤 3：校验与交付

- **先跑体检脚本**（三条分支通用）：
  ```bash
  python "<Skill目录>/scripts/verify_pdfs.py" --dir "<PDF 输出目录>" \
    --manifest "<导出用 manifest.json>"
  ```
  它查三类硬伤：页数与预期不符、同批 PDF 内某页尺寸突变、嵌入图体积过小（空白页）。清单条目找不到对应文件时会单独列出并提示"未做页数校验"，同样算失败（退出码 1），不要当成通过。退出码 1 就按明细重导对应讲。
- 页数必须等于课程列表/播放器显示的页数，不一致就重跑该讲；
- **必须人工抽检**（脚本查不出细微缺失）：每讲至少看 1 页动画最多的幻灯片，确认译文、注释等后续内容都在；4:3 与 16:9 各抽 1 页确认没有黑边或被裁；
- `present_files` 交付 PDF；原图目录只报路径不逐张展示；
- 汇报用表格：文件名、页数、大小、保存路径，并说明 PDF 是图片拼版、非可编辑 pptx。

## 五、目录与命名约定

- PDF 平铺在 `--outdir`；原图在 `--outdir/<原图子目录>/<讲名>/`（分支 B 为 `slide_页号.png`，分支 C 为 `page_页号.png`）；
- **命名按分支**：
  - 分支 B：默认 = 老师原标题（去 `\ / : * ? " < > |`，并去掉结尾的点与空格、避开 `CON`/`NUL` 这类 Windows 保留名），不加序号；要序号用 `--name-template "{seq:02d}_{title}"`；
  - 分支 C：直接用 manifest 的 `name` 字段当文件名（同上清洗），不加序号；
  - 分支 A：由 manifest 的 `title_en` / `title_cn` 决定，脚本产出 `{seq:02d}_{title_en}_{title_cn}.pdf`，不提供序号之外的模板开关；
- **中间文件不落交付目录**：截图与报告默认写系统临时目录（`--tmp` / `--report` 可改），`--outdir` 只放成品 PDF（和原图）；
- 分类归档时按类型建子文件夹（`作业` / `答案` / `参考资料`），子文件夹内仍用原名；
- 不覆盖用户其他文件；已有同名先提示确认。

## 六、合规边界（摘要）

仅处理本人账号、本人选课、教师已发布、个人学习留存的材料；不越权、不批量遍历全站、不公开传播、不存密码 cookie；教师明确禁止外传时停止。**分支 C 只取阅读器本就会渲染的位图，不绕过任何权限控制。** 完整 Do/Don't 与故障处理见 `references/compliance-and-troubleshooting.md`。

## 七、参考文件导航

- `references/browser-collect.md`：分支 A 的浏览器收集细节、选择器、`cw_NN.json`/`manifest.json` 格式。
- `references/render-modes-and-pitfalls.md`：分支 B/C 的原理、furl 与接口推导、播放器 DOM、**全部踩坑清单**（动画、视口、裁剪、内网域名、内置浏览器限制等）；动手前必读。
- `references/compliance-and-troubleshooting.md`：合规边界、登录/403/缺页/无图片渲染/依赖缺失等故障排查与退出码含义。
