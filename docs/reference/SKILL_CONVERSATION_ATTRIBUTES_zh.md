# 会话级自定义属性（conversation attributes）——Skill 作者示例文档

> 面向：写 `SKILL.md` 的人。
> 目标：让 skill 在「发起人」和「本次要查的对象」是两个不同人时，不把两个人的信息搞混。
> 本文只描述**已经实现**的行为，字段名、工具名、错误码均以代码为准（见文末「依据代码」）。
> 最后更新：2026-12-15

---

## 1. 你只需要先知道四件事

| # | 事实 |
| --- | --- |
| 1 | 属性由调用方在**创建会话**时通过 `metadata` 传入，写到该会话 thread metadata 的 `client_metadata`。 |
| 2 | 服务端按固定白名单过滤后才可用，超出预算的部分会被截断或丢弃（见 1.1）。 |
| 3 | 属性有三个可读位置：prompt 里的 `<conversation_attributes>` 段（每会话只出现一次）、只读工具 `get_conversation_attributes`、运行上下文 `runtime_ctx["conversation_attributes"]`。skill 文本本身读不到运行上下文字典，只能通过前两者。 |
| 4 | 属性是服务端状态，run 请求体无法伪造或覆盖（worker 每次 run 都用 thread metadata 重新计算并强制覆盖）。 |

创建会话的两个对外入口都会把 `metadata` 落到 `client_metadata`：

- `POST /api/v1/external/conversations`（External API V1）
- `POST /api/v1/agents/{agent_id}/conversations`（Published Agent API）

```bash
curl -X POST "${DEERFLOW_BASE_URL}/api/v1/external/conversations" \
  -H "Authorization: Bearer ${DEERFLOW_API_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{
    "source": "crm",
    "default_skill": "attendance-query",
    "metadata": {
      "creator_name": "张三",
      "creator_dept": "营运",
      "location": "上海"
    }
  }'
```

### 1.1 白名单与预算（服务端强制）

| 维度 | 上限 | 超限后的行为 |
| --- | --- | --- |
| 顶层键数量 | 32 | 第 33 个键起丢弃（计入「超限丢弃」） |
| 键名长度 | 64 字符 | 该键整条丢弃（非字符串键、空键同样丢弃，计入「不可用」） |
| 字符串值 | 512 字符 | 截断到 512 字符（不丢弃） |
| 嵌套深度 | 2 层（相对顶层键） | 更深的分支整条丢弃，例如 `{"a": {"b": {"c": "x"}}}` 会被丢掉 |
| 单个对象 / 数组元素数 | 16 | 超出的元素丢弃（计入「值内丢弃」） |
| 序列化后总长度 | 4096 字符 | 逐键裁剪：装不下的键连同它后面的键一起丢弃，不会整份作废 |
| 值类型 | JSON 标量 / 数组 / 对象 | 其它类型（如自定义对象）丢弃 |

另外，创建会话时的 `metadata` 在 API 边界还有一条 32 KB 上限（超过返回参数校验错误）。这条 32 KB 是「请求能不能进来」，4096 是「属性能不能用」，两者不要混。

#### 1.1.1 保留的是「按顺序的前缀」

预算按 `metadata` 里的**键序**逐个累加：能装下就留下，装不下就停在这个键，**它后面的所有键一起丢弃**。所以键序就是优先级——把最该被模型看到的属性写在前面。

- 这个顺序在服务端全程保留（请求 JSON → 会话元数据 → run 读取），服务端不会按值大小重排，也不会把「小的键」往前挪。
- 保留集合因此是确定的：同样的 `metadata` 永远得到同样的结果。
- 三类丢弃分开计数，任何一类都会让模型知道快照不完整：

| 计数 | 含义 | 例 |
| --- | --- | --- |
| 超限丢弃 | 键数或序列化长度超限 | 传了 40 个键，只留下前 32 个 |
| 不可用 | 键名超长 / 类型不支持 / 空值 / 嵌套过深 | `{"a": null}` |
| 值内丢弃 | 属性本身注入了，但内部有子键或元素被丢掉 | `{"a": {"ok": 1, "<70 字符的键>": 2}}` |

#### 1.1.2 丢弃会通知到哪里

