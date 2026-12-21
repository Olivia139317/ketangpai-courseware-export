# 渲染形态判定、分支 B/C 原理与踩坑清单

本文件是分支 B（HTML 阅读器截图）与分支 C（受限 PDF 逐页取图）的操作手册。
所有结论都来自实际跑通/失败的记录，**不要凭直觉改参数**。

## 一、三种形态怎么区分（30 秒判定）

打开任意一个课件/资料，在阅读页执行：

```js
document.querySelectorAll('img[src*="Download"]').length   // >0 → 分支 A
document.querySelector('#PageCount')                        // 有播放器 → 分支 B
document.querySelector('.btmRight')                         // 有「下一个动画」→ 一定带分步动画
```

- 地址形如 `https://document.ketangpai.com/?furl=...&sn=6`：这是**阅读器外壳**，本身免登、可直接按 `sn` 定位到第 N 页（0 起）。若它渲染的是 HTML 拼装的幻灯片 → 分支 B；若渲染的是 PDF 页 → 分支 C。
- 资料卡片上有「下载」→ 分支 D，走 UI 下载。
- 卡片上没有下载、点开提示「不允许下载」→ 分支 C。

## 二、分支 B：HTML 阅读器截图

### 2.1 为什么不能"直接抓图"

这类课件**没有整页位图**。页面里的图片是零散小图（图标、装饰），文字是 DOM 里的文本或形状，排版靠 CSS。所以：
- 不能用 `img[src*="Download"]` 收集；
- 不能把接口返回的碎片图拼起来；
- 重建本地 HTML 会排版错位，不可行；
- **唯一稳定路径：让浏览器渲染出来，再截图。**

### 2.2 播放器 DOM（实测有效）

| 用途 | 选择器 |
|---|---|
| 当前页码 | `#PageIndex`（文本为数字，1 起） |
| 总页数 | `#PageCount` |
| 下一个动画 | `.btmRight` |
| 上一个动画 | `.btmLeft` |
| 下一张幻灯片 | `#pageNext` |
| 上一张幻灯片 | `#pagePrev` |
| 加载遮罩 | `.waitmsg` |

**关键行为**：在动画最后一帧再点 `.btmRight`，会直接跳到下一张（`#PageIndex` +1）。因此「页码变化前的最后一帧」= 该页最完整态。这就是循环的终止条件。

### 2.3 必须遵守的五条（改错任何一条都会静默出错）

1. **点完动画再截**：每页循环点 `.btmRight`，直到 `#PageIndex` 变化。实测多页需要 3–7 次点击，最多遇到过每页 7 次。
2. **稳定帧**：点击后不要立刻截，`stable_shot()` 连拍两帧完全一致才采用。表现为"偶尔少最后一行"的根因就是动画还没渲染完。
3. **自动裁边**：截图四周有深色留白、底部有橙色工具栏。用亮度识别包围盒（缩到 120px 宽、按列/行亮像素占比 >50% 求边界），不要用固定像素——固定值必然留一条深色竖边。
4. **视口锁死**：`--window-size=W,H` 不等于页面视口（headless 带边框/滚动条），必须 `Emulation.setDeviceMetricsOverride(width=W,height=H,deviceScaleFactor=2)`。不锁会出现成品宽度比预期少几十像素、整体缩小。
5. **逐讲取尺寸**：16:9 常见 1219×686，4:3 常见 914×686，同一门课可能两种都有。用错会出现大面积留白或裁掉内容。

### 2.4 furl 怎么拿（不要臆造）

- 阅读器地址里 `?furl=` 后面那段（需 url-decode 后使用）；
- 或从课件插件页 HTML 里正则 `furl=(https?://…)`；
- furl 指向的是 `ketangpai-test.oss-cn-hangzhou-internal.aliyuncs.com` 这类**内网 OSS 域名，本机直连一定超时**。所以**不要试图直接下载 pptx**，这也是为什么必须走截图。

### 2.5 命令

```bash
python scripts/render_html_reader.py --manifest manifest.json --outdir "<输出目录>" --only 第4讲
```

