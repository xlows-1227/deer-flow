---
name: image-reading
display_name: 读取图片（image-reading）
description: 按平台判定的视觉能力分流读图，支持视觉时先缩放再一次性 view_image，不支持视觉时走预装 OCR 工具链且禁止试错安装。当用户提供图片、要求看图、截图分析或识别图中文字时使用；只要消息里带图片附件，即使用户没有明说要看图，也先用本技能，包括「帮我看看这张图」「这个截图里是什么」「图里写了什么」「图片里的门店/餐厅/编码是什么」「这张图里的文字」这类口语说法。
---

# 读取图片

目标：用最少步骤拿到图片内容。不要为了"能不能看图"去做探索式尝试，不要为了一个图片任务安装一堆候选库。

## 第 0 步 判定当前模型能不能看图（必须做，且只做一次）

能力由平台判定，你只负责读取结论：

1. 运行上下文里如果能看到只读能力字段 `supports_vision`（后端在 runtime context 中给出该值），直接用它。`true` 走分支 A，`false` 走分支 B。
2. 看不到该字段时，用工具清单判定：`view_image` 出现在你的工具列表里就是 `true`，没有就是 `false`。后端装配 `view_image` 的条件与 `supports_vision` 完全一致，所以这是同一份判定，不是猜测。
3. 两者都拿不到，才执行一次检测命令拿事实依据（见分支 B 的 `ocr.py check`），不得用"先调一次 `view_image` 看报不报错"来试探。

判定结果一旦确定，本轮不要重新判定，也不要在分支间来回跳。

## 分支 A 模型支持视觉

按固定顺序，最多 3 次工具调用读完一张图。

1. 定位（不要 `ls -R`、不要 glob 全盘翻目录）：

```bash
python /mnt/skills/public/image-reading/scripts/imgprep.py latest /mnt/user-data/uploads
```

输出第一行就是最新文件（最多列 3 个），直接用它。输出为空时再依次看 `/mnt/user-data/outputs`、`/mnt/user-data/workspace`。用户上传的图在 `uploads/`，历史产物在 `outputs/`，中间文件在 `workspace/`。

2. 需要确认尺寸/体积/扩展名时，一次 `info` 拿到全部事实：

```bash
python /mnt/skills/public/image-reading/scripts/imgprep.py info /mnt/user-data/uploads/<file>
```

3. 先缩后读（长边 1280 用于整体概览，需要看清小字用 1600）。输出必须写到 `workspace/`，不要覆盖 `uploads/` 原图：

```bash
python /mnt/skills/public/image-reading/scripts/imgprep.py resize \
  /mnt/user-data/uploads/<file> /mnt/user-data/workspace/<stem>-1280.jpg --max-side 1280
```

4. 只读一次：

```text
view_image("/mnt/user-data/workspace/<stem>-1280.jpg")
```

成功返回 `Successfully read image` 即已拿到内容。同一张图不要重复调用 `view_image`：重复读不会补充信息，只会重复消耗 base64。

5. 图很宽/很长或要看局部细节时，裁切后分块读，而不是硬读整张：

```bash
python /mnt/skills/public/image-reading/scripts/imgprep.py crop \
  /mnt/user-data/uploads/<file> /mnt/user-data/workspace/tiles --rows 1 --cols 3 --max-side 1600
```

逐块 `view_image`，一般 2 到 4 块足够；块数由内容密度决定，不要切成十几块。

## 分支 B 模型不支持视觉

不要读图，改为把图片转成文字。镜像里唯一预装的 OCR 后端是 `rapidocr_onnxruntime`；`tesseract` 不在镜像里，不要尝试安装，也不要在没有二进制时用它。

1. 检测（只读，不安装）：

```bash
python /mnt/skills/public/image-reading/scripts/ocr.py check
```

输出第一行就是 `recommended_backend=`，只信这一行：

- `rapidocr`：正常情况，第 2 步直接跑，不要装任何东西，不要再检测第二遍；
- `tesseract`：只有 `tesseract_binary=` 是真实路径时才会出现，说明这个镜像是自定义的、自带命令行 OCR。正常镜像不会出现这个值；
- `none`：没有可用 OCR，直接进分支 C，不要安装、不要换后端再试。

同一份输出里还有：`rapidocr_source=preinstalled`（命中预装，正常情况）或 `rapidocr_source=missing next=...`（原版镜像没预装，`next=` 已经给出结论和该走的路）；`install_allowed=no` 是默认值。`install_hint=` 只在 `--allow-install` 或 `--verbose` 下出现，那是给镜像运维方看的信息，**不是给你的下一步操作**。

`module_pytesseract=yes` 而 `tesseract_binary=none` 时 pytesseract 仍然不可用，脚本会额外打一行 `note=`；此时 `recommended_backend` 不会是 `tesseract`，也不要试图直接 import pytesseract。