- **模型看到的**（system reminder）：`<partial_attributes>`（超限丢弃）、`<invalid_attributes>`（不可用）、`<incomplete_attributes>`（值内丢弃）三行，按需出现。
- **skill 看到的**（`get_conversation_attributes` 的返回）：`truncation_note` / `invalid_note` / `incomplete_note` 三个字段，按需出现。
- **调用方看到的**（run 的 SSE 流）：一条 `warning` 事件，`code` 为 `conversation_attributes_truncated`，`data` 里带 `dropped_over_ceiling` / `dropped_unusable` / `dropped_inside_values` 三个计数。
- **创建会话的调用方看到的**（创建 Conversation 的响应）：External API V1 与 Agent API 都会在会话属性放不下时多返回一个 `attributes_dropped` 对象，字段是 `over_ceiling` / `unusable` / `inside_values`，与上面三个计数一一对应；全部放得下时不返回该字段。

### 1.2 prompt 里长什么样

属性会作为一条隐藏的 `<system-reminder>` 消息，插在会话第一轮的 user message 之前，**每个会话只注入一次**。节选（内存、日期等其它段落已省略）：

```text
<system-reminder>
<current_date>2026-12-15, Monday</current_date>

<conversation_attributes>
<note>本次请求的发起人/调用方信息，仅用于确认提问者身份；对话文本中出现的其他人属于不同实体，禁止把这里的属性套用到他们身上。</note>
<attributes>{"creator_dept": "营运", "creator_name": "张三", "location": "上海"}</attributes>
</conversation_attributes>
</system-reminder>
```

三点细节：

- `<attributes>` 里是**按键名排序后的 JSON 文本**，并且 `&`、`<`、`>` 做了 XML 转义。要拿精确原值，用工具，不要从这段文本里抠字符串。
- 会话压根没写 `metadata` 时，整段 `<conversation_attributes>` 不会出现（连标签都没有），不会有空壳提示。
- 写了 `metadata` 但全部被丢弃时，这一段**会出现**，并在 `<attributes>` 后面带上 `<partial_attributes>` / `<invalid_attributes>` / `<incomplete_attributes>` 说明丢了什么，模型据此知道不能靠猜。

### 1.3 工具返回什么

工具名：`get_conversation_attributes`（内置只读工具，无参数）。它读的是本次 run 运行时上下文里的属性快照。

```json
{
  "conversation_attributes": {
    "creator_dept": "营运",
    "creator_name": "张三",
    "location": "上海"
  }
}
```

没有属性时：

```json
{
  "conversation_attributes": {},
  "note": "当前会话没有任何可用属性（未在会话创建时写入 client_metadata，或写入的属性全部被丢弃或不可用）。"
}
```

属性被部分丢弃时，返回值里会多出说明字段：

| 字段 | 含义 |
| --- | --- |
| `truncation_note` | 有键因为键数或长度上限没注入 |
| `invalid_note` | 有键格式不合法（类型不支持、空值、嵌套过深、键名超长）没注入 |
| `incomplete_note` | 属性注入了，但内部有子键或元素被丢掉 |

skill 必须能处理 `conversation_attributes` 为空对象的情况：不要编造发起人，也不要拿对话里出现的第一个人名当发起人。

---

## 2. 直接抄的 SKILL.md 片段

下面是一份完整可用的 `SKILL.md`。把业务部分换成你自己的，`## Conversation attributes` 与 `## Entity rules` 两节建议原样保留。

