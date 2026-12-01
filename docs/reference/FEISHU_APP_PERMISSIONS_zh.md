# 飞书应用权限清单（按代码实际调用反推）

本文档用于回答一个问题：**DeerFlow 的飞书聊天机器人接入，在飞书开放平台后台到底需要开通哪些 API 权限（scope）？**

结论不是凭印象整理的，而是逐个扫描仓库中真实发起的飞书 OpenAPI 调用、订阅的事件，再对照飞书官方文档「权限要求」一栏核对得出。所有条目都标注了代码位置（文件 + 行号），可直接对照审查。

---

## 1. 结论速览

> 全部为**应用身份（tenant_access_token）**权限，不需要用户身份（user_access_token）权限，也不需要 OAuth 授权流程。

| # | 权限名称 | Scope key | 级别 | 用途一句话 |
|---|---|---|---|---|
| 1 | 以应用的身份发消息 | `im:message:send_as_bot` | **必须** | 发送/回复卡片与文件消息，是机器人唯一出口 |
| 2 | 读取用户发给机器人的单聊消息 | `im:message.p2p_msg:readonly` | **必须**（启用单聊时） | 接收「接收消息 v2.0」事件中的单聊消息 |
| 3 | 接收群聊中 @ 机器人消息事件 | `im:message.group_at_msg:readonly` | **必须**（启用群聊时） | 接收群内 @ 机器人的消息事件 |
| 4 | 发送、删除消息表情回复 | `im:message.reactions:write_only` | 功能必需 | 处理中打 `OK`、结束打 `DONE` 表情 |
| 5 | 获取与上传图片或文件资源 | `im:resource` | 功能必需 | 上传/发送图片与文件附件 |
| 6 | 获取单聊、群组消息 | `im:message:readonly` | 功能必需 | 下载收到的附件、读取卡片原始内容 |
| 7 | 获取群组中所有消息（敏感） | `im:message.group_msg` | 按需 | 群内「读消息」补充权限；要接收群内全部消息也必须 |
| 8 | 获取群组信息（只读） | `im:chat:readonly` | 可选 | 判定话题群/普通群，用于会话划分 |

> 关于用户记忆中的 `im:chat`：**已核实确实用到**，但只用于「获取群信息」这一个读接口，因此按最小权限应开只读的 `im:chat:readonly`（开 `im:chat` 也可用，但权限更大）。见第 2.6 节。

---

## 2. 逐项证据

### 2.1 发送 / 回复消息 —— `im:message:send_as_bot`

| 项 | 内容 |
|---|---|
| 接口 | `POST /open-apis/im/v1/messages`（发送消息）<br>`POST /open-apis/im/v1/messages/:message_id/reply`（回复消息） |
| 代码位置 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1916) 发送文件消息<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1913) 线程内回复文件消息<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3532) 发送卡片消息<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3520) 回复卡片消息 |
| 官方权限要求 | 以应用身份发消息时，以下三选一即可：`im:message`（获取与发送单聊、群组消息）/ `im:message:send_as_bot`（以应用的身份发消息）/ `im:message:send`（历史版本） |
| 本仓库取值 | 代码使用 `tenant_access_token` 以应用身份发送，**开 `im:message:send_as_bot` 即可**，无需 `im:message` 这类读写合并的宽权限 |

补充：消息发送走两条业务路径，缺这条权限机器人「不能说话」：
- 普通通道：`send()` → `_send_card_message()`（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1833)）
- 附件通道：`send_file()`（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1889)）

### 2.2 更新已发送的消息卡片 —— 由 `im:message:send_as_bot` 覆盖

| 项 | 内容 |
|---|---|
| 接口 | `PATCH /open-apis/im/v1/messages/:message_id` |
| 代码位置 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3552) 流式更新「Working on it」卡片<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4315) 审批卡片改为「处理中」<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4348) 失败后还原卡片<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4386) 还原失败降级为失败卡片<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4443) 审批结果终态补丁 |
| 官方权限要求 | 以下三选一：`im:message` / `im:message:send_as_bot` / `im:message:update`（更新消息） |
| 本仓库取值 | 已开 `im:message:send_as_bot`，**无需额外申请 `im:message:update`** |

> 注意：该接口只能更新**本应用自己发送**的卡片，且卡片 `config` 需声明 `"update_multi": true`。代码已满足（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4290-L4312)）。

### 2.3 上传图片 / 文件 —— `im:resource`

| 项 | 内容 |
|---|---|
| 接口 | `POST /open-apis/im/v1/images`（上传图片）<br>`POST /open-apis/im/v1/files`（上传文件） |
| 代码位置 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1928) 上传图片取 `image_key`<br>[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1949) 上传文件取 `file_key` |
| 官方权限要求 | 以下任一：`im:resource`（获取与上传图片或文件资源）/ 「上传文件V2」/ 历史版本 |
| 本仓库取值 | `im:resource` |
| 影响 | 不开通时纯文本/纯卡片仍可用；Agent 产出附件（图片、PDF、Excel 等）发送会失败并打日志（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1920-L1922)） |