2. 按推荐值执行，命令写死，不要自己换参数试：

```bash
python /mnt/skills/public/image-reading/scripts/ocr.py run /mnt/user-data/uploads/<file> \
  --lang chi_sim+eng --out /mnt/user-data/workspace/<stem>.txt
```

`--lang` 只影响 `--backend tesseract`；rapidocr 不需要语言参数，脚本会自动剔除镜像里没有加载的语言包，不会因此失败。

3. 统一口径：OCR 已内置，**默认不装、不联网、不换后端**。`rapidocr-onnxruntime==1.4.4` 已经烤进 `deer-flow-sandbox:enhanced` 镜像，`run` 直接 import 预装包，永远不进入安装分支。

- `recommended_backend=rapidocr`：跑第 2 步，结束。不查版本、不 pip、不 apt-get。
- `recommended_backend=none` 或 `rapidocr_source=missing`：不安装、不换后端重试，直接进分支 C 给结论。
- `--allow-install` / `DEERFLOW_OCR_ALLOW_INSTALL=1` 是镜像运维方的开关，不用于读图任务；读图时不加，也不要在它失败后再补第二个候选。它等价于 `python -m pip install rapidocr-onnxruntime==1.4.4`（纯联网下载，实测 10 分钟量级，网络受限直接超时），这正是预装要解决的问题，所以默认口径就是"不装"。
- 缺依赖时 `run` 会秒级返回 `OCR unavailable: ...`；这是结论，不是"再试一次"的信号。

4. 硬性禁止（出现任一即视为失败操作）：

- **禁止把图片转成 ASCII / 字符画 / 逐像素点阵去"猜"文字**。PIL 渲染像素、按亮度拼字符、肉眼对齐猜字都不是 OCR 结果，属于编造内容；OCR 不可用时直接走分支 C；
- 不要在 `rapidocr_source=missing` 时自行 `pip install`；
- 不要在 `rapidocr / tesseract / pytesseract / paddleocr / easyocr` 之间循环试装；
- 不要 `apt-get install`、不要下载模型权重、不要克隆仓库、不要联网临时试库；
- 不要修改沙箱镜像、不要改后端代码、不要写自定义推理服务；
- 安装或推理失败不要再换第二个候选，直接进分支 C。

5. 回答用户时必须说明：文字由 OCR 提取（可能有个别字符错误），不是模型直接看图；关键数字（金额、编号、日期）建议标注"请核对原图"。

## 分支 C 两端都不通

模型不支持视觉、OCR 也不可用时，停止尝试，一句话给结论加下一步：

- 结论：当前模型（`supports_vision=false`）不能直接看图，运行环境也缺少可用的离线 OCR 工具。
- 下一步（挑最合适的一条给用户）：切换支持视觉的模型后重发图片；或请用户用文字描述图片关键内容；或请用户把图片里的文字直接粘贴出来。

不要继续装包、不要反复调用 `view_image`、不要拿"路径是否正确"当新假设无限重试，也不要退化成把图片转成 ASCII / 字符画 / 像素点阵来逐格猜字——猜出来的不是图里的文字，等于编造内容。

## 输出约束（读完图之后怎么答）

读图只是手段，用户要的是结果。工具轮之间不写旁白，读完直接给结论。

1. **不复述过程**：不要写「我先放大 6 倍」「又裁切了 3 块」「又跑了一遍 OCR」「检测到 backend=rapidocr」这类过程叙述。脚本输出的诊断行（`rapidocr_preinstalled=`、`backend=`、`chars=`、`written=`、`tiles=` 等）不是答案，不要抄进回复。
2. **问什么答什么**：用户只问「图里写了什么」就只给识别出的文字或数值；不要输出「结论 / 依据 / 我的建议」这类三段式长文，也不要附加没被问到的建议。
3. **图是后续请求的输入时**（例如图里是门店编码，要拿它去查业务）：用一句话交代从图里读到的关键信息，然后继续完成用户原本的请求，不要先汇报读图经过。
4. **工具轮之间不写旁白**：需要调用工具就直接调用；不要在调用前后写「The image is viewable. Let me crop it...」这类说明句，更不要在中文回答里夹整句英文。
5. **语言**：始终与用户提问语言一致（默认简体中文）。正文里不得出现英文旁白；专有名词、编码（如 SH2039）、路径、URL 保持原样。
6. **不确定就一句话说清**：哪里看不清 + 一条补救建议（请补更清晰的图，或直接把文字打出来），不要列一堆选项，不要猜。
7. **不重复**：同一句结论只出现一次，不要在多个工具轮之间反复复述。