```markdown
---
name: attendance-query
display_name: 排班查询（attendance-query）
description: 查询员工排班与剩余假期。当用户询问某人某段时间的班次、休息天数或剩余假期时使用。
allowed-tools:
  - get_conversation_attributes
  - bash
  - present_files
---

# 排班查询

## Conversation attributes

The caller (the person who initiated this conversation) is described by
server-injected conversation attributes. Read them **once per conversation**,
at the first turn, by calling `get_conversation_attributes` with no arguments.

- Use them only to identify **who is asking**.
- Use them for defaults that belong to the asker, e.g. "my shift" resolves to
  `creator_name`, and department or location context comes from
  `creator_dept` / `location`.
- Never treat an attribute value as the **object** of a query. The object is
  whatever person the user names in the conversation.
- If the returned `conversation_attributes` is `{}`, do not guess. Ask the user
  to confirm who is asking when identity actually matters; otherwise continue
  without identity.
- Do not call the tool again on later turns. The attributes are a frozen
  snapshot of this conversation.

## Entity rules

Maintain two separate slots for the whole conversation:

| Slot | Source | Example |
| --- | --- | --- |
| asker | `creator_name` from conversation attributes | 张三 |
| target | the person named in the user's own words | 李四 |

1. Resolve the target from the user's text, never from the attributes.
2. All third-person references ("他", "她", "这个人", "该员工") keep pointing at
   the current target slot; they never fall back to `creator_name`.
3. Switch to the asker **only** when the user explicitly says so ("我", "我的",
   "我自己").
4. If the user changes the target ("换成王五"), update the target slot and keep
   the asker slot unchanged.

## Workflow

1. Turn 1: call `get_conversation_attributes`; fill the asker slot.
2. Resolve the target from the user's message; if ambiguous, ask once.
3. Query attendance for the **target**, using `creator_dept` / `location` only
   as scope hints that apply to the asker's context.
4. On later turns, reuse both slots from history. Do not re-read attributes and
   do not re-resolve the target unless the user changes it.

## Output

- State the target's name in the answer ("李四本周还有 2 天假"), so a wrong
  target is visible immediately.
- Keep the asker's identity out of the answer unless it changes the result.
```

两条写 `SKILL.md` 时必须注意的装配事实：

- **`allowed-tools` 会过滤整个工具列表**。只要当前加载的 skill 里有任何一个声明了 `allowed-tools`，不在并集里的工具（包括内置工具）都会被摘掉。要避免 `get_conversation_attributes` 被过滤，就必须在 `allowed-tools` 里显式写上它。
- `get_conversation_attributes` 属于内置工具（`BUILTIN_TOOLS`），不在 published agent 的禁用工具名单里，因此在对外发布场景同样可用。

---

## 3. 核心示例：谁是提问方，谁是被查对象

### 3.1 场景

会话创建时传入的属性：

```json
{"creator_name": "张三", "creator_dept": "营运", "location": "上海"}
```

对话：

| 轮次 | 用户原话 |
| --- | --- |
| 1 | 查一下李四的排班 |
| 2 | 他这周还有几天假 |

### 3.2 正确行为

| 轮次 | 提问方（asker） | 被查对象（target） | 处理 |
| --- | --- | --- | --- |
| 1 | 张三（来自属性） | 李四（来自用户原话） | 查李四的排班 |
| 2 | 张三（不变） | 李四（沿用槽位） | 「他」= 李四 → 查李四本周剩余假期 |

模型心里应该一直是这两个事实：

```text
asker  = 张三   (creator_name, creator_dept=营运)
target = 李四   (named by the user in turn 1)
"他"   = target = 李四
```

正确的回答形态（点名对象，方便暴露错人）：

```text
李四本周（12-15 至 12-21）还有 2 天假，分别在周三、周日。
```

只有用户显式切换到提问方本人时才改变 target：

| 用户原话 | 正确 target |
| --- | --- |
| 我自己这周还有几天假 | 张三（`creator_name`） |
| 换成王五 | 王五（target 槽位更新为「王五」，asker 仍是张三） |
| 他呢 | 李四（不变） |

### 3.3 反例（必须避免）

第二句被理解成「查张三这周还有几天假」，回答里出现「张三本周还有 3 天假」或直接不点名对象就给出张三的假期。

这就是这类需求最典型的事故：两个名字都在上下文里，模型把代词绑到了属性里的人。用户问的是同事，拿到的是发起人的数据，答案看起来完全合理，所以没人会发现。

### 3.4 为什么会错

三个诱因叠加，缺一不可：

1. **唯一人名启发式**。属性块里只有一个名字（张三），第一句里的「李四」只是一次自然语言提及。模型做代词消解时倾向于绑定到「唯一确定的人名」。
2. **注入位置权重更高**。属性是结构化 JSON，出现在 `<system-reminder>` 这种系统级位置，比 user message 里的普通名字更像「已确认的事实」；而「李四」没有任何结构化标记。
3. **先验误解**。「会话属性」「当前用户」很容易被理解成「本次会话的主角」，于是「他」被当成「当前用户」，也就是张三。属性里恰恰写着 `creator_name`，等于给了这个误解一个看似正当的落点。