### 2.4 消息表情回复 —— `im:message.reactions:write_only`

| 项 | 内容 |
|---|---|
| 接口 | `POST /open-apis/im/v1/messages/:message_id/reactions` |
| 代码位置 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3487) 调用点：收到消息打 `OK`（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3776)），回复结束打 `DONE`（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3660)） |
| 官方权限要求 | 以下任一：`im:message` / `im:message.reactions:write_only`（发送、删除消息表情回复） |
| 本仓库取值 | `im:message.reactions:write_only` |
| 影响 | 这是**体验型**能力：失败只记日志、不影响回复（`_add_reaction` 内部吞异常，[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3489-L3490)） |

> 该接口要求机器人已在目标会话内，且有 `im:message` 或 `im:message.reactions:write_only`。若想减少权限项，也可以改用 `im:message`，但它比 `write_only` 权限更大，不推荐。

### 2.5 读取消息内容 / 下载附件 —— `im:message:readonly`（群聊另加 `im:message.group_msg`）

这里有两条独立的读链路，都落在同一组读权限上：

| 链路 | 接口 | 代码位置 | 官方权限要求 |
|---|---|---|---|
| 下载收到的图片/文件（SDK 路径） | `GET /open-apis/im/v1/messages/:message_id/resources/:file_key` | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3078) | 以下任一：`im:message` / `im:message:readonly` / `im:message.history:readonly`（历史版本） |
| 下载收到的图片/文件（发布版 Agent，原生 HTTP + tenant token） | 同上 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L2104-L2127) | 同上 |
| 读取卡片原始 JSON（失败回滚用） | `GET /open-apis/im/v1/messages/:message_id` | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4264) | 单聊：`im:message` / `im:message:readonly`；**群聊：在此基础上还需 `im:message.group_msg`** |

关键差异（容易踩坑）：
- **附件下载**接口文档只要求上述三选一，未额外要求 `im:message.group_msg`；
- **读取指定消息内容**接口明确要求：群聊场景必须先具备单聊场景任一读权限，**再额外开通 `im:message.group_msg`**。

因此如果机器人只在单聊使用，`im:message:readonly` 就够；一旦在**群聊**里使用，要覆盖「附件下载 + 卡片回填」两条链路，建议同时开通 `im:message.group_msg`。

降级行为（可据此判断"缺了会怎样"）：
- 附件下载失败 → 消息里替换为 `Failed to obtain the [image]/[file]` 文本（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3084-L3095)）
- 卡片原内容读取失败 → 不改卡片，按钮保留可重新点击，仅打 warning（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4242-L4252)）

### 2.6 群信息 —— `im:chat:readonly` / `im:chat`

| 项 | 内容 |
|---|---|
| 接口 | `GET /open-apis/im/v1/chats/:chat_id` |
| 代码位置 | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3711)，由 `_resolve_chat_topic()` 调用（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3784)） |
| 官方权限要求 | 以下任一：`im:chat`（获取与更新群组信息）/「查看群信息」/「获取群组信息」（只读，`im:chat:readonly`） |
| 本仓库取值 | **只读场景，建议 `im:chat:readonly`**；若已有 `im:chat` 也能用 |
| 用途 | 判定 `chat_mode` 与 `group_message_type`，把「话题群」的根消息与话题内回复归到同一个 DeerFlow 会话（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3690-L3700)） |
| 影响 | 失败时降级为 `(None, None)`，保留事件自带的 `chat_type`，即退化为「整群一个会话」（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3721-L3744)）。属于**可选**：不开通也能跑，只是话题群会话可能划分不准 |

### 2.7 事件订阅（不是 scope，但同样必须配置）

代码通过 `lark-oapi` 的**长连接（WebSocket）**接收事件，不依赖公网回调地址：

| 事件 / 回调 | 代码位置 | 所需权限 |
|---|---|---|
| `im.message.receive_v1`（接收消息 v2.0） | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1435) | 单聊：`im:message.p2p_msg:readonly`<br>群内 @：`im:message.group_at_msg:readonly`<br>群内全部消息：`im:message.group_msg`（敏感） |
| `card.action.trigger`（卡片按钮回传） | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1443)、处理器 [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L4016) | 无独立 scope；需在开发者后台开启「消息卡片 → 卡片回调」，并选择长连接方式 |
| `im.message.message_read_v1`（消息已读） | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1439) | 无独立 scope，仅注册空处理器 ack 掉未订阅的推送 |
| `im.message.reaction.created_v1`（表情回复新增） | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L1440) | 同上 |

> 后台需要做的三件事：① 开启**机器人能力**；② 事件订阅方式选**长连接**，并订阅「接收消息 v2.0」；③ 发布应用版本并配置可用范围。三者缺一，权限开了也收不到消息。

群聊策略说明：代码**没有**做 @ 提及过滤（[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3830-L3940)），所以两种配法都成立——
- 只申请 `im:message.group_at_msg:readonly`：只有 @ 机器人时才收到事件（推荐，权限最小）；
- 申请 `im:message.group_msg`：群内所有消息都推送（权限敏感，需管理员审批）。

