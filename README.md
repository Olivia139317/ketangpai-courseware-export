# ketangpai-courseware-export

把课堂派的课件、资料导出为本地 PDF，供个人复习使用，可选保留逐页原图。

## 怎么用

1. 在浏览器里登录课堂派；
2. 把课程「资料」页的地址贴进对话，说清要导哪门课。

后续按 `SKILL.md` 的流程走：把课件导出成 PDF，缺依赖时脚本会直接报出缺哪个包。

## 适用场景

课程资料页里的条目形态不一样，处理方式也不同：

| 形态 | 判断方法 | 处理 |
|---|---|---|
| 逐页图片 | 阅读页里每页都是一张带签名的图片 | 收集每页地址后批量下载 |
| HTML 阅读器 | 幻灯片由网页元素拼成，没有整页图片 | 用 Chrome 逐页渲染截图 |
| PDF（标了不允许下载） | 能翻页，但没有下载按钮 | 逐页取阅读器渲染出的图片 |

同一门课里可能几种混在一起，按条目分别处理。

另外一点：部分课件带分步动画，译文、注释是点击后逐个出现的。截图前要把每页动画点完，否则导出的内容会缺，而且不容易发现。

## 安装

```
pip install -r requirements.txt
```

渲染截图需要本机安装 Chrome。脚本会自动查找常见安装路径，找不到时用 `--chrome` 指定。

## 使用

渲染截图（HTML 阅读器课件）。先写一份 `manifest.json`，格式见 `examples/manifest.example.json`：

```
python scripts/render_html_reader.py --manifest manifest.json --outdir ./output
```

只跑一讲方便调试时，加 `--only 第1讲`。

逐页图片下载。先用浏览器把每页图片地址收集成 JSON，流程见 `references/browser-collect.md`：

```
python scripts/export_courseware.py --manifest manifest.json --collected-dir ./collected \
    --outdir ./output --keep-originals --verify
```

PDF 逐页取图。格式见 `examples/manifest.pdf.example.json`：

```
python scripts/fetch_pdf_pages.py --manifest manifest.json --outdir ./output
```

## 导出后检查

```
python scripts/verify_pdfs.py --dir ./output --manifest manifest.json
```

检查页数与清单是否一致、同一批文件内页面尺寸是否统一、是否存在空白页。它查不出内容层面的细微缺失，交付前建议自己翻几页确认。

清单里的条目如果在目录里找不到对应 PDF，会单独列出并提示"未做页数校验"，退出码为 1，不会静默跳过。

## 说明与限制

- 需要能操作浏览器的 AI 才能跑通，例如豆包电脑版的工作模式、Manus、ChatGPT 的 Agent 模式、Claude 的 computer use；只用聊天窗口拿不到你的登录状态，会卡在读取课件这一步。
- 产出是图片版 PDF，没有文字层，不能选中和搜索。
- 渲染截图需要把每张幻灯片完整显示出来，因此速度约为每分钟 16 页。
- 目标文件已存在时默认中止，不会静默覆盖；确认要覆盖请加 `--overwrite`。
- 自动裁边按整讲各页识别的并集取框，宁可变大不裁掉内容；浅色背景识别最稳，深色或满版图会退回固定像素裁剪。
- `fetch_pdf_pages.py` 的 `plugin` 方式依赖浏览器登录态，纯脚本请求通常会被跳转登录，能拿到 furl 时优先直接给 furl。
- 与平台页面结构绑定，平台改版后需要跟着调整选择器和接口。
- 不处理登录。遇到登录拦截，需要在浏览器里自行登录，脚本不读取也不保存任何凭证。
- 仅用于本人账号、本人已选课程的个人学习留存。教师明确禁止留存的材料请勿使用。

## 目录

```
SKILL.md        面向 AI agent 的流程文档（分支判定、硬性规则、工作流）
references/     收集流程、渲染原理与踩坑记录、合规与故障排查
scripts/        三个导出脚本 + 一个交付前检查脚本
examples/       示例 manifest
```

## License

MIT
