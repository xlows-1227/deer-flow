---
name: image-reading
display_name: 读取图片（image-reading）
description: 按平台判定的视觉能力分流读图，支持视觉时先缩放再一次性 view_image，不支持视觉时走预装 OCR 工具链且禁止试错安装。当用户提供图片、要求看图、截图分析或识别图中文字时使用。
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

不要读图，改为把图片转成文字。先检测，再按预装优先选一条路。

1. 检测（只读，不安装）：

```bash
python /mnt/skills/public/image-reading/scripts/ocr.py check
```

输出里 `recommended_backend` 就是该走的后端。`tesseract` 表示镜像自带命令行 OCR；`rapidocr` 表示已装离线 OCR 包；`none` 表示都没有。

同一次 `check` 还会打两行：`rapidocr_source=` 与 `install_allowed=`。`rapidocr_source=preinstalled` 说明命中了增强镜像里预装好的 OCR（正常情况，第 2 步直接跑，不要装任何东西）；`missing` 说明这个镜像是原版、没预装。`install_allowed=no` 是默认值，表示脚本不会尝试任何联网安装。

只信 `recommended_backend`：`module_pytesseract=yes` 而 `tesseract_binary=none` 时 pytesseract 其实不可用，脚本会额外打一行 `note=` 提示，此时 `recommended_backend` 仍然是 `none`，不要试图直接 import pytesseract。

2. 按推荐值执行，命令写死，不要自己换参数试：

```bash
python /mnt/skills/public/image-reading/scripts/ocr.py run /mnt/user-data/uploads/<file> \
  --lang chi_sim+eng --out /mnt/user-data/workspace/<stem>.txt
```

`--lang` 只影响 tesseract；脚本会自动剔除镜像里没有加载的语言包，不会因此失败。

3. OCR 已内置，默认不装、不联网。`rapidocr-onnxruntime==1.4.4` 已经烤进 `deer-flow-sandbox:enhanced` 镜像，`run` 直接 import 预装包，不进入任何安装分支。

只有 `rapidocr_source=missing` 且确实需要现场补齐时，才允许开一次性开关（默认关闭）：给 `run` 加 `--allow-install`，或设 `DEERFLOW_OCR_ALLOW_INSTALL=1`。两者等价于下面这条命令，全流程最多执行一次：

```bash
python -m pip install rapidocr-onnxruntime==1.4.4
```

代价必须提前知道：沙箱里跑这条命令是纯联网下载，实测 1.4.4 及其依赖要装约 10 分钟量级，网络受限时会直接超时失败——这正是预装要解决的问题。所以**默认不要开这个开关**，更不要自己绕过它去 `pip install`。装完重跑第 1 步确认 `module_rapidocr_onnxruntime=yes`，再执行第 2 步。

`missing` 且没开开关时，`run` 会在秒级返回 `OCR unavailable: ...` 并给出可操作建议（换 enhanced 镜像），不会再挂到超时。看到这条就按提示换镜像或进分支 C。

4. 硬性禁止（出现任一即视为失败操作）：

- 不要在 `rapidocr_source=missing` 时自行 `pip install`，唯一入口是上面那个开关；
- 不要在 `tesseract / pytesseract / paddleocr / easyocr / rapidocr` 之间循环试装；
- 不要下载模型权重、不要 `apt-get install`、不要克隆仓库、不要联网临时试库；
- 不要修改沙箱镜像、不要改后端代码、不要写自定义推理服务；
- 安装失败不要再换第二个候选，直接进分支 C。

5. 回答用户时必须说明：文字由 OCR 提取（可能有个别字符错误），不是模型直接看图；关键数字（金额、编号、日期）建议标注"请核对原图"。

## 分支 C 两端都不通

模型不支持视觉、OCR 也不可用时，停止尝试，一句话给结论加下一步：

- 结论：当前模型（`supports_vision=false`）不能直接看图，运行环境也缺少可用的离线 OCR 工具。
- 下一步（挑最合适的一条给用户）：切换支持视觉的模型后重发图片；或请用户用文字描述图片关键内容；或请用户把图片里的文字直接粘贴出来。

不要继续装包、不要反复调用 `view_image`、不要拿"路径是否正确"当新假设无限重试。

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
| `recommended_backend=none` | 环境无 OCR | 只允许那一条固定安装命令，失败即分支 C |

## 平台限制速查（来自后端实现，不要在对话里重新探索）

- 可读路径：`/mnt/user-data/workspace`、`/mnt/user-data/uploads`、`/mnt/user-data/outputs`。
- 可读格式：`.jpg`、`.jpeg`、`.png`、`.webp`，且文件头 magic byte 必须与扩展名一致。
- 单文件上限 20MB。
- `view_image` 只在 `supports_vision=true` 的模型上装配；读取成功后图片以下一轮消息里的 base64 内容块交给模型，所以体积越大越慢、越费 token，这就是"先缩后读"的原因。
- 对外接口在模型不支持视觉时，带图片的请求会被直接拒绝（`vision_not_supported`），此时图片仍可能已落在 `uploads/`，但本轮拿不到，只能走分支 B。

## 沙箱环境已核实的工具事实（真实镜像实测，不要再自行探测）

- `python` 3.10 + Pillow 12.2 已预装，`imgprep.py` 开箱可用。
- `convert`（ImageMagick）与 `ffmpeg` 存在，但本案脚本不依赖它们，不需要用它们另造一套缩放流程。
- `tesseract` 二进制不存在；`pytesseract` 模块即使存在也无法工作，判定以 `recommended_backend` 为准。
- 增强镜像 `deer-flow-sandbox:enhanced`（由 `docker/sandbox` 构建）已预装 `rapidocr_onnxruntime==1.4.4`，模型随 wheel 一起在镜像层里，跑 OCR 不需要联网；`check` 会显示 `rapidocr_source=preinstalled`。
- 未加增强层的原版 `all-in-one-sandbox` 镜像没有 `rapidocr_onnxruntime`（`rapidocr_source=missing`），`paddleocr`、`easyocr` 两个镜像都没有（`cv2`、`numpy` 已装）。
- 沙箱容器可能没有外网；即使有外网，装 `rapidocr-onnxruntime` 也要走 pip 下载（实测 10 分钟量级），所以优先用预装镜像。`rapidocr_source=missing` 且未开 `--allow-install` 时脚本秒级退出并提示换镜像，不会挂到超时。

脚本说明见 `scripts/imgprep.py`（info / latest / resize / crop）与 `scripts/ocr.py`（check / run）。前者只依赖标准库与 Pillow；后者在 check 阶段同样只依赖标准库，仅在执行 OCR 时才需要后端。