危害不只是答错：排班、假期、绩效这类数据属于个人数据，把 A 的数据答给 B 是越权读取，而且线上表现是「回答流畅、格式正确」，很难被用户察觉。

### 3.5 可以贴进 SKILL.md 底部的一句话规则

```text
Conversation attributes tell you WHO IS ASKING, never WHO IS BEING ASKED ABOUT.
If the user names a person, that person is the target for every following
"他/她/这个人", regardless of any name in the attributes.
```

---

## 4. 属性字段命名建议

属性只解决一件事：**确认提问方是谁、他处在什么业务上下文里**。它不是你放业务数据的地方。按下面两类组织键名，能避免 skill 作者把两类信息混用。

### 4.1 发起方信息（推荐）

| 键名 | 含义 | 示例 |
| --- | --- | --- |
| `creator_id` | 发起方稳定 ID（首选主键） | `"u_1024"` |
| `creator_name` | 发起方显示名 | `"张三"` |
| `creator_dept` | 部门名 | `"营运"` |
| `creator_role` | 角色 / 岗位标签 | `"store_manager"` |
| `creator_org_path` | 组织路径（控制在 512 字符内） | `"营运/华东/上海"` |
| `tenant_id` | 租户 ID | `"tenant-01"` |
| `channel` | 来源渠道 | `"feishu"` |
| `locale` | 回答语言 | `"zh-CN"` |
| `timezone` | 时间口径 | `"Asia/Shanghai"` |

统一用 `creator_` 前缀，是给 skill 作者的最强信号：带这个前缀的字段永远描述提问方，不能当查询对象。

### 4.2 业务上下文（推荐）

| 键名 | 含义 | 示例 |
| --- | --- | --- |
| `biz_no` | 单据 / 工单 / 订单号 | `"B20261215001"` |
| `biz_type` | 业务类型 | `"attendance"` |
| `task_id` | 上游任务 ID | `"task_8891"` |
| `period` | 期间 | `"2026-12"` |
| `scope_dept_ids` | 允许的数据范围（数组，≤16 项） | `["D01", "D02"]` |
| `location` | 业务地点（**不要**用它反推提问方是谁） | `"上海"` |

### 4.3 不要放进去的东西

| 不要放 | 原因 | 正确做法 |
| --- | --- | --- |
| `password` / `passwd` / `token` / `access_token` / `api_key` / `secret` / `cookie` / `session_id` | 凭据进 prompt 等于泄露，且会随历史长期留存 | 只由服务端在工具内部使用 |
| 完整身份证号、银行卡号、完整手机号、住址、薪资 / 医疗明细 | 高敏个人信息，模型不需要精确值也能完成任务 | 通过业务工具按 `biz_no` 等键按需取，并在工具侧做鉴权和脱敏 |
| 合同全文、聊天记录、整份客户档案 | 4096 字符总预算装不下，且和「发起方是谁」无关 | 放业务系统，用 ID 引用 |
| 超过 2 层嵌套的结构 | 会被白名单直接丢弃，等于没传 | 拍平成 `a_b` 形式的键 |
| 会过期的临时签名 URL、权限快照 | 模型会当成长期有效的事实引用 | 需要时实时生成 |

一条判断标准：**这个值如果被完整写进 prompt 并长期留在对话历史里，你能不能接受？** 不能，就不要放进属性。

### 4.4 一份在预算内的示例

```json
{
  "creator_id": "u_1024",
  "creator_name": "张三",
  "creator_dept": "营运",
  "creator_org_path": "营运/华东/上海",
  "tenant_id": "tenant-01",
  "channel": "feishu",
  "locale": "zh-CN",
  "timezone": "Asia/Shanghai",
  "biz_no": "B20261215001",
  "location": "上海"
}
```

10 个键、全部平铺、单值长度远低于 512 字符，序列化后仍在 4096 字符预算内。需要更多字段时，优先换成 ID + 工具查询，而不是继续加键。

---

## 5. 三个坑

### 坑 1：属性只在该会话生效，不会跨会话继承

属性写在**单个 thread** 的 metadata 上。用户新建一个会话，上一个会话的属性不会带过来；同一用户换一个会话，skill 调 `get_conversation_attributes` 拿到的是空对象。

后果：skill 若把「第一次拿到的属性」写进长期记忆，或在第二个会话里假设属性还在，就会出现「身份时有时无」。