- 先单讲跑通、抽 2–3 页（含动画最多的那页）核对，再全量；
- 全量按讲串行（每个讲各起一个 headless Chrome，端口 9400 起顺延，讲数超过 100 时循环复用）；
- 单讲页数多时耗时较长，经验速率约 16 页/分钟，393 页约 25 分钟；
- 产物写 `render_report.json`（每讲 pages/size/wh/path），**默认在系统临时目录**，`--report` 可指定，不要让它落进交付目录；
- 截图与临时浏览器配置也在系统临时目录（`--tmp`），跑完自动清理 profile，交付目录只剩 PDF 与原图。

## 三、分支 C：受限 PDF 逐页取图

### 3.1 接口

```
GET https://document.ketangpai.com/PW/GetPage
    ?f=<f>&img=&isMobile=false&hd=&readLimit=&sn=<页序号,0起>&furl=&srv=0&revision=-1&comment=-1
→ JSON {NextPage(取图令牌), PageCount, PageWidth, Width, Height, ErrorMsg}

GET https://document.ketangpai.com/img?img=<NextPage>&tp=
→ 单页 PNG（A4 约 1761×2490）
```

**必须带 Referer `https://document.ketangpai.com/`**，否则可能被拒。

`f` 的推导（内网路径编码）：

```python
inner = "D:\\file2024\\" + urlparse(furl).hostname + ".80\\" + os.path.basename(urlparse(furl).path)
f = urllib.parse.quote(base64.b64encode(inner.encode()).decode(), safe="")
```

### 3.2 边界

- 只取阅读器**本就会渲染**的位图，不下载原文件、不绕过权限；
- 每页之间 sleep 0.15s，别打满；
- 单页图片 <1000 字节视为异常，报错不要凑数；
- 透明页垫白底再转 RGB，否则 PDF 里会变黑。

## 四、踩坑清单（都已验证，勿重复尝试）

| 坑 | 现象 | 结论 |
|---|---|---|
| **只截首帧** | PDF 里只有英文原文，中文译文/注释全无，肉眼翻不易发现 | 必须点完动画；这是最贵的一次错，14 个 PDF 全部返工 |
| 端口被残留无头 Chrome 占用 | CDP 连到旧实例，整讲截成一堆深灰空白页，**且因为 manifest 写了页数，"页数对得上"所以不报错** | 起 Chrome 前先试绑定端口，占用则换下一个；并强制要求播放器 `#PageIndex/#PageCount` 就绪，否则当场失败 |
| 中途 Ctrl+C / 任务超时 | Python 被杀但 Chrome 还活着，继续占端口占内存 | 结束后检查并清理端口；下次启动会靠端口探测自动绕开 |
| 点击后立即截图 | 偶发少最后一行（如某页末尾的注释行） | 双帧一致才算稳定；点击后等 0.55s 再判 |
| 窗口尺寸当视口 | 成品 2326 宽而非 2378，整页缩小 | `Emulation.setDeviceMetricsOverride` 锁视口 |
| 固定像素裁边 | 右/下留深色竖条、工具栏残留 | 亮度自动识别包围盒 |
| 直接连 furl 下 pptx | 连接超时（内网 OSS 域名） | 不可能成功，别试 |
| 在**内置浏览器**里锁视口 | CDP `setDeviceMetricsOverride` 不生效，窗口物理尺寸被锁（约 689×768） | 截图分支不要用内置浏览器，用本机 headless Chrome + raw CDP |
| 在内置浏览器里 `el.click()` 点资料卡片 | Vue 卡片不响应，预览打不开 | 改用 AX 索引真实点击 |
| 内置浏览器 `tab.back()` 回列表 | 列表状态丢失，需重新导航 | 直接 `goto` 列表 URL，别用 back |
| 本地静态重建 HTML | 排版错位、字体缺失 | 不可行 |
| 壳不认 `?f=` 参数 | 只用 `?furl=` + `sn=` | 按页定位用 `sn`（0 起） |

## 五、依赖

```bash
python -m pip install websocket-client Pillow
```

- `websocket-client`：raw CDP；
- `Pillow`：裁边、合成 PDF；
- 下载用标准库 `urllib`，无 requests 依赖；
- Chrome 路径脚本会自己找常见位置，找不到就 `--chrome` 指定。