### 2.8 不需要权限的接口

| 接口 | 代码位置 | 说明 |
|---|---|---|
| `POST /open-apis/auth/v3/tenant_access_token/internal` | [feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L2111)、[supervisor.py](file:///c:/projects/deer-flow/backend/app/channels/supervisor.py#L286) | 获取 tenant_access_token，**无需任何 scope**，只校验 App ID / App Secret |

> 注意：管理后台的「测试连接」只调用这个 token 接口（[supervisor.py](file:///c:/projects/deer-flow/backend/app/channels/supervisor.py#L282-L293)），**它成功不代表业务权限已开全**。权限是否齐全必须以真实发一条消息、发一个附件来验证。

---

## 3. 必须 / 按需 / 可选 的划分依据

| 场景 | 需要开通 | 不开通的后果 |
|---|---|---|
| 任何部署 | `im:message:send_as_bot` | 机器人完全无法回复（主链路不可用） |
| 支持单聊 | `im:message.p2p_msg:readonly` | 收不到单聊消息事件 |
| 支持群聊 @ | `im:message.group_at_msg:readonly` | 收不到群内 @ 消息事件 |
| 支持群聊全部消息 | `im:message.group_msg` | 只有 @ 时才响应（且群内读消息受限） |
| 收发附件（图片/文件） | `im:resource` + `im:message:readonly` | 附件发送/下载失败，正文降级为 `Failed to obtain...` |
| 使用审批卡片（点击、回填结果） | `im:message:readonly`（群聊再加 `im:message.group_msg`） | 卡片「处理中/已通过」补丁失效，卡片保持原样 |
| 需要 `OK` / `DONE` 表情反馈 | `im:message.reactions:write_only` | 无表情反馈，不影响回复 |
| 话题群按话题分会话 | `im:chat:readonly` | 话题群退化为整群一个会话 |

---

## 4. 明确不需要的权限（避免过度申请）

以下均为「代码里没有调用」的权限域，申请了也只是扩大暴露面：

- 通讯录：`contact:*`（代码未查询用户/部门信息，发送者 `open_id` 直接取自事件体，[feishu.py](file:///c:/projects/deer-flow/backend/app/channels/feishu.py#L3833)）
- 云文档 / 云空间：`drive:*`、`docs:*`、`wiki:*`、`sheets:*`
- 审批：`approval:*`（这里的"审批卡片"只是交互式消息卡片，走的是 IM 接口，不是飞书审批 OpenAPI）
- 日历 / 会议 / 任务：`calendar:*`、`vc:*`、`task:*`
- 用户身份类权限：`im:message:send_as_user`、`im:message.p2p_msg:get_as_user` 等

> 仓库内 `.trae/skills/tos-to-feishu-images/` 是另一套「图片同步到飞书云空间」的独立脚本，使用自己的 App 凭证并调用 `drive/v1/*`（[feishu_api.py](file:///c:/projects/deer-flow/.trae/skills/tos-to-feishu-images/feishu_api.py#L53-L169)），**不属于本文档的聊天机器人应用**，不要和上面的 scope 混在同一个应用里。

---

## 5. 后台开通核对清单

按顺序勾选（飞书开发者后台 → 应用 → 权限管理 → API 权限）：

- [ ] `im:message:send_as_bot` —— 以应用的身份发消息
- [ ] `im:message.p2p_msg:readonly` —— 读取用户发给机器人的单聊消息
- [ ] `im:message.group_at_msg:readonly` —— 接收群聊中 @ 机器人消息事件
- [ ] `im:message.reactions:write_only` —— 发送、删除消息表情回复
- [ ] `im:resource` —— 获取与上传图片或文件资源
- [ ] `im:message:readonly` —— 获取单聊、群组消息
- [ ] `im:message.group_msg` —— 获取群组中所有消息（敏感权限，群聊场景）
- [ ] `im:chat:readonly` —— 获取群组信息（可选）
- [ ] 功能 → 机器人：已添加机器人能力
- [ ] 事件与回调 → 事件配置：订阅方式＝长连接，已添加「接收消息 v2.0」
- [ ] 事件与回调 → 卡片回调：已开启，回调方式＝长连接
- [ ] 应用已发布新版本，且机器人可用范围包含目标用户/群

---

## 7. 已知不确定项

1. **群聊附件下载是否也需要 `im:message.group_msg`**：官方文档「获取消息中的资源文件」只列了三个读权限，未提 `im:message.group_msg`；但「获取指定消息的内容」在群聊场景明确要求它。代码在群聊里两条链路都会走，因此本文按「群聊建议一并开通」处理；若实测附件下载报权限错误，优先补该权限。
2. **「查看群信息」对应的新 scope key**：官方「获取群信息」接口列出三个可选项（`im:chat`、查看群信息、获取群组信息），其中只读项的 key 在不同版本文档中写法不完全统一（`im:chat:readonly` 为通行写法）。本文取 `im:chat:readonly`，如后台搜索不到该 key，直接选「获取与更新群组信息（`im:chat`）」即可，接口行为一致。