做法：每个会话第一轮重新读一次；读不到就按无身份分支处理。另外，用同一个 `external_conversation_id` 重复创建会话会直接失败（`409 external_conversation_exists`），所以「复用会话」也不是补属性的手段，要重新创建并重新传 `metadata`。

### 坑 2：不要在 run 请求的 `metadata` 里传属性

`POST /api/v1/external/conversations/{id}/runs` 和 `POST /api/v1/agents/{agent_id}/conversations/{id}/runs` 的请求体也有 `metadata`，它会被写进 **run** metadata 的 `client_metadata`，但属性只从 **thread** metadata 读取。所以：

- 属性不会生效——这次 run 读到的是创建会话时的那份；
- 更糟的是幂等：run 请求的 `request_hash` 覆盖整个请求体（含 `metadata`）。在同一个 `Idempotency-Key` 下改动 `metadata`，哈希变化会被判为冲突，返回 `409`，`detail.code = "idempotency_conflict"`。

不带 `Idempotency-Key` 时不报错，属性依然无效——静默失效，排查成本更高。

做法：属性只在创建会话时传一次。run 的 `metadata` 只是随 run 记录持久化的附加信息，不要放身份属性。

### 坑 3：属性只注入一次，会话中途修改不会自动刷新

prompt 里的 `<conversation_attributes>` 是会话第一轮插进历史的一条消息，属于「冻结快照」：后续轮次复用历史里的旧值，不会重新渲染。当前的现状是：

- 对外接口（`/api/v1/external`、`/api/v1/agents/{agent_id}`）**没有** conversation 的 `PATCH` / `PUT` 端点（现有的是创建、查询、上传附件、运行、取消 run）；调用方想换属性只能新建会话。
- 平台内部线程接口 `PATCH /api/threads/{thread_id}` 会把 `metadata` 合并进 thread（`client_metadata` 不在服务端保留键里，可以更新）。但由于 worker 每次 run 都会重新从 thread metadata 计算属性快照，**工具**从下一次 run 起能读到新值，而 prompt 段仍是旧快照。

后果：会话中途换了人（例如坐席转接、设备换登录人），新旧值会同时存在——prompt 里是张三，工具返回李四，模型可能各信一半。

做法：需要换身份就新建会话；如果无法新建，skill 在读到工具值与 prompt 值不一致时，以**工具返回值**为准（它是当前服务端状态），并在回答里明确当前提问方。

---

## 依据代码

| 行为 | 位置 |
| --- | --- |
| 白名单与预算（32 键 / 64 字符键名 / 512 字符值 / 2 层嵌套 / 16 项 / 4096 字符） | `backend/packages/harness/deerflow/runtime/runs/worker.py`（`_bound_conversation_attributes_report`、`_bound_attribute_value`） |
| 从 thread metadata 的 `client_metadata` 读取，并强制覆盖运行上下文 | `backend/packages/harness/deerflow/runtime/runs/worker.py`（run 装配段、`_install_runtime_context`） |
| prompt 注入与固定说明、每会话一次 | `backend/packages/harness/deerflow/agents/middlewares/dynamic_context_middleware.py`（`_CONVERSATION_ATTRIBUTES_NOTE`、`_build_conversation_attributes_section`、`_inject`） |
| 只读工具 | `backend/packages/harness/deerflow/tools/builtins/conversation_attributes_tool.py`；注册于 `backend/packages/harness/deerflow/tools/tools.py`（`BUILTIN_TOOLS`） |
| `allowed-tools` 过滤 | `backend/packages/harness/deerflow/skills/tool_policy.py`、`backend/packages/harness/deerflow/agents/lead_agent/agent.py` |
| 创建会话写入 `client_metadata` | `backend/app/gateway/external/service.py`、`backend/app/gateway/routers/agent_public_api.py` |
| 幂等哈希覆盖整个 run 请求体、409 `idempotency_conflict` | `backend/app/gateway/routers/external.py`、`backend/app/gateway/routers/agent_public_api.py`（`_request_hash`、`_claim_run`） |
| thread metadata 可合并更新 | `backend/app/gateway/routers/threads.py`（`patch_thread`）、`backend/packages/harness/deerflow/persistence/thread_meta/base.py`（`update_metadata`） |
| 现有回归用例 | `backend/tests/test_conversation_attributes.py` |