与分支 A/B/C 的关系：本节只约束"怎么说"，不改变能力判定、工具顺序和失败出口。分支 B 第 5 条要求的"说明文字由 OCR 提取"压缩成一句尾注（例如「（OCR 识别，关键数字请核对原图）」），不展开检测与执行过程。

## 什么时候不要读图

- 只问文件是否存在、多大、什么格式：用 `imgprep.py info` 或 `imgprep.py latest` 回答，无需 `view_image`。
- 只需要把图转格式、压缩、改名、批量处理：直接跑 `imgprep.py resize` / `crop`，不需要看图。
- 只需要图片数量、命名、时间顺序：`imgprep.py latest` 已给出最新文件，不要为排序去读图。
- 图片只是交付物的一部分（例如生成的报告图），没有提问涉及图片内容时不要读。

## 失败出口（出现即换动作，不要重试同一调用）

| 报错 | 含义 | 下一步 |
| --- | --- | --- |
| `Only image paths under /mnt/user-data/...` | 路径不在白名单 | 把文件移到 `/mnt/user-data/workspace/` 再用虚拟路径读 |
| `Image file not found` | 路径不存在 | 回到第 1 步用 `latest` 重新定位，不要猜文件名 |
| `Unsupported image format: .xxx` | 扩展名不在 jpg/jpeg/png/webp | 先用 `resize` 输出成 `.jpg` 或 `.png` 再读 |
| `Image file is too large` | 超过 20MB | 先 `resize` 到长边 1280/1600 再读 |
| `File contents do not match a supported image format` | 文件不是真图片（可能是 HTML 错误页或下载失败的残文件） | 重新获取原图，或改用 `info` 确认类型 |
| `Image contents are image/jpeg, but file extension indicates image/png` | 扩展名与真实格式不一致 | 用 `resize` 重新编码成正确扩展名后再读 |
| `recommended_backend=none` | 环境无 OCR（原版镜像没预装 rapidocr） | 直接分支 C 给结论，不安装、不转 ASCII 猜字 |
| `OCR unavailable: ...` / `OCR failed via tesseract: ...` | 缺依赖或该后端不存在 | 直接分支 C，不要换后端或装包重试 |

## 平台限制速查（来自后端实现，不要在对话里重新探索）

- 可读路径：`/mnt/user-data/workspace`、`/mnt/user-data/uploads`、`/mnt/user-data/outputs`。
- 可读格式：`.jpg`、`.jpeg`、`.png`、`.webp`，且文件头 magic byte 必须与扩展名一致。
- 单文件上限 20MB。
- `view_image` 只在 `supports_vision=true` 的模型上装配；读取成功后图片以下一轮消息里的 base64 内容块交给模型，所以体积越大越慢、越费 token，这就是"先缩后读"的原因。
- 对外接口在模型不支持视觉时，带图片的请求会被直接拒绝（`vision_not_supported`），此时图片仍可能已落在 `uploads/`，但本轮拿不到，只能走分支 B。

## 沙箱环境已核实的工具事实（真实镜像实测，不要再自行探测）

- `python` 3.10 + Pillow 12.2 已预装，`imgprep.py` 开箱可用。
- `convert`（ImageMagick）与 `ffmpeg` 存在，但本案脚本不依赖它们，不需要用它们另造一套缩放流程。
- **OCR 后端只有 rapidocr**：增强镜像 `deer-flow-sandbox:enhanced`（由 `docker/sandbox` 构建）已预装 `rapidocr_onnxruntime==1.4.4`，模型随 wheel 一起在镜像层里，跑 OCR 不需要联网；`check` 显示 `rapidocr_source=preinstalled`、`recommended_backend=rapidocr`。
- `tesseract` 二进制不存在，且镜像从不预装；`pytesseract` 模块即使存在也无法工作。`--backend tesseract` 只留给"镜像里确实装了 tesseract 二进制"的自定义场景，不是默认路径，更不需要为它安装任何东西。
- 未加增强层的原版 `all-in-one-sandbox` 镜像没有 `rapidocr_onnxruntime`（`rapidocr_source=missing`、`recommended_backend=none`），`paddleocr`、`easyocr` 两个镜像都没有（`cv2`、`numpy` 已装）。这种情况脚本秒级退出并给结论，不会挂到超时，也不该现场装包。
- 沙箱容器可能没有外网；即使有外网，装 `rapidocr-onnxruntime` 也要走 pip 下载（实测 10 分钟量级），所以口径固定为用预装镜像、不现场安装。

脚本说明见 `scripts/imgprep.py`（info / latest / resize / crop）与 `scripts/ocr.py`（check / run）。前者只依赖标准库与 Pillow；后者在 check 阶段同样只依赖标准库，仅在执行 OCR 时才需要后端。
