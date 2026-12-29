# 多租户 Agent 发布平台 — M3 飞书渠道部分代码复审与修复记录（合并版）

**合并日期：** 2026-12-28
**说明：** 本文由 M3 飞书渠道部分的历轮代码复审与修复报告合并而成，按轮次顺序完整保留每轮原文；重复的关联文档样板已上移到文首目录。

**关联文档：**

- 设计文档：[2026-07-12-multi-tenant-agent-publishing-design.md](./2026-07-12-multi-tenant-agent-publishing-design.md)
- 开发计划：[2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

## 目录

- <a href="#m3-r1"></a>第 1 轮复审
- <a href="#m3-r1-fix"></a>第 1 轮修复报告
- <a href="#m3-r2"></a>第 2 轮复审
- <a href="#m3-r2-fix"></a>第 2 轮修复报告
- <a href="#m3-r3"></a>第 3 轮复审
- <a href="#m3-r3-fix"></a>第 3 轮修复报告
- <a href="#m3-r4"></a>第 4 轮复审
- <a href="#m3-r4-fix"></a>第 4 轮修复报告
- <a href="#m3-r5"></a>第 5 轮复审
- <a href="#m3-r5-fix"></a>第 5 轮修复报告
- <a href="#m3-r6"></a>第 6 轮复审
- <a href="#m3-r6-fix"></a>第 6 轮修复报告
- <a href="#m3-r7"></a>第 7 轮复审
- <a href="#m3-r7-fix"></a>第 7 轮修复报告
- <a href="#m3-r8"></a>第 8 轮复审
- <a href="#m3-r8-fix"></a>第 8 轮修复报告
- <a href="#m3-r9"></a>第 9 轮复审
- <a href="#m3-r9-fix"></a>第 9 轮修复报告
- <a href="#m3-r10"></a>第 10 轮复审
- <a href="#m3-r10-fix"></a>第 10 轮修复报告
- <a href="#m3-r11"></a>第 11 轮复审
- <a href="#m3-r11-fix"></a>第 11 轮修复报告
- <a href="#m3-r12"></a>第 12 轮复审
- <a href="#m3-r13"></a>第 13 轮复审
- <a href="#m3-r13-fix"></a>第 13 轮修复报告
- <a href="#m3-r14"></a>第 14 轮复审
- <a href="#m3-r14-fix"></a>第 14 轮修复报告
- <a href="#m3-r15"></a>第 15 轮复审
- <a href="#m3-r15-fix"></a>第 15 轮修复报告
- <a href="#m3-r16"></a>第 16 轮复审
- <a href="#m3-r16-fix"></a>第 16 轮修复报告
- <a href="#m3-r17"></a>第 17 轮复审
- <a href="#m3-r17-fix"></a>第 17 轮修复报告
- <a href="#m3-r18"></a>第 18 轮复审
- <a href="#m3-r18-fix"></a>第 18 轮修复报告
- <a href="#m3-r19"></a>第 19 轮复审
- <a href="#m3-r19-fix"></a>第 19 轮修复报告
- <a href="#m3-r20"></a>第 20 轮复审
- <a href="#m3-r20-fix"></a>第 20 轮修复报告
- <a href="#m3-r21"></a>第 21 轮复审
- <a href="#m3-r21-fix"></a>第 21 轮修复报告
- <a href="#m3-r22"></a>第 22 轮复审
- <a href="#m3-r22-fix"></a>第 22 轮修复报告
- <a href="#m3-r23"></a>第 23 轮复审
- <a href="#m3-r23-fix"></a>第 23 轮修复报告
- <a href="#m3-r24"></a>第 24 轮复审
- <a href="#m3-r24-fix"></a>第 24 轮修复报告
- <a href="#m3-r25"></a>第 25 轮复审
- <a href="#m3-r25-fix"></a>第 25 轮修复报告
- <a href="#m3-r26"></a>第 26 轮复审
- <a href="#m3-r26-fix"></a>第 26 轮修复报告

<a id="m3-r1"></a>

## 第 1 轮复审

**状态：** Review Gate 未通过；当前 F3.1–F3.3 部分实现存在 4 项 Spec P1、2 项 Standards P1 和 1 项 Standards P2

**日期：** 2026-07-15

**固定点：** `2be6bdd6357ecd316edb344d66777ca06ef2a383`

**复审 HEAD：** `54e2fcd747aec84cfacbcee79b943e67afaccf6e`

**复审范围：** `git diff 2be6bdd6...HEAD`，即以下 3 个 M3 提交：

- `fb310f98` — Agent Channel 与加密 SecretStore
- `61426198` — 数据库驱动的 Feishu Supervisor
- `54e2fcd7` — 持久化会话映射与事件去重

**规格来源：**

- [多租户 Agent 发布平台开发计划](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md) F3.1–F3.3
- [多租户 Agent 发布平台设计](./2026-07-12-multi-tenant-agent-publishing-design.md) §6.2–§6.3、§7.6、§7.8–§7.9、§8.4、§10、§13、§18.5、§19–§20

用户说明本次只实现 M3 的部分功能，因此本复审不把尚未开始的整段 F3.4 当作缺陷；但已经声明实现的 F3.1–F3.3 必须满足各自的完整契约。

---

### 1. 结论

SecretStore、Agent Channel CRUD、Supervisor 基本骨架、事件去重表和会话映射仓储已经具备，聚焦测试与旧 Channel 回归也全部通过。不过，生产消息链路尚未把这些组件组合起来：动态 Feishu 事件进入 MessageBus 后仍由旧 `ChannelManager` 使用 JSON 映射并运行默认 Agent，新增 DB 映射没有生产消费者，也没有接入 Published-Agent Resolver 和 quota。与此同时，生产动态绑定没有实际校验 token/签名，`stop`/`restart` 不能终止真实 WebSocket 客户端，Supervisor 又会在连接真正建立前记录 healthy。

因此，当前测试通过只能证明组件级行为，不能证明 F3.3 的 `verify → dedup → binding → mapping → resolver → reserve → run` 主链路成立，也不能证明 F3.2 的动态生命周期成立。M3 Review Gate 当前应保持阻塞。

---

### 2. Spec 轴

#### [P1] M3-S1：绑定消息没有进入 DB 映射和 Published-Agent 执行链路

**证据：**

- `backend/app/gateway/deps.py:183` 仅把 `DbMappingStore` 放入 `app.state.channel_mapping_store`；生产代码没有读取该 state。
- `backend/app/channels/service.py:62-77` 仍固定用旧 `ChannelStore()` 构造 `ChannelManager`。
- `backend/app/channels/manager.py:756-810` 仍调用 JSON store 的 `get_thread_id()` / `set_thread_id()`，并通过旧路径创建 thread。
- `backend/app/channels/manager.py:612-658` 不读取 inbound metadata 中的 `binding_id` / `agent_id`，因此动态绑定仍解析为默认 assistant/session。
- `backend/app/channels/store.py:178-211` 的 `DbMappingStore` 接口也没有被 Manager 或其他生产分发器调用。

**对应规格：** 开发计划 F3.3 的持久化映射、并发一致性及固定执行顺序；设计 §7.8、§10。

**影响：**

- 多进程/多副本仍以进程本地 JSON 为会话事实来源，DB 唯一约束没有实际保护生产流量。
- 私聊 `(binding, chat, user)` 与群聊 `(binding, chat, topic)` 的隔离规则没有实际生效。
- 绑定到指定 Published Agent 的机器人可能运行默认 Agent。
- 事件没有经过 F2.1 Resolver、F2.5 quota reserve 和 Published runtime policy。
- 现有去重测试只证明同一事件进入 bus 一次，没有锁定“dedup 必须先于 reserve”的规范顺序。

**修复要求：** 增加 binding-aware 的生产分发分支，将 DB mapping、稳定 Agent 解析、Published-Agent Resolver、quota reserve 与 Run 串成一条受测链路；不得仅把仓储挂到 `app.state`。端到端测试必须同时断言目标 Agent、DB thread 映射、调用顺序、重复事件只产生一个 Run/一次计费。

#### [P1] M3-S2：生产动态绑定没有实际启用 token/签名校验

**证据：**

- `backend/app/channels/feishu.py:128` 对动态绑定默认构造 `FeishuEventVerifier()`，默认 verification token 为空。
- `backend/app/channels/feishu.py:43-49` 在 token 为空时完全跳过 token 比对，只检查 event id 与时间戳。
- `backend/app/channels/supervisor.py:54-72,165-173` 只向 `FeishuChannel` 传递 `app_id`、`app_secret`、`binding_id` 和 `agent_id`，没有传递 verification token、encrypt key 或等价签名材料。
- `backend/app/channels/feishu.py:244-250` 因而使用两个空值构建 SDK dispatcher。
- `backend/tests/test_feishu_event_dedup.py:85-100` 的“无效签名”测试只是注入恒定返回 `False` 的 lambda，没有覆盖生产 verifier 和 Supervisor 接线。

**对应规格：** 开发计划 F3.3“事件签名校验、重放时间戳拒绝”；设计 §6.3、§10 第 2 步、§18.5。

**影响：** 当前应用层只能拒绝缺失 event id 或过期时间戳，不能证明伪造/篡改事件会在 dedup、quota 和 Run 之前被拒绝。

**修复要求：** 明确动态 WebSocket 绑定使用的 Feishu 验签机制，把所需校验材料纳入加密 SecretStore 载荷并安全传入生产 channel；增加通过真实生产构造路径执行的合法、token/签名篡改、过期重放测试，不能以注入恒假 verifier 代替验签测试。

#### [P1] M3-S3：`stop` / `restart` 没有停止真实 Feishu WebSocket 客户端

**证据：**

- `backend/app/channels/feishu.py:252-259` 把 `ws_client` 保存在 `_run_ws()` 的局部变量中，并阻塞于 SDK `start()`。
- `backend/app/channels/feishu.py:264-275` 的 `stop()` 只修改 `_running`、取消 DeerFlow 本地 task 并执行 `thread.join(timeout=5)`；它没有保存或关闭 SDK connection/event loop。
- join 超时后，代码直接清空 `_thread` 引用并记录 stopped。
- `backend/app/channels/supervisor.py:231-274` 随后会把绑定标记为 inactive，或在 restart 时创建新实例。

**对应规格：** 开发计划 F3.2 的 stop/restart/delete API 契约、Supervisor 隔离生命周期与动态启停验收；设计 §6.3、§18.5。

**影响：** 停用或删除后的旧连接仍可能继续接收事件；restart/凭据轮换可能同时留下旧、新连接，造成重复消费、错误凭据继续生效和绑定隔离失效。

**修复要求：** 持有可终止的 SDK client/connection/event-loop 句柄，显式关闭连接并等待线程确认退出；只有确认停止后才从 registry 移除、更新 inactive 或启动替代实例。用阻塞式 fake 或真实 SDK seam 断言 stop 后线程/连接已经结束，restart 不存在双连接窗口。

#### [P1] M3-S4：Supervisor 在 WebSocket 尚未连接时就记录 healthy

**证据：**

- `backend/app/channels/feishu.py:201-218` 在启动后台线程前设置 `_running=True`，随后立即返回。
- `backend/app/channels/supervisor.py:173-188` 只检查该布尔值就持久化 `health=healthy`。
- 后续 WebSocket 鉴权、网络连接或线程退出异常只在 `_run_ws()` 中记日志，没有回传 Supervisor 或更新数据库健康态。
- `backend/tests/test_feishu_supervisor.py:104-118` 使用在 `start()` 内同步抛错的 fake，未覆盖真实 channel 的异步连接失败。

**对应规格：** 开发计划 F3.2“启动失败标记 unhealthy 且不影响其他 binding”及 Supervisor health 验收；设计 §6.3、§8.4、§18.5。

**影响：** 错误凭据、连接失败或线程立即退出时，start API 和数据库仍显示 healthy/running；运维和 owner API 会收到错误状态。

**修复要求：** 为 channel start 增加 ready/error 握手或 future，在真实连接成功后才记录 healthy；线程退出或重连失败必须回调 Supervisor，按 binding 更新 unhealthy，且不得影响其他 binding。补充“后台线程在 start 返回后失败”的回归测试。

---

### 3. Standards 轴

#### [P1] M3-T1：Channel Mapping 仓储不满足 owner-scope 硬约束

`backend/packages/harness/deerflow/persistence/channel_mapping/sql.py:55-129` 的 `get_or_create_thread()` 接受任意 `binding_id` / `agent_id`，既没有 `owner_user_id`，也不校验 binding → Agent → owner 关系；首次写入完全信任调用方。`list_mappings(binding_id=None)` 还可以枚举所有租户的 mapping 和内部 thread id。

这违反 `backend/CLAUDE.md:267` 的“所有 repository 方法必须 tenant/owner scoped”不变量。错误的内部调用方可以污染其他 binding 的映射，使合法流量后续触发 `MappingScopeConflictError`；导出的全局 list 入口也泄露跨 owner 会话元数据。

**修复要求：** owner 管理路径必须 join `agent_channels` / `published_agents` 验证 owner；可信 inbound 系统路径必须使用与 Supervisor 类似的不可伪造显式 system scope，并在仓储层校验 binding 与 agent 的稳定关系。移除无 scope 的全局 list 路径。

#### [P1] M3-T2：新架构和必需配置没有同步到 README / CLAUDE

M3 新增了 owner API、迁移、DB mapping、Supervisor 和必需的 `DEER_FLOW_SECRET_STORE_KEY`，但本轮 diff 没有修改 `backend/README.md` 或 `backend/CLAUDE.md`。当前 `backend/CLAUDE.md:493-525` 仍只描述 config.yaml + JSON mapping 的 legacy channel；`backend/README.md:183-187` 也只描述旧 Feishu 流程。

这违反 `backend/CLAUDE.md:70-76` 的关键文档同步规则，也违反开发计划 M3 Review Gate“更新 backend/CLAUDE.md 的 IM Channels 说明”。当前缺少 key 生成/配置、secret-store 位置、数据库生命周期、owner routes、legacy 兼容、迁移和故障诊断说明；而缺少 key 时 `backend/app/gateway/app.py:269-295` 会仅以 warning 静默禁用 DB Supervisor。

**修复要求：** 修复实现时同步 README 与 CLAUDE，写清部署配置、API、生命周期、兼容路径、迁移、健康诊断和聚焦测试命令。

#### [P2] M3-T3：新增公共操作缺少完整 docstring / 类型注解

`backend/app/channels/feishu.py:666`、`backend/app/channels/supervisor.py:114-310`、`backend/app/gateway/routers/published_agent_channels.py:133-266`、`backend/packages/harness/deerflow/persistence/agent_channel/sql.py:45-225` 和 `backend/packages/harness/deerflow/persistence/channel_mapping/sql.py:55-176` 的多项公共方法/路由没有 docstring；`_prepare_inbound(..., inbound, ...)` 与 `_owned_query(...)` 等签名缺少完整参数/返回类型。

这违反 `backend/CONTRIBUTING.md:144-151` 的类型注解和公共 API 文档要求。

**修复要求：** 为公共 repository、Supervisor lifecycle 和 route handler 补充 docstring，明确 owner/system scope、状态副作用、SecretStore 约束和并发语义；补齐具体类型，不使用无边界的隐式 `Any`。

本轮没有发现需要单列的 Fowler smell blocker；Ruff 已覆盖的格式问题未重复列为 finding。

---

### 4. 验证记录

```text
M3 focused + legacy IM Channel regression: 139 passed
ruff check --no-cache（24 个 M3 Python 文件）: All checks passed
ruff format --check --no-cache（24 个 M3 Python 文件）: 24 files already formatted
git diff --check 2be6bdd6...HEAD: passed
Alembic heads: 2026_07_14_channel_mappings (head)
Alembic fresh in-memory SQLite upgrade-to-head: passed
```

第一次在 Windows sandbox 内运行 pytest 时，28 个依赖 `tmp_path` 的用例因系统 Temp ACL 在 setup 阶段报 `PermissionError`，其余 111 个用例通过。使用获批的工作区专用 `--basetemp` 重跑后为 `139 passed`，因此这些 setup error 不计为代码失败；测试临时目录已清理。

本轮没有执行真实 Feishu app 的 live WebSocket smoke，也没有执行 PostgreSQL 并发门禁。两项仍属于 M3 Review Gate 的部署验证要求，且不能替代上述生产链路修复。

---

### 5. 关闭 Review Gate 所需的最小回归

1. 生产构造路径的合法签名、篡改签名/token、过期时间戳测试；失败事件不得触发 dedup claim、quota 或 Run。
2. 完整顺序测试：`verify → dedup → binding → DB mapping → PublishedAgentResolver → quota reserve → Run`。
3. 同一 `(binding_id, event_id)` 并发重放只产生一个 Run 和一条 usage；不同 binding 的相同 event id 互不影响。
4. 私聊 `(binding, chat, user)`、群聊 `(binding, chat, topic)` 在 SQLite 与 PostgreSQL 下并发 get-or-create 都只得到一个稳定 thread，且不跨 owner/Agent。
5. 两个 binding 并行运行时，stop/delete 一个不会影响另一个；被停止连接确认退出，不再接收事件。
6. restart/凭据轮换只保留一个新实例，旧实例连接已关闭；异步连接失败会把该 binding 标记 unhealthy。
7. 动态 binding 的 inbound 必须运行其稳定绑定的 Published Agent，并受 Release Resolver、runtime policy 和 quota 约束；不得回落到默认 Agent。
8. legacy `config.yaml` Channel 回归继续全绿；DB Supervisor 缺 key/单 binding 失败不得影响 legacy Channel 和 Agent 发布主流程。
9. README、CLAUDE 和部署示例完成同步，并执行一次真实 Feishu app add/test/start/message/stop smoke。

---

### 6. Review Gate 判定

在 M3-S1 至 M3-S4、M3-T1 至 M3-T2 关闭，并补齐第 5 节对应回归之前，不应把组件级 `139 passed` 解释为 F3.1–F3.3 已完成，也不应进入 M3 Review Gate 通过状态。

<a id="m3-r1-fix"></a>

## 第 1 轮修复报告

**状态：** 本轮代码复审中的 4 项 Spec P1、2 项 Standards P1 和 1 项 Standards P2 已完成代码侧修复；本地聚焦门禁通过。真实双 Feishu App smoke 与 PostgreSQL 并发门禁仍需部署环境确认，因此不以本文替代最终 M3 Review Gate。

**日期：** 2026-07-15

**修复范围：** M3-S1–M3-S4、M3-T1–M3-T3，以及复审第 5 节中可在本地自动化验证的回归项。

---

### 1. 结果概述

动态 Feishu 绑定现在形成独立于 legacy `config.yaml` Channel 的生产链路：

```text
authenticated WebSocket
  → event token / timestamp verification
  → durable (binding_id, event_id) claim
  → MessageBus
  → binding/Agent-validated DB conversation mapping
  → PublishedAgentResolver(source="feishu")
  → quota reserve
  → memory-free Gateway Published Run
  → terminal usage settlement
  → safe outbound response
```

动态绑定不会读取 legacy JSON mapping，不会选择默认 Agent，也不会让 `/memory`、`/models`、`/new` 等文本进入 legacy 命令路径。相同绑定事件的并发重放在 quota reserve 之前被数据库唯一约束拦截；成功、失败、取消和超时均沿用 Published Run 的安全终态与用量模型。

---

### 2. Finding 关闭记录

| Finding | 修复结果 | 主要落点 | 回归证据 |
|---|---|---|---|
| M3-S1 生产消息未接 Published 链路 | 增加 binding-aware dispatcher、DB mapping、Resolver、quota、Gateway Run executor 与 usage settlement；绑定命令同样禁止回落 legacy | `app/channels/published_runtime.py`、`manager.py`、`service.py`、`gateway/app.py` | `test_feishu_published_run_flow.py` 覆盖完整顺序、目标 Agent、DB thread、重复事件单 Run/usage、命令隔离、不可用/超限/超时和真实 Gateway Run seam |
| M3-S2 动态绑定无 token/签名材料 | SecretStore 改存版本化完整凭据包：`app_secret + verification_token + encrypt_key`；Supervisor 解密后传入生产 Channel；应用入口比较 token 并拒绝过期事件 | `publishing/feishu_credentials.py`、`published_agent_channels.py`、`supervisor.py`、`feishu.py` | `test_agent_channels_router.py`、`test_feishu_event_dedup.py` |
| M3-S3 stop/restart 未终止 SDK WS | 增加可终止 `_LarkWebSocketSession`，持有 event loop/client/session 句柄，显式 disconnect，等待 session 与 worker thread 确认退出后才移除 registry 或创建替代实例 | `app/channels/feishu.py`、`supervisor.py` | `test_feishu_websocket_lifecycle.py`、`test_feishu_supervisor.py` |
| M3-S4 未 ready 即 healthy、晚到错误丢失 | `start()` 等待 ready/error 握手；SDK receive task 显式观察 late failure；runtime callback 按 binding 持久化 unhealthy；generation token 忽略旧实例的迟到错误 | `app/channels/feishu.py`、`supervisor.py` | ready 前不返回、同步失败、ready 后失败、peer 隔离、stale generation 测试 |
| M3-T1 mapping 无 owner 硬约束 | trusted ingress 必须传不可伪造 system-scope sentinel，并在写入前验证 binding → Agent；owner list 强制 `binding_id + owner_user_id` join，不再提供全局枚举 | `persistence/channel_mapping/sql.py`、`app/channels/store.py` | `test_channel_mapping_store.py` 覆盖 forged scope、跨 owner list、跨 Agent 冲突及并发 get-or-create |
| M3-T2 README/CLAUDE 未同步 | 增加 key 生成、secret-store 路径、Owner API、生命周期、消息顺序、legacy 兼容、迁移、健康诊断和测试命令；补充 `.env.example` | `backend/README.md`、`backend/CLAUDE.md`、`.env.example` | 文档与当前生产接线一致 |
| M3-T3 docstring/type 不完整 | 补齐 repository、Supervisor lifecycle、route handler、Feishu ingress 和 Published runtime 的 docstring/具体类型；移除 review 指出的隐式 inbound `Any` | 相关 Python 模块 | Ruff、format、compileall 全部通过 |

#### 2.1 WebSocket 校验机制说明

Feishu 长连接通过 `app_id/app_secret` 建立已认证 WebSocket。当前 `lark-oapi` 的长连接实现会使用 `EventDispatcherHandler.do_without_validation()`，WebSocket 帧没有 HTTP callback 的 timestamp/nonce/signature headers；因此动态绑定不能声称执行了 HTTP 回调签名校验。生产入口现在显式校验事件 header 中的 `verification_token`、稳定 `event_id` 和 5 分钟时间窗，并在 durable dedup、quota 与 Run 之前失败关闭。`encrypt_key` 仍作为完整 Feishu 配置材料加密保存并传入 SDK dispatcher。

#### 2.2 生命周期不变量

- healthy 只表示该实例完成了 WebSocket ready 握手。
- stop/delete 只有在 SDK session 和 worker thread 确认退出后才持久化 inactive 或删除绑定。
- restart/凭据轮换先停止旧实例，再创建新实例；不存在两个活连接的切换窗口。
- late connection failure 只移除并标记对应 binding；其他 binding 不受影响。
- 每次启动拥有独立 generation token，旧实例迟到的 callback 不能污染替代实例。
- 缺少 durable event repository 的动态绑定拒绝启动。

#### 2.3 owner/system scope 不变量

- Owner 管理 API 的每次读写都通过 `published_agents.owner_user_id` 限定。
- Supervisor 跨 owner 扫描只能使用 `SYSTEM_CHANNEL_SUPERVISOR_SCOPE`。
- Inbound mapping 只能使用 `SYSTEM_CHANNEL_MAPPING_SCOPE`，且 repository 仍查询 `agent_channels` 验证稳定 binding → Agent 关系。
- Mapping owner list 必须同时提供 `binding_id` 与 `owner_user_id`；跨 owner 返回空列表，不暴露内部 thread id。

---

### 3. 部署与兼容结果

- 数据库仅保存 opaque `secret_ref`；完整凭据 JSON 在 `${DEER_FLOW_HOME:-.deer-flow}/secret-store/feishu/` 中使用 Fernet 加密。
- 必需部署变量为 `DEER_FLOW_SECRET_STORE_KEY`。缺失或无效时，只禁用数据库 Feishu Supervisor；Published-Agent 控制面/运行时与 legacy `config.yaml` Channel 继续可用。
- Gateway 启动时自动应用 `2026_07_14_agent_channels → 2026_07_14_channel_mappings`。
- legacy Slack/Telegram/DingTalk/Feishu 继续使用原有 config 与 JSON mapping；只有携带 Supervisor 可信 binding metadata 的消息进入 Published 分支。
- 第一版仍按开发计划采用单实例 Supervisor；多副本 binding lease 不在本轮范围内。

---

### 4. 本地验证记录

#### 4.1 M3 聚焦 + legacy IM 回归

```text
156 passed, 5 warnings
```

覆盖：

```text
test_secret_store.py
test_agent_channel_repo.py
test_agent_channels_router.py
test_feishu_supervisor.py
test_channel_mapping_store.py
test_feishu_event_dedup.py
test_feishu_websocket_lifecycle.py
test_feishu_published_run_flow.py
test_channels.py
test_feishu_parser.py
test_harness_boundary.py
test_published_agents_app_wiring.py
```

5 条 warning 均来自现有第三方依赖的 deprecation/pending-deprecation 提示，不是测试失败。

#### 4.2 静态与迁移检查

```text
ruff check --no-cache（19 个相关 Python 文件）: All checks passed
ruff format --check --no-cache: 19 files already formatted
python -m compileall: passed
Alembic heads: 2026_07_14_channel_mappings (head)
git diff --check: passed
```

---

### 5. 仍需部署环境完成的门禁

以下两项无法由本地 fake/SQLite 回归替代，仍应在最终 M3 Review Gate 前执行：

1. **真实 Feishu smoke：** 两个 Published Agent 各绑定一个真实 Feishu App，执行 add/test/start、私聊/群聊/话题消息、停用其一验证另一个存活、凭据轮换、restart、stop，并确认旧连接不再收事件。
2. **PostgreSQL 并发门禁：** 对同一 p2p/group/topic mapping 和同一 `(binding_id, event_id)` 做跨连接并发竞争，确认稳定单 thread、单 Run、单 usage；相同 event id 的不同 binding 相互独立。

完成上述部署验证并通过后，才可把本报告的“代码侧关闭”升级为最终 M3 Review Gate 通过。

<a id="m3-r2"></a>

## 第 2 轮复审

> 复审日期：2026-07-15
> 复审状态：已复审，待修复
> 关联开发计划：`docs/superpowers/plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md`
> 关联设计规范：`docs/superpowers/specs/2026-07-12-multi-tenant-agent-publishing-design.md`
> 上游运行时规范：`docs/superpowers/specs/2026-07-14-m2-published-runtime-agent-api-impl-spec.md`
> 第一轮复审：`docs/superpowers/specs/2026-07-15-m3-feishu-channel-partial-code-review.md`
> 修复报告：`docs/superpowers/specs/2026-07-15-m3-feishu-channel-partial-review-fix-report.md`

---

### 1. 复审范围

- 复审分支：`codex/m3-feishu-supervisor`
- 固定比较点：`54e2fcd747aec84cfacbcee79b943e67afaccf6e`
- 本轮复审 HEAD：`720d9af94e4c79685391ea3618e338ed9e487126`
- 本轮修复提交：`720d9af9 fix(m3): address Feishu channel review findings`
- 复审方式：按 Spec 轴与 Standards 轴分别检查，不合并或重排两个轴的严重级别。
- 工作区中未提交的 `config.yaml`、前端文件、临时目录及图片不属于本轮修复提交，未纳入结论。

---

### 2. 复审结论

第一轮指出的主问题已经有实质修复：动态 binding 消息已进入 DB mapping、Published-Agent Resolver、quota reservation 与 Gateway Run 链路；Feishu 凭据已包含 verification token；Supervisor 已增加 ready/failure/stop 生命周期握手；mapping 读写已引入 system scope；README 与 CLAUDE 已同步。

但第二轮仍发现以下未关闭问题：

- **Spec 轴：3 个 P1**
  - 多 binding 的真实 `lark-oapi` 客户端仍共享并覆盖模块级 event loop。
  - dispatcher 被外部取消时，后台 Run 可继续执行，但其 quota reservation 已被释放。
  - 动态 binding 路径仍未实现 F3.4 要求的流式卡片与附件处理。
- **Standards 轴：1 个 P1、1 个 P2**
  - event dedup claim 仍是无 system scope、无 binding 校验的跨 owner 入口。
  - 新增公共 runtime Protocol 仍缺少规范要求的 docstring。

上述 P1 均位于已经启用的生产动态 binding 路径，不只是尚未开始的后续功能。因此本轮不能关闭 M3 Review Gate。

**结论：Ready to merge：No。**

---

### 3. 已确认修复

- **M3-S1 的正常文本主链路已接通**：消息按 `binding_id` 获取稳定 thread，经 Published-Agent Resolver 解析 release，执行输入校验、配额预占、Gateway Run 和终态结算。
- **M3-S2 的 verification token 已落入加密凭据 bundle**：创建、轮换与 Supervisor 解密启动路径已统一使用版本化凭据格式。
- **M3-S3 的单 binding 停止语义已增强**：WebSocket session 暴露 stop，Supervisor 通过 generation token、ready handshake 与 worker join 避免旧实例回写状态。
- **M3-S4 的过早 healthy 已修复**：绑定只有在连接 ready 后才进入 running，连接后失败会反馈 Supervisor。
- **M3-T1 的 mapping 主仓储已增加边界保护**：`get_or_create_thread()` 与跨 owner 列表入口要求不可伪造的 `SYSTEM_CHANNEL_MAPPING_SCOPE`，并验证 binding 与 Agent 的稳定归属。
- **M3-T2 文档同步已完成**：README、CLAUDE 与 `.env.example` 已补充动态 binding、SecretStore、兼容路径和运维说明。
- **M3-T3 大部分公共操作已补齐类型与说明**：本轮只剩第 5.2 节列出的新增 Protocol 文档缺口。

---

### 4. Spec 轴：仍需修复的问题

#### 4.1 [P1] M3-RS1：多 binding 的真实 SDK event loop 会互相覆盖

**位置**

- `backend/app/channels/feishu.py:145-159`
- `backend/tests/test_feishu_websocket_lifecycle.py`
- `backend/tests/test_feishu_supervisor.py`

**问题**

`_LarkWebSocketSession.run()` 为每个 binding 在线程内创建独立 event loop，但随后把它写入 `lark_oapi.ws.client.loop`：

```python
loop = asyncio.new_event_loop()
ws_client_module.loop = loop
```

当前 lockfile 解析到的 `lark-oapi 1.5.5` 在连接、重连、ping、receive 和 message handler 创建任务时都会继续读取这个模块级全局 `loop`。第二个 binding 启动后会覆盖第一个 binding 写入的 loop；第一个客户端后续收到消息时，可能从自己的 worker 线程向第二个 binding 的 loop 创建任务，引发跨线程投递、事件丢失或连接异常。

现有生命周期测试均通过注入 fake session 验证 Supervisor 状态机，没有让两个真实 `_LarkWebSocketSession` 同时运行，因此 156 个聚焦测试通过不能证明该场景安全。

**违反规范**

- F3.2 要求按 binding 独立启动、停止、重启并做到故障隔离。
- M3 测试场景要求两个 binding 同时 running。
- M3 Gate 要求使用两个真实 Feishu 应用完成并行冒烟。

**建议修复**

1. 不要让每个 binding 的线程覆盖 SDK 模块级 loop。
2. 若 SDK 只能使用一个全局 loop，由 Supervisor 管理一个专用 SDK event-loop 线程，并把所有 Client 调度到该线程；或者封装/替换 SDK，使 loop 成为 client 实例状态。
3. 增加两个真实 `_LarkWebSocketSession` 并发启动、双向收消息、停止其中一个且另一个继续工作的适配器级测试。

---

#### 4.2 [P1] M3-RS2：dispatcher 外部取消后，Run 继续执行但 quota reservation 被释放

**位置**

- `backend/app/channels/published_runtime.py:237-250`
- `backend/app/channels/published_runtime.py:363-387`
- `backend/packages/harness/deerflow/persistence/agent_usage/sql.py:427-444`

**问题**

Gateway executor 使用 `asyncio.shield(record.task)` 等待后台 Run。dispatcher 自身收到取消时，`record.task` 不会被取消，`execute()` 在确认当前 task 正在 cancelling 后直接重新抛出 `CancelledError`。外层 `PublishedChannelRuntime.run()` 捕获所有 `BaseException` 并调用 `quota.release()`。

这时 reservation 已携带预分配的 `run_id`，而 `release_reservation()` 只校验 `status == "pending"`，没有限制 `run_id IS NULL`。结果是：

1. Gateway Run 仍在后台执行并可能实际消耗 token；
2. reservation 立即变为 `released`，并发额度提前腾出；
3. durable recovery 只扫描 `pending` 且 Run-bound 的 reservation，无法再结算这条记录；
4. 最终形成未计费 Run，并破坏 usage/audit exactly-once 语义。

**违反规范**

- F3.4 要求取消、失败和成功都必须完成一致的用量结算。
- 设计规范的 quota/recovery 约束要求 reservation 与 Run 持久绑定，终态只能结算或在确认 Run 未启动时释放。

**建议修复**

1. 区分“Run 尚未创建”和“Run 已启动后的 dispatcher 取消”。
2. Run 已启动时，先请求 RunManager 取消并等待终态，再按真实终态结算；如果当前进程不能等待完成，应保留 Run-bound reservation 为 `pending`，交给 durable recovery。
3. repository 层禁止普通 release 把仍绑定有效 Run 的 pending reservation 改为 released，或提供带明确前置条件的 pre-start release 操作。
4. 增加测试：Run 启动后取消 dispatcher，断言 reservation 不会提前释放，后台 Run 最终只产生一次 settlement。

---

#### 4.3 [P1] M3-RS3：动态 binding 只返回最终纯文本，流式卡片与附件仍被丢弃

**位置**

- `backend/app/channels/published_runtime.py:347-410`
- `backend/app/channels/manager.py:908-936`

**问题**

动态 runtime 虽然在 `RunCreateRequest` 中声明了 `stream_mode`，但实现只等待 `record.task` 完成，然后读取 `record.last_ai_message`。它没有消费 stream event，也没有从终态 values 中提取 `artifacts` / `attachments`。

`_handle_published_chat()` 随后只构造最终文本 OutboundMessage。入站执行同样只传递 `message.text`，没有下载或注入 `InboundMessage.files`。因此动态 binding 已被路由到新 runtime 后：

- 用户看不到 F3.4 要求的流式卡片更新；
- Agent 生成的附件不会交付到 Feishu；
- 用户发送给 Agent 的文件也不会进入 Run。

这不是 legacy 路径的能力缺口；legacy `_handle_chat()` 已有 stream、artifact 与 attachment 处理，而动态 binding 的新路径绕开了这些逻辑。

**违反规范**

- F3.4 要求“流式卡片 / 最终响应”以及附件处理。
- 设计规范运行链路要求发布最终响应或附件，并在 channel adapter 中处理流式/最终投递。

**建议修复**

1. 为 PublishedChannelRuntime 增加受控的 stream event 消费与 channel progress 回调，复用现有节流和卡片更新语义。
2. 从 Run values/terminal record 提取 artifact 与 attachment，填入动态路径的 OutboundMessage。
3. 明确定义入站 Feishu 文件的下载、大小限制、内容类型校验和 Run input 表达。
4. 增加流式增量、最终附件和入站文件三类端到端测试；在这些能力完成前，不应把动态路径标记为完成 F3.4。

---

### 5. Standards 轴：仍需修复的问题

#### 5.1 [P1] M3-RT1：event claim 仍缺少 system scope 和 binding 校验

**位置**

- `backend/packages/harness/deerflow/persistence/channel_mapping/sql.py:184-215`
- `backend/app/channels/feishu.py:28`

**问题**

`ChannelMappingRepository` 的跨 owner mapping 操作已经要求 `SYSTEM_CHANNEL_MAPPING_SCOPE`，但同一模块导出的 `ChannelEventRepository.claim(binding_id, event_id)` 仍只接受两个可调用方提供的字符串。它既不要求不可伪造的 system scope，也不验证 binding 是否存在、是否属于预期动态入口。

因此任意内部调用方都可以替其他 binding 预占 event id，造成合法消息被当作重复事件丢弃；该入口也与本轮新增的 owner/system-scope 架构约束不一致。

**违反规范**

- `backend/CLAUDE.md` 要求所有 repository 查询 owner-scoped；确需跨 owner 的 Supervisor / inbound path 必须持有不可伪造的 system scope。
- F3.3 要求 event dedup 在多进程下保持一致，但不能把调用方提供的租户标识直接提升为可信边界。

**建议修复**

1. `claim()` 要求同一个 `SYSTEM_CHANNEL_MAPPING_SCOPE`（或专用的 event-claim sentinel）。
2. 在 repository 内确认 binding 是有效的持久化 channel binding，再写入 dedup 记录。
3. 增加无 scope、伪造 scope、未知 binding、跨 binding event id 和正常并发 claim 测试。

---

#### 5.2 [P2] M3-RT2：新增公共 runtime Protocol 缺少 docstring

**位置**

- `backend/app/channels/published_runtime.py:52-112`

**问题**

新增并导出的 `MappingStoreLike`、`ResolverLike`、`QuotaLedgerLike`、`PublishedRunExecutor` 及其公共方法没有 docstring。它们承载稳定映射、owner context、reservation 生命周期和 Run 结算等关键契约，仅靠类型签名不足以说明调用顺序、副作用和异常语义。

**违反规范**

- `backend/CONTRIBUTING.md` 要求公共函数、类和方法使用 Google 风格 docstring，并完整提供类型注解。

**建议修复**

补充 class/method docstring，至少说明 owner/system scope、幂等键、reservation 的 acquire/release/settle 不变量、异常类型以及 executor 取消后的责任边界。

---

### 6. 验证记录

#### 6.1 聚焦回归

执行：

```text
pytest tests/test_secret_store.py
       tests/test_agent_channel_repo.py
       tests/test_agent_channels_router.py
       tests/test_feishu_supervisor.py
       tests/test_channel_mapping_store.py
       tests/test_feishu_event_dedup.py
       tests/test_feishu_websocket_lifecycle.py
       tests/test_feishu_published_run_flow.py
       tests/test_channels.py
       tests/test_feishu_parser.py
       tests/test_harness_boundary.py
       tests/test_published_agents_app_wiring.py -q
```

结果：`156 passed, 5 warnings`。

#### 6.2 静态检查

- `ruff check --no-cache`：通过。
- `ruff format --check --no-cache`：`19 files already formatted`。
- `git diff --check 54e2fcd7..HEAD`：通过。

#### 6.3 迁移检查

- `alembic heads`：单一 head，`2026_07_14_channel_mappings`。
- 全新内存 SQLite `upgrade head`：通过。

#### 6.4 尚未完成的环境门禁

- 未在本轮本地复审中执行真实 PostgreSQL 全新升级与历史升级。
- 未使用两个真实 Feishu 应用完成并行连接、收发、停启和故障隔离冒烟。
- 未执行覆盖动态 binding 的流式卡片、入站文件和出站附件端到端验证。

这些环境门禁与上述代码 findings 相互独立；即使环境门禁通过，也不能关闭第 4、5 节的问题。

---

### 7. 建议修复顺序

1. 修复 Run 外部取消后的 reservation / settlement 一致性，并补 durable recovery 回归。
2. 重构真实 `lark-oapi` 多 binding event-loop 所有权，补双实例适配器测试。
3. 完成动态 binding 的 stream、artifact、attachment 与入站文件链路。
4. 为 event claim 增加不可伪造 scope 与 binding 校验。
5. 补齐公共 Protocol docstring。
6. 重跑本轮 156 个聚焦测试、全量 backend 测试、真实 PostgreSQL 迁移和两个真实 Feishu 应用 Gate。

---

### 8. 最终复审结论

**Ready to merge：No**

本轮修复已经关闭第一轮多数直接问题，但动态 binding 的多实例隔离、取消结算和 F3.4 输出能力仍存在 P1 缺口，event claim 的 system-scope 边界也未闭合。修复以上问题并完成真实 PostgreSQL / 双 Feishu 应用门禁后，再进行下一轮复审。

<a id="m3-r2-fix"></a>

## 第 2 轮修复报告

**日期：** 2026-07-15
**关联复审：** [2026-07-15-m3-feishu-channel-partial-code-rereview.md](#m3-r2)
**状态：** 第二轮复审列出的 4 项 P1 与 1 项 P2 已完成代码侧修复，M3 聚焦回归、静态检查和全新 SQLite 迁移门禁通过。全 backend 测试仍有与本轮聚焦路径无直接关系的既有/环境失败，真实 PostgreSQL 与双 Feishu App 验证仍属于部署环境门禁，因此本报告不宣称最终 M3 Review Gate 已关闭。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| M3-RS1 多 binding 覆盖 SDK 全局 loop | 已修复 | 增加进程级 `_LarkSdkRuntime`，只设置一次 `lark_oapi.ws.client.loop`；所有 Client 调度到同一专用线程，每个 session 仅跟踪和停止自己的连接、receive/ping task | 两个真实 `_LarkWebSocketSession` 同时启动、双向收消息、停止一个后另一个继续工作 |
| M3-RS2 dispatcher 取消提前释放 Run-bound reservation | 已修复 | started Run 收到 dispatcher 取消后先调用 RunManager cancel 并 join，再按真实终态结算；无法确认 join 时抛出 `PublishedRunDetachedError` 并保留 pending；普通 release 仅允许 `run_id IS NULL`，新增精确 `release_unstarted(reservation, owner, run_id)` | started Run 取消后无 release、只写一次 cancelled usage；普通 release 无法释放 Run-bound reservation |
| M3-RS3 动态 binding 丢失流式与附件能力 | 已修复 | Gateway executor 消费 `StreamBridge` 的 `messages-tuple` / `values`，按既有 350ms 节流回调非终态文本；从最后一轮 values 提取 artifacts；Manager 复用附件解析/投递，并在 Run 前调用动态 Feishu Channel 下载入站文件 | 流式增量、最终附件、入站文件三条聚焦测试通过 |
| M3-RT1 event claim 无 system scope / binding 校验 | 已修复 | `claim()` 强制 `SYSTEM_CHANNEL_MAPPING_SCOPE`，写 dedup 前 join 校验持久化 Feishu binding；无 scope、伪造 scope、未知 binding 均拒绝 | 同 binding 并发仅一个 winner；相同 event id 的不同合法 binding 互不影响 |
| M3-RT2 公共 Protocol 无 docstring | 已修复 | 为 `MappingStoreLike`、`ResolverLike`、`QuotaLedgerLike`、`PublishedRunExecutor` 及其方法补充作用域、生命周期、异常和取消责任说明 | Ruff / format / compileall 静态门禁 |

---

### 2. 关键运行时不变量

#### 2.1 WebSocket 所有权

- `lark-oapi` 的模块级 loop 只指向一个进程拥有的专用 event loop。
- binding 拥有自己的 Client、连接、receive/ping task 与停止信号；单 binding 停止不会调用共享 loop 的 `stop()`。
- ChannelService 在所有静态与动态 Feishu Channel 退出后关闭共享 SDK runtime。

#### 2.2 Run 与配额结算

- 未绑定 Run 的 reservation 才能走普通 `release()`。
- 已预绑定但确认 Run 未创建时，只能使用 owner + 精确 run_id 的 `release_unstarted()`。
- Run 已启动后，dispatcher 负责 cancel/join 并返回真实终态，由 Runtime 写一次 settlement。
- 无法确认 Run 终止时保持 pending，让既有 durable recovery 接管，禁止提前返还并发和 token 额度。

#### 2.3 动态 Feishu 消息能力

- 入站文件在 DB conversation mapping 得到 thread_id 后、Resolver/输入大小校验/Run 之前下载并注入虚拟路径；SDK 入口只接受 image/file 资源，单文件最多读取 50 MiB，超限不落盘。
- 非终态文本通过 MessageBus 发布 `is_final=False`，复用 Feishu 同卡片更新语义。
- 最终 values 只提取最后一次用户消息之后的 `present_files`，继续执行 outputs 目录约束与附件解析，最终通过 `OutboundMessage.attachments` 交给 Feishu 上传。

#### 2.4 事件归属

- 验证 token / timestamp 后，dynamic ingress 使用不可伪造 system scope claim 事件。
- repository 在 dedup 插入前确认 binding 存在且 `channel_type == "feishu"`，未知 binding 不能抢占合法 event id。
- 唯一键仍为 `(binding_id, event_id)`；同一 binding 并发只有一个 winner，不同 binding 相互隔离。

---

### 3. 自动化验证

#### 3.1 通过的门禁

- M3 + legacy IM 完整聚焦集：`164 passed, 7 warnings`。
- 第二轮关键子集（事件归属、双 SDK session、取消结算、动态 Run）：`58 passed, 6 warnings`；入站大小限制、取消和双 session 追加定向验证：`3 passed, 6 warnings`。
- 全 backend Ruff：`All checks passed`（扫描无权限临时目录时输出 access warning，不影响检查结论）。
- 本轮 15 个 Python 文件：`ruff format --check --no-cache`，`15 files already formatted`。
- `python -m compileall app packages/harness/deerflow`：通过。
- `alembic heads`：单 head `2026_07_14_channel_mappings`。
- 第二个全新 SQLite 从空库 `upgrade head` 并查询 `alembic_version`：`2026_07_14_channel_mappings`。
- `git diff --check`：通过。

#### 3.2 全 backend 测试记录

执行 `pytest tests -q` 得到：

```text
4303 passed, 37 skipped, 64 failed, 22 warnings
```

因此全量门禁仍为非绿。本次失败包含 Windows symlink 权限、POSIX `dev-entrypoint.sh`、live 模型/本机 bash、旧迁移 head 断言，以及只在全套顺序中出现的全局状态串扰等；本轮复审列出的 164 项聚焦集单独执行全部通过。本报告保留该非绿事实，不把聚焦通过等同于全仓库通过，也没有扩大范围修改这些非本轮 finding。

---

### 4. 部署环境仍需执行的 Gate

以下验证需要真实凭据或外部数据库，不能由本地 fake/SQLite 回归替代：

1. 两个真实 Feishu App 并行连接、双向收发、停止/重启其中一个及另一绑定存活验证。
2. 动态 binding 的真实流式卡片、入站文件下载、出站图片/文件上传验证。
3. PostgreSQL fresh/history migration，以及跨连接并发 mapping/event claim/quota settlement 验证。

这些是部署门禁，不改变本报告对第二轮 review 代码 finding 的关闭结论；最终进入 M3 下一阶段前仍应完成并保存 smoke 证据。

<a id="m3-r3"></a>

## 第 3 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-15

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第二轮复审头：`720d9af94e4c79685391ea3618e338ed9e487126`
- 第三轮复审头：`5eb9a84751dc04010316ad4f12d6811210b012e2`
- 本轮修复提交：`5eb9a847 fix(m3): address Feishu rereview findings`
- 固定差异：`git diff 720d9af94e4c79685391ea3618e338ed9e487126...HEAD`
- 工作区中未提交的配置、前端文件、图片与既有临时目录不属于本轮提交，未纳入结论。
- 复审方式：Spec 轴与 Standards 轴分别检查，不合并或跨轴重排严重级别。

---

### 1. 复审结论

本轮修复已关闭第二轮 finding 的主要正常路径：event claim 已要求 system scope 并校验持久化 binding；公共 Published runtime Protocol 已补 docstring；两个 SDK session 不再互相覆盖模块级 loop；dispatcher 常规取消会 cancel/join Run 并结算；动态路径也已经具备基本的 stream、入站文件与最终 artifact 处理。

但是，第三轮复审仍发现：

- **Spec 轴：5 个 P1**
  - 共享 SDK loop 内执行同步且无 timeout 的连接请求，一个 binding 可阻塞全部 binding。
  - timeout cleanup 失败仍会把已启动 Run 当成 unstarted 释放。
  - 附件在 Resolver、入站限流与 quota reserve 前下载，且实际字节未计入有效输入限额。
  - stream consumer 同步等待 Feishu progress 网络投递，慢投递会丢失最终 values/artifacts。
  - 动态文件读写使用 ambient `default` 用户目录，而 Published Run 使用 Agent owner 目录。
- **Standards 轴：1 个 P2、1 个 P3 判断性 smell**
  - 新增的 repository/event Protocol 方法仍缺方法级 docstring。
  - event dedup Protocol 在两个 App 模块重复定义，形成 Duplicated Code / Shotgun Surgery 风险。

5 个 Spec P1 都位于已启用的动态 binding 路径，并有静态证据或定向复现，不能由现有 202 个聚焦测试通过抵消。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **第二轮 M3-RS1 的“每 binding 覆盖全局 loop”已关闭**：`_LarkSdkRuntime` 只设置一次 `lark_oapi.ws.client.loop`，两个 session 的连接与任务位于同一个进程级 loop。
- **第二轮 M3-RS2 的常规 dispatcher 取消已关闭**：已启动 Run 收到外层取消后会调用 RunManager cancel、等待 worker 并按 cancelled 终态结算；普通 `release()` 也已限制为 `run_id IS NULL`。
- **第二轮 M3-RS3 的基础能力已落地**：Gateway executor 会订阅 StreamBridge，Manager 会发布非终态消息、解析最后一轮 artifact，并调用动态 Feishu Channel 处理入站文件。
- **第二轮 M3-RT1 已关闭**：`ChannelEventRepository.claim()` 要求不可伪造的 `SYSTEM_CHANNEL_MAPPING_SCOPE`，并在插入 dedup 前验证持久化 Feishu binding。
- **第二轮 M3-RT2 已关闭**：`MappingStoreLike`、`ResolverLike`、`QuotaLedgerLike`、`PublishedRunExecutor` 及其关键方法已补充契约说明。
- **文档与测试同步有实质改善**：README、CLAUDE 和 M3 聚焦测试已覆盖本轮宣称的主要正常路径。

---

### 3. Spec 轴：仍需修复的问题

#### 3.1 [P1] 共享 SDK loop 内的同步连接请求会破坏 binding 故障隔离

**相关位置：**

- `backend/app/channels/feishu.py:248-287`
- `backend/tests/test_feishu_websocket_lifecycle.py`
- `backend/uv.lock:2121-2123`

**问题说明：**

`_LarkSdkRuntime` 把全部 Feishu Client 调度到同一个专用 event loop；`_LarkWebSocketSession._run_client()` 随后在该 loop 中直接执行：

```python
await client._connect()
```

当前 lockfile 使用 `lark-oapi 1.5.5`。该版本的 `_connect()` 会同步调用 `_get_conn_url()`，而 `_get_conn_url()` 内部使用没有 timeout 的 `requests.post(...)`。所以任一 binding 在启动、重启或网络异常时卡在 endpoint 请求，都会阻塞共享 loop；其他已连接 binding 的 receive、message handler 与 ping 也无法继续执行。

新增双 session 测试把 `_SdkClient._connect()` 实现成纯异步、立即返回的 fake，因此没有覆盖这个真实 SDK 行为。

**违反规范：**

- F3.2 要求单个 binding 的启动、停止、重启和失败互不影响。
- 设计 §6.3 与验收 #14 要求一个不健康 binding 不得中断其他已发布 Agent。

**建议修复：**

1. 不要在共享 loop 上执行 SDK 内部的同步 endpoint 请求。
2. 将 endpoint 获取放到有严格 connect/read timeout 的线程或异步 HTTP 调用中，再在共享 loop 上建立 WebSocket；如果无法安全封装该私有 SDK 流程，应使用进程级隔离，而不是共享一个可被同步调用冻结的 loop。
3. 为每个 binding 增加有界的连接 deadline，并确保超时只标记该 binding unhealthy。
4. 增加真实适配器测试：让第二个 Client 的 endpoint 请求阻塞，断言第一个 Client 仍可收消息和执行 ping。

---

#### 3.2 [P1] timeout cleanup 失败会把已启动 Run 误释放为 unstarted

**相关位置：**

- `backend/app/channels/published_runtime.py:342-351`
- `backend/app/channels/published_runtime.py:519-548`
- `backend/packages/harness/deerflow/persistence/agent_usage/sql.py:447-474`

**问题说明：**

Run timeout 后，executor 调用 `run_manager.cancel(record.run_id)`。如果取消或状态持久化抛出普通异常，该异常会离开 executor；外层 `PublishedChannelRuntime.run()` 只对 `PublishedRunDetachedError` 保留 pending，对其他所有 `BaseException` 都调用 `release_unstarted()`。

repository 的 `release_unstarted_reservation()` 只验证 reservation、owner 与精确 `run_id` 相等，并不能证明 Run 从未启动。因此一个已经持久化、已经执行甚至已经消耗 token 的 Run 仍会被标记为 `unstarted/released`，随后也不会被 pending settlement recovery 扫描。

本轮定向复现结果：

```text
error= persistence unavailable
run_started= True
release_unstarted_calls= ['reservation-1']
```

**违反规范：**

- F3.4 与 M2 运行时规范要求 success/cancelled/timeout/failed 恰好结算一次。
- 设计 §12.3 要求预留在成功、取消、超时和失败时最终结算或在确认 Run 未启动时释放。

**建议修复：**

1. `run_starter` 成功返回后，executor 的任何清理失败都必须转换为 `PublishedRunDetachedError`，保留 Run-bound pending reservation。
2. 不要把“调用方知道精确 run_id”等同于“Run 不存在”。`release_unstarted` 应只由已经通过 RunStore/RunManager 确认不存在的恢复或启动补偿路径调用，必要时增加专用 system scope。
3. 增加 timeout cancel 抛异常、worker 仍存活的测试，断言 reservation 保持 pending，后续 recovery 只写一次 terminal usage。

---

#### 3.3 [P1] 附件在授权与限流前下载，且可以绕过有效输入限额

**相关位置：**

- `backend/app/channels/published_runtime.py:289-324`
- `backend/app/channels/manager.py:920-930`
- `backend/app/channels/feishu.py:26-36`

**问题说明：**

当前顺序是：DB mapping → `prepare_inbound()` 下载并落盘文件 → Resolver → 只对 `message.text` 执行 `max_input_bytes` 检查 → quota reserve。

这意味着：

- 未发布、暂停或归档的 Agent 也会先下载附件；
- quota/RPS/并发已超限的请求仍会先消耗 Feishu API、内存和磁盘；
- 单文件允许读取 50 MiB，文件数量与总字节数没有聚合上限；
- `max_input_bytes` 只计算插入虚拟路径后的文本字节，不计算已下载附件的真实字节，因此 owner/platform 输入限额可以被附件绕过。

**违反规范：**

- F3.3 锁定了 `verify → dedup → binding → mapping → Resolver → reserve → Run` 的可信顺序。
- 设计 §12.1 要求最大输入体积、附件大小、入站速率与过载保护由平台硬限制覆盖。
- 被拒绝请求不得在进入 Run 前无界消耗后端资源。

**建议修复：**

1. mapping 后先执行 Resolver 与轻量入站 admission，再处理附件。
2. 使用 provider metadata 或有界流式读取，同时限制单文件、文件数量和总字节，并以生效 quota 为上限；不要一次把 50 MiB 全部读入内存。
3. 把附件真实总字节纳入 Published 输入限额；部分下载失败时清理已落盘文件。
4. 增加未发布 Agent、quota 已满、多附件总量超限和单文件接近上限的回归测试，断言拒绝发生时没有下载和文件残留。

---

#### 3.4 [P1] 慢速 progress 投递会阻塞 stream drain 并丢失最终附件

**相关位置：**

- `backend/app/channels/published_runtime.py:479-509`
- `backend/app/channels/published_runtime.py:550-566`
- `backend/app/channels/message_bus.py:142-157`
- `backend/app/channels/feishu.py:615-646`

**问题说明：**

stream consumer 在读到文本增量后同步 `await on_progress(latest_text)`。该 callback 会同步经过 MessageBus listener，最终等待 Feishu card patch；Feishu 发送还可能进行 1 秒、2 秒退避重试。

在 callback 等待期间，consumer 不再读取后续 `values`。Run 完成后 executor 只等待 stream task 1 秒，超时便取消它，所以排在慢 progress 后面的最终 values 不会赋给 `last_values`，最终 `artifacts` 变为空。

本轮使用现有 MemoryStreamBridge 做定向复现，progress callback 延迟 2 秒，结果为：

```text
progress_started= True
artifacts= ()
Published Feishu stream did not terminate after Run completion
```

**违反规范：**

- F3.4 与设计 §10 要求在支持时推送流式更新，同时可靠发布最终响应或附件。
- 设计 §18.5 要求流式/最终响应与附件处理具备回归覆盖。

**建议修复：**

1. 把 stream ingestion 与外部 progress I/O 解耦：consumer 必须持续 drain values/messages，卡片更新通过有界 latest-value queue 或独立发送任务完成。
2. progress 失败或变慢只能丢弃中间快照，不能阻止最终 state/artifact 收集。
3. 最终 artifact 应来自可靠终态 state/checkpoint，不能依赖“1 秒内刚好消费完 stream”。
4. 增加 progress 延迟、Feishu patch 重试和 callback 永久失败的测试，断言最终文本与附件仍完整投递。

---

#### 3.5 [P1] 动态文件 I/O 使用 `default` 用户目录，与 Published owner 运行目录不一致

**相关位置：**

- `backend/app/channels/feishu.py:783-787`
- `backend/app/channels/manager.py:378-400`
- `backend/app/channels/manager.py:455-533`
- `backend/app/gateway/services.py:390-418`

**问题说明：**

Feishu WebSocket/MessageBus dispatcher 没有浏览器 owner ContextVar，所以 `get_effective_user_id()` 返回 `default`。入站 `receive_file()`、`_ingest_inbound_files()` 以及最终 `_resolve_attachments()` 都依赖这个 ambient user；而真正的 Published Run 在 Gateway 中明确使用 `published_context.owner_user_id`。

路径诊断确认同一 thread 会解析到两个不同 bucket：

```text
ambient_user= default
ambient_uploads= .../users/default/threads/thread-review/user-data/uploads
owner_uploads=   .../users/owner-a/threads/thread-review/user-data/uploads
ambient_outputs= .../users/default/threads/thread-review/user-data/outputs
owner_outputs=   .../users/owner-a/threads/thread-review/user-data/outputs
```

结果是：入站文件写进 default bucket 后，owner-scoped Run 看不到它；Run 在 owner bucket 生成的 artifact，Manager 又会去 default bucket 查找并跳过上传。现有测试用 mock path 忽略 `user_id`，因此没有发现这个错误。

**违反规范：**

- 设计 §6.4/§13.1 要求 Published Run 在 owner principal 下访问授权资源，并保持 external actor 与 owner 分离。
- F3.4 与设计 §18.5 要求入站和出站附件在真实运行链路可用。
- 仓库 CLAUDE 的线程目录约束要求所有 thread 文件位于正确的 per-user isolation scope。

**建议修复：**

1. Resolver 得到可信 owner 后，把 `owner_user_id` 显式传给入站落盘、artifact 解析和 attachment delivery；不要让 Published 路径依赖 ambient fallback。
2. 将相关 helper 改成显式 `(thread_id, owner_user_id, ...)` 契约，或在受控范围内设置并恢复可信 user context。
3. 增加真实 `get_paths()` 测试：两个 owner 各执行动态 Feishu 入站/出站附件，断言物理路径、Run 可见性和上传解析均严格 owner-scoped。

---

### 4. Standards 轴：仍需修复的问题

#### 4.1 [P2] 新增公共 Protocol 方法缺少方法级 docstring

**相关位置：**

- `backend/packages/harness/deerflow/publishing/quota.py:164-170`
- `backend/app/channels/feishu.py:39-42`
- `backend/app/channels/supervisor.py:24-33`

**问题说明：**

本轮新增的 `UsageRepoLike.release_unstarted_reservation()`，以及两处承载新 `system_scope` 安全契约的 `claim()` Protocol 方法仍只有省略号，没有方法级 docstring。它们需要说明不可伪造 sentinel、binding 校验、异常语义，以及“仅在确认 Run 未启动时释放”的前置条件。

**违反标准：**

- `backend/CONTRIBUTING.md` 要求公共函数、类和方法提供 docstring，并完整描述参数、返回值和异常。

**建议修复：**

补充 Google 风格方法 docstring，并让 Protocol 说明与实现的安全前置条件一致。

---

#### 4.2 [P3 判断性 smell] EventDeduplicator Protocol 重复定义

**相关位置：**

- `backend/app/channels/feishu.py:39-42`
- `backend/app/channels/supervisor.py:24-33`

**问题说明：**

`FeishuEventDeduplicator` 与 `EventDeduplicator` 表达同一 `claim(binding_id, event_id, system_scope)` 契约。本次安全签名变更需要同步修改两处，已经表现出 Duplicated Code / Shotgun Surgery 风险。

**建议修复：**

把 ingress event-claim Protocol 收敛到一个中立的 App contracts 模块，由 FeishuChannel 与 Supervisor 同时引用，避免后续 scope/异常契约漂移。

---

### 5. 第二轮问题关闭情况

| 第二轮 finding | 第三轮状态 | 说明 |
|---|---|---|
| M3-RS1：多 binding 覆盖 SDK 全局 loop | **直接问题已关闭，隔离仍未关闭** | loop 不再被覆盖，但共享 loop 可被 SDK 同步连接请求整体阻塞，见 3.1 |
| M3-RS2：dispatcher 取消提前释放 Run-bound reservation | **常规路径已关闭，异常路径未关闭** | 常规取消会结算；timeout cancel 失败仍走 `release_unstarted`，见 3.2 |
| M3-RS3：动态 binding 缺流式与附件 | **部分关闭** | happy path 已实现；授权/限流顺序、慢 progress 终态丢失与 owner 文件 scope 仍有缺口，见 3.3–3.5 |
| M3-RT1：event claim 无 system scope / binding 校验 | **已关闭** | repository 与调用链均携带 sentinel，并验证持久化 Feishu binding |
| M3-RT2：Published runtime Protocol 无 docstring | **已关闭，新增契约有尾项** | 原四个 Protocol 已补齐；本轮新方法仍有第 4.1 节缺口 |

---

### 6. 验证记录

#### 6.1 聚焦回归

本轮执行 M3、legacy IM、quota、Agent public API 与 boundary 相关 14 个测试文件：

```text
202 passed, 6 warnings in 51.11s
```

聚焦测试全部通过，但没有覆盖第 3 节的真实 SDK 阻塞、异常 cleanup、慢 progress 与实际 owner 路径。

#### 6.2 静态与格式检查

```text
ruff check --no-cache <15 changed Python files>: All checks passed!
ruff format --check --no-cache <15 changed Python files>: 15 files already formatted
git diff --check 720d9af9...HEAD: passed
```

#### 6.3 迁移检查

```text
alembic heads: 2026_07_14_channel_mappings (head)
fresh in-memory SQLite upgrade head: passed
```

#### 6.4 定向诊断

- timeout cancel 抛普通异常：已启动 Run 的 reservation 仍调用 `release_unstarted`。
- progress callback 延迟 2 秒：最终 stream values 未被消费，`artifacts=()`。
- 无认证 channel dispatcher 的 ambient user 为 `default`，与 Published owner 的 uploads/outputs 路径不同。
- 锁定的 `lark-oapi 1.5.5` 在 `_connect()` 内执行同步、无 timeout 的 `requests.post`。

#### 6.5 尚未完成的 Gate

- 本轮没有重新执行全 backend 测试；修复报告记录的最近一次全量结果仍是 `4303 passed, 37 skipped, 64 failed`，因此 `make test` Gate 未关闭。
- 未执行真实 PostgreSQL fresh/history migration 与跨连接并发门禁。
- 未使用两个真实 Feishu App 验证连接阻塞隔离、动态流式卡片与双向附件。

---

### 7. 建议修复顺序

1. 先修复 timeout/post-start 任意异常下的 Run-bound reservation 保留与 recovery 语义。
2. 消除共享 SDK loop 上的同步 endpoint 请求，并补真实阻塞隔离测试。
3. 把 Resolver/admission 前置到附件下载之前，实施单文件、总大小、数量和流式读取上限。
4. 将 Published 文件 I/O 改为显式 owner scope，补真实物理路径隔离测试。
5. 解耦 stream drain 与 Feishu progress I/O，确保最终 state/artifact 不依赖中间投递速度。
6. 补齐新 Protocol docstring，并收敛重复的 event claim 契约。
7. 重跑本轮聚焦测试、全 backend 测试、PostgreSQL Gate 与两个真实 Feishu App smoke。

---

### 8. 最终判定

**Ready to merge：No。**

本轮修复已让第二轮 finding 的正常路径明显前进，但多 binding 故障隔离、Run/配额 exactly-once、附件 admission、终态 artifact 可靠性与 owner 文件隔离仍存在 P1 问题。完成第 3 节问题并补齐真实 PostgreSQL/双 Feishu App Gate 后，应进行第四轮复审。

<a id="m3-r3-fix"></a>

## 第 3 轮修复报告

**日期：** 2026-07-15

**关联复审：** [2026-07-15-m3-feishu-channel-partial-code-third-review.md](#m3-r3)

**状态：** 第三轮复审列出的 5 项 P1、1 项 P2 和 1 项 P3 判断性 smell 已完成代码侧修复，并通过定向、聚焦、静态和全量回归核验。真实 PostgreSQL 与双 Feishu App smoke 仍属于部署环境 Gate，本报告不将其声明为已完成。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| 共享 SDK loop 被同步 endpoint 请求阻塞 | 已修复 | 使用带 connect/read timeout 的异步 HTTP 获取 endpoint；SDK `_connect()` 只消费缓存 URL；每个 binding 有独立连接 deadline | 第二个 endpoint 永久阻塞时，第一个 session 仍能 ready、ping、收消息；阻塞 session 独立超时退出 |
| timeout cleanup 失败误释放 started Run reservation | 已修复 | `run_starter` 返回后，timeout/cancel 清理失败统一转换为 `PublishedRunDetachedError`；RunManager 未确认取消且 worker 仍存活时同样保持 detached/pending | cancel 抛出持久化错误时不调用 `release_unstarted`、不提前 settlement；既有 recovery exactly-once 测试继续通过 |
| 附件在 Resolver/quota 前下载且未计入有效输入额度 | 已修复 | 调整为 mapping → Resolver → 轻量准入 → reserve → 有界下载 → Run；限制文件数、单文件和实际总字节；64 KiB 分块写盘；失败清理本次全部文件 | 未发布与 quota 拒绝时零下载；聚合超限无残留；精确边界通过；materialization 失败只释放尚未启动的 reservation |
| 慢 progress 阻塞 stream drain 并丢失最终 artifacts | 已修复 | stream consumer 与外部 progress I/O 解耦；使用容量为 1 的 latest-value queue 和独立 sender；慢 progress 仅允许丢弃中间快照 | 2 秒 progress callback 下执行快速返回，最终文本和 `present_files` artifacts 完整 |
| Published 文件 I/O 落入 ambient `default` owner | 已修复 | Resolver 得到的 `owner_user_id` 显式传入入站 uploads、通用 ingest、最终 outputs 解析和 attachment delivery；Execution 携带可信 owner | 使用真实 `Paths` 对相同 thread 的两个 owner 做物理路径隔离；Manager 最终 artifact 解析断言使用 `owner-a` |
| 公共 Protocol 方法缺少方法级 docstring | 已修复 | 为 reservation release 与 event claim 补充 Args、Returns、Raises 和安全前置条件 | Ruff、format、compileall 通过 |
| EventDeduplicator Protocol 重复定义 | 已修复 | 收敛到中立的 `app.channels.contracts.EventDeduplicator`，Feishu adapter 与 Supervisor 共同引用 | Feishu lifecycle、event dedup 与 Supervisor 回归通过 |

---

### 2. 关键运行时不变量

#### 2.1 多 binding 连接隔离

- `lark-oapi` 的模块级 loop 仍只由进程级 `_LarkSdkRuntime` 设置一次。
- endpoint 请求由 `httpx.AsyncClient` 执行，connect/read timeout 分别为 5 秒和 10 秒，不再在共享 SDK loop 中执行 `requests.post()`。
- endpoint 获取与 WebSocket 建连共同受单 binding 15 秒 deadline 约束；一个 binding 卡住只会让该 binding 启动失败，不会冻结其他连接的 receive/ping。

#### 2.2 Run 与 reservation 生命周期

- quota reserve 之后、Run 启动之前的失败才允许 `release_unstarted(owner, reservation, run_id)`。
- `run_starter` 返回后，timeout/cancel 清理无法确认完成时抛出 `PublishedRunDetachedError`，reservation 保持 pending，由 durable recovery 接管。
- RunManager 返回未取消且 worker 仍存活时不会无限 join，也不会将 reservation 误标为 `unstarted/released`。

#### 2.3 附件准入与资源上限

- 可信顺序为：mapping → Resolver → 文件数量/声明大小/文本准入 → quota reserve → 实际下载 → Run。
- Published Feishu 单次最多 10 个文件，单文件最多 50 MiB，且 `文本 UTF-8 字节 + 实际附件字节` 不得超过 effective `max_input_bytes`。
- provider 流按 64 KiB 分块直接写入安全文件句柄，不再一次性把 50 MiB 内容读入内存。
- 单文件失败、聚合超限、sandbox 同步失败或任务取消时，当前部分文件及本次已完成文件都会被清理。

#### 2.4 流式最终态可靠性

- StreamBridge consumer 只负责持续消费 `messages-tuple`、`values` 和 `__end__`，不再同步等待 Feishu/MessageBus 网络 I/O。
- progress queue 只保留最新中间快照；慢回调在 250 ms drain 窗口后可以被丢弃。
- 最终文本与 artifacts 来自已完整 drain 的最终 values，不依赖“1 秒内恰好发完 progress”。

#### 2.5 owner 文件隔离

- Published inbound materialization 显式使用 `context.owner_user_id` 写入 owner uploads。
- 通用 published ingest helper 支持显式 owner，不再只能读取 ambient ContextVar。
- Runtime 返回的 `PublishedChannelExecution` 携带可信 owner；Manager 使用它解析 outputs 与构造附件。
- legacy IM 调用仍保留 ambient fallback，兼容既有非 Published 路径。

---

### 3. 自动化验证

#### 3.1 第三轮关键定向回归

覆盖 timeout cleanup、慢 progress、materialization 失败释放：

```text
3 passed, 2 warnings
```

覆盖 SDK loop 隔离、附件 admission/边界/清理、双 owner 真实路径：

```text
9 passed（分组执行）
```

最终 Feishu、Published Run、event dedup、Supervisor 与 quota 核心回归：

```text
72 passed, 6 warnings in 32.79s
```

#### 3.2 M3 + legacy IM 聚焦集

14 个相关测试文件执行结果：

```text
215 passed, 2 failed, 8 warnings in 68.06s
```

两项失败均在测试准备阶段创建 Windows symlink 时触发 `WinError 1314`，属于当前账户缺少符号链接权限；没有执行到本轮业务代码。其余 M3、legacy Channel、quota、attachment、mapping 与 wiring 用例全部通过。

#### 3.3 全 backend 回归

```text
4312 passed, 37 skipped, 64 failed, 22 warnings in 540.16s
```

失败数量与第二轮报告一致。本轮新增 9 项回归全部通过，且失败列表中没有第三轮新增用例；现有 64 项仍包括 Windows symlink 权限、POSIX `dev-entrypoint.sh`、live model/bash、本机路径/编码、全局状态串扰和旧 migration head 断言等既有环境或仓库问题。因此全 backend Gate 仍非绿色，本轮没有扩大范围修改这些无关问题。

#### 3.4 静态、格式与迁移检查

```text
ruff check --no-cache <11 changed Python files>: All checks passed!
ruff format --check --no-cache <11 changed Python files>: 11 files already formatted
python -m compileall app packages/harness/deerflow: passed
alembic heads: 2026_07_14_channel_mappings (head)
git diff --check <本轮文件>: passed
```

本轮没有新增或修改数据库 migration。

---

### 4. 仍需部署环境完成的 Gate

以下验证不能由本地 fake/SQLite 回归替代：

1. 两个真实 Feishu App 并行长连接，其中一个 endpoint/网络异常时验证另一 binding 的实际消息接收与心跳存活。
2. 真实动态 binding 的流式卡片更新、重试、最终文本，以及双向图片/文件传输。
3. PostgreSQL fresh/history migration 与跨连接并发 mapping、event claim、quota settlement/recovery。

---

### 5. 最终判定

**第三轮 review 的代码 finding：已关闭。**

从代码和本地自动化证据看，第三轮列出的 5 个 P1 已完成修复，P2/P3 standards 项也已关闭。由于全 backend 仍有 64 项既有失败，且真实 PostgreSQL 与双 Feishu App Gate 尚未执行，最终 M3 部署验收仍应在这些环境验证完成后再判定为 Ready to merge。

<a id="m3-r4"></a>

## 第 4 轮复审

**状态：** 已复审，待修复
**日期：** 2026-07-15

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第三轮复审头：`5eb9a84751dc04010316ad4f12d6811210b012e2`
- 第四轮复审头：`529b4d6f9d693c8ae558c99f61207ad3823e0175`
- 本轮修复提交：`529b4d6f fix(m3): address Feishu third review findings`
- 固定差异：`git diff 5eb9a84751dc04010316ad4f12d6811210b012e2...529b4d6f9d693c8ae558c99f61207ad3823e0175`
- 工作区已有的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx` 修改不属于本轮提交，未纳入结论。
- 复审继续采用 Spec 与 Standards 两条独立轴；以下严重级别保留各轴原始判断。

---

### 1. 复审结论

本轮已经真实关闭第三轮中的若干问题：共享 SDK loop 上的 endpoint 获取改成了异步且有界的 HTTP 请求；Resolver、配额预留与附件下载的主顺序已调整；附件数量、单文件与聚合输入边界开始执行；慢 progress callback 不再阻塞最终 stream state 与 artifact 收集；入站主机路径和出站 artifact 解析开始显式携带 owner；重复的 event claim Protocol 也已收敛。

但当前版本仍未达到可合并标准。本轮复审发现 **5 个 Spec P1** 与 **2 个 Standards P2**：Run 启动后的 progress-drain 取消仍可能错误释放 reservation；timeout cleanup 可以无界等待；所谓流式附件下载在 SDK 内仍先整包进内存；显式 owner 主机路径之后仍以 ambient user 获取并缓存沙箱；下载线程被取消时仍可能留下未准入文件。此外，README/CLAUDE 未同步，新增公共 API 的 docstring 契约也不完整。

**Ready to merge：No。**

---

### 2. 已确认关闭或前进的第三轮问题

- **共享 loop 的同步 endpoint 阻塞已关闭**：`_resolve_lark_endpoint()` 使用 `httpx.AsyncClient`，连接、读取和整体 connect 均有超时；一条 binding 的 endpoint 卡住不再冻结同一 loop 上的其他 binding。
- **附件下载的主准入顺序已前移**：当前为 mapping → Resolver → 轻量输入检查 → quota reserve → materialize → Run；未发布 Agent 与 quota 拒绝不会启动下载。
- **常规边界已补齐**：最多 10 个附件、单文件 50 MiB、基于实际落盘字节的聚合输入检查，并在普通异常路径删除已登记的主机文件。
- **慢 progress 与最终 stream 已解耦**：有界 latest-value queue 和独立 progress task 使慢卡片更新不再阻塞 `values` / artifact drain。
- **主机文件路径显式 owner 化**：入站 uploads 与出站 outputs 的路径解析不再直接依赖 `get_effective_user_id()`。
- **Protocol 重复与旧 docstring 缺口已关闭**：`EventDeduplicator` 已收敛到 `app/channels/contracts.py`，第三轮指出的 Protocol 方法已补充契约。

这些改进不等价于完整关闭第三轮 Gate；第 3、4 节仍有阻断问题。

---

### 3. Spec 轴：仍需修复的 P1 问题

#### 3.1 [P1] Run 已完成后取消 progress drain，仍会按“Run 未启动”释放 reservation

**相关位置：**

- `backend/app/channels/published_runtime.py:380-389`
- `backend/app/channels/published_runtime.py:638-652`
- `backend/packages/harness/deerflow/persistence/agent_usage/sql.py:447-472`

**问题说明：**

`GatewayPublishedRunExecutor.execute()` 已等待 Run worker 和主 stream consumer 结束后，还会等待 `progress_queue.join()`。这里仅捕获 `TimeoutError`；如果 dispatcher 此时收到取消，`CancelledError` 会直接离开 executor。

外层 `PublishedChannelRuntime.run()` 只把 `PublishedRunDetachedError` 识别为“Run 已启动、reservation 必须留给恢复任务”，其余 `BaseException` 都调用 `release_unstarted()`。数据库实现只校验 reservation 仍为 pending 且绑定同一 `run_id`，并不会再次证明 Run 不存在。因此下列时序会错误释放一个已经执行甚至已经终态的 Run：

```text
Run 持久化并执行完成
  → stream/artifact 已 drain
  → progress callback 仍很慢
  → dispatcher 在 progress_queue.join() 处取消
  → CancelledError 逃逸
  → release_unstarted(reservation, run_id)
```

这会破坏 M2 §7.3 和设计 §10/§12.3 的 exactly-once 用量与 reservation 语义。

**建议修复：**

1. `start_run()` 成功返回后，executor 的所有取消/清理失败都必须转换为 `PublishedRunDetachedError`，或通过显式 started-state 契约告知外层绝不能释放 reservation。
2. progress drain 取消只能丢弃中间进度，不能把已启动 Run 降级成 unstarted。
3. 增加“Run success + slow progress + 在 queue drain 取消 dispatcher”的回归，断言 `release_unstarted()` 零调用，reservation 最终结算或保留给恢复任务。

---

#### 3.2 [P1] timeout cleanup 无界等待取消后的 worker，`max_run_seconds` 不是硬上限

**相关位置：**

- `backend/app/channels/published_runtime.py:454-464`
- `backend/app/channels/published_runtime.py:589-609`

**问题说明：**

Run 超时后 `_cancel_started_run()` 先等待 `RunManager.cancel()`，随后直接 `await task`，两个 await 都没有 cleanup deadline。如果 worker 抑制 `CancelledError`、卡在 `finally`、token flush、持久化或外部 I/O 中，Feishu dispatcher 会在 `max_run_seconds` 之后继续永久挂起，最终响应、结算与 binding 可用性都无法恢复。

本轮新增的“cancel 抛异常时保留 reservation”测试只覆盖立即失败，没有覆盖 cancel 成功但 worker 永不 join 的情况。这违反设计 §12.1 的最大执行时长和 §14 的超时响应契约。

**建议修复：**

1. 为 `RunManager.cancel()` 与 worker join 设置独立、短且有界的 cleanup timeout。
2. cleanup 超时后抛 `PublishedRunDetachedError`，保留 Run-bound reservation 给 durable recovery；不能无限等待，也不能 release-unstarted。
3. 增加 worker 捕获取消并永久等待的测试，断言 executor 在 cleanup deadline 内退出且 reservation 未释放。

---

#### 3.3 [P1] 64 KiB 落盘循环发生在 SDK 整包缓冲之后，附件内存硬限制仍未实现

**相关位置：**

- `backend/app/channels/feishu.py:877-918`
- `backend/uv.lock:2121-2132`（锁定 `lark-oapi 1.5.5`）
- 已安装 SDK：`lark_oapi/api/im/v1/resource/message_resource.py::MessageResource.get()`

**问题说明：**

新代码调用 `message_resource.get()`，等它返回后才从 `response.file` 每次读取 64 KiB。锁定的 `lark-oapi 1.5.5` 在 `get()` 内部先访问 `resp.content`，再执行 `io.BytesIO(resp.content)`；也就是说完整 HTTP 响应已经进入内存，之后的 64 KiB 读取只是在遍历一个内存缓冲区。

因此超大或恶意资源可在应用检查 50 MiB 上限前占用完整响应内存，设计 §12.1 的“最大输入体积与附件大小”仍不能作为硬性滥用防护。

**建议修复：**

1. 不要通过会读取 `resp.content` 的生成 SDK 下载方法；使用带鉴权的真正 streaming HTTP 路径或扩展 transport 暴露原始流。
2. 有可信 `Content-Length` 时先拒绝超限响应，同时仍对每个网络 chunk 累计校验，超过上限立即关闭响应并删除 partial file。
3. 测试应让 fake transport 分块产出且禁止读取完整 body，断言边界值成功、超限时网络流被中止、内存中未构造完整 payload。

---

#### 3.4 [P1] owner 文件落盘后仍按 ambient user 获取沙箱，并按 thread_id 缓存错误映射

**相关位置：**

- `backend/app/channels/feishu.py:886-928`
- `backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py:175-263`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:305-319,458-525`
- `backend/app/gateway/services.py:390-426`

**问题说明：**

主机 uploads 已正确写入 `owner_user_id` 目录，但紧接着仍调用 `sandbox_provider.acquire(thread_id)`。Local 与 AIO provider 都在内部通过 `get_effective_user_id()` 选择挂载路径，而 Feishu WebSocket / MessageBus dispatcher 没有 owner session ContextVar，此处通常得到 `default`。

两个 provider 又只按 `thread_id` 缓存沙箱。第一次 materialize 可把该 thread 的 sandbox 永久绑定到 `default` 挂载；后续 Published Run 即使在 config 中携带 owner，也会复用这个错误缓存。结果可能是 owner 文件被复制到 default sandbox、Run 看见错误 bucket、输出 artifact 又无法从 owner 路径解析，仍违反设计 §6.4/§13.1 的 tenant isolation。

现有 owner 测试把 provider mock 成恒定返回 `"local"`，没有覆盖真实 provider 的挂载与缓存语义。

**建议修复：**

1. Published 路径不要让沙箱 acquisition 依赖 ambient fallback；显式传递可信 `owner_user_id`，或在严格设置/恢复 owner context 的受控作用域中获取沙箱。
2. 若 provider 支持同一 thread 标识出现在不同 owner scope，缓存键必须包含 owner；至少要断言已经缓存的映射 owner 与当前请求一致，冲突时 fail closed。
3. Published Run worker 也应在生命周期内建立真实 owner user context，而不只把 user_id 写进 Runnable config。
4. 使用真实 Local/AIO provider 增加双 owner 回归，断言 uploads、sandbox virtual path、outputs 和最终 attachment 都落在相同 owner scope。

---

#### 3.5 [P1] 取消 `to_thread()` 不会停止下载线程，未准入附件仍可能在取消后落盘

**相关位置：**

- `backend/app/channels/feishu.py:891-918`
- `backend/app/channels/feishu.py:821-853`
- `backend/app/channels/feishu.py:920-934`

**问题说明：**

`persist_stream()` 通过 `asyncio.to_thread()` 写文件。取消等待该 coroutine 只会取消 asyncio Future，不会停止工作线程。如果 dispatcher 在下载期间被取消：

1. `_materialize_published_file()` 尚未返回；
2. 外层 `created_paths.append()` 尚未执行；
3. 外层 cleanup 列表为空；
4. 后台线程仍可继续写完文件并正常返回，之后无人删除它。

沙箱同步的 `to_thread()` 也存在相同取消窗口。在 Windows 上同步线程持有文件时直接 `unlink()` 还可能失败并遮蔽原始取消。这样被取消、未通过最终 aggregate admission、也未启动 Run 的消息仍能向 thread workspace 留下文件，破坏第三轮要求的失败清理和设计 §12.1 的滥用防护。

**建议修复：**

1. 在启动阻塞工作前登记目标路径，并为 worker 提供 cooperative cancel flag，在每个 chunk 处终止。
2. coroutine 被取消后应有界等待工作线程停止，再执行 host 与非挂载 sandbox 的幂等 cleanup；如果无法确认清理完成，应记录可恢复的清理任务，而不是静默返回。
3. 增加阻塞 stream 回归：下载开始后取消 dispatcher，释放阻塞线程并等待其退出，最终断言 owner uploads 与 sandbox 中均无残留。

---

### 4. Standards 轴：P2 问题

#### 4.1 [P2] README/CLAUDE 未同步，现有 M3 运行说明已经与实现不一致

**相关位置：**

- `backend/CLAUDE.md:71-77`
- `backend/CLAUDE.md:512-528`
- `backend/README.md:210-214`
- `docs/superpowers/plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md:866-870`

**问题说明：**

本提交修改了 WebSocket endpoint 获取、附件准入顺序、数量/聚合边界、owner 路径以及 progress drain，却没有更新 `backend/README.md` 或 `backend/CLAUDE.md`。现有说明仍称附件“在 resolver input-size checks 前”下载，只记录每个文件 50 MiB，没有记录 10 文件、实际字节聚合、endpoint timeout 与 progress queue 语义。

这既违反 `backend/CLAUDE.md` 的强制文档策略，也未满足 M3 Review Gate 的 IM Channels 文档同步要求。

**建议修复：**

- 修复代码问题后，同步更新 README 的部署/行为说明与 CLAUDE 的 Published Feishu flow、隔离、附件、超时和测试命令；确保描述的是最终真实顺序与硬限制，而不是本轮尚未成立的“流式下载”。

---

#### 4.2 [P2] 新公共附件 API 与新增 user_id 参数缺少完整 docstring 契约

**相关位置：**

- `backend/app/channels/feishu.py:800-808`
- `backend/packages/harness/deerflow/uploads/manager.py:40-52`
- `backend/CONTRIBUTING.md:149-168`

**问题说明：**

`FeishuChannel.materialize_published_files()` 以及新增 `user_id` 参数的 `get_uploads_dir()` / `ensure_uploads_dir()` 只有一句摘要，没有说明：

- `owner_user_id` / `user_id` 必须来自可信 owner scope，何时允许 ambient fallback；
- 返回的 message、attachment byte count 与路径语义；
- 数量、大小、空文件、下载、沙箱同步和 cleanup 失败时抛出的异常；
- 取消时的清理保证。

这不符合 `backend/CONTRIBUTING.md` 对公共函数、类和方法的 docstring 要求。

**建议修复：**

- 补充 Google 风格 `Args` / `Returns` / `Raises`，并让文档契约与修复后的 owner、取消和清理语义一致。

---

### 5. 第三轮 finding 关闭状态

| 第三轮 finding | 第四轮状态 | 说明 |
|---|---|---|
| 3.1 共享 SDK loop 被同步 endpoint 请求阻塞 | **已关闭** | 异步 endpoint resolver 与 connect timeout 已落地，并有 stalled-binding 隔离测试 |
| 3.2 post-start cleanup 失败后错误释放 reservation | **部分关闭** | timeout cancel 立即失败会保留 reservation；progress drain 取消仍会 release-unstarted，cancel/join 也可能无界等待，见 3.1、3.2 |
| 3.3 Resolver/quota 前下载及附件硬限制缺失 | **部分关闭** | 主顺序、数量、单文件和聚合检查已补；SDK 仍整包缓冲，取消下载可留残余，见 3.3、3.5 |
| 3.4 慢 progress 阻塞最终 artifact | **直接问题已关闭** | consumer 与 sender 已解耦；但 Run 结束后的 progress 取消会破坏 reservation，见 3.1 |
| 3.5 Published 文件使用 default owner 路径 | **部分关闭** | host uploads/outputs 显式 owner 化；sandbox acquisition 与缓存仍依赖 ambient user，见 3.4 |
| 4.1 新 Protocol 方法缺 docstring | **原 finding 已关闭，出现新同类 P2** | 旧 Protocol 契约已补齐；新公共附件 API 仍缺完整契约，见 4.2 |
| 4.2 EventDeduplicator 重复定义 | **已关闭** | 已收敛到中立 contracts 模块 |

---

### 6. 验证记录

#### 6.1 聚焦回归

执行 15 个 M3、legacy IM、quota、Agent public API 与 harness boundary 相关测试文件：

```text
232 passed, 2 failed, 6 warnings in 62.66s
```

两个失败均发生在用例 setup 阶段：当前 Windows 账号缺少创建符号链接权限（`WinError 1314`），对应：

```text
test_rejects_preexisting_symlink_destination
test_rejects_dangling_symlink_destination
```

本轮没有把这两个环境权限错误判定为代码回归，也没有据此声明相关安全用例通过。

#### 6.2 静态、格式与迁移图

```text
ruff check --no-cache <11 changed Python files>: All checks passed!
ruff format --check --no-cache <11 changed Python files>: 11 files already formatted
git diff --check 5eb9a847...529b4d6f: passed
alembic heads: 2026_07_14_channel_mappings (head)
```

#### 6.3 定向代码证据

- 锁定的 `lark-oapi 1.5.5` 在 binary resource `get()` 中使用 `io.BytesIO(resp.content)`，证实 64 KiB 循环不是网络流式读取。
- `release_unstarted_reservation()` 只按 pending + owner + reservation + run_id 更新，不查询 Run 是否已存在，证实 progress-drain 取消路径可以错误释放。
- Local/AIO provider 都从 `get_effective_user_id()` 构造 thread mount，并只按 `thread_id` 缓存，证实显式 host owner 尚未贯穿 sandbox scope。
- `asyncio.to_thread()` 取消不停止工作线程，且 `created_paths` 只在单文件 coroutine 返回后登记，证实取消窗口会绕过外层 cleanup。

#### 6.4 尚未完成的 Gate

- 未重新执行全 backend `make test`；历史基线仍存在与本提交无关的失败。
- 未执行真实 PostgreSQL migration / 多进程 quota 并发门禁。
- 未使用两个真实 Feishu App 验证连接隔离、凭据轮换、流式卡片与双向附件。
- 未在具备 Windows symlink 权限或 Linux CI 的环境补跑两个符号链接安全用例。

---

### 7. 建议修复顺序

1. 先建立“Run 一旦启动，任何异常都不能 release-unstarted”的单一状态契约，并修复 progress-drain 取消路径。
2. 为 cancel 与 worker join 增加有界 cleanup deadline；超时转入 detached recovery。
3. 用真正的网络流式下载替换 SDK 的整包缓冲，并补 cooperative cancellation、host/sandbox 完整清理。
4. 将可信 owner 显式贯穿 sandbox acquisition、缓存和 Published Run worker context，补真实 provider 双 owner 测试。
5. 更新 README/CLAUDE 与公共 API docstring。
6. 重跑聚焦测试、全 backend、PostgreSQL Gate、双 Feishu App smoke 与 symlink 安全用例。

---

### 8. 最终判定

**Ready to merge：No。**

本轮修复使 endpoint 隔离、准入顺序、常规附件边界、慢 progress artifact 与显式主机 owner 路径显著前进，但 post-start reservation、执行时长硬上限、真正流式下载、取消清理和 sandbox owner scope 仍存在 P1 阻断。关闭第 3 节问题并补齐第 4 节文档后，建议进行第五轮复审。

<a id="m3-r4-fix"></a>

## 第 4 轮修复报告

**日期：** 2026-07-15
**关联 Review：** [2026-07-15-m3-feishu-channel-partial-code-fourth-review.md](#m3-r4)
**状态：** 第四轮 Review 列出的 5 项 P1 与 2 项 P2 已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| Run 完成后取消 progress drain 会误释放 reservation | 已修复 | `run_starter` 成功后进入统一 started-state 契约；所有未处理异常/取消统一转换为 `PublishedRunDetachedError`。progress drain 取消和 progress cleanup 超时均保留 Run-bound reservation | Run success + slow progress + drain 阶段取消时，`release_unstarted()` 与 settlement 均为零调用，reservation 留给恢复任务 |
| timeout cleanup 可无限等待 | 已修复 | `RunManager.cancel()` 与 worker join 分别使用独立、短且有界的 cleanup deadline；超时转 detached recovery | worker 吞掉第一次 `CancelledError` 并永久等待时，dispatcher 在 deadline 内退出，reservation 未释放 |
| SDK binary resource API 仍整包缓冲 | 已修复 | Published 附件不再调用 `message_resource.get()`；改用携带 tenant token 的 `httpx` 真正流式 GET，先检查 `Content-Length`，再按 transport 原始 chunk 累计实际字节 | 精确边界成功；声明超限时零 chunk 读取；无长度头的响应在超限 chunk 立即停止，后续 payload 未生成 |
| sandbox acquisition/cache 未贯穿 owner | 已修复 | Feishu materialize 显式传入可信 `owner_user_id`；Local/AIO provider 绑定 thread 与 owner，冲突 fail-closed；AIO deterministic ID 包含 owner；Published worker 全生命周期建立真实 user ContextVar | 真实 Local/AIO provider owner 回归通过；同 thread 的 owner 冲突被拒绝；owner uploads、virtual path、Run context、outputs 与最终 attachment 使用同一 owner |
| 取消 `to_thread()` 后可能留下 host/sandbox 文件 | 已修复 | 网络下载改为 async transport，取消会关闭 response 并删除已登记 partial；非挂载 sandbox 同步延后到整批附件准入完成之后，取消时有界等待 worker，超时则登记受跟踪 cleanup task，最终同时删除 host 与 sandbox 残留 | 阻塞网络流取消后 owner uploads 为空；阻塞 sandbox sync 释放 worker 后 host 与 remote sandbox 均为空 |
| README/CLAUDE 与实现不一致 | 已修复 | 同步最终准入顺序、10 文件、50 MiB、实际聚合字节、5/10/60 秒网络边界、progress latest-value queue、owner 与 cleanup 语义 | 文档内容已与本报告所述实现一致 |
| 公共附件 API docstring 不完整 | 已修复 | 为 `materialize_published_files()`、`get_uploads_dir()`、`ensure_uploads_dir()` 补充 Google 风格 Args/Returns/Raises，并说明可信 owner、ambient fallback 和取消清理契约 | Ruff 与格式检查通过 |

---

### 2. 最终运行时不变量

#### 2.1 Run 与 reservation

- `run_starter` 返回前的失败仍允许按精确 `run_id` 执行 `release_unstarted`。
- `run_starter` 返回后，executor 的任意未处理异常或取消都表示 Run 已启动，只能结算终态或进入 detached recovery，不能再降级成 unstarted。
- cancellation RPC、worker join 和 progress cleanup 均有独立 deadline；不合作的 worker 不再无限占用 Feishu dispatcher。
- progress callback 与主 stream consumer 解耦。容量为 1 的队列只保留最新中间进度，250 ms drain window 后可以丢弃中间进度，但最终 values/artifacts 不依赖 callback 完成。

#### 2.2 附件准入与流式下载

- 顺序固定为：mapping → Published resolver → 廉价声明检查 → quota reserve → 实际附件 materialize → Run。
- 单次最多 10 个文件，单文件最多 50 MiB，且 `UTF-8 文本字节 + 实际附件字节` 不得超过 Release 的 effective `max_input_bytes`。
- tenant token 请求和 resource 下载均使用 async HTTP；resource 连接、单次读取和整体下载边界分别为 5 秒、10 秒和 60 秒。
- 有 `Content-Length` 时在读取 body 前拒绝超限；无论是否有长度头，都对每个原始网络 chunk 做累计检查。
- 只有整批文件全部通过实际字节准入后才同步到非挂载 sandbox，避免 aggregate rejection 留下 remote 文件。

#### 2.3 owner 与取消清理

- `owner_user_id` 只能来自 Published resolver，不读取 Feishu 消息中的非可信 owner 字段。
- host uploads、sandbox acquisition、provider cache ownership、Run worker ContextVar、outputs 解析和最终附件发送使用同一 owner。
- Local/AIO provider 对已绑定 thread 的 owner 冲突 fail-closed；AIO 跨进程 deterministic sandbox ID 同时包含 owner 和 thread。
- async HTTP 取消会关闭 response、关闭文件句柄并删除 partial file。
- sandbox 同步线程在取消后先进行有界 join；若仍未退出，则由持有强引用的 cleanup task 等待 worker 结束，再删除可能写入的 sandbox 文件和 host 文件。

---

### 3. 自动化验证

#### 3.1 第四轮关键回归

- post-start progress drain 取消：通过。
- worker 抑制取消的 bounded cleanup：通过。
- chunk-only transport 精确边界、`Content-Length` 预拒绝、运行中累计超限：通过。
- 网络流取消与阻塞 sandbox sync 的最终清理：通过。
- 真实 Local/AIO provider owner 绑定与冲突拒绝：通过。
- Published worker owner ContextVar 设置与恢复：通过。

#### 3.2 M3 + attachment + sandbox 聚焦集

执行 13 个相关测试文件：

```text
228 passed, 2 failed, 6 warnings in 53.83s
```

两项失败均发生在测试 setup 创建 Windows symlink 时，错误为 `WinError 1314`：

```text
test_rejects_preexisting_symlink_destination
test_rejects_dangling_symlink_destination
```

当前 Windows 账户缺少创建符号链接权限，两个用例未执行到业务代码；该环境限制与第四轮修复前 Review 的记录一致。本报告不据此声明 symlink 安全用例已通过。

补充定向结果：

```text
Published flow + Feishu parser + user context + gateway services: 92 passed
AIO provider + sandbox middleware: 24 passed
AIO sandbox delete/streaming/serialization: 25 passed
Local provider explicit-owner regression: 1 passed
```

#### 3.3 静态与编译检查

```text
ruff check --no-cache <17 changed Python files>: All checks passed!
ruff format --check/format <changed Python files>: passed
python -m compileall app packages/harness/deerflow: passed
git diff --check: passed
```

本轮没有新增或修改数据库 migration。

---

### 4. 仍需部署环境完成的 Gate

以下内容不由本地 fake/SQLite 回归替代：

1. 在具备 symlink 权限的 Windows 环境或 Linux CI 重跑两个上传目标安全用例。
2. 两个真实 Feishu App 的并行长连接、凭据轮换、流式卡片与双向大文件 smoke。
3. 真实 PostgreSQL fresh/history migration，以及多进程 mapping、event claim、quota settlement/recovery 并发验证。
4. 非挂载远程 AIO sandbox 的真实大文件流式上传、取消和清理 smoke。

---

### 5. 最终判定

**第四轮 Review 的代码 finding：已关闭。**

当前没有遗留第四轮 Review 所列的 P1 代码问题。M3 是否最终 Ready to merge，仍应在第 4 节的部署环境 Gate 完成后判定；本报告不把未执行的真实 Feishu/PostgreSQL/远程 sandbox 验证声明为已通过。

<a id="m3-r5"></a>

## 第 5 轮复审

**状态：** 已复审，待修复  
**日期：** 2026-07-16

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第四轮复审头：`529b4d6f9d693c8ae558c99f61207ad3823e0175`
- 第五轮复审头：`5211479182c83c09a837f05e4d83764f2823af30`
- 本轮修复提交：`52114791 fix(m3): address Feishu fourth review findings`
- 固定差异：`git diff 529b4d6f9d693c8ae558c99f61207ad3823e0175...5211479182c83c09a837f05e4d83764f2823af30`
- 差异规模：21 个文件，1598 行新增、211 行删除
- 工作区已有的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx` 及既有未跟踪文件不属于本轮提交，未纳入结论。
- 复审采用 Spec 与 Standards 两条独立轴；以下严重级别保留各轴原始判断，不在汇总时重新排序。

---

### 1. 复审结论

第四轮报告中的 started-state、Run cleanup deadline、HTTP 真流式下载、显式 sandbox owner 绑定、README/CLAUDE 和公共 API docstring 已取得实质修复，相关定向回归也通过。

但当前版本仍未达到可合并标准。本轮确认 **3 个 Spec P1、1 个 Spec P2**：Published Feishu Run 的 owner scope 直到 worker 内才建立，真实 SQL Run 持久化会在 worker 创建前失败；延迟附件清理会被 binding `stop/restart` 取消，远端删除失败也没有恢复机制；异步 dispatcher 同步调用 AIO sandbox acquisition，会阻塞 Gateway 主事件循环；正常 sandbox 同步还缺少应用级 deadline。

Standards 轴未发现书面标准硬违规，但记录了 2 个判断性设计 smell。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Run 一旦启动便不再错误释放 reservation：** `run_starter` 返回后的异常与取消统一进入 detached recovery，progress drain 取消不再降级为 unstarted。
- **timeout cleanup 已有界：** Run cancel、worker join 与 progress cleanup 均有独立短 deadline，不合作 worker 不再无限阻塞 dispatcher。
- **Published 附件改为真实 HTTP 流式读取：** 使用 async `httpx`、`Content-Length` 预检查和逐 transport chunk 累计，SDK 整包缓冲问题已关闭。
- **sandbox owner 契约已显式化：** `SandboxProvider.acquire(..., user_id=...)`、Local/AIO owner binding 与 AIO deterministic ID 已落地，并有 owner 冲突回归。
- **下载取消与部分文件清理已改善：** async response/file handle 能在取消时关闭，已登记的 host partial 可被删除。
- **文档与 docstring 已同步：** README/CLAUDE 已描述当前附件、owner、timeout 与 progress 契约；新增公共 API 具备类型和 Google 风格契约说明。

---

### 3. Spec 轴：P1 问题

#### 3.1 [P1] owner scope 建立晚于 Run/Thread 持久化，真实 Published Feishu Run 无法启动

**相关位置：**

- `backend/app/gateway/services.py:341-361`
- `backend/app/gateway/services.py:367-387`
- `backend/app/gateway/services.py:418-435`
- `backend/packages/harness/deerflow/persistence/run/sql.py:80-103`
- `backend/packages/harness/deerflow/runtime/user_context.py:206-229`
- `backend/tests/conftest.py:158-219`

**问题说明：**

`start_run()` 只在 `_run_with_effective_config()` worker 内进入 `runtime_user_scope(owner_user_id)` 与 `effective_app_config_scope(owner_user_id)`。在此之前，它已经执行：

1. 使用全局 `get_app_config()` 校验 model；
2. `RunManager.create_or_reject()` 持久化 pending Run；
3. `thread_store.get/create/update_status()` 读写 ThreadMeta。

生产 SQL `RunRepository.put()` 的 `user_id` 默认值是 `AUTO`，会调用 `resolve_user_id()`；Feishu MessageBus 后台任务没有浏览器认证中间件设置的 current-user ContextVar，因此会直接抛出 `RuntimeError`。这个错误发生在 worker 创建之前且不在 `ConflictError` / `UnsupportedStrategyError` 分支内，导致真实 Published Feishu Run 无法持久化和启动。ThreadMeta 的同类错误虽然被当作 non-fatal 吞掉，仍会丢失 owner-scoped 会话元数据。

当前测试的 autouse user fixture 默认建立了用户上下文，新增测试没有使用 `@pytest.mark.no_auto_user` 配合真实 SQL store 覆盖 Feishu 后台路径，因此误把 worker 内 ContextVar 测试当成了完整生命周期验证。此外，owner 自定义且已由 Resolver 认可的 model 也可能在 owner effective config 生效前被全局 allowlist 再次误拒。

这违反设计 §6.4、§10、§13.1 与开发计划 F3.4 的受信任 owner 执行上下文要求。

**影响：**

- 使用 SQL repositories 的 Published Feishu 消息可能全部在 Run 创建前失败；
- 若未来存在 ambient/default user，Run/Thread 可能错误归属到非 owner scope；
- owner-scoped model 可能被全局配置错误拒绝；
- 配额已经预留但 Run 未创建，错误恢复只能依赖上层缺失-Run 路径。

**建议修复：**

1. 在任何 model 校验、Run/Thread 持久化和 worker 创建之前解析可信 owner，并让 `runtime_user_scope` 与 `effective_app_config_scope` 覆盖整个 Published `start_run()` 生命周期；或向 RunManager/ThreadMeta 显式传递 owner，不能用 `user_id=None` 绕过隔离。
2. owner effective config 生效后再校验 model，保持 Resolver 与运行时策略一致。
3. 增加 `@pytest.mark.no_auto_user` + 真实 SQL Run/Thread repositories 回归，断言 Run 与 ThreadMeta 的 `user_id` 都等于 `PublishedAgentContext.owner_user_id`。
4. 增加 owner 自定义 model 的 Published Feishu 启动测试，并断言上下文在成功、失败和取消后恢复。

---

#### 3.2 [P1] deferred sandbox cleanup 会被 stop/restart 取消，删除失败也不可恢复

**相关位置：**

- `backend/app/channels/feishu.py:670-676`
- `backend/app/channels/feishu.py:1011-1041`
- `backend/app/channels/feishu.py:1074-1095`
- `backend/tests/test_feishu_parser.py:316-389`

**问题说明：**

当 `sandbox.update_file_from_path()` 的 `to_thread()` worker 在 dispatcher 取消后仍未退出，代码会登记 `_finish_cancelled_sandbox_sync()` 到 `_background_tasks`，等待 worker 结束后再删除 remote sandbox 与 host 文件。

但是 `FeishuChannel.stop()` 会无差别 `cancel()` 所有 `_background_tasks` 并立即 `clear()`，既不等待也不区分关键 cleanup 与可丢弃后台任务。cleanup task 在 `await asyncio.gather(sync_task, ...)` 处被取消时，底层线程仍可能继续写入，后续 sandbox/host 删除则不会执行。binding 的 stop、restart、删除或 Gateway shutdown 都能触发这个窗口。

即使 cleanup task 正常运行，`_delete_published_sandbox_files()` 仍把所有远端删除失败降级为 warning；没有重试、持久化 cleanup 记录或 unhealthy 状态，task 随后仍删除 host 文件并成功结束。瞬时远端错误因此可永久留下被取消或未通过准入的附件。

现有回归只在释放阻塞 worker 后等待 cleanup 完成，没有在等待期间调用 `channel.stop()` / Supervisor restart，也没有模拟 `delete_file()` 瞬时失败。

这违反第四轮 §3.5 所要求的“无法确认清理时登记可恢复任务”，也破坏开发计划 F3.2 的 binding 生命周期隔离与附件失败清理保证。

**影响：**

- stop/restart 后，已取消或未准入附件可能继续写入并永久留在 owner sandbox；
- 远端删除的瞬时失败没有恢复点，残留不会在后续启动被扫描；
- shutdown 清空 task 引用后无法再观测或告警未完成清理。

**建议修复：**

1. 将关键 attachment cleanup 与 card/progress 等可取消后台任务分开管理；`stop()` 对 cleanup 做有界 drain，不应直接取消后丢引用。
2. 超过 shutdown deadline 的 cleanup 写入可恢复的持久化任务/outbox，并在 startup/周期任务重试。
3. 让 remote/host 删除返回结构化结果；remote 删除未确认时不能把 cleanup 标记成功，采用有界退避和最终告警/健康态。
4. 增加“阻塞 sync → 取消 dispatcher → stop/restart → 释放 worker”的回归，最终断言 host 与 remote 都为空；再增加 remote delete 首次失败、重试成功，以及进程重启恢复用例。

---

#### 3.3 [P1] async Feishu dispatcher 同步 acquire AIO sandbox，可阻塞所有 binding

**相关位置：**

- `backend/app/channels/feishu.py:1054-1056`
- `backend/packages/harness/deerflow/sandbox/sandbox_provider.py:29-39`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:580-633`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:830-862`

**问题说明：**

`_sync_published_files()` 是 async dispatcher 路径，却直接调用同步 `sandbox_provider.acquire(thread_id, user_id=owner_user_id)`。AIO provider 的同步 acquire 会执行 thread/file lock、backend discovery、容器创建和同步 readiness polling，新 sandbox 探活最长可到约 60 秒；这些操作全部发生在 Gateway 主事件循环上。

本轮已经为抽象 provider 与 AIO provider 实现了 owner-aware `acquire_async()`，但 Feishu 路径没有使用它。单个 binding 的冷启动或故障 provisioner 因此能冻结同一事件循环中的其他 binding、API 和 lifecycle 操作，违反设计 §6.3 与开发计划 F3.2 的 per-binding failure isolation。

**影响：**

- 一个附件消息可让全部 Feishu binding 数十秒无响应；
- Supervisor stop/restart、健康检查和其他 Gateway 请求会一起延迟；
- AIO backend 故障被放大为进程级可用性问题。

**建议修复：**

1. 在 async 路径使用 `await sandbox_provider.acquire_async(thread_id, user_id=owner_user_id)`。
2. 对 acquisition 使用受平台硬上限约束的 deadline；超时映射为安全外部错误并释放未启动 reservation。
3. 增加 stalled AIO acquisition 并发回归：一个 binding 阻塞时，另一个 binding 的消息和 stop/restart 仍能及时完成。

---

### 4. Spec 轴：P2 问题

#### 4.1 [P2] 正常 sandbox sync 没有应用级 deadline，可在 Run 创建前长期占用 reservation

**相关位置：**

- `backend/app/channels/feishu.py:1062-1073`
- `backend/app/channels/feishu.py:1074-1095`

**问题说明：**

正常路径通过 `await asyncio.shield(sync_task)` 等待 `sandbox.update_file_from_path()`，没有应用级 timeout。底层 AIO client 的长 timeout 不能替代 Published admission deadline；sync 发生在 Run 创建之前、quota reserve 之后，因此 Release 的 `max_run_seconds` 尚未开始约束它。远端卡住时可长时间占用 reservation 与 dispatcher。

取消路径虽然有 2 秒 cleanup join deadline，但只有上层先取消时才生效，无法限制正常 admission 自身。

**建议修复：**

1. 为单文件和整批 sandbox sync 设置平台硬上限与剩余 admission budget。
2. timeout 后进入与取消相同的 deferred cleanup/recovery 状态机，并安全释放未启动 reservation。
3. 增加永久阻塞 sync 回归，断言 deadline 内返回、未创建 Run、reservation 被正确释放且最终无 host/remote 残留。

---

### 5. Standards 轴

#### 5.1 书面标准检查

未发现书面标准硬违规：

- README/CLAUDE 已同步，满足 `backend/CLAUDE.md` 的文档更新要求；
- 未引入 Harness → App 反向依赖；
- 新增公共 API 具备类型、docstring 与测试。

#### 5.2 判断性设计 smell（不改变 Spec 严重级别）

1. **Duplicated Code / Shotgun Surgery：** owner 解析、校验及 `(thread_id, user_id)` 传播重复分散在 SandboxProvider、Local/AIO provider 多层。owner 契约变化需要同时修改多个入口和内部方法，容易再次出现“部分路径 owner-aware、部分路径仍依赖 ambient context”的状态。
2. **Data Clumps：** sandbox、owner、lock 由多个平行字典维护。Local LRU eviction 只删除 sandbox mapping，AIO release/destroy 也没有统一处理 owner binding，多个容器的生命周期容易漂移。建议把 thread sandbox binding 聚合成单一记录，并用一个原子生命周期入口完成 acquire/reuse/release/evict。

---

### 6. 第四轮 finding 关闭状态

| 第四轮 finding | 第五轮状态 | 说明 |
|---|---|---|
| 3.1 progress drain 取消错误释放 reservation | **已关闭** | started-state 契约统一，post-start 异常转 detached recovery |
| 3.2 timeout cleanup 可无限等待 | **已关闭** | cancel、worker join 与 progress cleanup 均已有界 deadline |
| 3.3 SDK 整包缓冲，不是真流式下载 | **已关闭** | async HTTP 原始 chunk 流式读取和双层大小检查已落地 |
| 3.4 sandbox / worker owner 未贯穿 | **部分关闭** | provider owner binding 已修复；Run/Thread 持久化和 model 校验仍早于 owner scope，见 3.1 |
| 3.5 取消 `to_thread()` 后可能留 host/sandbox 文件 | **部分关闭** | 下载 partial 与常规 cleanup 已改善；deferred cleanup 会被 stop 取消，删除失败不可恢复，见 3.2 |
| 4.1 README/CLAUDE 未同步 | **已关闭** | 最终准入顺序、边界、owner 与 cleanup 语义已补充 |
| 4.2 公共附件 API docstring 不完整 | **已关闭** | Args/Returns/Raises 与 owner/取消契约已补齐 |

本轮 3.3 与 4.1 是在第四轮修复引入/重构的 sandbox admission 路径上新确认的问题，不属于对已关闭 finding 的重复计数。

---

### 7. 验证记录

#### 7.1 聚焦回归

对 M3、legacy channel、附件、sandbox、user context 与 harness boundary 的较大范围组合执行结果：

```text
319 passed, 8 skipped, 7 failed, 6 warnings in 51.80s
```

7 项失败均位于本轮未修改的 Windows/platform 基线路径：

- 2 项在 setup 创建 symlink 时因当前账户缺少权限失败：`WinError 1314`；
- 5 项是 LocalSandbox 既有的 Windows path reverse-resolution、`/bin/sh` 与 write/read 路径语义失败；本轮 LocalSandbox 差异只新增 `delete_file()`，未改动这些路径。

本报告没有把这些环境/基线失败判定为本轮代码回归，也不据此声称对应安全用例已通过。

随后对本轮新增/变更核心行为单独运行 5 个测试文件及 Local explicit-owner 用例，并排除上述 2 个 symlink setup 用例：

```text
91 passed, 1 warning in 7.46s
```

现有测试全绿仍不能覆盖第 3 节问题：test autouse user context 掩盖了无认证 Feishu dispatcher，cleanup 测试未调用 `stop/restart`，也没有 stalled sync/acquire 并发用例。

#### 7.2 静态、格式与差异检查

```text
ruff check --no-cache <17 changed Python files>: All checks passed!
ruff format --check --no-cache <17 changed Python files>: 17 files already formatted
git diff --check 529b4d6f...52114791: passed
```

本轮没有新增或修改数据库 migration。

#### 7.3 尚未完成的 Gate

- 未重新执行全量 backend `make test`；历史 Windows 基线失败仍存在。
- 未在具备 symlink 权限的 Windows 或 Linux CI 补跑两项上传目标安全用例。
- 未执行真实 PostgreSQL、双 Feishu App 和远程 AIO sandbox smoke。
- 未验证进程 stop/restart 后的持久化附件 cleanup recovery。

---

### 8. 建议修复顺序

1. 先把 trusted owner scope 提升到 Published `start_run()` 最外层，并补无 autouse user 的真实 SQL 回归。
2. 将 attachment cleanup 从可取消 background task 中分离，增加 stop 有界 drain、持久恢复和远端删除重试。
3. 把 Feishu sandbox acquisition 改为 `await acquire_async()`，补跨 binding 非阻塞回归。
4. 为正常 sandbox sync 设置 admission deadline，并统一复用 cancel/timeout cleanup 状态机。
5. 收敛 provider 的 owner/sandbox/lock 平行状态，避免生命周期漂移。
6. 重跑聚焦测试、全 backend、Linux/symlink、真实 PostgreSQL、双 Feishu App 与远程 AIO sandbox Gate。

---

### 9. 最终判定

**Ready to merge：No。**

第四轮的 Run started-state、cleanup deadline、网络流式下载与文档问题已经关闭，但 owner scope 的建立时机仍阻断真实 SQL Published Feishu Run，关键附件清理在 stop/restart 与远端删除失败时仍不可靠，同步 AIO acquire 还会破坏 binding 隔离。完成第 3、4 节修复并补齐对应回归后，建议进行第六轮复审。

<a id="m3-r5-fix"></a>

## 第 5 轮修复报告

**日期：** 2026-07-16  
**关联 Review：** [2026-07-16-m3-feishu-channel-partial-code-fifth-review.md](#m3-r5)  
**状态：** 第五轮 Review 列出的 3 项 Spec P1 与 1 项 Spec P2 已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| Published owner scope 晚于 Run/Thread 持久化 | 已修复 | `start_run()` 在 model allowlist 校验、`RunManager.create_or_reject()`、ThreadMeta upsert 和 worker 创建之前进入可信 `runtime_user_scope(owner)` 与 owner effective-config scope；worker 继承同一 ContextVar，调用方在返回、失败或取消后恢复 | `@no_auto_user` + 真实 SQLite SQL Run/Thread repositories 断言两行 `user_id=owner-a`；仅存在于 owner effective config 的自定义 model 可启动；worker 取消后调用方 ContextVar 为空 |
| deferred cleanup 被 stop/restart 取消，远端删除不可恢复 | 已修复 | cleanup task 与 card/progress task 分组；stop 只对 cleanup 做 2 秒有界 drain，不取消或丢引用；不确定 cleanup 先原子写入 per-job JSON outbox，远端删除最多重试 3 次；startup 与 30 秒周期任务恢复；Supervisor 保持连接同时持久化 redacted cleanup health | 阻塞 sync → 取消 → stop → 释放 worker 后 host/remote 均为空；首次 delete 失败、第二次成功；永久失败留下 outbox，新 binding 实例恢复后 outbox/remote 清空；cleanup health 可在不停止 binding 的情况下切换 unhealthy/healthy |
| async dispatcher 同步 acquire AIO sandbox | 已修复 | Feishu admission 使用 `acquire_async()`；兼容 provider 的 fallback 也通过 `to_thread()`；acquire 有 15 秒 deadline；超时/取消后继续跟踪晚完成 acquisition 并释放 sandbox capacity | 一个 binding 的 acquire 阻塞时，另一个 binding 的附件 admission 与 stop 在 200 ms 内完成；acquire deadline 返回后，晚完成 sandbox 被 release |
| 正常 sandbox sync 没有应用级 deadline | 已修复 | 非挂载 sandbox sync 增加 60 秒单文件与 120 秒整批 deadline；timeout 与 cancellation 复用同一 durable cleanup 状态机 | 永久阻塞 sync 在 deadline 内抛出安全 timeout，未等待 Run 创建；释放 worker 后 host/remote 均为空；既有 Published runtime 回归确认 materialization 失败只执行 `release_unstarted()`，不调用 executor/settlement |

---

### 2. 最终运行时不变量

#### 2.1 Published owner 生命周期

- `PublishedAgentContext.owner_user_id` 在 `start_run()` 的最外层建立受信任 scope，不依赖 Feishu dispatcher 的 ambient browser user。
- owner effective config 在 model allowlist 校验前生效，因此 Resolver 已认可的 owner custom model 不会被 global-only allowlist 二次误拒。
- pending Run 与 ThreadMeta 的 SQL 写入、worker `create_task()`、middleware、uploads、outputs 和最终 attachment resolution 使用同一 owner。
- child worker 持有复制后的 owner/effective-config ContextVars；调用 `start_run()` 的父 task 在成功返回、异常和取消路径均恢复原上下文。

#### 2.2 异步附件准入 deadline

- sandbox provider acquisition 只走 async lifecycle；平台 admission deadline 为 15 秒。
- acquisition 在 deadline 后仍可能由底层不可取消线程/后端完成，因此 late-acquisition cleanup 会等待结果并调用 provider `release()`，避免长期占用 active capacity。
- 非挂载 sandbox 的单文件同步最多 60 秒，整批同步最多 120 秒；两者都发生在 Run 创建前，并受应用级边界约束。
- acquire/sync timeout 作为附件准入失败返回，Published runtime 只释放按精确 `run_id` 预绑定但尚未启动的 reservation，不创建 Run 或 usage settlement。

#### 2.3 Durable attachment cleanup

- card/progress/recovery loop 属于可取消 background tasks；可能决定租户附件残留的 cleanup tasks 使用独立集合。
- binding stop 对 cleanup 最多 drain 2 秒；超过 deadline 的 task 保留强引用继续运行，不被 stop/restart 主动取消。
- 每个不确定 cleanup 在 `${DEER_FLOW_HOME:-.deer-flow}/published-attachment-cleanup/` 使用独立 JSON 文件和 atomic replace 落盘，只记录 binding、owner、thread 与受限 `/mnt/user-data/uploads/*` virtual paths，不记录凭据或任意 host path。
- remote delete 最多尝试 3 次并有界退避；remote 未确认或 host delete 失败时 outbox 不完成，记录 error/critical log 并上报 unhealthy。
- binding startup 和运行期 30 秒 recovery pass 重新获取 owner-scoped sandbox 并幂等删除；只有 remote 与 host 都确认删除后才移除 outbox。

---

### 3. 自动化验证

#### 3.1 第五轮直接回归

执行 owner SQL lifecycle、Feishu parser/admission、Supervisor health、owner channel API 与 Published Run flow：

```text
97 passed, 1 warning in 8.76s
```

覆盖：

- `@pytest.mark.no_auto_user` + 真实 SQL Run/Thread owner 持久化；
- owner custom model 与 worker cancellation ContextVar 恢复；
- stop/restart cleanup drain、remote delete retry、outbox restart recovery；
- stalled acquire 的跨 binding 非阻塞、acquire deadline 与 late release；
- sync deadline 与最终 host/remote cleanup；
- running binding 的 cleanup unhealthy/healthy 持久化更新。

#### 3.2 M3 聚焦集

执行 README/CLAUDE 所列 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
303 passed, 8 skipped, 5 failed, 6 warnings in 48.25s
```

5 项失败均来自本轮未修改的 Windows LocalSandbox 基线路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项是 Windows host path 反向映射/roundtrip 语义，1 项要求本机不存在的 `/bin/sh`。第五轮变更没有修改 `local_sandbox.py`；这些失败与第五轮 Review 的基线记录一致。本报告不把它们声明为通过。

#### 3.3 静态、格式与编译检查

```text
ruff check --no-cache <7 changed Python files>: All checks passed!
ruff format --check --no-cache <7 changed Python files>: passed
python -m compileall app/channels/feishu.py app/channels/supervisor.py app/gateway/services.py: passed
git diff --check: passed
```

本轮没有新增或修改数据库 migration。附件 cleanup recovery 使用应用状态目录内的 per-job outbox。

#### 3.4 全量 backend Gate

`pytest tests -q` 在本地运行 300 秒后到达工具 deadline，只推进到约 24%，未生成最终测试汇总，因此本报告不声明全量 backend 通过。超时前已经出现多项非本轮聚焦路径失败；需要在 CI 或更长运行窗口重新执行并取得完整报告。

---

### 4. 仍需部署环境完成的 Gate

以下内容不能由本地 fake/SQLite 回归替代：

1. 真实 PostgreSQL 下验证无 HTTP user context 的 Published Feishu Run/Thread owner 落库与 custom-model 启动。
2. 两个真实 Feishu App 的并行长连接、stop/restart、凭据轮换、卡片进度与大文件 smoke。
3. 真实远程 AIO/provisioner 的冷启动 15 秒边界、late acquisition release、60/120 秒 sync deadline 与进程重启 outbox recovery。
4. 多 Gateway replica 共享 `${DEER_FLOW_HOME}` 时的 cleanup job 幂等竞争与 redacted health 更新。
5. 在 Linux CI 或修复 Windows LocalSandbox 基线后重跑完整 M3/全 backend 套件。

---

### 5. 最终判定

**第五轮 Review 的 3 项 P1 与 1 项 P2：代码侧已关闭。**

第五轮直接回归全部通过，M3 聚焦集除 5 项已知 Windows LocalSandbox 基线外通过。本报告不把全量 backend 超时或第 4 节的真实 Feishu/PostgreSQL/远程 sandbox Gate 声明为通过；完成这些部署验证后再做最终 merge 判定。

<a id="m3-r6"></a>

## 第 6 轮复审

**状态：** 已复审，待修复
**日期：** 2026-07-16

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第五轮固定点：`5211479182c83c09a837f05e4d83764f2823af30`
- 当前 `HEAD` 仍为 `5211479182c83c09a837f05e4d83764f2823af30`；本轮修复尚未提交，复审目标是工作区差异。
- 固定差异：`git diff 5211479182c83c09a837f05e4d83764f2823af30 -- <9 个相关 backend 文件>`
- 实现差异规模：9 个文件，1116 行新增、50 行删除。
- 第五轮 review 与修复报告是未跟踪文档，作为本轮规范和修复声明来源读取，不计入上述实现差异规模。
- 工作区已有的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx` 及其他既有未跟踪文件不属于本轮修复，未纳入结论。
- 复审采用 Spec 与 Standards 两条独立轴；以下严重级别保留各轴原始判断，不跨轴重新排序。

---

### 1. 复审结论

第五轮的 owner lifecycle 与正常 sandbox sync deadline 已真实关闭：Published `start_run()` 在 model 校验、Run/Thread SQL 持久化和 worker 创建前建立 owner/effective-config scope；Feishu sandbox acquisition 已切到 async lifecycle；单文件与整批 sandbox sync 也有 60/120 秒应用级边界。对应 `@no_auto_user` SQL、owner custom model、跨 binding 非阻塞和 timeout 回归均通过。

但 durable cleanup 与 late acquisition 补偿仍未达到可合并标准。本轮 Spec 轴确认 **4 个 P1、3 个 P2**：同步启动恢复在 Supervisor 全局锁内执行；outbox 可在 producer 仍可能写入时被恢复器提前完成；binding 删除可让 job 永久失去恢复者；late acquire 会裸 `release` 可能已被其他请求复用的 sandbox；另外 health、永不返回的 late acquisition 和周期恢复任务仍有可靠性缺口。

Standards 轴未发现书面标准硬违规，记录 3 个判断性设计 smell。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Published owner scope 已覆盖完整启动生命周期：** owner ContextVar 与 effective config 在 model allowlist、Run/Thread SQL 持久化和 worker 创建前生效，父 task 返回后恢复。
- **真实 SQL owner 回归已补齐：** `@pytest.mark.no_auto_user` + SQLite SQL repositories 断言 Run 与 ThreadMeta 均落到 `owner-a`，worker 内也保持同一 owner。
- **owner custom model 不再被 global-only allowlist 误拒：** model 校验发生在 owner effective config 内。
- **async sandbox acquisition 主路径已落地：** Feishu 使用 `acquire_async()`；同步兼容 provider 通过 `to_thread()`，不会直接阻塞 Gateway event loop。
- **正常 sandbox sync deadline 已落地：** acquisition 15 秒、单文件 sync 60 秒、整批 sync 120 秒，timeout/cancellation 进入 cleanup 安排。
- **stop 不再主动取消 critical cleanup：** card/progress/background tasks 与 `_cleanup_tasks` 分组；stop 对 cleanup 做 2 秒 drain 后保留强引用。
- **远端删除具备有限重试，cleanup job 已有本地 outbox：** JSON 使用临时文件替换，startup 与周期任务能够读取同 binding job。
- **README/CLAUDE 已同步，新增行为具备定向测试。**

---

### 3. Spec 轴：P1 问题

#### 3.1 [P1] binding 启动在 Supervisor 全局锁内同步恢复全部 cleanup job，破坏跨 binding 隔离

**相关位置：**

- `backend/app/channels/feishu.py:605-659`
- `backend/app/channels/feishu.py:1334-1366`
- `backend/app/channels/supervisor.py:277-290`
- `backend/app/channels/supervisor.py:394-401`

**问题说明：**

动态 `FeishuChannel.start()` 在 WebSocket ready handshake 之前同步 `await recover_published_attachment_cleanups()`。Supervisor 的 `start_binding()` / `load_active_bindings()` 又在单个进程级 `_lifecycle_lock` 内等待整个 `channel.start()`。

恢复会串行遍历该 binding 的所有 job。每个 job 最多先等待 15 秒 sandbox acquire，而 `sandbox.delete_file()` 自身没有应用级调用 deadline；job 数量也没有单次恢复上限或总预算。一个 binding 的大 backlog、故障 provisioner 或挂起 delete 因此能长期占住 Supervisor 全局锁，使其他 binding 的 start、stop、restart 和 health transition 全部等待。

这违反开发计划 F3.2 的“单个绑定启动失败不影响其他绑定”与总验收 #14 的动态生命周期隔离。新增“一个正常消息不受另一个 stalled acquire 影响”的测试只覆盖消息准入，没有覆盖 Supervisor 持锁启动恢复。

**建议修复：**

1. `start()` 只做快速、只读的 backlog 检查并标记 unhealthy，WebSocket ready 后把恢复交给 per-binding 后台 coordinator；不要在 ready handshake 前同步清空全部 job。
2. 将进程级 lifecycle lock 拆为 registry 锁与 per-binding lock，不能跨外部网络、sandbox 或 cleanup I/O 持有全局锁。
3. 为单次 recovery pass 设置 job 数、总时长和单次 delete deadline；未完成 job 留给下一轮。
4. 增加双 binding 回归：A 的 recovery acquire/delete 永久阻塞时，B 的 start/stop/restart 仍在短 deadline 内完成。

---

#### 3.2 [P1] outbox 可在 sync producer 结束前被恢复器确认完成，之后重新产生无记录残留

**相关位置：**

- `backend/app/channels/feishu.py:1289-1314`
- `backend/app/channels/feishu.py:1334-1375`
- `backend/app/channels/feishu.py:1407-1461`

**问题说明：**

取消或 timeout 后，代码先持久化 cleanup job，再等待最多 2 秒让不可取消的 `to_thread(update_file_from_path)` producer 退出；producer 未结束时，job 已经对周期恢复、新 channel 实例或其他 Gateway replica 可见。

job 没有 `producer_pending/ready` phase、lease、claim 或 fencing token。恢复器可以在旧 producer 仍阻塞时：

1. 删除当时可见的 remote/host 文件；
2. 将 outbox JSON unlink，认为 cleanup 已完成；
3. 随后旧 producer 恢复并再次写入 remote 文件。

如果进程或旧 channel 在 producer 完成后的第二次 in-memory cleanup 前退出，remote 文件已经重新出现，而 durable job 已被提前删除，后续没有任何恢复依据。restart 测试只在旧 producer 已释放且首次 delete 已失败后才创建新 channel，未覆盖“恢复先于 producer 完成”的窗口。

这破坏第五轮要求的“只有 remote 与 host 删除都确认后才完成 outbox”；在仍可能写入的 producer 存在时，一次瞬时 delete 不能构成最终确认。

**建议修复：**

1. 把 job 建模为持久状态机：`producer_pending → ready_to_delete → deleting → completed`。
2. 同进程 coordinator 在 producer 真正退出后以原子 CAS/fencing token 推进到 `ready_to_delete`；普通周期恢复不能处理仍有活跃 producer lease 的 job。
3. startup 在确认原进程 lease 已过期后才接管 `producer_pending` job，因为进程重启意味着旧 producer 已不存在。
4. 增加回归：worker 阻塞时启动 recovery/restart，确认 job 不会提前完成；释放 worker 并模拟旧实例退出后，最终 remote/host 和 outbox 均为空。

---

#### 3.3 [P1] cleanup pending 时仍允许删除 binding，进程退出后 outbox 永久无人恢复

**相关位置：**

- `backend/app/channels/feishu.py:744-767`
- `backend/app/channels/feishu.py:1155-1169`
- `backend/app/channels/feishu.py:1378-1389`
- `backend/app/gateway/routers/published_agent_channels.py:303-315`

**问题说明：**

DELETE 路由对 active binding 调用 `stop_binding()`，但 stop 对 critical cleanup 只 drain 2 秒；pending task 与 outbox 仍存在时，路由随后直接删除 binding row 和 secret。

当前 outbox 只由同一个 `binding_id` 的 channel startup/30 秒周期任务扫描。binding row 被删除后，Supervisor 不会再实例化该 binding。若旧进程在 in-memory cleanup 完成前退出，job、host/remote 残留将永久没有恢复者。现有恢复设计因此覆盖 restart，却没有覆盖第五轮报告明确列出的 binding 删除生命周期。

**建议修复：**

1. 将 cleanup recovery 提升为不依赖活跃 binding/secret 的 Gateway 级 janitor；job 已包含 owner、thread 与受限 virtual path，删除不需要 Feishu credential。
2. 或在 binding 删除前要求 cleanup 全部完成；超时则返回冲突/accepted-delete 状态并保留 tombstone，直到全局 recovery 完成再物理删除。
3. 增加 `pending cleanup → DELETE binding → 模拟进程重启` 回归，最终必须删除 remote、host、outbox 和 tombstone。

---

#### 3.4 [P1] late acquisition 无条件 release 可能释放另一个请求正在使用的同 thread sandbox

**相关位置：**

- `backend/app/channels/feishu.py:1175-1238`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:668-677`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:881-905`

**问题说明：**

acquire timeout/cancellation 后，Feishu 保留 shielded acquisition task；task 晚返回任意字符串 sandbox id 时，补偿逻辑无条件调用 `sandbox_provider.release(sandbox_id)`。

但 AIO `acquire_async()` 会优先复用同 thread 的进程内 sandbox。典型竞态是：请求 A 正在创建/使用 thread sandbox，请求 B 等待相同 thread lock 并超时；B 的 late task 随后返回 A 已经激活的 cached id。B 的补偿 `release()` 会从 `_sandboxes` 与 `_thread_sandboxes` 删除该活跃映射并放入可淘汰 warm pool，导致 A 的后续 `get()` 失败或容器被驱逐。

当前 provider contract 只返回裸 id，调用方无法知道本次 acquire 是新建 lease、复用还是仅观察到已有资源，因此不能安全地通过裸 id 做补偿释放。现有测试的 fake provider 每次返回独占 id，没有覆盖 reuse。

**建议修复：**

1. 让 provider 返回具有 ownership/lease token 的 acquisition handle，并仅释放本次 acquire 实际持有的 lease；provider 内部用 refcount 或 generation 做条件释放。
2. 或提供 provider 级 cancel/abandon API，由 provider 决定 late completion 是否需要回收，调用方不要按 sandbox id 猜测所有权。
3. 增加同 thread 双请求回归：第二次 acquire timeout 后晚返回第一个请求的 id，不得移除第一请求仍在使用的 active mapping。

---

### 4. Spec 轴：P2 问题

#### 4.1 [P2] mounted/local cleanup 删除失败后仍可能把 binding 报为 healthy

**相关位置：**

- `backend/app/channels/feishu.py:1274-1287`
- `backend/app/channels/feishu.py:1334-1375`

**问题说明：**

recovery 对 `sandbox_id == "local"` 或 `uses_thread_data_mounts` 的分支中，如果 `_delete_published_host_files()` 返回 `False`，代码只 `continue`：job 保留，但没有设置 `_attachment_cleanup_unhealthy=True`。当本轮没有其他失败时，方法最后也不会因为 `completed != len(jobs)` 自动标记 unhealthy。

Supervisor 因而可能持久化 `health=healthy`，虽然 outbox 和 host 残留仍存在。这与 F3.2 的每 binding 健康态以及 README/CLAUDE 的“pending outbox keeps binding unhealthy”声明不一致。

**建议修复：**

- 让 health 从当前 binding 的有效 outbox/invalid job/in-flight 状态派生，而不是由多个并发路径直接写一个 bool；任何未完成 job 都必须 unhealthy。
- 增加 mounted host unlink 失败回归，断言 outbox 保留且 Supervisor/数据库 health 为 unhealthy，成功重试后才恢复 healthy。

---

#### 4.2 [P2] acquire deadline 只约束前台请求，late cleanup 本身可永久等待且不可恢复

**相关位置：**

- `backend/app/channels/feishu.py:1193-1238`
- `backend/app/channels/feishu.py:1718-1729`

**问题说明：**

前台在 15 秒后返回 timeout，但 `_release_late_sandbox_acquisition()` 会无限等待 shielded acquire task。provider 永不返回时，该 cleanup task 永久保留 channel、provider 和 request 相关引用；stop 只等待 2 秒且不取消它。late acquisition cleanup 也没有 durable job，进程退出时无法确认远端 provisioner 是否已创建容量。

**建议修复：**

- 将 acquisition 的取消/补偿纳入 provider 自身的 lease 状态机，并给后台等待设置最终 deadline 与可观测状态。
- 如果后端 create 可在调用方退出后完成，持久化 acquisition operation id，由 provider/Gateway janitor 查询并条件释放。
- 增加永不返回 acquisition、进程 shutdown 与后端晚创建三类测试。

---

#### 4.3 [P2] 一次 health 持久化异常会永久终止该 binding 的周期 cleanup recovery

**相关位置：**

- `backend/app/channels/feishu.py:1378-1405`
- `backend/app/channels/supervisor.py:338-361`

**问题说明：**

30 秒 recovery loop 在每次 `recover_published_attachment_cleanups()` 后直接 `await _runtime_health_callback(...)`。如果数据库 health update 瞬时失败，异常会逃出整个 while loop；task 只被 done callback 记录日志，不会重启。此后仍在 outbox 的失败 job 将不再周期重试，直到人工 restart binding 或重启 Gateway。

**建议修复：**

- recovery loop 必须逐轮捕获非取消异常、记录有界退避并继续；cleanup retry 不能依赖 health 写入成功。
- 将 cleanup execution 与 health projection 解耦，health 更新失败保留 dirty projection，由下一轮补写。
- 增加 repository `update_health` 首次失败、恢复后下一轮 cleanup/health 均成功的回归。

---

### 5. Standards 轴

#### 5.1 书面标准检查

未发现书面标准硬违规：

- README/CLAUDE 已同步，满足 `backend/CLAUDE.md` 的文档更新策略；
- 改动位于 App 层，没有引入 Harness → App 反向依赖；
- 新增行为具有类型、公共 docstring 与测试；
- Ruff 与格式检查通过。

#### 5.2 判断性设计 smell（不改变 Spec 严重级别）

1. **Divergent Change：** `feishu.py:1102-1562` 让同一个 Channel 同时承担 HTTP 下载、sandbox admission、JSON outbox、恢复调度、删除重试和健康上报；本轮该文件新增约 500 行。建议拆出 `PublishedAttachmentLifecycle` 与 `CleanupOutbox`，Channel 只负责平台消息编排。
2. **Duplicated Code / Data Clumps：** `_background_tasks` / `_cleanup_tasks` 以及两套 track/finalize 逻辑同形，`(task, name, msg_id)` 持续成组传播。建议使用 typed `TaskRegistry`，通过 lifecycle policy 表达 cancel、drain 与 durable ownership。
3. **Primitive Obsession：** 单个 `_attachment_cleanup_unhealthy: bool` 同时表示 durable backlog、invalid job、in-flight cleanup 和删除失败，且被实时 cleanup 与周期恢复并发写入，无法准确表达真实状态。建议串行 coordinator，并从结构化 job/error 状态派生 health projection。

---

### 6. 第五轮 finding 关闭状态

| 第五轮 finding | 第六轮状态 | 说明 |
|---|---|---|
| 3.1 owner scope 晚于 Run/Thread 持久化 | **已关闭** | scope 覆盖 model、SQL persistence、worker creation；真实 SQL/no-auto-user 回归通过 |
| 3.2 deferred cleanup 被 stop 取消、删除失败不可恢复 | **部分关闭** | stop 不再取消 cleanup、远端删除有重试、outbox 已落地；producer fencing、binding delete/global recovery 和 bounded startup 仍缺失，见 3.1–3.3 |
| 3.3 async dispatcher 同步 acquire sandbox | **主问题已关闭，补偿路径仍有 P1** | async acquisition 不阻塞 event loop；late completion 裸 release 可能破坏复用 sandbox，见 3.4 |
| 4.1 正常 sandbox sync 无应用 deadline | **已关闭** | 15/60/120 秒 admission boundary 已落地，timeout 进入 cleanup 安排 |

---

### 7. 验证记录

#### 7.1 第五轮直接回归

执行 owner SQL lifecycle、Feishu parser/admission、Supervisor、owner channel API 与 Published Run flow：

```text
97 passed, 1 warning in 10.83s
```

这些测试证明 owner scope、async acquire 主路径、常规 stop drain、单实例 outbox retry 与 sync deadline 生效，但未覆盖本报告第 3、4 节的跨实例 producer fencing、binding DELETE、same-thread reuse、mounted unlink failure 和 health callback failure。

#### 7.2 M3 聚焦集

执行 README/CLAUDE 所列 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
303 passed, 8 skipped, 5 failed, 6 warnings in 48.41s
```

5 项失败均来自本轮未修改的 Windows LocalSandbox 基线路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项是 Windows host path 反向映射/roundtrip 语义，1 项要求本机不存在的 `/bin/sh`。本轮未修改 `local_sandbox.py`，因此没有把这些失败判定为本轮回归，也不据此声称对应用例已通过。

#### 7.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <7 changed Python files>: All checks passed!
ruff format --check --no-cache <7 changed Python files>: 7 files already formatted
python -m compileall <3 changed source files>: passed
git diff --check <fixed worktree diff>: passed
```

本轮没有新增或修改数据库 migration；cleanup recovery 使用应用状态目录内的 JSON outbox。

#### 7.4 尚未完成的 Gate

- 未取得全量 backend `pytest tests -q` 的最终通过报告。
- 未在 Linux CI 或修复 Windows LocalSandbox 基线后跑通完整 M3 集。
- 未执行真实 PostgreSQL、双 Feishu App、远程 AIO/provisioner 与多 Gateway replica smoke。
- 未验证 producer/recovery fencing、binding 删除后的全局 cleanup、same-thread late acquisition lease 与 process-crash recovery。

---

### 8. 建议修复顺序

1. 先为 outbox 增加 producer phase、lease/claim 与 fencing，阻止 worker 结束前被恢复器提前完成。
2. 将 cleanup recovery 提升为 binding-independent 全局 janitor，或以 tombstone 阻止 pending cleanup 的 binding 被物理删除。
3. 改造 sandbox acquisition contract，引入 lease/ownership token，禁止 late completion 按裸 sandbox id release。
4. 从 Supervisor 全局 lifecycle lock 中移除同步 recovery；使用 per-binding coordinator、总预算和单次 I/O deadline。
5. 从结构化 cleanup 状态派生 health，修复 mounted delete failure，并让周期 loop 在 health 写入失败后继续。
6. 补齐上述竞态回归，再重跑第五轮直接集、M3、全 backend、Linux、真实 PostgreSQL/Feishu/AIO 与多副本 Gate。

---

### 9. 最终判定

**Ready to merge：No。**

第五轮的 owner scope 与正常 admission deadline 已关闭，但当前 outbox 仍可能在 producer 结束前被提前完成，binding 删除后也可能永久失去恢复者；late acquisition 补偿还可能释放其他请求正在使用的 sandbox。完成第 3、4 节修复并补齐跨实例、删除和 lease 回归后，建议进行第七轮复审。

<a id="m3-r6-fix"></a>

## 第 6 轮修复报告

**日期：** 2026-07-16  
**关联 Review：** [2026-07-16-m3-feishu-channel-partial-code-sixth-review.md](#m3-r6)  
**状态：** 第六轮 Review 列出的 4 项 Spec P1 与 3 项 Spec P2 已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| Supervisor 全局锁内同步恢复 cleanup backlog | 已修复 | Supervisor lifecycle lock 改为 per-binding lock；`FeishuChannel.start()` 只做本地 backlog 投影，WebSocket ready 后才启动 recovery coordinator；active bindings 并发启动；单次 recovery 限制为最多 25 jobs / 10 秒，并给 acquire/delete 独立 deadline | A binding 的 `start()` 永久阻塞时，B 的 start/restart/stop 均在 200 ms 内完成；阻塞 recovery 不延迟 WebSocket ready；stalled remote delete 在应用 deadline 内返回并保留 job |
| recovery 可在 sync producer 结束前提前完成 outbox | 已修复 | cleanup job 持久化为 `producer_pending → ready_to_delete → deleting`；producer token 持续 heartbeat 续租，worker 真正退出后才在文件锁内推进 phase；delete 使用 claim token、lease、版本与 fencing；进程崩溃后仅接管过期 lease | 旧 sync worker 阻塞且可能二次写入时，新 channel recovery 返回 0，job/remote 均保留；worker 退出后才删除 remote/host/outbox；Gateway janitor 可接管已过期 producer lease |
| binding 删除后 job 永久失去恢复者 | 已修复 | Gateway 启动独立全局 janitor，按共享 outbox 中的 binding IDs 恢复，不依赖 active binding row、Feishu secret 或 WebSocket；DELETE 在 backlog 存在时返回 409，并保留 row/secret；停止期间新出现 backlog 时恢复 active runtime | inactive binding 的 expired-producer job 在 `load_active_bindings()` 后由 janitor 清除；pending outbox 下 DELETE=409，row 与当前 encrypted secret 均保留，job 清除后重试 DELETE 成功 |
| late acquisition 按裸 sandbox ID release 可能破坏同 thread 复用 | 已修复 | `SandboxProvider` 新增 `SandboxAcquisition`、`acquire_with_lease_async()`、`accept_acquisition()`、`abandon_acquisition()`；Feishu 成功路径 accept、超时路径 abandon；AIO 记录 active-before 与 accepted-use generation，仅条件释放本次引入且未被后继接受的容量 | abandon 一个复用 handle 后，第一请求的 `_thread_sandboxes` 与 active sandbox 保持不变；Feishu late completion 只调用 abandon，测试显式禁止裸 `release()` |
| mounted/local 删除失败仍可能投影 healthy | 已修复 | recovery 以有效 outbox/invalid/pending/claim 结果决定最终 health；mounted host unlink 失败显式 unhealthy，只有 job 全部完成后恢复 healthy | mounted unlink 首次失败时 outbox 保留且 `attachment_cleanup_healthy=False`；成功重试移除 outbox 后才恢复 true |
| late acquisition cleanup 可永久等待 | 已修复 | foreground 15 秒 deadline 之外新增 30 秒最终补偿 deadline和 0.5 秒 cancel drain；永不返回 task 被取消并释放引用；AIO backend create 使用 shielded operation，取消后晚返回的 `SandboxInfo` 由 provider 后台 destroy | never-returning acquisition 在最终 deadline 被取消，cleanup task 集合归零且 health unhealthy；取消中的 backend create 晚返回后调用 destroy，未注册 active sandbox |
| health 持久化异常会终止周期 recovery | 已修复 | recovery execution 与 health projection 分开捕获；非取消异常只记录，下一轮继续 cleanup 并重试 dirty health projection | `update_health` 等价 callback 首次抛错后，第二轮 recovery 与 health projection 均继续并成功 |

---

### 2. 最终运行时不变量

#### 2.1 Binding 生命周期隔离

- Supervisor 只在同一 `binding_id` 内串行 start/stop/restart/runtime health；不存在跨外部网络、WebSocket、sandbox 或 cleanup I/O 持有的进程级 lifecycle lock。
- `load_active_bindings()` 并发启动各 active binding；单个 binding 启动失败或阻塞不延迟 peers。
- `FeishuChannel.start()` 在 ready handshake 前只读取本地 outbox 并投影 unhealthy；实际 recovery 是 ready 后的 per-binding background task。
- recovery pass 最多读取 25 个 jobs，总预算 10 秒；未处理或未完成 job 留给下一轮。

#### 2.2 Durable producer 与 delete fencing

- 不确定 sync cleanup 在 worker 仍可能写入时以 `producer_pending` 落盘，包含不可猜测 producer token 与 lease deadline。
- 同进程 active producer token 阻止本进程其他 channel 接管；heartbeat 每 5 秒把 30 秒 producer lease 原子续期。
- producer 真正退出后，持 token 的 coordinator 在 file lock 内推进为 `ready_to_delete`；进程重启只能接管已过期 producer lease。
- delete 前必须取得带 15 秒 lease 的 `deleting` claim；另一个进程只能在 claim 过期后 fencing 接管。正常失败会释放 claim 回 `ready_to_delete`，进程崩溃则由 lease 恢复。
- remote delete 单次调用 deadline 为 2 秒，最多重试 3 次；remote 与 host 均确认删除后，且 claim token 仍匹配，才能 unlink JSON outbox。

#### 2.3 Binding-independent recovery 与删除

- Supervisor 启动一个 30 秒 Gateway janitor，直接扫描 `${DEER_FLOW_HOME:-.deer-flow}/published-attachment-cleanup/`。
- job 已持久化受信任 owner、thread 与受限 `/mnt/user-data/uploads/*` virtual paths；janitor 不读取 Feishu credential，不要求 active binding 或 WebSocket。
- pending/invalid outbox 下物理 DELETE fail closed：HTTP 409，数据库 row 与 encrypted secret 保留。
- cleanup execution 和 health projection 解耦；repository 瞬时错误不会停止后续 recovery。

#### 2.4 Sandbox acquisition ownership

- timeout-sensitive caller 不再从裸 sandbox ID 推断所有权；provider 返回 typed `SandboxAcquisition` handle。
- foreground 在 admission deadline 内成功后显式 accept；late completion 只交给 provider abandon。
- AIO 对同 thread acquisition 在 thread lock 内记录 existing-active 与 accepted-use generation。abandon 只有在本 operation 引入 active mapping、generation 未被后继接受且 mapping 仍匹配时才 release。
- AIO async backend create 被取消后仍保留 completion task；若 capacity 晚创建，则由 provider destroy，不进入 active cache。
- 永不返回 acquisition 在最终 compensation deadline 后取消；不会无限持有 Channel/provider/request 引用。

---

### 3. 自动化验证

#### 3.1 第六轮直接回归

执行 owner SQL lifecycle、Feishu parser/admission、Supervisor、owner channel API、AIO provider 与 WebSocket lifecycle：

```text
110 passed, 5 warnings in 17.16s
```

覆盖：

- blocked binding start 与 recovery 的跨 binding 隔离；
- producer lease/heartbeat、restart fencing、delete claim 与 mounted health；
- inactive binding 的 Gateway janitor recovery 与 pending DELETE 409 retention；
- managed acquisition accept/abandon、same-thread reuse 与 late backend create destroy；
- never-returning acquisition 的最终 cancellation；
- health projection 首次失败后的下一轮恢复。

#### 3.2 M3 聚焦集

执行 README/CLAUDE 所列 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
313 passed, 8 skipped, 5 failed, 6 warnings in 42.08s
```

5 项失败与第五/第六轮 Review 基线一致，均来自本轮未修改的 Windows LocalSandbox 路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项是 Windows host path 反向映射/roundtrip 语义，1 项要求本机不存在的 `/bin/sh`。本轮未修改 `local_sandbox.py`，因此不把这些失败判定为第六轮回归，也不声明对应测试通过。

#### 3.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <12 changed Python files>: All checks passed!
ruff format --check --no-cache <12 changed Python files>: 12 files already formatted
python -m compileall <6 changed source files>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

本轮没有新增或修改数据库 migration。cleanup phase/lease/claim 状态仍使用应用状态目录内的 per-job JSON outbox与 file lock。

#### 3.4 全量 backend Gate

本轮重新执行全量 `pytest tests -q`，在 300 秒工具 deadline 时推进到 58%，没有生成最终测试汇总；超时前已出现多项非本轮聚焦路径失败。本报告不声明全量 backend 通过。

---

### 4. 仍需部署环境完成的 Gate

1. 真实 PostgreSQL 下验证 owner SQL lifecycle、health projection retry 与 DELETE 409/重试流程。
2. 两个真实 Feishu App 的并行长连接、per-binding start/stop/restart、凭据轮换与 backlog health smoke。
3. 真实远程 AIO/provisioner 验证冷启动取消、late backend create destroy、managed handle generation 与 2 秒 delete deadline。
4. 至少两个 Gateway replicas 共享数据库与 `${DEER_FLOW_HOME}`，验证 producer heartbeat、file-lock claim fencing、claim crash takeover 和 binding-independent janitor。
5. 真实进程 kill（producer_pending、deleting、backend create 三个窗口）后重启，确认 remote、host、outbox 最终收敛。
6. Linux CI 或修复 Windows LocalSandbox 基线后重跑完整 M3/全 backend 套件。

---

### 5. 最终判定

**第六轮 Review 的 4 项 P1 与 3 项 P2：代码侧已关闭。**

第六轮直接回归全部通过；M3 聚焦集除 5 项既有 Windows LocalSandbox 基线外通过。当前可以进入第七轮代码复审，但在全量 backend、Linux CI 和第 4 节真实多副本/Feishu/AIO crash-recovery Gate 完成前，本报告不宣称最终 Ready to merge。

<a id="m3-r7"></a>

## 第 7 轮复审

**状态：** 已复审，待修复
**日期：** 2026-07-17

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第六轮固定点：`5211479182c83c09a837f05e4d83764f2823af30`
- 当前 `HEAD` 仍为 `5211479182c83c09a837f05e4d83764f2823af30`；第五、六轮修复均叠加为未提交工作区差异，无法从 Git 单独切出“仅第六轮”提交。
- 固定差异：`git diff 5211479182c83c09a837f05e4d83764f2823af30 -- <14 个相关 backend 文件>`。
- 实现差异规模：14 个文件，2450 行新增、78 行删除。
- 第五/六轮 review 与修复报告是未跟踪文档，作为规范和修复声明来源读取，不计入上述实现差异规模。
- 工作区已有的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx` 及其他既有未跟踪文件不属于本轮复审，未纳入结论。
- 复审结构参考 M1 第七轮报告，并继续采用 M3 的 Spec 与 Standards 两条独立轴；严重级别保留各轴判断，不跨轴重新排序。

---

### 1. 复审结论

第六轮要求的核心方向已经落地：Supervisor 生命周期锁已拆到 binding 级；WebSocket ready 不再等待 cleanup；outbox 具备 producer lease、delete claim 与 fencing；Gateway janitor 不依赖 binding row/secret；DELETE 在已知 backlog 下返回 409；sandbox acquisition 改为 typed handle；mounted 删除失败和 health callback 异常也有定向回归。

但当前仍未达到可合并标准。本轮 Spec 轴确认 **3 个 P1、4 个 P2**：binding DELETE 的 quiesce 与物理删除之间仍有生命周期 TOCTOU；取消中的 AIO backend create 会无条件销毁晚返回容量，可能误杀后继已接管的同一 sandbox；异步 OS file-lock 等待的取消路径会并发关闭仍由工作线程使用的句柄。另有 late create 超时后容量泄漏、全局 recovery 实际不受 25-job/10-second 总预算约束且可能饥饿、health 快照竞态，以及 per-binding lock registry 无界增长。

Standards 轴未发现书面标准硬违规，记录 3 个判断性设计 smell。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Supervisor 全局 lifecycle lock 已移除：** start/stop/restart/runtime health 按 `binding_id` 串行，active bindings 并发启动；单 binding 的阻塞启动不再直接占住所有 binding 的同一把锁。
- **WebSocket ready 与 cleanup recovery 已解耦：** dynamic channel 在 ready 前只读取本地 outbox 投影，实际 recovery 在 ready 后由后台 coordinator 执行。
- **producer 与 delete 状态机主路径已落地：** outbox 使用 `producer_pending → ready_to_delete → deleting`，producer heartbeat、claim token、lease 和 file lock 可阻止正常窗口内的提前完成。
- **binding-independent janitor 已落地：** Gateway 可以从共享 outbox 枚举 binding，而不读取 Feishu secret，也不要求 binding 仍处于 active。
- **已知 backlog 下的 DELETE 会 fail closed：** 返回 HTTP 409，并保留数据库 row 与 encrypted secret。
- **裸 sandbox ID 补偿已移除：** Feishu 成功路径 accept typed `SandboxAcquisition`，超时/取消路径只调用 provider 的 abandon。
- **mounted/local 删除失败与 health callback 瞬时异常的直接问题已关闭：** job 保留时 unhealthy，health projection 失败不会终止周期 recovery。
- **第六轮直接回归、Ruff、格式与编译检查通过。**

---

### 3. Spec 轴：P1 问题

#### 3.1 [P1] binding quiesce 与数据库/secret 物理删除不在同一个生命周期临界区

**相关位置：**

- `backend/app/channels/supervisor.py:290-305`
- `backend/app/channels/supervisor.py:407-423`
- `backend/app/gateway/routers/published_agent_channels.py:303-320`

**问题说明：**

`prepare_binding_delete()` 在 per-binding lock 内检查 backlog、停止 runtime、再次检查 backlog，然后返回并释放锁。路由随后才在锁外执行 `repository.delete()` 与 `secrets.delete()`。

因此 DELETE 与 start/restart/credential rotation 之间仍有确定的 TOCTOU：

1. DELETE 在 lock 内停止 runtime，并确认无 backlog；
2. DELETE 返回路由层、释放 lock；
3. 并发 start/restart 取得同一 lock，从仍存在的 row/secret 重建 runtime；
4. DELETE 再删除 row 和 secret；
5. 进程中留下一个没有数据库所有者、无法正常管理且 secret 已被擦除的孤儿 channel。

当前路由测试只覆盖“已有 backlog 时 409 → 清理 job → 顺序重试 DELETE”，没有在 quiesce 与 row delete 之间强制并发 start/restart。该窗口违反设计 §6.3 和开发计划 F3.2/总验收 #14 的单 binding 生命周期安全，也削弱第六轮“物理 DELETE fail closed”的声明。

**建议修复：**

1. 把 row 删除纳入 Supervisor 的同一 per-binding 临界区，并让 secret 删除以删除结果为依据执行；或先持久化不可逆的 `deleting` tombstone，使所有 start/restart/update 路径在物理删除完成前拒绝重建。
2. 不要只暴露 `prepare_*` 后由路由分两阶段提交；提供一个拥有完整 lifecycle transaction/状态机的删除入口。
3. 增加 barrier 回归：DELETE 完成 stop 后暂停，放行并发 start/restart，再继续删除；最终只能是“删除成功且无 runtime”或“删除被拒绝且 row/secret/runtime 一致”。

---

#### 3.2 [P1] 取消中的 backend create 可销毁后继已经接管并接受的同一 sandbox

**相关位置：**

- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:664-731`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:837-875`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:955-1011`

**问题说明：**

managed handle 的 generation fencing 只应用于 `abandon_acquisition()`。当 `_create_sandbox_async()` 在 `backend.create()` 中被取消时，provider 会另起 `_destroy_late_created_sandbox()`；该任务取得晚返回的 `SandboxInfo` 后直接调用 `backend.destroy(info)`，完全不检查 thread mapping、accepted-use version 或 operation token。

同一 thread 的 sandbox ID 是确定性的，因而存在以下竞态：

1. 请求 A 持 file lock 调用 backend create，随后被最终 deadline 取消；A 释放 thread/file lock，但 backend create 在线程中继续；
2. 请求 B 进入同一 thread，backend discovery 发现 A 刚创建的容器，注册并 accept；
3. A 的 late cleanup 收到同一个 `SandboxInfo`，无条件 destroy；
4. B 的 active mapping 仍存在，但底层容器已经被旧操作销毁。

现有 `test_cancelled_async_create_destroys_backend_capacity_that_arrives_late` 只断言“无后继消费者时应 destroy”，没有覆盖 cancel → successor discover/accept → old completion 的窗口。第六轮修复解决了“旧 late waiter 按裸 ID release 后继”的一条路径，但 backend-create 补偿仍有同类 ownership 问题。

**建议修复：**

1. 为 backend create 分配 provider-owned operation/generation token，late completion 只能销毁仍由该 operation 独占且尚未被后继 adopt/accept 的容量。
2. late destroy 前在同一 thread/file-lock 协议下重新检查 active mapping 与 accepted-use version；已经被后继接管时只完成旧 operation，不得 destroy。
3. 增加确定性回归：旧 create 被取消后暂停其返回，B discover 并 accept 同一 sandbox，再放行旧 create；断言 `destroy()` 未被调用且 B 的 `get()` 仍有效。

---

#### 3.3 [P1] 等待跨进程 file lock 时取消，会关闭仍由工作线程使用的锁文件句柄

**相关位置：**

- `backend/app/channels/feishu.py:1490-1515`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:837-875`

**问题说明：**

`_discover_or_create_with_lock_async()` 用 `await asyncio.to_thread(_lock_file_exclusive, lock_file)` 等待 OS lock。若 Feishu 的最终补偿 deadline 在锁仍被其他进程/请求持有时取消 acquire task，协程立即进入 `finally`；此时局部 `locked` 仍为 `False`，代码跳过 unlock，却通过另一个工作线程关闭同一个 `lock_file`。原来的 lock worker 仍可能阻塞或随后获得锁。

这造成对同一文件对象的并发 lock/close：在不同平台上可能表现为锁调用异常、获得后无人 unlock，或错误操作已复用的文件描述符。结果是同 thread 后续 acquisition 可能永久阻塞或失去跨进程互斥。`to_thread` Future 被取消并不会停止底层阻塞调用。

当前测试验证了正常 lock wait 不阻塞 event loop，也验证了 thread lock 的后继释放，但没有覆盖“取消发生在 OS lock 尚未取得”的路径。

**建议修复：**

1. 把 OS lock acquisition 封装成 cancellation-safe operation：取消只取消调用方等待，不得并发 close；底层 worker 最终返回后必须由专门 cleanup 在同一 ownership 协议内 unlock + close。
2. 可复用 `_acquire_thread_lock_async` 的 shield/late-release 思路，但必须对 OS file handle 保留强引用直到 lock worker 已确认结束。
3. 增加跨线程 barrier 回归：先占住 file lock，启动 async acquire 并取消，随后释放原锁；确认旧 waiter 不遗留锁，新的 acquire 能在短 deadline 内完成。

---

### 4. Spec 轴：P2 问题

#### 4.1 [P2] backend create 超过 120 秒后仍会丢失补偿所有权并持续泄漏容量

**相关位置：**

- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:50`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:955-1011`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py:1083-1118`

**问题说明：**

`_destroy_late_created_sandbox()` 最多等待 120 秒。超时后调用 `create_task.cancel()` 并返回，但 `create_task` 包装的是 `asyncio.to_thread(self._backend.create, ...)`；取消 asyncio Task 不会停止底层线程。backend create 如果在 120 秒之后成功，返回的 `SandboxInfo` 已经没有任何消费者，也没有 durable operation id。当前仅靠下次 provider 初始化时的 startup reconciliation，意味着一个长期运行的 Gateway 可在整个进程余生保留未跟踪容量。

同步 `shutdown()` 也没有等待或接管 `_late_create_cleanup_tasks`，所以它不是该窗口的可靠恢复者。这只部分关闭了第六轮 4.2 的“late cleanup 可永久等待且不可恢复”。

**建议修复：**

- 不要通过取消包装 `to_thread` 的 Task 假设 backend 调用停止；保留一个最终回调直到真实 Future 完成，或持久化 backend operation id 并由周期 janitor 查询、adopt/条件销毁。
- 让 shutdown/reconciliation 能观察未完成 create operation，而不是只枚举进程启动前已经存在的容器。
- 增加 create 超过 compensation deadline、但在同一进程稍后成功的回归，最终必须被 adopt 或 destroy。

---

#### 4.2 [P2] “25 jobs / 10 秒”没有覆盖发现与全局调度，且固定前 25 个 job 会饥饿后续 ready job

**相关位置：**

- `backend/app/channels/feishu.py:187-230`
- `backend/app/channels/feishu.py:1409-1422`
- `backend/app/channels/feishu.py:1728-1760`
- `backend/app/channels/supervisor.py:444-458`

**问题说明：**

recovery deadline 在 `_read_attachment_cleanup_jobs()` 完整扫描目录之后才创建，`jobs[:25]` 只限制执行，不限制读取。全局 janitor 又先扫描一次全部 JSON 取得 binding IDs，再对所有 binding 无并发上限地 `gather()`；每个 binding coordinator 都重新扫描全部目录。因此一次全局 pass 的实际成本是近似 `O(binding_count × job_count)`，总 acquisition/delete 并发也不是 25。

此外没有排序、优先级或持久游标。若目录枚举稳定地把 25 个持续 heartbeat 的 `producer_pending` job 放在前面，后续已经 `ready_to_delete` 的 job 每轮都被切掉，可能无限饥饿。第六轮修复报告所称“recovery pass 最多读取 25 个 jobs，总预算 10 秒”与当前实现不一致。

**建议修复：**

1. 由单个全局 coordinator 每轮只解析每个 job 一次，在扫描、claim、acquire 和 delete 之前就执行统一 deadline、并发 semaphore 和 job 上限。
2. 使用持久/轮转 cursor，或优先选择 claimable `ready_to_delete` / expired lease job，确保活跃 producer 不会永久占据窗口。
3. 增加 25 个 active producer + 第 26 个 ready job、多 binding 大目录及 stalled acquire 的负载回归，验证总扫描/并发/时长均有界且 ready job 最终完成。

---

#### 4.3 [P2] cleanup health 仍由并发路径覆盖单个 bool，旧快照可把新 backlog 误报为 healthy

**相关位置：**

- `backend/app/channels/feishu.py:1350-1389`
- `backend/app/channels/feishu.py:1619-1653`
- `backend/app/channels/feishu.py:1728-1772`

**问题说明：**

`recover_published_attachment_cleanups()` 开始时无条件把 `_attachment_cleanup_unhealthy` 设为 `False`，读取一次 jobs 快照，最后在 `completed == len(jobs)` 时再次清为 `False`。与此同时，前台 admission 可以持久化新 job 并把同一个 bool 设为 `True`，另一个 cleanup execution 也会读写该值。

因此旧 recovery 快照可能在新 outbox 已写入后覆盖其 unhealthy 状态；下一次 30 秒轮询前，Supervisor/数据库可以暂时显示 healthy。delete 路由会直接扫描 outbox，所以不一定误删，但 F3.2 要求的 per-binding health 与真实 durable backlog 不一致。第六轮 mounted delete 失败的直接分支已修复，health 的并发派生问题仍未关闭。

**建议修复：**

- 不让多个任务直接写共享 bool；从 file-locked store 的当前 durable jobs、active producers/claims 与 invalid-state generation 派生 health。
- recovery 完成时以 snapshot generation/CAS 提交 health；发现期间有新 generation 时必须保持 unhealthy 并触发下一轮。
- 增加 barrier 回归：旧 recovery 读取空/旧快照后暂停，前台写入新 job，再放行 recovery；最终 health 必须保持 unhealthy。

---

#### 4.4 [P2] per-binding lock registry 在 binding churn 下无界增长

**相关位置：**

- `backend/app/channels/supervisor.py:145-156`
- `backend/app/channels/supervisor.py:407-423`
- `backend/app/channels/supervisor.py:487-502`

**问题说明：**

`_binding_locks` 对每个见过的 `binding_id` 永久保存一个 `asyncio.Lock`。binding 删除、runtime 停止和 Supervisor shutdown 都不会移除条目。owner 可以持续创建/删除 binding；即使每个 Agent 同时只有一个 active binding，长生命周期 Gateway 仍会按历史 binding 总数持续增长该字典。

直接在 `prepare_binding_delete()` 返回时 `pop()` 也不安全，因为同一旧 lock 上可能已有 waiter，贸然移除会让新调用得到第二把 lock。需要显式的 keyed-lock 引用/等待者生命周期。

**建议修复：**

- 使用带 refcount/waiter count 的 keyed lock registry，仅在 binding 已物理删除、无 owner、无 holder、无 waiter 时回收。
- 增加大量 create/delete/recreate 与并发 waiter 回归，既断言 registry 收敛，也断言同一 binding 不会同时出现两把有效 lock。

---

### 5. Standards 轴

#### 5.1 书面标准检查

未发现书面标准硬违规：

- README/CLAUDE 已同步；
- Harness 没有反向依赖 App；
- 新增公共 API 具有类型标注、docstring 与对应测试；
- Ruff、格式和编译检查通过。

#### 5.2 判断性设计 smell（不改变 Spec 严重级别）

1. **Divergent Change：** `feishu.py:1227-2014` 让 `FeishuChannel` 同时负责 WebSocket/卡片、下载、JSON outbox、文件锁、租约/claim 状态机、sandbox 补偿与 health 投影；当前累计新增约 1000 行。建议拆出 `PublishedAttachmentCleanupStore` 与 `CleanupCoordinator`。
2. **Duplicated Code / Repeated Switches：** `feishu.py:1253-1407,1580-1700` 多个转换重复“加锁 → 读取 → 检查 phase/token → replace/version+1 → 写回”，phase 分支又散布在恢复与执行路径。建议由领域状态对象集中提供原子 transition。
3. **Duplicated Code / Data Clumps：** `aio_sandbox_provider.py:598-731` 的三种 acquire 路径重复 owner 校验、thread lock、绑定和内部 acquire；多个平行 dict 保存同一 sandbox 生命周期。建议统一为返回 lease handle 的内部入口，旧 API 自动 accept，并用聚合记录承载 sandbox/owner/version/activity。

---

### 6. 第六轮 finding 关闭状态

| 第六轮 finding | 第七轮状态 | 说明 |
|---|---|---|
| 3.1 Supervisor 全局锁内同步恢复 cleanup backlog | **部分关闭** | per-binding lock、ready 后恢复和单 binding 执行 deadline 已落地；全局 janitor 的扫描、fan-out 与公平性仍不受声明的总预算约束，见 4.2 |
| 3.2 recovery 可在 sync producer 结束前完成 outbox | **已关闭主竞态** | producer phase/heartbeat/lease 与 delete claim/fencing 已落地，未发现 producer 活跃时被正常恢复器提前完成的路径 |
| 3.3 binding 删除后 job 永久失去恢复者 | **部分关闭** | global janitor 与 backlog 409 已落地；quiesce 和物理删除仍非原子，并发 start 可产生孤儿 runtime，见 3.1 |
| 3.4 late acquire 裸 release 破坏同 thread 复用 | **部分关闭** | typed handle 与 abandon generation 已落地；backend-create late destroy 与 OS lock cancel 仍缺 ownership/cancellation fencing，见 3.2–3.3 |
| 4.1 mounted/local 删除失败仍投影 healthy | **已关闭直接分支** | unlink 失败保留 outbox 且 unhealthy；通用 health 快照仍有并发覆盖，见 4.3 |
| 4.2 late acquisition cleanup 可永久等待且不可恢复 | **部分关闭** | Feishu 最终 deadline 和普通晚返回 destroy 已落地；超过 120 秒的 `to_thread` create 仍丢失补偿所有权，见 4.1 |
| 4.3 health 持久化异常终止周期 recovery | **已关闭** | recovery 与 health projection 分开捕获，下一轮继续执行 |

---

### 7. 验证记录

#### 7.1 第六轮直接回归

执行 Gateway service、Feishu parser/admission、Supervisor、owner channel API、AIO provider 与 WebSocket lifecycle：

```text
110 passed, 5 warnings in 35.34s
```

这些测试证明第六轮已有的 happy path 与定向故障注入仍通过，但没有覆盖本报告的 DELETE 两阶段竞态、successor adopt 后的 old late destroy、取消中的 OS file-lock waiter、超过 120 秒的 create，以及 25+ job 公平性。

#### 7.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件。第二次完整运行结果：

```text
313 passed, 8 skipped, 5 failed, 6 warnings in 59.49s
```

5 项失败与第五/第六轮基线一致，来自本轮未修改的 Windows LocalSandbox 路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

首次完整运行还出现一次 `test_loading_active_bindings_isolates_start_failures` 的数据库 health 断言失败；该用例随后独立重复 20 次全部通过，第二次完整 M3 聚焦集也通过，因此本轮不把它列为已证实 finding，但保留为并发 Gate 稳定性观察。

#### 7.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <12 changed Python files>: All checks passed!
ruff format --check --no-cache <12 changed Python files>: 12 files already formatted
python -m compileall <6 changed source files>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

#### 7.4 未完成 Gate

- 本轮未重新执行全量 backend `pytest tests -q`；第六轮全量运行在 300 秒时无最终汇总。
- M3 聚焦集仍有 5 项 Windows LocalSandbox 基线失败，不能声明 M3 Review Gate 全绿。
- 真实 PostgreSQL、双 Feishu App、远程 AIO/provisioner、多 Gateway replica、真实进程 kill 与 Linux CI Gate 仍需部署环境验证。

---

### 8. 修复优先级

1. 先把 binding 物理删除纳入单一 lifecycle 状态机/临界区，关闭 DELETE → concurrent start 的孤儿 runtime 窗口。
2. 给 backend create/late destroy 加 operation generation fencing，并把 OS file-lock acquisition 改成 cancellation-safe ownership。
3. 为超过最终 deadline 的 backend operation 提供持久或持续可观测的补偿者，不能通过取消 `to_thread` Task 丢失结果。
4. 把 outbox 发现、调度、执行统一到有总预算、有并发上限、有公平游标的 coordinator。
5. 从 durable generation 派生 cleanup health，并实现安全可回收的 keyed binding lock registry。
6. 增加上述并发 barrier/负载回归后，重跑直接回归、M3 聚焦集、全量 backend 与部署环境 Gate。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭第 3 节的 3 个 P1：DELETE 不能在 quiesce 后被并发 start 重建；旧取消 create 不能销毁后继已接受的 sandbox；取消中的 OS file-lock waiter 不能遗留锁或并发关闭工作线程仍在使用的句柄。第 4 节的 durable compensation、bounded/fair recovery、health 一致性与 lock registry 也应形成确定性回归；同时 M3/全量 backend 与真实多副本、Feishu、AIO crash-recovery Gate 仍需补齐。

<a id="m3-r7-fix"></a>

## 第 7 轮修复报告

**日期：** 2026-07-17  
**关联 Review：** [2026-07-17-m3-feishu-channel-partial-code-seventh-review.md](#m3-r7)  
**状态：** 第七轮 Review 列出的 3 项 Spec P1 与 4 项 Spec P2 已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：binding quiesce 与物理删除之间存在 lifecycle TOCTOU | 已修复 | Supervisor 在同一 ref-counted per-binding lifecycle lock 内执行 backlog 检查、runtime stop、二次检查和 owner-scoped row delete；路由按实际删除行擦除 secret。credential rotation 也进入同一临界区；startup 对 `list_active()` 快照重新查行 | DELETE 在 repository barrier 内暂停时，并发 start/rotation 均等待；删除提交后得到 not-found。startup 取得旧 active 快照后并发删除，也不会启动孤儿 runtime |
| P1：旧取消 create 会销毁后继已接管的同一 sandbox | 已修复 | 每个 backend create 分配 operation token，并记录 thread、sandbox、owner 与 use generation；late compensation 重新取得同一 thread/file lock，检查 active mapping、tracked info/warm pool 与 accepted-use generation 后才 destroy | A 取消后，B 注册并 accept 同一 sandbox，再放行 A；`destroy()` 未调用且 B 的 `get()` 有效。无后继时晚返回容量仍销毁 |
| P1：取消 OS file-lock waiter 会关闭 worker 正在使用的句柄 | 已修复 | file open + exclusive lock 合并成 shielded worker operation；取消只停止调用方等待，worker 最终取得的 handle 由专用 cleanup unlock + close | lock worker 被 barrier 阻塞时取消，句柄保持可用；原持有者释放后旧 waiter 完成清理，下一 live acquire 在短 deadline 内成功 |
| P2：create 超过 120 秒后丢失补偿所有权 | 已修复 | 120 秒改为告警 deadline，不再取消包装 `to_thread` 的 task；operation registry 与 late cleanup 一直保留到真实 backend call 返回；shutdown 显式记录未完成 operation | create 超过缩短后的 deadline 再成功，最终仍 destroy，operation registry 收敛为空 |
| P2：25 jobs / 10 秒不覆盖全局调度且 ready job 可饥饿 | 已修复 | global janitor 每轮只解析每个 JSON candidate 一次；deadline 从 discovery 前开始；全局最多选择 25 个 claimable jobs、最多 4 并发。active lease 在选取前排除，并用 file-locked persisted cursor 轮转 | 25 个 active producer 后的第 26 个 ready job 本轮完成；30 个跨 binding ready jobs 第一轮完成 25、第二轮完成 5；慢 discovery 计入总 deadline |
| P2：旧 health 快照可覆盖新 backlog | 已修复 | health 改为 local generation CAS；job write/transition/delete 在 file-locked mutation 中更新 durable generation。recovery 校验 discovery generation，并在 healthy 前重新从 durable store 投影 | 旧 recovery 暂停后持久化新 job，再放行旧 recovery；最终 `attachment_cleanup_healthy` 保持 false |
| P2：per-binding lock registry 无界增长 | 已修复 | keyed lock entry 记录 holder/waiter `users` 与 `retired`；物理删除只标记 retired，最后一个既有 waiter 退出后才删除 entry；shutdown 也退休空闲 entries | 删除期间排队 20 个 start waiter，只存在一个 lock entry；全部看到 not-found 后 registry 收敛为空 |

---

### 2. 最终运行时不变量

#### 2.1 Binding 生命周期与删除

- start、stop、restart、credential rotation、runtime health/error 和 physical delete 按同一 `binding_id` 串行，不影响其他 binding。
- delete 只有两种结果：backlog 存在时返回 409 并保留 row/secret；或者 stop 完成、row 删除提交后才释放 lock，后继 lifecycle 只能看到 not-found。
- secret 删除使用 Supervisor 实际删除返回的 row；`load_active_bindings()` 获得 lock 后重新查询当前 row/status。
- deleted keyed lock 在 holder/waiter 全部退出后回收；retired entry 尚有 waiter 时不会创建第二把锁。

#### 2.2 AIO create ownership 与 cancellation-safe locking

- backend create 从开始到真实 completion 始终有 operation token；120 秒只是告警，不代表底层 `to_thread` 已停止。
- 正常成功在注册 active sandbox 后结束 operation；backend/readiness 失败 destroy 后结束；取消把 operation 转交 late compensation。
- late compensation 在 thread lock 与 deterministic sandbox file lock 内检查 successor adoption/use generation；已接管时保留，无接管者时 destroy。
- file-lock worker 独占 open/lock handle。调用方取消后，由 worker completion callback 负责 unlock/close，没有并发 lock/close。

#### 2.3 Bounded/fair cleanup 与 health

- global 10 秒 deadline 在 discovery 前建立；JSON candidate 在该 pass 中只解析一次。
- active producer、未过期 producer lease、active claim 和未过期 claim lease不占 25-job window。
- claimable jobs 通过 persisted cursor 轮转；每轮最多 25 jobs、最多 4 个 execution 并发，每个 acquire/delete 仍受剩余总预算和单调用 deadline 限制。
- per-binding recovery 使用同一 selector；执行阶段不为每个 job 重扫目录，只在最终可能 healthy 时做 durable projection。
- job write、phase transition、claim/release 和 final unlink 更新 file-locked store generation；healthy 只有在 local generation 未改变、discovery generation 稳定且最终 durable projection为空时提交。

---

### 3. 自动化验证

#### 3.1 第七轮直接回归

执行 Supervisor、owner channel API、AIO provider、Feishu parser/cleanup、WebSocket lifecycle 与 Gateway service：

```text
121 passed, 5 warnings in 29.98s
```

覆盖 DELETE/start/rotation/startup barrier、lock registry 20 waiter、successor adoption fencing、超 deadline eventual destroy、OS file-lock cancellation、cleanup 公平/上限/discovery deadline，以及 health generation/CAS。

#### 3.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
324 passed, 8 skipped, 5 failed, 6 warnings in 64.46s
```

5 项失败与第五、六、七轮 Review 基线一致，均来自本轮未修改的 Windows LocalSandbox 路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项为 Windows host path 反向映射/roundtrip，1 项要求本机不存在的 `/bin/sh`。本轮未修改 `local_sandbox.py`，不把它们判定为第七轮回归，也不声明 M3 Gate 全绿。

#### 3.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <12 changed Python files>: All checks passed!
ruff format --check --no-cache <12 changed Python files>: 12 files already formatted
python -m compileall <6 changed source files>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

本轮没有数据库 migration。新增 generation 与 fairness cursor 位于现有 `${DEER_FLOW_HOME:-.deer-flow}/published-attachment-cleanup/` durable store，并使用 file lock。

#### 3.4 全量 backend Gate

重新执行 `pytest tests -q`。运行超过 300 秒仍未生成最终汇总，随后已终止并确认没有残留 Python/pytest/uv 进程。本报告不声明全量 backend 通过。

---

### 4. 尚未关闭的非代码/非本轮 Gate

1. 修复或在 Linux CI 规避 5 项 Windows LocalSandbox 基线后重跑完整 M3 Gate。
2. 在可完成的 CI runner 上取得全量 backend `pytest tests -q` 最终汇总。
3. 真实 PostgreSQL 下验证 concurrent DELETE/start/rotation 和 health projection。
4. 两个真实 Feishu App 验证并行 WebSocket、凭据轮换与 backlog 409。
5. 真实远程 AIO/provisioner 验证 create cancellation、successor adoption 与超过 120 秒的 completion。
6. 至少两个 Gateway replicas 验证全局上限、公平 cursor、generation、producer/claim fencing 和进程 kill 后收敛。

第七轮 Standards 轴的 3 项 design smell 不是书面标准违规，本轮没有进行高风险的大规模模块拆分；cleanup store/coordinator 与 AIO lifecycle 聚合仍可作为后续架构重构任务，但不影响上述 7 个 Spec finding 的行为闭环。

---

### 5. 最终判定

**第七轮 Review 的 3 项 Spec P1 与 4 项 Spec P2：代码侧已关闭。**

直接回归全部通过；M3 聚焦集除 5 项既有 Windows LocalSandbox 基线外通过。由于全量 backend 无最终汇总、真实 PostgreSQL/Feishu/AIO/多副本 crash-recovery Gate 尚未执行，本报告不宣称最终 Ready to merge。

<a id="m3-r8"></a>

## 第 8 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-17

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第七轮固定点：`5211479182c83c09a837f05e4d83764f2823af30`
- 第八轮复审头：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 本轮修复提交：`044fa174 fix(m3): address Feishu channel review findings`
- 固定差异：`git diff 5211479182c83c09a837f05e4d83764f2823af30..044fa17489b1d064286b97ea88dee65ed08060fe -- <14 个相关 backend 文件>`。
- 实现差异规模：14 个 backend 文件，3547 行新增、124 行删除；同一提交还纳入第五至第七轮 review/fix 文档。
- 工作区已有的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx`、图片、备份与临时目录不属于本轮修复提交，未纳入结论。
- 复审结构参考 M1 第七轮报告，并继续采用 Spec 与 Standards 两条独立轴；两条轴的严重级别不跨轴重排。

---

### 1. 复审结论

第七轮的三项关键机制已有实质改进：同进程 binding 删除/start/rotation 现在共享 ref-counted lifecycle lock；取消中的 OS file-lock acquire 会在工作线程真正取得句柄后再释放；AIO create 超过 120 秒不再主动取消结果；全局 cleanup 也新增了总 deadline、执行并发上限和持久 cursor。

但当前仍未达到可合并标准。本轮 Spec 轴发现 **3 个 P1、4 个 P2**：凭据轮换失败不会进入声明的回滚分支并会擦除旧 secret；DELETE 在数据库或 secret 删除失败时仍会留下半完成状态；AIO successor fencing 只检查本进程内存，跨 Gateway 仍可误删已接管 sandbox。除此之外，AIO/Supervisor shutdown、cleanup 扫描公平性以及跨 binding health generation 仍未闭环。

Standards 轴发现 **1 个书面规范违规**：本轮新增的三个 file-lock helper 缺少完整类型标注。另有三组既存/加重的设计 smell，不改变 Spec 轴严重级别。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **同进程 DELETE/start/rotation 的原始 TOCTOU 已关闭**：row 删除已进入同一 per-binding lifecycle 临界区，等待者共享同一个 ref-counted lock entry，retire 后只在最后一个使用者退出时回收。
- **取消中的 OS file-lock acquire 已关闭句柄竞态**：取消方不再提前关闭仍由 lock worker 使用的句柄；worker 最终取得锁后会执行 unlock/close。
- **同进程 successor adoption 已加 generation fencing**：旧 create 的补偿会重新进入 thread/file-lock 协议，并检查本进程 mapping 与 use version。
- **超过 120 秒的 backend create 不再因 warning deadline 丢失结果**：deadline 只记录错误日志，等待任务继续存活到 blocking create 真正完成。
- **cleanup 执行侧已有全局上限**：一次 pass 最多选择 25 个 claimable job，并发执行上限为 4；cursor 能在本次已经发现的集合内轮转。
- **health 已加入本进程 generation CAS**：旧本地快照不能覆盖同一进程内更新过的 dirty generation。
- **keyed binding lock registry 的 churn 泄漏已关闭**：entry 使用 `users`/`retired` 管理，删除和 shutdown 可安全回收 idle entry。
- **第七轮直接回归全部通过**：121 个定向测试通过，新增测试覆盖上述同进程 happy path 与故障注入。

---

### 3. Spec P1 问题

#### 3.1 [P1] 凭据轮换启动失败被转换为 health，回滚分支实际不可达

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)

**问题说明：**

`FeishuSupervisor._start_row()` 在 channel 构造、secret 解密或 `channel.start()` 失败时捕获普通异常，清理 runtime 后返回 `BindingHealth(health="unhealthy", running=False)`，并不抛出。`rotate_binding_credentials()` 在写入新 `app_id/secret_ref` 后，虽然用 `try/except BaseException` 包围 stop/start 并实现了旧 row 回滚，但它只 `await _start_row()`，没有检查返回值。因此最常见的启动失败不会进入 rollback。

路由随后把 Supervisor 的正常返回解释为轮换成功，删除 `previous["secret_ref"]` 并返回 200。最终状态是：数据库永久指向无法启动的新凭据、旧 runtime 已停止、旧 secret 已被不可逆擦除，且调用方看到成功响应。

这违反开发计划 F3.2 的“新 secret 入库 → 重启实例”契约，也使第七轮修复报告所称的 credential rotation rollback 不成立。

**建议修复：**

- 让 rotation 使用会传播启动失败的严格入口，或让 `_start_row()` 返回可判定的结构化结果并在 `running=False` 时进入回滚；`load_active_bindings()` 所需的“失败隔离”应由调用层处理，而不是吞掉所有 start 失败。
- 只有新实例完成 ready handshake 后才能提交轮换并删除旧 secret；失败时恢复旧 row、重新启动旧实例，再删除新 secret。
- 增加确定性回归：新 secret 已落库 → 新 channel start 失败 → API 非 2xx、row/secret_ref 恢复、旧 runtime 再次 running、旧 secret 仍可读取、新 secret 被清理。

#### 3.2 [P1] DELETE 仍不是 row、runtime 与 secret 的失败原子操作

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)

**问题说明：**

`delete_binding()` 在 lifecycle lock 内先停止并移除 runtime，再调用 `repository.delete()`。如果数据库删除抛错或返回 `None`，函数直接退出，不会为原来 active 的 row 恢复 runtime；数据库仍声明 active，但本进程已经停止服务。

数据库删除成功后，路由才在 Supervisor 临界区之外执行 `secrets.delete()`。若 secret store 删除失败，row 已不存在，API 返回 500，`secret_ref` 也没有 durable tombstone/outbox 保存；重试 DELETE 只能得到 404，遗留加密 secret 无法再通过绑定生命周期回收。

所以本轮虽然关闭了“quiesce 后被同进程 start 重建”的竞态，却没有达到第七轮要求的失败原子性：操作必须成功收敛为 row/secret/runtime 全部删除，或拒绝并保持三者仍可管理。

**建议修复：**

- 为删除引入 durable `deleting` tombstone/cleanup outbox，至少持久化 `binding_id + secret_ref + desired status`，所有 start/restart/rotate 在 tombstone 存在时 fail closed。
- DB delete 失败且原 row 为 active 时，在释放 lifecycle lock 前恢复 runtime；若无法恢复，应保留明确、可恢复的 durable health/state，而不是留下“active 但无 runtime”。
- secret 擦除成功前不要丢失最后一个 durable ref；失败应可由重试或 startup janitor 收敛。
- 增加 repository delete exception/`None`、secret delete exception、进程重启恢复三组故障注入测试。

#### 3.3 [P1] AIO late-create fencing 只在单进程生效，另一 Gateway 接管后仍可能被旧进程 destroy

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)
- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py)

**问题说明：**

late compensation 会重新取得 deterministic sandbox 对应的 file lock，这是必要改进；但锁内的 `operations`、`_thread_sandboxes`、`_sandboxes`、`_sandbox_infos`、`_warm_pool` 与 `_sandbox_use_versions` 都是当前 provider 进程内字典。

可复现的跨进程序列为：

1. Gateway A 发起 deterministic backend create，调用方取消，A 释放 acquisition file lock，blocking create 继续；
2. Gateway B 取得同一个 file lock，discover/create 同一个 sandbox ID，注册并 `accept` 后释放锁；
3. A 的旧 create 返回并重新取得 file lock；
4. A 看不到 B 的 mapping/use version，`adopted=False` 且 `accepted_after_start=False`，于是 destroy B 已接管的远端 sandbox。

file lock 只串行化临界区，不能让进程内 generation 变成跨进程事实源。现有 successor test 在同一个 provider 上直接调用 `_register_discovered_sandbox()`，没有覆盖第二个 Gateway/provider。

**建议修复：**

- 在 file lock 保护下写入可跨进程读取的 operation/adoption generation，内容至少包含 sandbox ID、owner/thread、operation token、accepted generation 与状态；补偿必须 compare-and-delete 自己仍拥有的 generation。
- 如果 backend 支持 lease/version/conditional delete，应优先使用 backend 原子 fencing token；不能只按裸 sandbox ID destroy。
- 增加两个独立 provider 实例共享 backend 与 filesystem 的 barrier 测试，强制执行 A cancel → B discover/accept → A completion，并断言 A 不 destroy。

---

### 4. Spec P2 问题

#### 4.1 [P2] AIO shutdown 不接管未完成 create，正常 create 可在 shutdown 后重新注册容量

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)

**问题说明：**

`_create_sandbox_async()` 在 blocking backend create 和 readiness 完成后无条件调用 `_register_created_sandbox()`；期间没有检查 `_shutdown_called`。同步 `shutdown()` 只快照当前 `_sandboxes/_warm_pool` 并记录 `_backend_create_operations` 数量，不等待、取消、接管或持久化未完成 create。

因此一个没有被调用方取消、但在 shutdown 快照时仍处于 create/readiness 的操作，可以在 shutdown 已销毁全部已知容量并返回后继续注册新 sandbox。此后 `_shutdown_called=True` 使再次 shutdown 直接返回，该容量不再被 provider 生命周期清理。若 late-cleanup task 随 event loop 关闭而取消，`_destroy_late_created_sandbox()` 也会直接传播 `CancelledError`，operation registry 不是 durable compensation owner。

**建议修复：**

- shutdown 开始时设置 create admission gate；完成中的 create 在注册前再次检查 shutdown epoch，若已关闭则 destroy 而不是注册。
- 为 async provider 提供可等待的 shutdown/drain，限时等待 operation；超时后把补偿所有权持久化并由下次启动恢复。
- 增加 create barrier → shutdown → create 返回，以及 cleanup task cancel/event-loop close 两组回归。

#### 4.2 [P2] fairness cursor 只覆盖已扫描集合，目录尾部 job 仍可永久饥饿

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

`_select_cleanup_jobs()` 的 cursor 只旋转 `_scan_all_cleanup_jobs()` 已经返回的 jobs；discovery 本身每一轮仍从 `outbox_dir.glob("*.json")` 的固定起点开始，并在 10 秒 deadline 到达时返回当前前缀。只要稳定目录前缀的解析成本持续吃满预算，尾部 job 永远不会进入 cursor，更不可能被调度。

定时故障注入用 20 个 job、每次读取约 10 ms、45 ms discovery deadline 连续跑两轮，结果仍是相同目录前缀：

```text
first  = [job-00, job-01, job-02, job-03]
second = [job-00, job-01, job-02, job-03, job-04]
timed_out = [True, True]
```

此外 `wait_for(asyncio.to_thread(...))` 只能取消 asyncio waiter，不能停止正在阻塞单个文件读取的工作线程；慢/挂起读取可越过总 deadline，并在后续 pass 叠加 worker。

**建议修复：**

- 给 discovery 本身增加持久、原子更新的扫描 cursor/pagination，使用稳定排序并从上次未扫描位置续读；选取 cursor 不能替代发现 cursor。
- 将“发现、选择、claim、执行”纳入同一个可观测总预算，单文件读取也要有可中断/隔离的上限。
- 增加大目录 + 慢前缀的多 pass 测试，断言有限轮数内尾部 ready job 一定被发现并执行。

#### 4.3 [P2] 全局 store generation 与 per-binding health 语义不匹配，租户之间会互相污染健康状态

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

durable store 只有一个全局 `.store-generation`；任何 binding 写 job、heartbeat 或状态转换都会 bump。`_refresh_attachment_cleanup_health()` 却只读取当前 binding 的 jobs，再比较两次全局 generation。另一个 binding 在两次读取之间正常写入，就会让当前无 backlog 的 binding 得到 `store_stable=False` 并被标记 unhealthy，直到下一轮刷新。

定向验证在 binding A 扫描期间写入 binding B job，得到：

```text
after_binding_b_write = False
after_next_refresh = True
binding_a_healthy = True
```

反方向也仍有窗口：第二次 generation 读取结束后，到本地 `_commit_attachment_cleanup_health()` 之间没有跨进程 CAS。同一 binding 的另一个 Gateway 可在此时写入新 job，而旧进程仍把旧空快照提交为 healthy。当前 local generation 只能防住本进程 producer，不能证明共享 durable store 的 per-binding health。

**建议修复：**

- 使用 per-binding durable generation，并在同一个 binding file lock/事务内完成快照校验与 health projection；或直接从可原子查询的 durable backlog 事实派生 health。
- 不要用其他 binding 的变更使当前 binding unhealthy；同一 binding 的远端新 job 也不能被旧快照清为 healthy。
- 增加两个 binding、两个 channel/provider 实例的双向 barrier 测试，分别覆盖 cross-binding false unhealthy 与 same-binding stale healthy。

#### 4.4 [P2] Supervisor shutdown 只快照 `_running`，可与尚未注册的 start 交错并留下 shutdown 后 runtime

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`shutdown()` 只为调用瞬间 `list(self._running)` 中的 binding 创建 stop task。若并发 `start_binding()` 已持有 lifecycle lock、正在等待 `channel.start()`，但尚未写入 `_running`，shutdown 快照看不到它，也没有 `_shutting_down` admission gate 或 active lifecycle task registry。shutdown 随后把 lock entry 标记 retired 并返回；原 start 仍可继续写入 `_running` 和 dynamic channel registry。

现有 shutdown 测试只覆盖“先完成 start，再顺序 shutdown”，没有 barrier 覆盖 start-ready 窗口。

**建议修复：**

- shutdown 起始先关闭新的 start/restart/rotate admission，再等待所有已进入的 lifecycle operation 退出；之后重新快照并 stop，直至 registry 稳定为空。
- start 在 ready 后、注册前检查 shutdown epoch，关闭期间应 stop 新 channel 并拒绝注册。
- 增加 blocked `channel.start()` → concurrent shutdown → release ready 的确定性测试，断言 shutdown 返回后 `_running` 与 dynamic registry 都为空。

---

### 5. Standards 轴

#### 5.1 书面规范违规：新增 file-lock helper 缺少完整类型标注

`backend/CONTRIBUTING.md` 要求函数签名使用类型标注。本轮新增的以下函数不完整：

- `aio_sandbox_provider.py:81`：`_open_and_lock_file()` 缺返回类型；
- `aio_sandbox_provider.py:91`：`_unlock_and_close_file()` 缺 `lock_file` 参数类型；
- `aio_sandbox_provider.py:98`：`_acquire_file_lock_async()` 缺返回类型。

建议使用一致的 `TextIO`/`IO[str]` 类型补齐参数和返回值，并保留现有 cancellation-safe ownership 语义。

其余书面要求未发现新增违规：README/CLAUDE 已同步；新增测试存在；Harness 没有反向 import `app.*`；公共 API docstring 未发现缺失；Ruff、格式与编译检查通过。

#### 5.2 判断性设计 smell（不改变 Spec 严重级别）

1. **Divergent Change / Feature Envy：** `feishu.py` 让 `FeishuChannel` 同时负责 WebSocket、下载、durable outbox、cleanup 状态机、全局调度与 health；全局 janitor 还要实例化完整 channel 才能复用 cleanup。建议拆出 `PublishedAttachmentCleanupStore` 和独立 coordinator。
2. **Repeated Switches / Duplicated Code：** cleanup 的 phase/token/lease 转换分散在多条“加锁 → 读取 → 校验 → replace/version+1 → 写回”路径，建议由领域状态对象集中提供原子 transition。
3. **Duplicated Code / Data Clumps：** AIO 三套 acquire 流程重复 owner/lock/bind/accept，同一 sandbox 生命周期仍由多张平行 dict 表示。建议统一内部 lease handle，并用一个聚合记录承载 operation/owner/version/activity。

---

### 6. 第七轮问题关闭状态

| 第七轮问题 | 本轮状态 | 说明 |
|---|---|---|
| P1：DELETE quiesce 与 row/secret delete 的 TOCTOU | **部分关闭** | 同进程生命周期竞态已关闭；DB/secret 删除失败原子性仍未关闭 |
| P1：旧取消 create destroy 后继已接管 sandbox | **部分关闭** | 同 provider generation fencing 已实现；跨 Gateway 的 adoption 不可见 |
| P1：取消 OS file-lock waiter 提前关闭句柄 | **已关闭** | eventual unlock/close 由 worker 接管，定向回归通过 |
| P2：超过 120 秒后丢失 compensation ownership | **部分关闭** | warning deadline 不再取消 create；shutdown/event-loop close 仍无 durable owner |
| P2：25 jobs / 10 秒未覆盖发现与公平调度 | **部分关闭** | 选择/执行有上限和 cursor；discovery 仍固定从目录头部开始 |
| P2：health stale snapshot | **部分关闭** | 本进程 generation CAS 已实现；全局 generation 污染 per-binding health，跨进程提交窗口仍在 |
| P2：per-binding lock registry 无界增长 | **已关闭** | ref-counted entry 在 retire 且 users=0 后安全回收 |

本轮新增确认的 credential rotation rollback、DELETE failure UOW 和 Supervisor shutdown/start 问题，不是上述“已关闭”项的重复描述。

---

### 7. 验证记录

#### 7.1 第八轮直接回归

执行 Supervisor、owner channel API、AIO provider、Feishu parser/cleanup、WebSocket lifecycle 与 Gateway service：

```text
121 passed, 5 warnings in 23.84s
```

这些测试证明现有 happy path 和新增的同进程故障注入通过，但没有覆盖本报告的 rotation start failure、DELETE storage failure、双 provider successor adoption、shutdown barrier、discovery cursor 与跨 binding generation。

#### 7.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 测试文件：

```text
324 passed, 8 skipped, 5 failed, 6 warnings in 58.41s
```

5 项失败与第五至第七轮基线一致，均来自本轮未修改的 Windows LocalSandbox 路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项为 Windows host path 反向映射/roundtrip，1 项要求本机不存在的 `/bin/sh`。本轮不把它们判定为第八轮回归，也不声明 M3 Gate 全绿。

#### 7.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <12 changed Python files>: All checks passed!
ruff format --check --no-cache <12 changed Python files>: 12 files already formatted
python -m compileall <6 changed source files>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

Ruff 当前规则没有覆盖第 5.1 节的完整签名类型要求，因此静态检查通过不代表该书面规范已满足。

#### 7.4 专项行为验证

- 慢目录扫描连续两轮都只返回稳定前缀并 `timed_out=True`，确认选择 cursor 无法推进 discovery 尾部。
- binding A health 刷新期间写入 binding B job，会令 A 本轮错误返回 unhealthy；下一次无并发写入时才恢复。
- rotation 与 DELETE failure findings 由固定控制流确认：`_start_row()` 吞掉普通启动异常；row delete 与 secret delete 分属两个无 durable handoff 的阶段。

#### 7.5 未完成 Gate

- 本轮未重新执行全量 backend `pytest tests -q`；第七轮修复报告的全量运行在 300 秒时仍无最终汇总。
- 真实 PostgreSQL、双 Feishu App、远程 AIO/provisioner、多 Gateway replica、真实进程 kill 与 Linux CI Gate 仍需部署环境验证。
- 当前 M3 聚焦集仍有 5 项 Windows LocalSandbox 基线失败，不能声明完整 Review Gate 全绿。

---

### 8. 修复优先级

1. 先修复凭据轮换的严格 ready/rollback 语义，确保失败不返回 200、不删除旧 secret。
2. 把 DELETE 建模为 durable、可重试的 row/runtime/secret 状态机，关闭 DB 与 secret store 两个失败窗口。
3. 将 AIO create/adoption generation 持久化或下沉到 backend conditional delete，补双 provider fencing 测试。
4. 为 AIO 与 Supervisor 增加 shutdown admission gate、operation drain 和 durable compensation handoff。
5. 给 cleanup discovery 增加持久扫描 cursor，并改为 per-binding durable generation/原子 health projection。
6. 补齐 file-lock helper 类型标注与本报告所有 barrier/故障注入回归，再重跑聚焦、全量 backend 和部署环境 Gate。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭第 3 节的 3 个 P1：失败轮换不能擦除旧凭据并返回成功；DELETE 不能在 DB/secret 删除失败后留下不可恢复的半状态；旧 Gateway 的 late create 不能按裸 sandbox ID destroy 另一 Gateway 已接受的后继容量。第 4 节的 shutdown、发现公平性和跨 binding/cross-process health 一致性也应形成确定性回归；同时完整 backend 与真实多副本、Feishu、AIO crash-recovery Gate 仍需补齐。

<a id="m3-r8-fix"></a>

## 第 8 轮修复报告

**日期：** 2026-07-17
**关联 Review：** [2026-07-17-m3-feishu-channel-partial-code-eighth-review.md](#m3-r8)
**状态：** 第八轮 Review 列出的 3 项 Spec P1、4 项 Spec P2 与 1 项 Standards 类型标注问题已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：凭据轮换启动失败未进入回滚 | 已修复 | rotation 使用严格 ready 入口；新 runtime 未 ready 时抛出 `BindingStartError`，恢复旧 `app_id/secret_ref` 并重新启动旧 runtime。Owner API 清理新 secret、保留旧 secret并返回 502 | API 故障注入覆盖新 secret 入库、新 channel start 失败、旧 row/runtime/secret 恢复与新 secret 擦除 |
| P1：DELETE 的 row/runtime/secret 失败原子性 | 已修复 | 新增数据库 `deleting` tombstone 与 `delete_previous_status`；删除顺序为 tombstone → stop → secret erase → physical row delete。start/restart/rotate/activate/deactivate/update credentials 对 tombstone fail closed；startup 自动重试 tombstone | 覆盖 tombstone 写入异常、repository delete exception/`None`、secret delete exception、重启恢复、backlog 409 与并发 lifecycle |
| P1：AIO late-create fencing 仅单进程有效 | 已修复 | deterministic sandbox 的 file lock 内写入 durable lifecycle generation、operation token 与状态；另一 provider discover/adopt 会推进 generation；旧补偿仅 compare-and-delete 自己仍拥有的 generation | 两个独立 provider 共享 backend/filesystem，强制 A cancel → B discover/accept → A completion；旧 provider 未调用 destroy |
| P2：AIO shutdown 后 create 可重新注册 | 已修复 | shutdown 先关闭 create admission；注册动作在同一 provider lock 内再次检查 shutdown。已返回 backend capacity 在 shutdown 后完成时会被 destroy 而非注册；async cleanup 被取消时，补偿所有权原子移交 backend worker/daemon fallback | create barrier → shutdown → create return 后得到明确失败；另覆盖 cleanup 在等待 create 与执行 async compensation 两个阶段被取消，capacity 均最终 destroy |
| P2：cleanup discovery 尾部可永久饥饿 | 已修复 | 新增与执行选择 cursor 分离的 persisted discovery cursor，稳定排序并在解析候选前推进；单文件读取由两个 bounded daemon slots 隔离并受剩余 pass deadline 限制，挂起读取不会叠加无界 worker | 20 个 job、慢读取和短 deadline 连续多 pass，尾部 `slow-job-19` 在有限轮数内被发现；原 25/4 全局上限测试保持通过 |
| P2：全局 generation 污染 per-binding health | 已修复 | durable generation 改为 per-binding file；job write/transition/delete 只 bump 所属 binding。healthy projection 在 binding generation lock 内读快照并执行 local CAS；健康属性还会读取同 binding 的 durable backlog | binding B 在 binding A 扫描期间写 job，A 仍 healthy；第二个 Gateway 为同 binding 写 job后，第一个 Gateway 立即观察为 unhealthy |
| P2：Supervisor shutdown/start 可留下晚注册 runtime | 已修复 | shutdown 设置 admission gate，快照并等待所有已有 lifecycle lock entry，再停止 registry；channel ready 后、注册前同时检查 shutdown 和数据库 tombstone | blocked `channel.start()` → concurrent shutdown → ready 放行，start 被拒绝并 stop，shutdown 返回后 `_running` 与 dynamic runtime 均为空 |
| Standards：file-lock helper 缺完整类型标注 | 已修复 | `_open_and_lock_file()`、`_unlock_and_close_file()`、`_acquire_file_lock_async()` 及相邻 lock helper 统一使用 `TextIO` 与泛型 Task/Future 标注 | Ruff、format、compileall 通过；书面签名要求已满足 |

---

### 2. 最终运行时不变量

#### 2.1 Credential rotation 与 durable deletion

- active credential rotation 只有在新 WebSocket runtime 完成 ready handshake 后才提交成功并擦除旧 secret。
- 新凭据启动失败时，数据库恢复旧 `app_id/secret_ref`，旧 runtime 在同一 binding lifecycle lock 内重新启动；Owner API 只擦除被拒绝的新 secret。
- DELETE 在停止 runtime 前先把最后一个 durable `secret_ref` 写入 `status=deleting` 的 row tombstone；secret store 或数据库失败都不会丢失重试依据。
- physical row delete 只接受 `deleting` row。secret 已删除但 row delete 失败时，重试依赖 secret delete 的幂等语义继续收敛。
- tombstone 存在时，start/restart/rotation 以及 repository activate/deactivate/update-credentials 均 fail closed；ready 后注册 runtime 前还会重新查询数据库，关闭跨 Gateway 的 stale-start 窗口。
- Gateway startup 先恢复所有 tombstone，再加载 active rows。attachment backlog 仍存在时保留 tombstone和恢复责任。

#### 2.2 AIO cross-process create ownership

- 每个 thread-scoped backend create 持有 operation token 与 durable generation；状态文件与 deterministic sandbox file lock 位于相同 owner/thread 目录。
- 第二个 Gateway 在 file lock 内 discover/adopt 时推进 durable generation，旧 Gateway 的 late compensation 因 compare 失败而保留后继容量。
- 没有 successor 时，取消后的 capacity 仍由原 operation destroy；正常完成、失败或补偿完成后只清理自己拥有的 lifecycle state。
- shutdown 关闭新 create admission；正在执行的 create 在注册前再次检查 epoch，shutdown 后到达的 capacity 被 destroy。
- event-loop shutdown 取消 late-cleanup task 时，operation 的 mutable handoff record 由 cleanup 与 backend worker 原子 claim；backend 未返回时由原 worker补偿，已经返回时启动 daemon fallback，不丢失 destroy ownership。
- OS file-lock worker 始终拥有 handle；调用方取消只转交 eventual unlock/close，不并发关闭 live handle。

#### 2.3 Fair discovery 与 tenant-local health

- discovery cursor 与 claimable-job selection cursor 相互独立；cursor 在候选解析前原子推进，因此慢前缀或单个慢文件不会把后续 pass 固定在目录头部。
- 单候选读取受 pass 剩余 deadline 约束，并最多占用两个 daemon reader slots；外层 scan worker 可以按 deadline 返回，后续 pass 继续从下一候选扫描。
- 每轮仍只选择最多 25 个 claimable jobs、最多 4 个 execution 并发，并受同一个 10 秒总预算约束。
- generation 按 binding 隔离；其他 binding 的 producer、heartbeat 或 transition 不会使当前 binding false-unhealthy。
- healthy 只有在 local generation CAS 与 file-locked same-binding durable snapshot 都为空时提交；同 binding 的另一 Gateway 写入后，durable health projection仍会返回 unhealthy。

#### 2.4 Supervisor shutdown

- shutdown 开始即关闭 start/restart/rotation/load admission。
- 所有已经进入 ref-counted lifecycle registry 的操作都会被 shutdown 等待；ready 后的 runtime 在注册前检查 shutdown并自行 stop。
- shutdown 最终停止稳定 registry 快照并退休 keyed lock entries，不改变数据库的 active desired status。

---

### 3. 数据库变更

新增 Alembic revision：

```text
2026_07_14_channel_mappings
  → 2026_07_17_channel_deletion_state
```

`agent_channels` 新增可空字段：

```text
delete_previous_status VARCHAR(16)
```

它只在 `status=deleting` 时保存删除前的 desired status。数据库 row 在 secret 成功擦除和 physical delete 完成前始终保留最后一个 durable `secret_ref`。

---

### 4. 自动化验证

#### 4.1 第八轮直接回归

执行 repository、owner channel API、Supervisor、AIO provider、Feishu parser/cleanup、WebSocket lifecycle、Gateway services 与完整迁移链：

```text
146 passed, 1 skipped, 5 warnings in 30.50s
```

#### 4.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
339 passed, 8 skipped, 5 failed, 6 warnings in 56.17s
```

5 项失败与第五至第八轮 Review 基线一致，均来自本轮未修改的 Windows LocalSandbox 路径：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项为 Windows host path 反向映射/roundtrip，1 项要求本机不存在的 `/bin/sh`。第一次聚焦运行还暴露了新增 ready-row re-fetch 与 SQLite in-memory 单连接并发 health projection 的时序；Supervisor 随后对 ready re-fetch/health persistence 增加 repository projection serialization，定向回归和最终聚焦运行均已通过。

#### 4.3 静态、格式、编译与差异检查

```text
ruff check --no-cache <13 changed Python files>: All checks passed!
ruff format --check --no-cache <13 changed Python files>: 13 files already formatted
python -m compileall <7 changed source/migration targets>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

#### 4.4 全量 backend Gate

本轮不重复执行此前连续超过 300 秒且无最终汇总的全量 `pytest tests -q`。第七轮报告已记录该环境限制；本报告不宣称全量 backend 通过。

---

### 5. 尚未关闭的非代码/环境 Gate

1. 修复或在 Linux CI 规避 5 项 Windows LocalSandbox 既有基线后重跑完整 M3 Gate。
2. 在可完成的 CI runner 上取得全量 backend `pytest tests -q` 最终汇总。
3. 真实 PostgreSQL 下验证 tombstone、并发 DELETE/start/rotation 与 per-binding health projection。
4. 两个真实 Feishu App 验证失败轮换 rollback、parallel WebSocket 与 backlog/tombstone 运维。
5. 真实远程 AIO/provisioner 验证跨 Gateway durable generation、shutdown 与进程 kill 后 reconciliation。
6. 至少两个 Gateway replicas 验证 discovery cursor、bounded reader、per-binding generation 与 stale-start fencing。

第八轮 Standards 轴列出的三组 design smell 是判断性架构建议，不是书面规范违规。本轮没有在行为修复中进行高风险的 `FeishuChannel` store/coordinator 拆分或 AIO lifecycle 聚合重构；它们仍适合作为后续独立架构任务。

---

### 6. 最终判定

**第八轮 Review 的 3 项 Spec P1、4 项 Spec P2 与类型标注问题：代码侧已关闭。**

直接回归和迁移链通过。由于 M3 聚焦集仍有既有 Windows LocalSandbox 基线、全量 backend 无最终汇总，且真实 PostgreSQL/Feishu/AIO/多副本 crash-recovery Gate 尚未执行，本报告不宣称最终 Ready to merge。

<a id="m3-r9"></a>

## 第 9 轮复审

**状态：** 已复审，待修复
**日期：** 2026-07-20

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第九轮固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 本轮实现是固定点之后尚未提交的工作区差异：14 个已跟踪 backend 文件，以及新增迁移 `2026_07_17_channel_deletion_state.py`
- 已排除与本轮无关的 `config.yaml`、`frontend/src/components/workspace/workspace-header.tsx`、图片、备份和既有临时目录
- 继续采用 Spec 与 Standards 两条独立复审轴；两条轴的严重级别不交叉重排

---

### 1. 复审结论

第八轮报告中的关键路径已有明显改进：rotation readiness 失败现在会进入严格回滚；DELETE 引入了持久化 `deleting` tombstone；AIO late-create 增加了跨 provider 的生命周期 generation；Supervisor shutdown 已关闭进程内的新启动准入；cleanup discovery 也加入了持久化 cursor 和有界 reader 槽。

但当前仍未达到可合并标准。本轮 Spec 轴确认 **3 个 P1、4 个 P2**。主要阻断点是：DELETE stop 失败时只恢复数据库状态而没有恢复被部分停止的 runtime；AIO compensation 在阻塞 destroy 中被取消时会提前释放 fencing lock 并并发执行第二次 destroy；ready 后的数据库重读仍是跨 Gateway 的 check-then-act，不能阻止另一副本删除后本副本继续注册 runtime。

Standards 轴另发现 **2 组书面规范/验证缺口**：本轮新增测试函数缺少完整类型标注；新增迁移没有针对新增列和 downgrade 建立直接验证，PostgreSQL 路径在本地仍可跳过。Ruff 全绿不覆盖这两项书面要求。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **rotation 的核心 ready/rollback 路径已修复：** `_start_row(strict=True)` 会把启动失败传播给路由；旧 row 和旧 secret 不再因为普通 readiness 失败被当作成功轮换。
- **DELETE 已引入 durable tombstone：** `status=deleting`、`delete_previous_status`、startup resume 以及 start/restart/rotate 的 fail-closed 语义已经形成基础状态机。
- **AIO 正常的跨 provider successor adoption 已有 durable generation：** 两个 provider 共享 filesystem 时，旧 operation 能识别后继已接管的 deterministic sandbox。
- **shutdown 后的新容量注册已被拒绝：** create 在注册前会检查 shutdown gate，并进入补偿路径。
- **全局 cleanup discovery 已有持久化扫描 cursor：** 慢文件前缀不再必然让目录尾部永久不可见。
- **cleanup health 已改为 per-binding durable generation：** 未发现第八轮 cross-binding health 污染问题的直接回归。
- **Supervisor 进程内 shutdown/start 竞态已关闭：** shutdown admission gate 和 lifecycle drain 能覆盖尚未注册到 `_running` 的本地 start。
- **生产 file-lock helper 的类型标注已补齐，README/CLAUDE 已同步。**

---

### 3. Spec P1 问题

#### 3.1 [P1] DELETE stop 失败只恢复 active row，没有恢复已部分停止的 runtime

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`delete_binding()` 在 `mark_deleting()` 后调用 `_stop_runtime()`；stop 抛错时只执行 `restore_deleting()` 并重新抛出。问题在于 `FeishuChannel.stop()` 在可能失败之前已经设置 `_stop_requested=True`、`_running=False`、取消后台任务并取消 outbound 订阅；session stop 超时或线程未退出都可能在这些不可逆动作之后抛错。

与此同时，`_stop_runtime()` 只有完整成功后才从 Supervisor 的 `_running` 移除对象。因此失败结果可能是：数据库 row 已恢复为 `active`，Supervisor map 仍声称 runtime 存在，但 channel 已不运行、已取消订阅，或遗留一个未确认退出的 WebSocket 线程。后续 `_start_row()` 还可能把这个 map entry 当作已有实例，无法自动恢复服务。

这违反第八轮 DELETE UOW 的要求：失败后若保留 row/secret，runtime 也必须保持可管理、可恢复，而不能返回“active 但不可用”的半状态。

**建议修复：**

- 将 stop 建模为可确认的状态转换；在任一步失败后不要直接恢复 `active`。
- 若旧 runtime 已被部分停止，应在同一个 binding lifecycle 临界区内重新创建并严格等待 ready，成功后再恢复 `active`。
- 如果无法恢复，保留 durable `deleting`/`unhealthy` 状态和 secret ref，让 startup janitor 或显式重试继续收敛。
- 增加 session stop 返回 `False`、thread join 后仍存活以及 stop 中途抛错三组故障注入；断言最终状态只能是“active 且新 runtime ready”或“durable deleting/unhealthy 且可重试”。

#### 3.2 [P1] AIO compensation 在 backend destroy 中被取消会提前释放 fencing 并重复 destroy

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)
- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py)

**问题说明：**

`_compensate_late_created_sandbox()` 在持有 thread/file lock 时执行 `await asyncio.to_thread(self._backend.destroy, info)`。若 cleanup task 此时被取消，等待协程立刻进入 `finally` 并释放两把锁，但真正的 blocking destroy 线程仍在后台运行。外层 `_destroy_late_created_sandbox()` 随后启动同步 fallback；fallback 能重新取得刚释放的锁，并对同一个裸 sandbox ID 再执行一次 destroy。

定向 barrier 验证结果：

```text
second_destroy_started_before_first_returned=True
destroy_calls=2
```

这不只是重复调用。锁提前释放后，另一个 Gateway/provider 可以在第一个 destroy 线程尚未返回时接管或创建同一 deterministic ID；旧 destroy 仍会按裸 ID 删除后继容量，持久化 generation 的 compare-and-delete 语义因此失效。

当前 `test_cleanup_cancelled_during_async_compensation_uses_worker_fallback` 把整个 compensation helper 替换成阻塞 coroutine，只覆盖 destroy 之前被取消，没有覆盖 `to_thread(destroy)` 已开始后的真实窗口。

**建议修复：**

- compensation 必须只有一个 durable owner；destroy worker 未结束前不得释放 fencing lock，也不得启动第二个 destroy。
- 可以 shield 整个阻塞 destroy 并等待 worker 完成，或把 file-lock ownership 与最终结果明确移交给唯一后台 worker。
- backend 若支持 lease/version/conditional delete，应把 operation generation 下沉到原子删除条件，不能只依赖进程侧按 ID destroy。
- 新增确定性测试：第一 destroy 已进入但未返回时取消 cleanup，断言没有第二次 destroy、锁未释放、后继不能接管；第一 destroy 完成后才允许状态收敛。

#### 3.3 [P1] ready 后重读仍未关闭跨 Gateway stale-start TOCTOU

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`_start_row()` 在 `channel.start()` ready 后读取一次当前 row，离开 `_repository_projection_lock` 后检查 `status != deleting`，然后写入本进程 `_running` 和 dynamic registry。该锁只保护当前进程；另一 Gateway 可以在最后一次 SELECT 之后提交 tombstone、停止其本地 runtime 并删除 secret/row，本 Gateway 仍会继续注册已 ready 的 channel。

现有 `test_start_ready_rechecks_cross_process_deletion_tombstone` 只让 tombstone 在释放 ready barrier 之前可见，覆盖的是“删除先于最后一次 SELECT”，没有覆盖“SELECT 已返回、注册尚未发生”的最后窗口。第八轮修复报告声称 ready 后重读关闭了跨 Gateway stale-start，但当前实现仍是 check-then-act。

**建议修复：**

- 为 active runtime 引入数据库 lease/generation，由 start 在注册前原子 claim，DELETE 原子撤销；runtime 必须持续验证 lease。
- 或明确强制单 Supervisor leader，并把该部署约束做成可验证的 leader election/admission，而不是依赖进程内锁。
- 增加双 Supervisor barrier：A 完成最后 SELECT 后暂停，B 提交 deleting/delete，A 再继续；断言 A 必须 stop 新 channel，不能写入 `_running` 或 registry。

---

### 4. Spec P2 问题

#### 4.1 [P2] AIO shutdown 的 compensation handoff 仍不 durable

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)

**问题说明：**

shutdown 后的 late create 会进入 cleanup，这是改进；但实际 cleanup owner 仍是当前进程里的 operation map、async task 或 daemon thread。`.lifecycle.json` 只被当前 operation 用于 ownership 比较，startup `_reconcile_orphans()` 不读取它恢复未完成 compensation，而是把发现的容器直接收进 warm pool，等待 idle checker。

若进程在 destroy 之前退出，下一进程没有恢复该 cleanup intent；`idle_timeout=0` 或 idle checker 不运行时，容量可永久遗留。daemon thread 也不能提供进程退出后的 durable handoff。

**建议修复：** startup 应扫描 lifecycle records，区分 accepted lease 与 cancelled-create cleanup intent，并在 fencing lock 下恢复未完成 destroy；只有成功收敛后才能删除 record。增加 create 完成后、destroy 前强制终止进程，再由新 provider 启动恢复的进程级测试。

#### 4.2 [P2] cleanup discovery 的有界线程方案会永久失去进展，per-binding 扫描仍可叠加阻塞 worker

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

全局 discovery 使用容量为 2 的 `_ATTACHMENT_CLEANUP_READ_SLOTS`。reader 只有在文件读取真正返回时才释放槽；两个永久挂起的读取会永久占满全部槽，之后每个 pass 都立即得到 `TimeoutError`，cursor 虽继续移动但所有正常 job 都无法被解析。定向验证中，两条挂起 job 占槽后连续四轮均得到：

```text
jobs=[] invalid=False timed_out=True
```

此外，per-binding `_recover_attachment_cleanup_jobs()` 仍对无界 `_read_attachment_cleanup_jobs()` 使用 `wait_for(asyncio.to_thread(...))`；timeout 只能取消 asyncio waiter，不能停止线程，周期重试仍可叠加 blocking worker。`attachment_cleanup_healthy` 还会在事件循环上同步取得 file lock 并遍历整个 outbox。

本轮新增 `test_global_cleanup_discovery_cursor_reaches_slow_directory_tail` 在定向测试集内出现一次失败，但单独重复执行可通过，说明当前时序测试和实现都未证明有限轮次内的稳定进展。

**建议修复：**

- 使用可终止的隔离执行单元，或让挂起 path 进入有期限的 quarantine；不能让一次永久 I/O 永久消耗全局 reader 容量。
- 全局和 per-binding 路径统一使用同一个有界、可观测、可恢复的 discovery executor。
- 不要在事件循环同步扫描 outbox；health projection 应使用异步/缓存的 durable generation 结果。
- 增加两个永久挂起文件加一个正常尾部 job 的多 pass 测试，断言正常 job 在有限轮次内被处理，活跃 worker 数始终有界。

#### 4.3 [P2] startup 只重试一次 deleting tombstone，janitor 清空 backlog 后不会继续删除

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`load_active_bindings()` 启动 cleanup janitor 后只枚举一次 deleting rows，并对每行调用一次 `delete_binding()`。如果该次调用先于 janitor 清空 attachment backlog，会捕获 `BindingCleanupPendingError` 并保留 tombstone；之后 `_run_cleanup_janitor()` 只恢复 attachment jobs，从不重新扫描 deleting rows。

因此 cleanup 随后成功也不会自动触发 row/secret 删除。除非用户再次调用 DELETE 或进程再次重启，tombstone 会无限期保留。这与第八轮修复报告所述的“startup 自动重试并最终收敛”不一致。

**建议修复：** 让 janitor 每轮 cleanup 后扫描并收敛可删除 tombstone，或为 backlog 完成事件建立 durable wakeup；增加 startup 时 backlog 尚在、首轮 janitor 清空、无需外部 DELETE 即最终删除 row/secret 的测试。

#### 4.4 [P2] rotation 的 secret 擦除失败仍会产生不可重试的加密 secret 孤儿

**相关文件：**

- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)
- [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py)

**问题说明：**

严格 readiness 回滚修复了主 UOW，但 secret 擦除仍没有 durable ownership：

- rotation 失败后，`secrets.delete(new_ref)` 若失败，会覆盖原来的业务异常；new ref 没有 row/tombstone/outbox 保存，无法重试。
- rotation 成功后，删除旧 ref 失败只记录 warning；row 已只引用 new ref，旧 ref 同样永久失去 durable owner。

F3.2 要求凭据通过 SecretStore 生命周期管理；当前两个分支都可能留下无法由 binding 生命周期回收的加密 secret。

**建议修复：** 为 secret deletion 建立 durable outbox/tombstone，保存 `secret_ref + binding_id + reason`，擦除成功后再完成记录；错误响应应保留原始业务语义，同时让 cleanup 可观测、可重试。补充新 ref rollback delete 失败与旧 ref superseded delete 失败的故障注入测试。

---

### 5. Standards 轴

#### 5.1 书面规范违例：本轮新增测试函数缺少完整类型标注

`backend/CONTRIBUTING.md` 要求函数签名使用类型标注。本轮新增的 [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py) 中，`_make_lifecycle_provider()`、第 526/572/608/656 行附近的新测试函数，以及内部 `create()`、`destroy()`、`blocked_compensation()` callbacks 均缺少部分参数或返回值类型。

建议至少为 pytest fixtures 使用 `Path`、`pytest.MonkeyPatch`，为动态 module/backend 使用明确 Protocol 或 `Any`，并补齐所有 callback 返回类型。Ruff 当前规则不会报告该书面规范违例。

#### 5.2 迁移 Review Gate 未直接验证新增列与 downgrade

新增 [2026_07_17_channel_deletion_state.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_17_channel_deletion_state.py) 提供了 upgrade/downgrade，但 [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 本轮主要只把 expected head 更新为新 revision；SQLite/PostgreSQL 测试没有断言 `agent_channel_bindings.delete_previous_status` 的存在、类型、nullable/default 语义，也没有执行 downgrade 后验证列被移除。PostgreSQL 在本地不可用时仍会 skip。

这不足以证明开发计划要求的 SQLite/PostgreSQL 迁移兼容性。建议新增 migration-specific upgrade/downgrade 测试，并在 CI 中强制真实 PostgreSQL gate。

#### 5.3 判断性设计 smell（不改变 Spec 严重级别）

1. **Duplicated Code：** AIO async/sync compensation 分别复制了 thread lock、file lock、adoption/generation 检查和 destroy 流程，取消语义已在两份实现间产生分叉。建议收敛成单一 ownership state machine，async 路径只负责等待唯一 worker。
2. **Divergent Change：** `FeishuChannel` 同时承担 WebSocket、attachment outbox、全局 discovery、claim/lease、health projection 和 shutdown drain。建议拆出独立 cleanup store/coordinator，统一全局与 per-binding 的预算和恢复语义。

---

### 6. 第八轮问题关闭状态

| 第八轮问题 | 本轮状态 | 说明 |
|---|---|---|
| P1：rotation failure rollback 不可达 | **核心关闭，cleanup 部分未关闭** | strict readiness/旧 row 回滚已修复；新旧 secret 擦除失败仍无 durable retry |
| P1：DELETE failure atomicity | **部分关闭** | tombstone 已实现；stop 失败会恢复 active 半状态，跨 Gateway stale-start 仍在 |
| P1：AIO cross-Gateway successor fencing | **部分关闭** | 正常跨 provider adoption 已修复；destroy 中取消会提前释放 lock 并重复删除 |
| P2：AIO shutdown/lost ownership | **部分关闭** | shutdown admission 已修复；进程退出后的 durable recovery consumer 仍缺失 |
| P2：cleanup scan fairness/discovery | **部分关闭** | 持久化 cursor 已实现；两个挂起 reader 可永久耗尽容量，per-binding worker 仍可叠加 |
| P2：global generation 污染 per-binding health | **已关闭** | 已改为 per-binding durable generation，未发现直接回归 |
| P2：Supervisor shutdown/start race | **进程内已关闭** | admission gate/lifecycle drain 有效；跨 Gateway 删除与注册仍需 DB lease/leader |
| Standards：生产 helper 类型标注 | **生产代码已关闭，测试未关闭** | helper 已补齐；本轮新增测试函数仍缺完整签名类型 |

---

### 7. 验证记录

#### 7.1 第九轮直接回归

Supervisor、owner channel API、AIO provider、Feishu parser/cleanup 等直接回归集：

```text
139 passed, 1 failed, 5 warnings in 33.96s
```

失败项：

```text
test_feishu_parser.py::test_global_cleanup_discovery_cursor_reaches_slow_directory_tail
```

该测试单独重复执行 5 次均通过，因此当前表现为 suite timing 相关的不稳定失败，不能据此声明第九轮直接回归全绿。

迁移专项：

```text
6 passed, 1 skipped, 1 warning in 4.35s
```

skip 为本地 PostgreSQL 不可用；测试仍未验证本轮新增列和 downgrade。

#### 7.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 M3、legacy channel、attachment、sandbox、user-context 和 Gateway service 测试：

```text
339 passed, 8 skipped, 5 failed, 6 warnings in 70.46s
```

5 项失败与前几轮已记录的 Windows LocalSandbox 基线一致：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

本轮不把它们判定为 M3 修复回归，但也不声明完整 Review Gate 全绿。

#### 7.3 静态、格式与编译检查

```text
ruff check <13 changed Python files>: All checks passed!
ruff format --check <13 changed Python files>: 13 files already formatted
python -m compileall <7 changed source/migration files>: passed
```

#### 7.4 专项行为验证

- AIO destroy 已进入 worker 后取消 cleanup：第二个 destroy 在第一个返回前开始，最终同一 sandbox ID 被调用两次 destroy。
- 全局 cleanup 两个永久挂起 reader 占满槽后，连续四轮均 `jobs=[]` 且 `timed_out=True`，正常 job 无进展。
- ready 后跨 Gateway 删除窗口、DELETE stop 半失败以及 tombstone 单次 startup retry 由控制流和锁/事务边界确认；现有测试 barrier 均未覆盖最后 check 与 act 之间的窗口。

#### 7.5 未完成 Gate

- 未重新执行全量 backend `pytest tests -q`。
- 真实 PostgreSQL、双 Feishu App、远程 AIO/provisioner、多 Gateway replica、进程 kill/restart 和 Linux CI Gate 仍需部署环境验证。
- 当前直接回归集有 1 个时序失败，M3 聚焦集有 5 个既有 Windows LocalSandbox 失败，不能声明测试全绿。

---

### 8. 修复优先级

1. 修复 DELETE stop failure rollback：失败后只能收敛为 ready active runtime，或保留 durable 可重试状态。
2. 修复 AIO destroy cancellation ownership，确保单一 destroy、锁持有到 blocking worker 真正完成，并增加真实窗口 barrier 测试。
3. 用 DB lease/generation 或单 leader 关闭跨 Gateway start/delete 最后 TOCTOU。
4. 为 AIO lifecycle record 增加 startup recovery consumer，形成进程退出后的 durable compensation。
5. 统一并修复 global/per-binding cleanup discovery，保证永久挂起 I/O 下正常 job 仍能在有限轮次进展；同时让 janitor 重试 deleting tombstone。
6. 为 secret erase 建立 durable cleanup outbox，并补齐类型与迁移 upgrade/downgrade/真实 PostgreSQL gate。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭第 3 节的 3 个 P1：DELETE 失败不能恢复为 active 半运行态；AIO cleanup 取消不能提前释放 fencing 并重复 destroy；跨 Gateway 的删除不能在最后一次 SELECT 后仍允许旧副本注册 runtime。第 4 节的 durable shutdown、cleanup liveness、tombstone convergence 和 secret erase 也应形成确定性回归证据，再执行完整 backend 与真实多副本/进程恢复 Gate。

<a id="m3-r9-fix"></a>

## 第 9 轮修复报告

**日期：** 2026-07-20
**关联 Review：** [2026-07-20-m3-feishu-channel-partial-code-ninth-review.md](#m3-r9)
**状态：** 第九轮 Review 列出的 3 项 P1、4 项 P2 与 2 组 Standards 缺口已完成代码侧修复和本地自动化核验。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：DELETE stop 失败恢复出 active 半停止 runtime | 已修复 | stop 失败后立即移除不可信的本地 runtime/registry；只有新 runtime 再次 ready 且成功取得数据库 runtime claim，row 才能从 `deleting` 原子恢复为 `active`。恢复失败则保留 unhealthy、可重试 tombstone | 覆盖 stop 部分失败后重新 ready、恢复失败保留 tombstone，以及旧 runtime 不再留在 registry |
| P1：AIO destroy 中取消导致提前释放锁和重复 destroy | 已修复 | generation 检查、file-lock ownership、destroy 与 lifecycle 收敛全部移交给同一个同步 worker；取消方 shield 并等待该 worker，不再启动第二条 fallback destroy | 真实阻塞 destroy barrier 中取消 cleanup，断言 destroy 只调用一次，worker 返回前 lifecycle record/锁不被提前释放 |
| P1：最终 SELECT 后仍可跨 Gateway stale-start | 已修复 | ready runtime 注册前必须原子写入 `runtime_lease_token` 并推进 `runtime_generation`；DELETE tombstone 会撤销 token 并推进 generation，因此删除提交在最后 SELECT 之后也能使旧启动 claim 失败 | 精确 barrier 覆盖“最终读取已经返回、注册尚未发生”时另一 Gateway 写入 tombstone，旧 Gateway 未注册 runtime |
| P2：AIO cleanup handoff 无法跨进程恢复 | 已修复 | 取消意图先持久化为 `cleanup_pending`；provider startup 在 deterministic sandbox file lock 下扫描 lifecycle records，销毁仍匹配的遗留容量，成功后才删除 record | 覆盖新 provider 启动恢复 `cleanup_pending`，断言遗留 sandbox 被 destroy 而非 adopt；真实进程 kill/restart 保留为部署 Gate |
| P2：两个挂起 cleanup reader 永久饿死正常 job | 已修复 | global/per-binding discovery 统一走同一个有界扫描器；超时 reader 按 path 隔离到全局 quarantine，逻辑槽立即释放，同一路径在原线程结束前不重复提交；扫描继续推进到后续文件。health property 改为 cache-only，异步刷新负责 durable projection | 两个永久挂起文件加一个正常尾部 job，正常 job 在 6 轮内被发现，活跃 reader 始终有界；per-binding/health 回归通过 |
| P2：startup 只重试 tombstone 一次 | 已修复 | 公开单轮 `recover_cleanup_state()` 固定执行 attachment cleanup、secret cleanup、全部 deleting tombstone 收敛；janitor 每轮重复执行，不再只依赖 startup 或外部 DELETE | startup 时存在 backlog，单轮 janitor 清空 backlog 后自动删除 tombstone/secret/row，无需额外 API 调用 |
| P2：rotation secret erase 失败产生不可重试孤儿 | 已修复 | binding row 新增 durable secret-cleanup 状态；新 secret 在 row 切换前先 stage，失败回滚转为 `rotation_rollback`，成功切换转为旧 ref 的 `rotation_superseded`；matching acknowledgement 后才清空 cleanup 状态，未清完时拒绝下一次 rotation | 覆盖新 ref rollback erase 失败、旧 ref superseded erase 失败、janitor 重试，以及原始 502/成功业务语义不被 cleanup 异常覆盖 |
| Standards：新增测试签名类型不完整 | 已修复 | 新增/修改的 AIO、Supervisor、cleanup、migration 测试及 callbacks 补齐 fixture、参数和返回值类型 | Ruff/format 通过，书面签名要求已落实 |
| Standards：迁移未直接验证新增列和 downgrade | 已修复 | SQLite 迁移专项直接检查列名、类型、nullable/default，并执行 downgrade 验证列全部删除后重新 upgrade head；PostgreSQL 路径检查同一组列 | 迁移专项包含在直接回归；本地 PostgreSQL 不可用时 1 项 skip，CI 可用 `REQUIRE_POSTGRES_TESTS=1` 强制缺库即失败 |

---

### 2. 最终运行时不变量

#### 2.1 Binding 删除与 runtime fencing

- `deleting` row 是删除流程的唯一 durable owner；stop、attachment cleanup、secret erase 或 physical delete 失败都不会丢失重试依据。
- stop 返回失败后，旧 runtime 一律视为不可信并从本地 registry 移除。只有新的 ready runtime 成功完成数据库 claim，才允许恢复 `active`。
- runtime claim 使用 token 与单调 generation。标记 `deleting`、activate/deactivate/restore 等状态迁移会撤销旧 token并推进 generation。
- ready 后的最后一次 row read 不是注册凭证；原子 claim 才是允许写入 `_running` 和 dynamic registry 的提交点。
- janitor 每轮先处理 cleanup backlog，再重试全部 tombstone，因此 backlog 清空后无需重启或重复 DELETE 即可继续收敛。

#### 2.2 AIO cancellation 与 crash recovery

- backend create 返回后的 generation 检查、file lock、destroy 和 lifecycle record 清理由一个不可分叉的 worker拥有。
- event-loop cancellation 只取消调用方等待，不会提前释放 fencing lock，也不会并发发起第二次裸 ID destroy。
- 未完成补偿以 `cleanup_pending` durable record 表示。新 provider 启动时先恢复该状态，再进行 warm sandbox adoption。
- 只有 matching sandbox 已成功销毁或确认不存在时才删除 cleanup record；异常会保留 record 供下一次 startup 重试。

#### 2.3 Cleanup liveness 与 health projection

- global recovery、per-binding recovery 和异步 health refresh 共享同一个 bounded discovery 实现，不再分别叠加不可取消的 `to_thread` reader。
- 单个挂起 path 只拥有一个 quarantine worker；其逻辑 scan slot 会立即释放，后续 pass 可以继续扫描其他文件。
- persisted cursor 在超时文件之后继续前进，正常尾部 job 不会被永久饥饿。
- `attachment_cleanup_healthy` 只读取缓存投影，不在 event loop 上同步取得 file lock 或遍历 outbox；异步 refresh 更新 durable generation 投影。

#### 2.4 Secret cleanup durability

- rotation candidate 在数据库切换前先写入 durable cleanup ownership；进程在任意阶段退出后，startup 可根据 row 当前 `secret_ref` 判断应保留 candidate 还是回收 candidate。
- rollback candidate 和已被替换的旧 secret 都通过 `secret_cleanup_ref/reason/not_before` 重试，erase 成功且 matching ack 后才释放 durable ownership。
- 已有 cleanup pending 时，新的 credential rotation 返回冲突，避免单槽 cleanup 状态被覆盖。
- physical binding DELETE 会先处理额外 cleanup ref，再擦除 row 当前 secret，最后删除 tombstone。

---

### 3. 数据库变更

Alembic revision `2026_07_17_channel_deletion_state` 在 `agent_channels` 增加：

```text
delete_previous_status        VARCHAR(16)  NULL
runtime_lease_token           VARCHAR(64)  NULL
runtime_generation            INTEGER      NOT NULL DEFAULT 0
secret_cleanup_ref            VARCHAR(128) NULL
secret_cleanup_reason         VARCHAR(32)  NULL
secret_cleanup_not_before     TIMESTAMP    NULL
rotation_previous_secret_ref  VARCHAR(128) NULL
```

`rotation_previous_secret_ref` 只用于恢复进程中断的 candidate rotation；cleanup matching ack 后与其余 cleanup 字段一起清空。downgrade 会删除以上全部列。

---

### 4. 自动化验证

#### 4.1 第九轮直接回归

执行 repository、Owner Channel API、Supervisor、AIO provider、Feishu parser/cleanup、WebSocket lifecycle、Gateway services 与迁移链：

```text
155 passed, 1 skipped, 5 warnings in 33.85s
```

唯一 skip 为本地未提供 PostgreSQL。迁移测试已支持在 CI 使用：

```bash
REQUIRE_POSTGRES_TESTS=1 pytest tests/test_user_model_capabilities_migration.py -q
```

此时 PostgreSQL 不可用会直接失败，不会静默跳过。

#### 4.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 测试文件：

```text
347 passed, 8 skipped, 5 failed, 6 warnings in 61.70s
```

5 项失败与第五至第九轮已记录的 Windows LocalSandbox 基线完全一致，均位于本轮未修改的 `test_local_sandbox_provider_mounts.py`：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项是 Windows host path 反向映射/roundtrip，1 项依赖本机不存在的 `/bin/sh`。本轮新增或修改的 M3 测试没有失败。

#### 4.3 静态、格式、编译与差异检查

```text
ruff check <14 changed Python files>: All checks passed!
ruff format --check <14 changed Python files>: 14 files already formatted
python -m compileall <changed source/migration targets>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

#### 4.4 全量 backend Gate

本轮未重复执行此前在当前环境连续超过 300 秒且没有最终汇总的全量 `pytest tests -q`。本报告不宣称全量 backend 测试通过。

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 中以 `REQUIRE_POSTGRES_TESTS=1` 执行完整 migration upgrade/downgrade Gate。
2. 使用至少两个 Gateway replicas 验证 runtime generation claim、并发 start/delete 和 tombstone janitor 收敛。
3. 真实进程 kill/restart 验证 AIO `cleanup_pending` 恢复，并在远程 provisioner 上验证 conditional ownership 行为。
4. 两个真实 Feishu App 验证 credential rotation、WebSocket readiness、secret cleanup retry 与 attachment backlog 运维。
5. 在 Linux CI 或修复 Windows LocalSandbox 既有基线后取得完整 M3 全绿结果。
6. 在可完成的 runner 上取得全量 backend `pytest tests -q` 最终汇总。

---

### 6. 最终判定

**第九轮 Review 的 3 项 P1、4 项 P2 与 2 组 Standards 缺口已在代码侧关闭，直接回归全部通过。**

由于真实 PostgreSQL、多 Gateway、进程 kill/restart、远程 AIO/Feishu Gate 尚未执行，且 M3 聚焦集仍有 5 项既有 Windows LocalSandbox 失败，本报告不宣称最终 Ready to merge；这些剩余项属于环境和部署验收，不是本轮尚未修复的代码级 P1。

<a id="m3-r10"></a>

## 第 10 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-20

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第十轮固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 当前 HEAD 仍为固定点；本轮修复是未提交工作区差异，没有新增 commit
- 相关范围为 15 个已跟踪 backend 文件，以及新增迁移 `2026_07_17_channel_deletion_state.py`
- 已跟踪 backend 差异规模：2089 行新增、201 行删除；新增迁移另行纳入
- `config.yaml`、前端文件、图片、备份和既有临时目录不属于本轮修复，未纳入结论
- 继续采用 Spec 与 Standards 两条独立复审轴；两条轴不交叉重排严重级别

---

### 1. 复审结论

第九轮修复取得了几项实质进展：AIO destroy 的正常 cancellation 路径已经收敛为一个同步 ownership worker，不再启动第二个并发 destroy；janitor 每轮都会重试 deleting tombstone；两个挂起 cleanup reader 不再立即占死仅有的两个逻辑槽；SQLite 迁移已增加 upgrade/downgrade 专项；AIO 和 migration 新增测试的主要类型缺口也已补齐。

但当前仍未达到可合并标准。本轮 Spec 轴确认 **3 个 P1、4 个 P2**。3 个 P1 均已确定性复现：runtime claim 提交后的 DELETE 仍允许旧 Gateway 注册 runtime；stop 失败恢复期间的 post-claim 异常仍会留下 `active + 无 runtime`；PATCH 对 crash-recovery `rotation_candidate` 执行普通 cleanup 时会删除 row 当前正在引用的 secret。

Standards 轴另有 **3 组硬缺口**：新增测试签名的类型标注仍只部分补齐；迁移/PostgreSQL/全量测试 Review Gate 仍未闭环；README 对 cleanup reader 上限的描述与实现不一致。另有 2 项判断性设计 smell，不参与 Spec 严重级别排序。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **AIO cancellation 的重复 destroy 主路径已关闭：** destroy 开始后取消 cleanup，async 路径会等待同一个同步 worker，单次 cancellation 下不再提前释放 file/thread fencing，也不再启动第二次 fallback destroy。
- **tombstone 周期收敛已实现：** `recover_cleanup_state()` 每轮依次运行 attachment cleanup、secret cleanup 和 deleting row 重试，backlog 清空后不再必须重启或再次调用 DELETE。
- **两个挂起 reader 的原始特例已改善：** 超时 path 会进入 quarantine 并释放逻辑 scan slot，扫描 cursor 可继续走向后续正常文件。
- **secret cleanup 已有 durable row 字段和 matching acknowledgement：** rollback/superseded ref 的普通失败可由 janitor 重试。
- **SQLite 迁移专项已覆盖新增列和 downgrade：** 新增列、nullable/default 以及删除列路径已有直接断言。
- **AIO、migration 新增测试的函数类型标注已补齐。**
- **生产文档已同步新增 tombstone、runtime claim、secret cleanup、AIO lifecycle 和 quarantine 设计。**
- **harness → app import firewall 仍通过。**

---

### 3. Spec P1 问题

#### 3.1 [P1] stale-start TOCTOU 只从最后 SELECT 后移到了 runtime claim 之后

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`_start_row()` 在 channel ready 后调用 `claim_runtime()`；claim 提交返回后，才把 channel 写入本进程 `_running` 和 dynamic registry。另一 Gateway 可以在 claim 提交之后、内存注册之前执行 DELETE：`mark_deleting()` 会撤销 token、推进 generation，甚至继续删除 secret/row，但启动方没有再验证 token，仍会注册已经失去数据库 lease 的 runtime。

确定性 barrier 结果：

```text
returned_running=True
row_status=deleting
runtime_lease_token=None
registered=True
channel_running=True
```

当前 `test_start_claim_rejects_delete_committed_after_final_row_read` 的 barrier 位于最后 row read 与 claim 之间，只证明 tombstone 先于 claim 时会被拒绝，没有覆盖 claim 已提交后的最后窗口。

此外，`claim_runtime()` 没有拒绝已有非空 token，会直接覆盖另一个 Gateway 的 runtime lease；它不能提供双副本互斥。开发计划风险表原本明确第一版采用单实例 Supervisor，而当前代码和文档把不完整 token 描述为多 Gateway fencing，既没有强制单 leader，也没有实现可持续 lease。

**建议修复：**

- 若坚持第一版单实例，必须通过 leader election/admission 强制只有一个 Supervisor 能 start/delete，而不只是写文档约束。
- 若支持多副本，claim 必须拒绝未过期的其他 token，并具有 owner/heartbeat/expiry；DELETE 必须等待或撤销远端 lease，runtime 需要持续检测撤销并自行 stop。
- 新增 claim 返回后暂停、另一 Gateway 完整 DELETE、启动方继续的 barrier；断言 channel 必须 stop，不能写入 `_running`/registry。

#### 3.2 [P1] stop 失败恢复在 post-claim 异常时仍会留下 active 无 runtime

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

stop 部分失败后，旧 map entry 已正确视为不可信并移除；但恢复路径调用 `_start_row(..., restore_deleting=True)` 时，`claim_runtime()` 会在本地 registry 和 health 写入之前直接把 row 从 `deleting` 改成 `active` 并清除 `delete_previous_status`。

若 claim 之后的 `register_dynamic_channel()` 或 `_record_health()` 失败，`_start_row()` 只 stop 新 channel、移除 map 并释放 token，不会把 row 重新标记为 tombstone。外层 delete 只记录 recovery error，随后重新抛出原 stop 异常。

在恢复 runtime 已 ready 并 claim 成功后注入一次 health repository 失败，结果为：

```text
delete_error=partial stop
row_status=active
runtime_lease_token=None
registered=()
new_channel_running=False
```

这与第九轮要求的最终不变量相反：失败只能收敛为“ready active runtime”或“durable retryable tombstone”。

**建议修复：**

- 恢复 claim 不应提前把 tombstone 改成 active；使用 `recovering`/provisional token，完成本地注册与必要投影后再用 CAS 最终切换 active。
- 如果最终 active CAS 之后的本地步骤仍可能失败，异常路径必须用 matching token/generation 原子恢复 tombstone。
- 增加 post-claim 的 registry failure、health failure、task cancellation 三个 barrier 测试。

#### 3.3 [P1] PATCH 会把 crash-recovery rotation candidate 当作垃圾删除，擦除当前凭据

**相关文件：**

- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)
- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py)
- [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py)

**问题说明：**

进程若在 row 已切换到 candidate、但 cleanup reason 仍是 `rotation_candidate` 时退出，startup janitor 会先调用 `recover_staged_secret_cleanup()`，正确把 cleanup owner 转换为旧 ref 的 `rotation_superseded`。

但新的 PATCH 在发现任意 `secret_cleanup_ref` 时直接调用 `cleanup_binding_secrets()`；该公开路径只执行 `_erase_secret_cleanup_row()`，没有 candidate recovery。于是它会删除 `secret_cleanup_ref` 指向的 candidate，而此时 row 的当前 `secret_ref` 也正是 candidate，并同时清空 `rotation_previous_secret_ref`。

定向恢复状态验证：

```text
row_secret_is_candidate=True
current_secret_exists=False
previous_secret_exists=True
secret_cleanup_ref=None
rotation_previous_secret_ref=None
```

此后如果进程重启，active row 无法读取当前 secret；若下一次 rotation 失败，rollback 也只会恢复到已被删除的 candidate ref。

**建议修复：**

- 所有 secret cleanup 入口必须共享同一状态机；遇到 `rotation_candidate` 必须先执行 crash recovery，再决定应删除 candidate 还是 previous ref。
- 禁止通用 cleanup helper 删除与 row 当前 `secret_ref` 相同的值，除非该 row 已是 deleting 且正在完成 physical delete。
- 增加“crash after credential row switch → owner PATCH”测试，断言当前 secret 始终存在，旧 ref 才进入 superseded cleanup。

---

### 4. Spec P2 问题

#### 4.1 [P2] AIO destroy 失败或过早 startup reconciliation 仍会丢失 durable cleanup intent

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)
- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py)

**问题说明：**

单 worker fencing 已修复，但 durability 没有闭环。`_run_worker_create_compensation()` 无论 `_compensate_late_created_sandbox_sync()` 是否成功，都会在 `finally` 调用 `_finish_backend_create_operation()`；async 路径记录异常后也继续调用同一 finish。finish 会删除 operation 仍拥有的 lifecycle record。

注入一次 transient backend destroy failure：

```text
destroy_failed=True
cleanup_pending_record_exists=False
operation_tracked=False
```

因此下一进程没有任何 retry intent，与修复报告“异常保留 record”不一致。

另一个窗口位于 startup reconciliation：只要 backend 列表中存在任意其他 running sandbox，所有当前未出现在该快照中的 `cleanup_pending` records 都会被直接删除。如果旧 Gateway 的 blocking create 尚未物化目标 sandbox，新 Gateway 会删除其 record；旧 create 随后返回时因 generation ownership 已消失而保留容量。专项结果为 `record_exists=False`。

**建议修复：**

- 分离“移除进程内 operation”与“ack durable cleanup record”；只有 matching destroy 成功或经可靠 backend 查询确认目标不存在后才能删除 record。
- 对尚未 materialize 的 `cleanup_pending` 使用创建时间/owner heartbeat/lease，不能凭一次 `list_running()` miss 删除。
- 增加 destroy transient failure retry，以及 Gateway A create 未返回、Gateway B reconcile、A 随后返回的双 provider barrier。

#### 4.2 [P2] quarantine 满 8 个挂起 reader 后，正常 job 再次永久停摆

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

超时后释放逻辑 semaphore 让两个挂起 path 的特例有进展，但每个不同 path 都会留下一个实际 daemon reader 和 quarantine future。实现最多累计 8 个 quarantine entries；达到上限后，在检查 logical read slot 之前直接拒绝所有新 path，因此正常 job 也无法读取。

8 个永久挂起文件加一个正常尾部文件连续 20 轮的结果：

```text
max_quarantine=8
last_five_passes: jobs=[] timed_out=True quarantine=8
normal_job_seen=False
```

已完成但对应 path 不再存在的 future 也没有全局 prune 入口，会永久占用 quarantine 表。当前测试只覆盖两个挂起 path，不能证明一般的有限进展。

**建议修复：** 使用真正可终止的隔离单元，或将 quarantine 与新路径 admission 分离；表满时仍要保留处理非 quarantine 正常 job 的容量。每轮应清理 done/stale entries，并增加超过上限、文件消失和正常尾部 job 的测试。

#### 4.3 [P2] 新 secret 在 DB stage 前仍有无主窗口，删除竞态返回 500 并泄漏 ref

**相关文件：**

- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)
- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py)

**问题说明：**

PATCH 先执行 `SecretStore.put()`，随后才进入 Supervisor 并调用 `stage_secret_cleanup()`。进程在两者之间退出时，新 ref 没有 row/outbox owner。

即使不退出也有确定性竞态：初始 owner read 后创建 new ref，另一 Gateway 把 binding 标记 deleting；Supervisor 抛 `BindingCleanupPendingError`。路由没有把该异常映射为 409，而是进入通用 `BaseException`；随后调用 row-based `cleanup_binding_secrets()`，但 row 从未 stage 过该 new ref，因此 cleanup no-op，API 返回 500 且 ref 仍存在：

```text
error=BindingCleanupPendingError
new_secret_exists_after_cleanup=True
```

`BindingNotFoundError` 分支同样只尝试 row-based cleanup，row 已删除时也无法找到 new ref。

**建议修复：** 至少在所有 pre-stage 异常分支直接擦除本次 `new_ref` 并正确映射 404/409；要关闭进程崩溃窗口，需要独立于 binding row 的 durable secret-ingest outbox，或让 SecretStore.put 本身生成可枚举、可回收的 pending ownership record。

#### 4.4 [P2] 统一 global scan 重新引入跨 binding health 污染

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

`_refresh_attachment_cleanup_health()` 虽然只筛选当前 binding 的 jobs，但 `healthy` 同时依赖全局 `invalid` 和 `timed_out`。任意其他 binding 的损坏/挂起文件都会让当前 clean binding 变成 unhealthy。

在 outbox 放入一个属于其他路径的无效 JSON，刷新 clean binding A：

```text
refresh=False
binding_a_healthy=False
```

这与第九轮修复报告和 README 的“其他租户不能使 clean binding unhealthy”相反。现有 cross-binding 测试只覆盖另一个 binding 的正常 job，没有覆盖 invalid/hung discovery。

**建议修复：** 为 discovery 建立可在读取前确定 binding 的索引/目录分区，让 per-binding health 只消费自己的 scan completeness；无法归属的损坏记录应进入独立 global store health，而不是污染每个 binding。补充另一个 binding 的 invalid/hung path 测试。

---

### 5. Standards 轴

#### 5.1 书面规范违例：新增测试签名的类型标注仍只部分关闭

`backend/CONTRIBUTING.md` 要求所有函数签名使用类型标注。AIO 和 migration 的本轮新增函数已补齐，但以下 diff 内测试仍缺 fixture、参数或返回值类型：

- [test_agent_channel_repo.py](../../../backend/tests/test_agent_channel_repo.py)：第 156、193、225、262 行附近；
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)：第 888 行附近；
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)：第 436、474、536、574、608、631、666 行附近；
- 同一 Supervisor 测试中的 callbacks：第 479、581、614、637、672 行附近。

因此第九轮修复报告所称“新增/修改测试及 callbacks 补齐类型”不准确。Ruff 当前配置不会检查该书面要求。

#### 5.2 migration/TDD Review Gate 仍未闭环

SQLite 新增列和 downgrade 测试是有效改进；但 [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 的 PostgreSQL 路径不执行 downgrade，也没有完整验证 default、字符串长度和所有列语义，本地仍允许 skip。开发计划要求迁移 upgrade/downgrade 在 SQLite 与 PostgreSQL 双向兼容，`backend/CLAUDE.md` 还要求 bug fix 运行全量 suite 且测试通过。

本轮没有执行全量 backend；直接回归反而得到 1 个 suite-only failure。`test_loading_active_bindings_isolates_start_failures` 单独重复 10 次均通过，但在直接集合中数据库 health 偶发保持 `unknown`，并且该测试启动 janitor 后没有 shutdown，失败日志显示 fixture 数据库关闭后 janitor 仍在查询。

因此当前不能声明 TDD/Review Gate 已关闭。建议强制真实 PostgreSQL upgrade/downgrade CI，补齐 schema 断言，并让所有启动 janitor 的测试在 `finally` 中 shutdown。

#### 5.3 文档与实现不一致：reader 上限不是两个 daemon readers

`backend/CLAUDE.md` 的文档更新政策要求 README/CLAUDE 与代码准确同步。[README.md](../../../backend/README.md) 声称全局 pass 把不可中断读取限制为两个 isolated daemon readers；实际实现会在每次 timeout 后释放两个逻辑 slot，并累计最多 8 个 quarantined readers，同时还可再运行两个 active readers。

应把文档区分为 logical active slots、quarantine 上限和实际 OS threads；更重要的是先修复第 4.2 节的 quarantine-full liveness，避免把不成立的不变量写入运维文档。

#### 5.4 判断性设计 smell（不改变 Spec 严重级别）

1. **Primitive Obsession / Data Clumps：** Supervisor 与 Repository 持续以 `dict[str, Any]` 和裸字符串表达 binding row、status、cleanup reason、token/generation。建议引入 typed row DTO、状态 enum 和聚合 lifecycle transition。
2. **Divergent Change：** `feishu.py` 同时承担消息通道、attachment outbox、global discovery、quarantine、claim/lease、health projection 和 shutdown drain。建议拆出独立 cleanup store/coordinator，统一预算、隔离和恢复语义。

---

### 6. 第九轮问题关闭状态

| 第九轮问题 | 本轮状态 | 说明 |
|---|---|---|
| P1：DELETE stop 失败恢复 active 半状态 | **部分关闭** | 旧半停止 runtime 已丢弃；恢复 claim 后的 registry/health/cancel 异常仍会留下 active 无 runtime |
| P1：AIO destroy 中取消导致重复 destroy | **已关闭主路径** | 单次 cancellation 等待唯一同步 worker，未发现第二次 destroy 回归 |
| P1：ready 后跨 Gateway stale-start | **部分关闭** | tombstone 先于 claim 可阻止启动；claim 返回后仍可被 DELETE 撤销并继续本地注册 |
| P2：AIO shutdown compensation 不 durable | **部分关闭** | startup consumer 已有；destroy failure 和 pre-materialization reconciliation 会丢 record |
| P2：cleanup discovery 永久失去进展 | **部分关闭** | 两挂起 path 特例已修复；8 个 quarantine 满后再次全局停摆 |
| P2：startup 只重试一次 tombstone | **已关闭** | 每轮 janitor 都会重试 deleting rows |
| P2：rotation secret erase 无 durable owner | **部分关闭** | 普通 rollback/superseded retry 已有；candidate pre-clean 和 pre-stage new ref 仍可泄漏/误删 |
| Standards：新增测试类型标注 | **部分关闭** | AIO/migration 已补齐，repo/parser/supervisor 仍有缺口 |
| Standards：迁移 upgrade/downgrade Gate | **部分关闭** | SQLite 已覆盖；PostgreSQL downgrade/完整 schema 与强制 CI 仍缺失 |

---

### 7. 验证记录

#### 7.1 第十轮直接回归

执行 repository、Owner Channel API、Supervisor、AIO provider、Feishu parser/cleanup、WebSocket、Gateway service 和迁移测试：

```text
154 passed, 1 failed, 1 skipped, 5 warnings in 36.81s
```

失败项：

```text
test_feishu_supervisor.py::test_loading_active_bindings_isolates_start_failures
expected database health=unhealthy, actual=unknown
```

该测试单独启动新进程重复 10 次均通过，表明它是集合时序/测试隔离相关的不稳定失败；不能据此声明直接回归全绿。唯一 skip 为本地 PostgreSQL 不可用。

#### 7.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 测试文件：

```text
347 passed, 8 skipped, 5 failed, 6 warnings in 66.84s
```

5 个失败仍是此前记录的 Windows LocalSandbox 基线：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

本轮不把它们判定为第九轮修复回归，但也不声明 M3 Review Gate 全绿。

#### 7.3 边界、静态、格式与编译检查

```text
tests/test_harness_boundary.py: 1 passed
ruff check <14 changed Python files>: All checks passed!
ruff format --check <14 changed Python files>: 14 files already formatted
python -m compileall <changed source/migration targets>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

#### 7.4 专项行为验证

- claim 提交后写入 deleting：start 仍返回 running 并注册 channel，row lease 已被撤销。
- stop 失败恢复 claim 后注入 health 写失败：row 为 active、token 为空、本地 runtime/registry 为空。
- 模拟 crash 后 row 当前 ref 等于 rotation candidate，再执行 PATCH 的预清理形状：当前 candidate 被擦除，previous ownership 同时丢失。
- AIO destroy 抛 transient error：`cleanup_pending` record 与 operation 均被清除。
- 8 个永久挂起 cleanup files：quarantine 达 8 后连续 pass 无 job，正常尾部文件从未被发现。
- PATCH 在 SecretStore.put 后遭遇 deleting：抛 `BindingCleanupPendingError`，row-based cleanup 后 new ref 仍存在。
- 另一个 binding 的 invalid cleanup JSON 会把 clean binding 的 health 投影为 unhealthy。

#### 7.5 未完成 Gate

- 未执行全量 backend `pytest tests -q`。
- 真实 PostgreSQL upgrade/downgrade、双 Feishu App、远程 AIO/provisioner、多 Gateway leader/lease、真实进程 kill/restart 和 Linux CI Gate 仍未执行。
- 当前直接回归存在 1 个 suite-only failure，M3 聚焦集存在 5 个既有 Windows LocalSandbox failure，不能声明测试全绿。

---

### 8. 修复优先级

1. 先关闭 runtime claim 后的 DELETE 窗口，并明确选择“强制单 leader”或“完整多副本 lease/heartbeat/revocation”模型。
2. 让 stop-failure recovery 在全部 post-claim 异常下保持 tombstone，只有完整 ready/registration/CAS 后才能变 active。
3. 统一 secret cleanup 状态机，禁止普通 cleanup 擦除 row 当前 candidate；同时为 SecretStore.put → DB stage 窗口建立 durable owner。
4. 保留 AIO destroy failure 的 lifecycle record，并避免用单次 list snapshot 删除尚未 materialize 的 cleanup intent。
5. 修复 quarantine-full 和 cross-binding health 污染，增加超过上限、invalid/hung peer 的确定性测试。
6. 补齐测试类型、janitor teardown、PostgreSQL downgrade/完整 schema 与全量 backend Gate，并修正文档 reader 上限。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭第 3 节的 3 个 P1：DELETE 不能在 claim 之后仍留下无 lease runtime；stop recovery 的 post-claim 失败不能恢复出 active 空壳；rotation candidate cleanup 不能删除 row 当前凭据。第 4 节的 AIO durability、cleanup liveness、pre-stage secret ownership 和 per-binding health 也应形成确定性回归，再完成真实 PostgreSQL、多副本、进程恢复和全量 backend Gate。

<a id="m3-r10-fix"></a>

## 第 10 轮修复报告

**日期：** 2026-07-20

**关联 Review：** [2026-07-20-m3-feishu-channel-partial-code-tenth-review.md](#m3-r10)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十轮列出的 3 项 P1、4 项 P2 和 3 组 Standards 缺口已完成代码侧修复与本地分层验证；真实 PostgreSQL、多 Gateway、远程 AIO、双 Feishu App、进程 kill/restart 和全量 backend Gate 仍属于环境/部署验收项。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：runtime claim 返回后仍可被 DELETE 穿透并注册旧 runtime | 已修复 | runtime claim 改为带过期时间的互斥 provisional lease；本地 registry/health 完成后必须再次以 matching token CAS confirm。DELETE 保留并撤销 lease，等待远端 release/expiry，物理删除拒绝任何残留 token；已注册 runtime 持续 heartbeat，观察到撤销后自行 stop | claim 返回后暂停，另一 Gateway 完整 DELETE，再恢复启动；断言旧 channel 已 stop，且不进入 `_running`/registry |
| P1：stop 失败恢复的 post-claim 异常留下 `active + 无 runtime` | 已修复 | `restore_deleting` 的 provisional claim 不再提前切换 row；只有 registry、health 和最终 confirm 全部成功后才由 CAS 恢复 `active`。registry/health/cancellation 失败都会释放 lease、清理本地 runtime，并保留 durable tombstone | 覆盖 registry failure、health projection failure 和 task cancellation；三条路径均保留 `deleting`，无本地 runtime/registry |
| P1：PATCH 预清理误删当前 rotation candidate | 已修复 | 所有 secret cleanup 入口统一先执行 `rotation_candidate` crash recovery；通用 cleanup 禁止删除非 deleting row 当前引用的 `secret_ref` | 覆盖“credential row 已切到 candidate 后进程退出，再由 owner PATCH”的恢复路径；当前 candidate 始终存在，旧 ref 才进入 superseded cleanup |
| P2：AIO destroy 失败或 materialize 前快照导致 cleanup intent 丢失 | 已修复 | destroy 失败不再 finish/ack operation；`cleanup_pending` record 与 operation 保留供重启恢复。缺席单次或过期的 `list_running()` 快照不会删除 durable intent；即使 `idle_timeout=0` 也会周期 reconcile，目标出现后才 destroy 并清记录 | transient destroy failure 后重启 provider 可重试；Gateway B 先看不到目标时 record 保留，Gateway A 随后物化后下一轮完成 destroy |
| P2：quarantine 满 8 后正常尾部 job 永久饥饿 | 已修复 | 每轮全局 prune 已完成 future；8 个 released-slot quarantine 之外，最多两个 saturated reader 继续持有真实 slot，仍可为正常 tail 保留前进容量；实际 reader 总数上限为 10 | 8 个永久挂起 path 加正常尾部 job，断言正常 job 可发现、quarantine 不超过 8、实际 active readers 不超过 10 |
| P2：SecretStore.put 到 DB stage 之间无 durable owner | 已修复 | `SecretStore.put_pending()` 在写密文前先原子写 pending-ingest record；DB stage 后 matching ack。startup/周期 janitor 对 row-owned ref 只 ack，对超时无主 ref erase 后 ack；pre-stage 404/409 直接擦除本次 ref并正确映射响应 | 覆盖 pending record 生命周期、PATCH 与 DELETE 竞态返回 409 且不泄漏新 ref，以及未入库 pending 的 janitor 回收 |
| P2：global invalid/timed-out discovery 污染 clean binding health | 已修复 | 每个有效 cleanup job 维护独立 binding index；per-binding health 只读取自己的索引。无法归属的损坏/挂起 global record只影响 global store recovery，不再把所有租户标记 unhealthy | 其他 binding 的 invalid JSON 存在时，clean binding health 仍保持 healthy |
| Standards：新增/修改测试签名类型缺口 | 已修复 | review 指出的 repository、parser、supervisor fixtures/callbacks，以及本轮新增 AIO、router、migration、SecretStore 测试均补齐参数和返回值类型 | Ruff/format 全绿，并对 review 指定测试文件执行 AST 签名复核 |
| Standards：migration upgrade/downgrade 与 schema 断言不足 | 代码侧已修复 | SQLite/PostgreSQL 共用完整列集合断言，补齐 nullable、default、字符串长度、`runtime_lease_expires_at` 和 downgrade 后重新 upgrade；PostgreSQL 可用 `REQUIRE_POSTGRES_TESTS=1` 强制缺库失败 | 本地 SQLite 双向路径通过；本地无 PostgreSQL，集成项为 1 skip，真实 PG Gate 尚待 CI |
| Standards：reader 上限文档与实现不一致 | 已修复 | README/CLAUDE 明确区分 2 个 logical active slots、8 个 released-slot quarantine readers、2 个 saturated readers和最多 10 个实际 daemon readers；同步 provisional lease、pending ingest、binding index 与 AIO durable intent 语义 | 文档与实现常量/测试一致 |

---

### 2. 最终运行时不变量

#### 2.1 Runtime lease、删除与失败恢复

- `claim_runtime()` 只创建带 `runtime_lease_expires_at` 的 provisional ownership；未过期的其他 token 不可被覆盖，没有 expiry 的遗留非空 token也按 fail-closed 处理。
- channel ready 后先取得 claim，再写入本地 `_running`、dynamic registry 与 health projection；最后的 `confirm_runtime()` matching-token CAS 才是发布完成点。
- `restore_deleting=True` 不会在 provisional 阶段清除 tombstone；只有最终 confirm 才将 `deleting` 切回 `active`。
- 注册后的 runtime 周期 heartbeat；DELETE 写入 tombstone 后使 renew 失败，远端 runtime观察撤销并 stop/release。DELETE 等待 release 或 expiry，不能在远端 runtime 仍持有 lease 时擦除 secret/row。
- 任意 post-claim 异常都会 stop 未发布 channel、移除 registry/map 并释放 matching lease；stop 失败恢复只能收敛为“完整 ready active runtime”或“durable retryable tombstone”。
- Supervisor shutdown 即使 channel stop 报错，也会取消 lease heartbeat、移除 registry/map 并释放数据库 claim，避免测试或进程关闭后留下后台任务。

#### 2.2 Secret rotation 与 pending ingest

- PATCH 写入新凭据前先建立独立于 binding row 的 pending-ingest owner；进程在 DB stage 前退出后仍可枚举和回收该 ref。
- DB stage 成功后 ack pending record，并由 row 的 `secret_cleanup_*` 字段继续拥有 candidate/rollback/superseded cleanup。
- 所有 cleanup 入口先恢复 `rotation_candidate` 状态机，再决定回收 candidate 还是 previous ref；非 deleting row 当前引用的 ref不能由通用 cleanup 删除。
- pre-stage `BindingNotFoundError` 和 `BindingCleanupPendingError` 分别映射 404/409，并直接回收本次尚未进入 row outbox 的 ref。

#### 2.3 AIO cleanup durability

- backend create cancellation 的 file lock、generation fencing、destroy 和 durable acknowledgement仍由唯一 ownership worker 串行拥有。
- transient destroy failure 会同时保留进程内 operation 和 `cleanup_pending` record，不会在 `finally` 中错误确认。
- 尚未 materialize 的目标不会因一次 absent backend snapshot 或本地时间阈值被当作已清理；record 保留到目标实际出现并成功 destroy。
- lifecycle reconciliation 与 idle eviction 解耦；`idle_timeout=0` 只关闭 idle cleanup，不关闭 durable cleanup recovery。

#### 2.4 Attachment cleanup liveness 与 health isolation

- global discovery 最多运行 2 个逻辑 active reads、8 个 released-slot quarantine reads 和 2 个持真实 slot的 saturated reads，实际 daemon readers 上限为 10。
- quarantine 满后仍有正常 path 的 admission；done future 会在后续读取前被全局 prune，不永久占表。
- 有效 job 写入 binding-specific index；per-binding health 不再依赖无法归属的 global `invalid/timed_out` 状态。

---

### 3. 数据库与持久化变更

Alembic revision `2026_07_17_channel_deletion_state` 在既有删除/cleanup 字段之外新增：

```text
runtime_lease_expires_at  TIMESTAMP WITH TIME ZONE  NULL
```

runtime 相关字段现在共同表达：

```text
runtime_lease_token       VARCHAR(64)  NULL
runtime_lease_expires_at  TIMESTAMP    NULL
runtime_generation        INTEGER      NOT NULL DEFAULT 0
```

`downgrade()` 会删除包括 expiry 在内的全部本 revision 字段；SQLite 和 PostgreSQL 测试均断言完整列语义，随后重新升级到 head。

SecretStore 在 `${DEER_FLOW_HOME:-.deer-flow}/secret-store/feishu/.pending/` 下维护不含明文的 pending-ingest metadata；它只保存 ref、owner/binding identity 与回收时间，用于在 binding row stage 之前提供 durable ownership。

有效 attachment cleanup job 同时维护 `${DEER_FLOW_HOME:-.deer-flow}/published-attachment-cleanup/.binding-index/<binding-hash>/` 索引；job 完成后索引与主 outbox 一起删除。

---

### 4. 自动化验证

#### 4.1 TDD 专项证据

第十轮修复先以故障注入/barrier 用例复现：

```text
P1 初始专项：3 failed
P1 修复后：3 passed
P2 初始专项：4 failed（quarantine 用例随后加强为超过上限的确定性场景）
P2 修复后：5 passed
补充 recovery 专项：3 passed
```

#### 4.2 第十轮直接回归

覆盖 repository、Owner Channel API、Supervisor、AIO provider、Feishu parser/cleanup、WebSocket lifecycle、Gateway services、SecretStore 与 migration：

```text
171 passed, 1 skipped, 5 warnings in 41.07s
```

唯一 skip 为本地未提供 PostgreSQL。可在 CI 强制执行：

```bash
REQUIRE_POSTGRES_TESTS=1 pytest tests/test_user_model_capabilities_migration.py -q
```

#### 4.3 M3 聚焦回归

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 测试文件：

```text
358 passed, 8 skipped, 5 failed, 6 warnings in 68.40s
```

5 项失败与此前 review 记录的 Windows LocalSandbox 基线完全一致，均位于本轮未修改的 `test_local_sandbox_provider_mounts.py`：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项为 Windows host path 反向映射/roundtrip，1 项依赖本机不存在的 `/bin/sh`。本轮新增或修改的 M3 测试没有失败。

#### 4.4 静态、边界、编译与差异检查

```text
ruff check <16 changed Python files>: All checks passed!
ruff format --check <16 changed Python files>: 16 files already formatted
tests/test_harness_boundary.py: 1 passed
python -m compileall <changed source/migration targets>: passed
git diff --check -- backend docs/superpowers/specs: passed
```

#### 4.5 全量 backend Gate

已执行：

```bash
pytest tests -q
```

该命令在本地 Windows runner 的 300 秒门限内运行到约 52%，已经出现多项仓库/环境基线失败，但超时前没有生成最终失败摘要：

```text
command timed out after 300.7s
progress: 52%
```

因此本报告不宣称全量 backend Gate 通过，也不把未完成运行中的 failure 数量当作稳定结论。第十轮受影响路径由 4.2 的直接集合全绿以及 4.3 的完整 M3 聚焦集合覆盖。

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 中以 `REQUIRE_POSTGRES_TESTS=1` 强制执行完整 upgrade/downgrade 与 schema Gate。
2. 使用至少两个真实 Gateway replicas 验证 lease heartbeat、并发 start/delete、远端撤销和 expiry 接管。
3. 以真实进程 kill/restart 验证 provisional runtime、pending secret ingest 与 AIO `cleanup_pending` 的跨进程恢复。
4. 在远程 AIO/provisioner 环境验证 `list_running()` 一致性、materialization 延迟和 transient destroy retry。
5. 使用两个真实 Feishu App 验证 credential rotation、WebSocket readiness、attachment recovery 与跨 binding health isolation。
6. 在 Linux CI 或修复既有 Windows LocalSandbox 基线后取得 M3 全绿结果。
7. 在可完成的 runner 上取得全量 backend `pytest tests -q` 最终汇总。

---

### 6. 最终判定

**第十轮 Review 指出的 3 项 P1、4 项 P2 与 3 组 Standards 缺口已在代码侧关闭；当前没有已知的第十轮未修复 P1。**

由于真实 PostgreSQL、多 Gateway、进程 kill/restart、远程 AIO/Feishu Gate 尚未执行，M3 聚焦集仍有 5 项既有 Windows LocalSandbox 基线失败，且本地全量 backend 在 300 秒内未完成，本报告不宣称最终 `Ready to merge`。这些剩余项属于环境、部署和仓库全量 Gate，不是第十轮仍未修复的代码级 P1/P2。

<a id="m3-r11"></a>

## 第 11 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-20

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 第十一轮固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 当前 HEAD 仍为固定点；第十轮修复是未提交工作区差异，没有新增 commit
- 相关范围为 17 个已跟踪 backend 文件，以及新增迁移 `2026_07_17_channel_deletion_state.py`
- 已跟踪 backend 差异规模：3292 行新增、319 行删除；新增迁移另行纳入
- `config.yaml`、前端文件、图片、备份和既有临时目录不属于本轮修复，未纳入结论
- 继续采用 Spec 与 Standards 两条独立复审轴；两条轴不交叉重排严重级别

---

### 1. 复审结论

第十轮修复关闭了多项确定性缺陷：runtime claim 返回后的 DELETE 已增加 matching-token final confirm；`restore_deleting` 不再在本地注册完成前提前恢复 `active`；rotation candidate 的普通 cleanup 会先恢复状态机；AIO transient destroy failure 会保留 durable intent；per-binding cleanup index 已隔离其他 binding 的 invalid global record；测试签名和 SQLite 双向迁移断言也已补齐。

但当前仍未达到可合并标准。本轮 Spec 轴确认 **3 个 P1、3 个 P2**：stop/lease 只证明数据库 token 消失，不能证明 Feishu SDK runtime 已退出；pending-secret janitor 可以基于过期快照删除已经成为当前凭据的密文；AIO 周期 reconcile 会把其他 Gateway 正在使用的 sandbox 当作本地 warm capacity 并在 idle 后销毁。三个 P2 分别是 cleanup reader 在 10 个永久挂起路径后再次失去进展、进程 kill 留下的 `creating` lifecycle 无恢复者，以及 POST create 仍存在普通 `put()` 到数据库落行之间的无主密文窗口。

Standards 轴确认类型标注、Ruff、format、SQLite migration 和 harness boundary 已关闭；但全量 backend/PostgreSQL Review Gate 仍无成功证据，M3 聚合集本轮还出现一次新增 cleanup 测试的顺序相关失败。代码注释也仍把实际最多 10 个 daemon readers 描述为 bounded pair。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **claim 后 DELETE 的本地发布窗口已关闭：** `_running`、dynamic registry 和 health 投影后增加 matching-token `confirm_runtime()`；DELETE 在 confirm 前撤销 lease 时，启动方会清理本地 runtime。
- **stop 失败恢复的 provisional 状态已改善：** `restore_deleting=True` 的 claim 不再提前把 tombstone 改成 `active`；registry、health 和 cancellation 的 post-claim 测试均能保留 `deleting`。
- **rotation candidate 的顺序恢复已关闭：** 普通 cleanup 会先运行 `recover_staged_secret_cleanup()`，非 deleting row 的当前 `secret_ref` 还有 erase guard。
- **AIO transient destroy 与 absent snapshot 已改善：** destroy 抛错时保留 operation/`cleanup_pending`；单次 backend snapshot 缺席不再确认 cleanup。
- **per-binding health 的 global invalid 污染已关闭顺序场景：** health 只读取 binding-specific index；其他 binding 的 invalid JSON 不再直接污染 clean binding。
- **测试类型标注缺口已关闭：** 对 diff 内新增/修改签名执行 AST 复核，未发现第十轮列出的缺失项。
- **SQLite migration 双向路径已补齐：** 新增列的类型、nullable/default、downgrade 和 re-upgrade 均有测试；本地 PostgreSQL 仍按环境 skip。
- **Ruff、format、compileall、`git diff --check` 和 harness boundary 均通过。**

---

### 3. Spec P1 问题

#### 3.1 [P1] lease release/expiry 不能证明 Feishu runtime 已退出，stop 失败会产生双实例或幽灵机器人

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`_stop_runtime()` 只有在 `channel.stop()` 成功返回后才取消 heartbeat、release lease 和移除 registry；但它的调用方在 stop 抛错时会直接丢弃本地 runtime entry、取消 heartbeat 并 release token。`_monitor_runtime_lease()` 观察到 durable revocation 后，若 `channel.stop()` 抛错，也只记录异常然后永久退出。DELETE 随后把 lease expiry 当成 quiesced，可以删除 secret 和 row；它没有任何证据证明 SDK worker/thread 已真正退出。

delete 的 stop-failure recovery 还会在 release 旧 token 后立即启动 replacement。使用一个“stop 抛错且保持 `is_running=True`”的 channel fake，确定性结果为：

```text
delete_error=RuntimeError
instances=2
states=[True, True]
row_status=active
replacement_lease_present=True
```

即旧 WebSocket 仍活着，新 WebSocket 也已确认 lease。现有测试中的失败 fake 会在抛错前把自身标记为 stopped，因此没有覆盖真实 SDK thread 无法关闭的失败形状。

同一根因还影响非 runtime 所在副本执行 STOP：`stop_binding()` 的本地 `_running` 为空时，`_stop_runtime()` 直接 no-op，随后 `deactivate()` 清除远端 token并返回成功；远端 runtime 至少会继续到下一次 heartbeat，若其 stop 再失败就会永久成为 `inactive + 无 lease` 的幽灵实例。

这违反 F3.2 的“先 stop”生命周期语义、每 binding 单 runtime 不变量，以及第十轮修复报告所声明的 DELETE 等待 release/expiry 后即可安全物理删除。

**建议修复：**

- 把“实际 transport/SDK worker 已退出”的 matching acknowledgement 作为 lease release 的前置条件；stop 抛错时保留 fencing ownership并周期重试，不能启动 replacement。
- 远端 STOP 应先写 revocation，再等待原 lease owner 明确 release；未确认退出时返回 retryable 409/503，而不是提前返回成功。
- 若底层 SDK 无法可靠确认退出，需要引入 provider-side generation fencing，使旧 runtime 即使线程存活也无法继续投递/接收业务事件。
- 增加 stop 抛错且 `is_running/thread_alive` 仍为 true、远端 STOP、lease expiry 后接管三组 barrier 测试。

#### 3.2 [P1] pending-secret janitor 的检查后删除竞态可擦除已经成为当前凭据的密文

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py)
- [secret_store.py](../../../backend/packages/harness/deerflow/publishing/secret_store.py)
- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)

**问题说明：**

`_recover_pending_secret_ingests()` 先读取 binding row，在内存中计算 pending ref 是否已被 row 拥有，然后基于这个快照执行 `SecretStore.delete()`。这一段既没有 binding lifecycle lock，也没有 per-ref claim/CAS；PATCH 的 `stage_secret_cleanup() → acknowledge_pending() → update_credentials()` 可以在 owner check 和 delete 之间完成。

确定性 barrier：janitor 先读到旧 row 并暂停，PATCH 随后完成 stage、ack 和 current-ref 切换，再恢复 janitor。结果为：

```text
row_points_to_new_ref=True
new_ciphertext_missing=True
```

如果 runtime 已在 janitor 删除前解密新凭据，PATCH 可以成功并继续回收旧 secret，最终数据库只剩一个指向不存在密文的当前 ref；下一次 restart/start 将永久失败。120 秒 grace 只能降低发生概率，无法消除长生命周期锁、数据库停顿或跨进程调度后的 TOCTOU。

这说明第十轮 P2 的 durable pending owner 只关闭了“可枚举”问题，没有关闭 owner transfer 与 janitor erase 的原子性。

**建议修复：**

- 为 pending ref 增加可持久化的 janitor claim；janitor 只有在 matching claim 后才能删除，PATCH 的 DB stage/ack 必须检测并拒绝已被 claim 的 ref。
- 或把 pending ingest 放入数据库事务/outbox，使“最终 owner recheck → erase”与“binding stage → owner transfer”共享同一行锁/CAS。
- 增加同进程与双 Gateway barrier：janitor owner check 后暂停，PATCH 完成 row switch，恢复 janitor；断言 current ref 永远不可删除。

#### 3.3 [P1] 周期 AIO orphan reconcile 会销毁其他 Gateway 正在使用的 active sandbox

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)
- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py)

**问题说明：**

`_reconcile_orphans()` 会把 backend `list_running()` 返回、但当前进程本地 maps 不认识的所有 sandbox 无条件放入本进程 `_warm_pool`。新增的 always-on idle checker 每 60 秒再次运行 reconcile；当本地 warm timestamp 超过 `idle_timeout` 后，`_cleanup_idle_sandboxes()` 直接调用 backend destroy。

在两个 Gateway 共用 Docker/provisioner backend 时，Gateway B 无法区分 Gateway A 正在执行 Run 的 active sandbox，却会把它当成自己的未使用 warm capacity；默认约 10 分钟后 B 可以销毁 A 的活跃运行环境。A 的真实活动不会更新 B 的 `_last_activity` 或 warm timestamp。

代码注释已经明确承认“无法区分 orphan 与其他进程正在使用”，但当前策略仍把这种对象纳入本地 idle eviction。它违反 M2/M3 的多租户运行隔离，也与本轮新增的跨 Gateway lifecycle/attachment recovery 目标冲突。

**建议修复：**

- 为 sandbox 建立 durable owner/heartbeat lease，只有确认 owner 失效后才允许其他 Gateway adopt 为 warm/cleanup。
- `cleanup_pending` recovery 只能销毁持有 matching cleanup intent/generation 的目标；普通 discovery target 不应自动成为本进程 idle eviction 候选。
- 增加两个 provider 共享 fake backend 的测试：A 持续使用 sandbox，B 多轮 reconcile + 超过 idle timeout，断言 B 不得 destroy；A owner lease 失效后才允许接管。

---

### 4. Spec P2 问题

#### 4.1 [P2] quarantine liveness 只把永久饥饿阈值从 8 个挂起 reader 移到了 10 个

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py)

**问题说明：**

前 8 个永久挂起 reader 会进入 quarantine 并释放两个 logical permits；第 9、10 个在 quarantine 满后进入 saturated map，并永久持有两个真实 permits。此后 `_ATTACHMENT_CLEANUP_READ_SLOTS.acquire(blocking=False)` 对所有正常 tail path 都失败，global scan 只能持续 timeout。

确定性专项结果：

```text
quarantined=8
saturated=2
normal_tail=timeout
```

当前回归只构造 8 个 hung jobs 加 1 个正常 job，因此恰好没有占满两个 saturated slots；它不能证明修复报告所称的“quarantine 满后仍保留正常 path admission”。

**建议修复：** 使用真正可终止的隔离单元（例如可 kill 的子进程）读取不可信持久状态，或永久保留不允许 saturated work 占用的正常扫描容量；新增 10 个永久挂起 path、正常尾部 job 和多轮 cursor 的确定性测试。

#### 4.2 [P2] 进程在 AIO lifecycle 仍为 `creating` 时被 kill，durable cleanup 没有恢复者

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py)
- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py)

**问题说明：**

`_begin_backend_create_operation()` 在调用 backend create 前写入 `state="creating"`；只有进程内 cancellation handler 有机会把它改成 `cleanup_pending`。若进程在 backend create 已开始、但 cancellation handler 尚未运行时被 kill，新进程的 reconcile 只收集 `cleanup_pending`，完全忽略 stale `creating`。

目标稍后 materialize 后会被当作普通 warm sandbox 收养；当 `idle_timeout=0` 时 idle eviction 被关闭，container 和 `creating` record 都会永久存在。当前所谓 materialization recovery 测试预置的仍是 `cleanup_pending`，没有覆盖真正的 `creating + process kill`。

**建议修复：** 给 `creating` 增加 owner heartbeat/lease 和 stale transition；owner 失效后以 generation + sandbox file lock 原子转换为 cleanup pending，并只在 matching target 实际出现、destroy 成功后确认。补充真实进程 kill 或双 provider barrier。

#### 4.3 [P2] POST create 仍有 `SecretStore.put → DB create` 的无 durable owner 崩溃窗口

**相关文件：**

- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py)
- [secret_store.py](../../../backend/packages/harness/deerflow/publishing/secret_store.py)
- [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py)

**问题说明：**

PATCH 已改用 `put_pending()`，但 POST create 仍先调用普通 `SecretStore.put()`，随后才执行 repository create。进程在密文写入后、数据库 row 提交前退出时，该 ref 既不在 binding row，也没有 pending record；janitor 无法枚举，密文会永久泄漏。异常补偿中的 `delete()` 再次失败时同样没有 durable retry owner。

**建议修复：** 由路由预生成 binding id，create 与 PATCH 统一使用 `put_pending()`；数据库 row 提交后 matching ack，失败/崩溃由 janitor恢复。增加“put 返回后进程退出”和“DB commit 后 ack 前退出”两条故障注入测试。

---

### 5. Standards 轴

#### 5.1 全量 backend / PostgreSQL Review Gate 仍未闭环

`backend/CLAUDE.md` 要求 bug fix 运行完整 suite 且通过，开发计划要求迁移在 SQLite 与 PostgreSQL 上双向可执行。本轮本地 migration 路径仍有 1 个 PostgreSQL skip；第十轮修复报告记录的全量 `pytest tests -q` 在 300 秒、52% 处超时，当前仍没有成功的全量汇总。

本轮 M3 聚合集还出现一次新增测试失败：`test_cleanup_discovery_reaches_normal_job_when_quarantine_is_full` 期望 `max_quarantine == 8`，聚合运行实际为 7；该测试独立重复 10 次均通过，说明 global future/thread 状态存在顺序相关或 teardown 不完整。它不改变第 4.1 节的生产 liveness 结论，但当前不能据此声明 M3 Review Gate 全绿。

#### 5.2 reader 注释仍与实际资源上限不一致

[feishu.py](../../../backend/app/channels/feishu.py) 的 global scan 注释仍写“a bounded pair of daemon readers”，而实现和 README/CLAUDE 正文允许 8 个 released-slot quarantine readers 加 2 个 saturated readers，实际 daemon reader 上限为 10。应明确区分 logical active slots 与实际 OS threads，避免运维人员按错误资源上限排障。

#### 5.3 判断性设计 smell（不改变 Spec 严重级别）

1. **Duplicated Code / Hidden Temporal Coupling：** Supervisor 用多个布尔标志手工表达 claim → register → health → confirm → rollback 顺序，三个异常分支重复同一补偿调用；建议用 lifecycle guard/transaction object 收敛状态转移。
2. **Primitive Obsession / Data Clumps：** repository 和 Supervisor 用 `dict[str, Any]`、裸 status/reason/token 字符串表达越来越复杂的 lease/cleanup 状态；建议引入 typed DTO、enum 和显式 transition result。
3. **Divergent Change：** `feishu.py` 已同时负责 WebSocket、消息、附件下载、outbox、global scan、quarantine、health 和 recovery；建议拆出 attachment cleanup store/coordinator。

---

### 6. 第十轮问题关闭状态

| 第十轮问题 | 本轮状态 | 说明 |
|---|---|---|
| P1：claim 后 DELETE 注册旧 runtime | **部分关闭** | matching-token confirm 已阻止本地发布；实际 stop 失败时 lease release/expiry 仍可留下幽灵 runtime |
| P1：stop 恢复 post-claim 留下 active 空壳 | **部分关闭** | registry/health/cancel 已保留 tombstone；transport stop 失败会同时保留旧实例并启动 replacement |
| P1：PATCH 预清理误删 rotation candidate | **已关闭顺序路径** | candidate recovery 与 current-ref erase guard 已生效；pending janitor 另有独立 TOCTOU |
| P2：AIO destroy/absent snapshot 丢 intent | **部分关闭** | `cleanup_pending` transient failure 已关闭；`creating + process kill` 仍无恢复者 |
| P2：quarantine 满后失去进展 | **部分关闭** | 8 个挂起路径可前进；10 个挂起路径会占满 saturated slots |
| P2：SecretStore 到 DB stage 无 durable owner | **部分关闭** | PATCH 已有 pending record；owner transfer/delete 不原子，POST create 仍使用普通 put |
| P2：global invalid 污染 per-binding health | **已关闭顺序路径** | binding index 已隔离其他 binding 的 invalid record |
| Standards：测试类型标注 | **已关闭** | AST 复核未发现缺失 |
| Standards：迁移/全量 Gate | **部分关闭** | SQLite 双向路径通过；真实 PostgreSQL 和全量 backend 尚无通过证据 |
| Standards：reader 上限文档 | **部分关闭** | README/CLAUDE 正文已改；代码注释仍写 bounded pair |

---

### 7. 验证记录

#### 7.1 第十一轮直接回归

覆盖 repository、Owner Channel API、Supervisor、AIO provider、Feishu parser/cleanup、WebSocket lifecycle、Gateway services、SecretStore 与 migration：

```text
171 passed, 1 skipped, 5 warnings in 36.23s
```

唯一 skip 为本地未提供 PostgreSQL。

#### 7.2 M3 聚焦集

按 `backend/CLAUDE.md` 执行 14 个 M3、legacy channel、attachment、sandbox、user-context 与 Gateway service 文件：

```text
357 passed, 8 skipped, 6 failed, 6 warnings in 70.59s
```

其中 5 项仍是此前记录的 Windows LocalSandbox 基线；新增的 1 项是本轮 cleanup quarantine 测试在聚合集内得到 `max_quarantine=7`、独立运行重复 10 次通过的顺序相关失败。

#### 7.3 静态、边界、编译与差异检查

```text
ruff check <16 changed Python files>: All checks passed!
ruff format --check <16 changed Python files>: 16 files already formatted
tests/test_harness_boundary.py: 1 passed（单独边界检查）
python -m compileall <changed source/migration targets>: passed
git diff --check -- backend: passed
```

#### 7.4 专项行为验证

- stop 抛错且旧 channel 保持 running：delete recovery 产生两个同时 running 的实例，row 恢复为 active 并持有 replacement lease。
- pending janitor 在 owner check 后暂停，PATCH 完成 stage/ack/current-ref switch，再恢复 janitor：row 指向新 ref，但密文已被删除。
- 10 个永久挂起 cleanup paths：8 个 quarantined + 2 个 saturated，占满全部实际 permits，正常 tail path 永久 timeout。
- 代码路径审查确认 stale `creating` 不进入 lifecycle recovery 集合，POST create 的普通 secret ref 也不进入 pending 枚举。

#### 7.5 未完成 Gate

- 未取得全量 backend `pytest tests -q` 成功汇总。
- 未执行真实 PostgreSQL upgrade/downgrade、双 Feishu App、远程 AIO/provisioner、多 Gateway leader/lease 和真实进程 kill/restart。
- M3 聚焦集仍有 5 项既有 Windows LocalSandbox failure 和 1 项本轮顺序相关测试 failure，不能声明 Review Gate 全绿。

---

### 8. 修复优先级

1. 先让 lease 与实际 runtime quiescence 绑定：stop 未确认成功时不得 release/expiry-delete，也不得启动 replacement；远端 STOP 必须等待 acknowledgement。
2. 为 pending secret owner transfer 和 janitor erase 建立同一 ref claim/CAS，确保 current ref 不会被过期快照删除。
3. 修复 AIO 跨 Gateway ownership：普通 discovery 不能进入本地 idle eviction；为 active/creating/cleanup 建立 durable lease 与 generation。
4. 关闭 10 个 hung readers 后的 global liveness，并用可终止 reader 边界替代永久 daemon thread。
5. 把 POST create 纳入 pending-ingest 协议，补齐 crash/ack 故障注入。
6. 修复聚合集测试隔离，完成真实 PostgreSQL、Linux M3 和全量 backend Gate，并同步 reader 注释。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭第 3 节的 3 个 P1：数据库 lease 消失不能替代 SDK runtime 已退出的证据；pending janitor 不能删除已由 binding row 接管的当前密文；AIO reconcile 不能销毁其他 Gateway 的活跃 sandbox。第 4 节的 cleanup liveness、stale `creating` 和 POST secret ownership 也应形成确定性回归，再完成 PostgreSQL、进程恢复、多 Gateway 和全量测试 Gate。

<a id="m3-r11-fix"></a>

## 第 11 轮修复报告

**日期：** 2026-07-20

**关联 Review：** [2026-07-20-m3-feishu-channel-partial-code-eleventh-review.md](#m3-r11)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十一轮列出的 3 项 P1、3 项 P2 已完成代码修复和本地自动化回归。真实 PostgreSQL、多 Gateway/进程 kill、远程 AIO、双 Feishu App 和全量 backend 最终汇总仍属于环境/部署 Gate。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：lease release/expiry 不能证明 Feishu transport 已退出 | 已修复 | 新增 durable `runtime_stop_requested`。STOP/DELETE 先写撤销状态；只有原 channel 的 `stop()` 实际返回后才释放 matching lease。stop 抛错时保留原 runtime、token 和重试 ownership，不启动 replacement。远端 STOP 等待 owner acknowledgement，未完成时返回 retryable `409` | 覆盖 stop 抛错且 `is_running=True`、DELETE 不产生第二实例、远端 STOP 等待、owner 后续成功退出后再 deactivate |
| P1：pending-secret janitor 快照竞态误删当前 ref | 已修复 | 新增数据库 `agent_channel_secret_ingests` outbox。janitor 必须先取得 matching claim；create/stage 在同一数据库事务中删除 ingest 并转移 owner。旧快照在 transfer 后无法 claim，因此不能 erase current ref | barrier 用例在 janitor 取快照后完成 PATCH owner transfer，再恢复 janitor；当前 ref 和密文均保留 |
| P1：AIO 周期 reconcile 销毁其他 Gateway 的 active sandbox | 已修复 | AIO lifecycle 记录增加 provider instance owner、generation 和 lease。普通 `list_running()` 发现只观察、不放入本地 warm pool。idle/shutdown/destroy 在 sandbox file lock 内复核 owner；显式接管后旧 provider 也不能销毁 | 双 provider 共享 backend：B 多轮 reconcile 不 adopt/destroy A；ownership transfer 后 A 的 idle cleanup 只移除旧本地状态 |
| P2：10 个 hung cleanup reader 永久饿死正常尾部 | 已修复 | 常驻 daemon quarantine 上限固定为 8。达到上限后不再创建 saturated daemon thread，改用受两个逻辑槽限制的可终止子进程；超时执行 terminate/kill，继续推进 cursor | 10 个 hung path 后正常第 11 个 job 可发现；daemon reader 不超过 8；Windows spawn 子进程有效 job round-trip 通过 |
| P2：进程在 AIO `creating` 阶段被 kill 后无人恢复 | 已修复 | `creating` 在 backend create 前持久化 owner lease；周期任务续租。新 provider 只在 lease 过期后于 file lock 内把 matching generation 转为 `cleanup_pending`，目标 materialize 后 destroy 并确认 | stale `creating` + 已出现 backend target 被新 provider 销毁；未过期 live owner 不受影响；`idle_timeout=0` 仍执行 lifecycle reconcile |
| P2：POST create 的 `SecretStore.put → DB create` 无 owner 窗口 | 已修复 | POST 预生成 binding/ref，先提交 DB ingest owner，再写密文，最后由 `create_from_secret_ingest()` 原子创建 row 并转移 owner。route compensation 也必须取得 matching DB claim | “密文写入后、binding commit 前进程退出”由重启 janitor 回收；“binding commit 后、route 返回前退出”保留 row 和当前密文 |
| Standards：reader 注释与资源上限不一致 | 已修复 | 代码注释、README、CLAUDE 统一为“2 个逻辑槽、最多 8 个 daemon quarantine、随后使用可 kill 子进程”，删除旧的 10 个 saturated daemon reader 描述 | Ruff/format、聚焦集合和 10 hung 顺序回归通过 |
| Standards：migration/schema 覆盖不足 | 代码侧已修复 | Alembic head 增加 `runtime_stop_requested` 和 `agent_channel_secret_ingests` 表/索引；upgrade/downgrade/re-upgrade 的 SQLite schema 断言已更新 | migration 集成测试本地通过；真实 PostgreSQL 因无连接配置而 skip |
| Standards：全量 backend / PostgreSQL Gate | 未闭环 | 已重新执行全量 backend 并记录实际超时位置；未把未完成运行声明为通过 | `pytest tests -q` 300 秒到 36% 超时；`DATABASE_URL`/`POSTGRES_URL` 均未配置 |

---

### 2. 最终运行时不变量

#### 2.1 Runtime stop/delete

- `runtime_stop_requested` 是 active STOP 的 durable fence；`status=deleting` 是 DELETE fence。
- live owner 观察到 fence 后进入 quiescing 模式：普通 heartbeat 停止，但 matching token 的 quiescing lease 会续期，直到同一个 transport 的 `stop()` 真正返回。
- stop 失败不会 pop `_running`、不会释放 token、不会恢复 `active`、不会创建 replacement；后续 heartbeat/janitor 在同一 ownership 下重试。
- 非 owner Gateway 的 STOP/DELETE 只能等待 matching token 被真实 owner 释放；超时返回可重试冲突。只有 owner 进程消失、lease 确实过期时才允许清除 fencing token，因为进程退出同时终止了该 transport。
- physical delete 仍拒绝任何残留 runtime token，因此 secret/row 不会早于 transport quiescence 被删除。

#### 2.2 Secret ingest owner transfer

- POST/PATCH 都先生成 `secret_ref`，再写入 `agent_channel_secret_ingests`，最后调用 `put_reserved()` 写密文。
- create/stage 与 ingest row 删除处于同一个数据库事务；数据库 row/outbox 始终有且只有一个 durable owner。
- janitor 和 route compensation 都先以 ref + identity + token 执行 claim CAS，删除密文后再 matching ack；transfer 已获胜时旧清理方无法 claim。
- 旧 `.pending` 文件协议仅保留向后兼容恢复，新 POST/PATCH 不再写入该协议。

#### 2.3 AIO lifecycle ownership

- `creating`/active lifecycle record 包含 `owner_instance_id`、`operation_token`、`generation` 和 `lease_expires_at`。
- 周期 reconcile 不再无条件 adopt backend target；未识别 target 和其他 live owner 的 target 均不会进入本地 warm/idle eviction。
- stale `creating`/active 只能在 sandbox file lock 内转为 `cleanup_pending`，随后才允许 destroy。
- 显式 discovery/adoption 会转移 durable owner；旧 provider 的 idle、capacity eviction、explicit destroy 和 shutdown 都必须在 destroy 前重新核验 owner。
- absent backend snapshot 不会确认 cleanup；record 保留到 matching target 出现并成功销毁。

#### 2.4 Attachment cleanup reader liveness

- 两个逻辑 read slots 控制同时进行的读取；前 8 个永久阻塞线程可进入 path-keyed daemon quarantine，并立即释放逻辑 slot。
- quarantine 达到 8 后，后续路径使用 spawn 子进程读取；每次超时都会 terminate/kill 子进程，不产生第 9、10 个永久 daemon reader。
- persisted discovery cursor 在超时路径后继续前进，因此多个坏路径不能永久遮蔽正常尾部 job。
- 完成的 quarantine future 会被清理；per-binding health 仍只读取本 binding 的 durable index。

---

### 3. 数据库与持久化变更

Alembic revision `2026_07_17_channel_deletion_state` 新增：

```text
agent_channels.runtime_stop_requested  BOOLEAN NOT NULL DEFAULT FALSE

agent_channel_secret_ingests
  secret_ref        VARCHAR(128) PRIMARY KEY
  agent_id          VARCHAR(64)  NOT NULL
  binding_id        VARCHAR(64)  NOT NULL
  owner_user_id     VARCHAR(128) NOT NULL
  state             VARCHAR(16)  NOT NULL DEFAULT 'pending'
  claim_token       VARCHAR(64)  NULL
  claim_expires_at  TIMESTAMP    NULL
  not_before        TIMESTAMP    NOT NULL
  created_at        TIMESTAMP    NOT NULL
  updated_at        TIMESTAMP    NOT NULL
```

并创建 agent、binding 和 `(state, not_before, claim_expires_at)` due 索引。`downgrade()` 删除 ingest 表并移除本 revision 的 runtime/cleanup/deletion 列；SQLite downgrade 后重新 upgrade 到 head 的测试已通过。

---

### 4. 自动化验证

#### 4.1 TDD 专项

本轮先构造失败用例，再实现修复：

- transport stop 失败仍保持 live：初始 DELETE 传播错误/产生错误恢复语义；修复后保留单一 fenced runtime。
- 远端 STOP + owner stop failure：修复后等待 acknowledgement，不把 expiry 当作 live owner 已退出。
- janitor stale snapshot + PATCH transfer：初始可误删；修复后 claim CAS 失败且 current ciphertext 保留。
- 双 AIO provider periodic reconcile：初始 B adopt/warm；修复后 B 不接管、不销毁。
- stale AIO `creating`：初始不恢复；修复后 expired owner 被 fenced/cleanup。
- 10 hung cleanup paths：初始出现第 9 个 daemon/saturated reader；修复后正常尾部可达且 daemon 上限为 8。
- POST 两个 crash 注入点：pre-commit ciphertext 可恢复，post-commit current ref 不被补偿误删。

#### 4.2 第十一轮直接回归

覆盖 repository、Owner Channel API、Supervisor、AIO provider、Feishu parser/cleanup、SecretStore 和 migration：

```text
128 passed, 1 skipped, 1 warning in 31.96s
```

唯一 skip 是本地没有 PostgreSQL。当前环境同时确认：

```text
DATABASE_URL_NOT_SET
POSTGRES_URL_NOT_SET
```

#### 4.3 M3 聚焦回归

按后端文档执行 M3、legacy channels、attachment、sandbox、user-context、Gateway service、SecretStore 和 migration 集合：

```text
376 passed, 9 skipped, 5 failed, 6 warnings in 81.15s
```

5 个失败与此前记录的 Windows LocalSandbox 基线相同，均位于本轮未修改的 `test_local_sandbox_provider_mounts.py`：

```text
test_reverse_resolve_path_nested
test_execute_command_path_replacement
test_reverse_resolve_paths_in_output_supports_backslash_separator
test_read_file_reverse_resolves_local_paths_in_agent_written_files
test_write_then_read_roundtrip
```

其中 4 项是 Windows host path reverse mapping/round-trip，1 项依赖本机不存在的 `/bin/sh`。第十一轮原有的 cleanup quarantine 聚合集顺序失败已不再出现。

#### 4.4 静态、格式、编译与差异检查

```text
ruff check <16 changed Python targets>: All checks passed!
ruff format --check <16 changed Python targets>: 16 files already formatted
python -m compileall <changed source/migration targets>: passed
git diff --check -- backend: passed
```

#### 4.5 全量 backend Gate

已执行：

```bash
pytest tests -q
```

本地 Windows runner 在 300 秒时运行到 36% 并超时，期间已出现多项失败，但 pytest 尚未生成最终失败摘要：

```text
command timed out after 300.5s
progress: 36%
```

因此本报告不声明全量 backend Gate 通过，也不把未完成运行中的 failure 数量作为稳定结论。

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 中设置 `REQUIRE_POSTGRES_TESTS=1`，执行 upgrade/downgrade/re-upgrade 与完整 schema Gate。
2. 使用至少两个真实 Gateway replicas 验证 remote STOP、owner heartbeat/quiescing retry、进程退出后的 lease expiry 接管，以及不会双开 Feishu transport。
3. 用真实进程 kill/restart 验证 DB secret-ingest、AIO stale `creating` 和 runtime stop fence 的跨进程恢复。
4. 在远程 AIO/provisioner 环境验证 lifecycle owner lease、materialization 延迟和 destroy retry。
5. 使用两个真实 Feishu App 验证 WebSocket readiness、credential rotation、stop failure 和 attachment recovery。
6. 在 Linux CI 或修复既存 Windows LocalSandbox 基线后取得 M3 全绿结果。
7. 在可完成的 runner 上取得全量 backend `pytest tests -q` 最终汇总。

---

### 6. 最终判定

**第十一轮 Review 指出的 3 项 P1 和 3 项 P2 已在代码侧关闭；当前没有已知的第十一轮未修复 P1/P2。**

由于真实 PostgreSQL、多 Gateway、进程 kill、远程 AIO/Feishu 部署 Gate 尚未执行，M3 聚焦集仍有 5 项既存 Windows LocalSandbox 失败，且全量 backend 在 300 秒内未完成，本报告不宣称最终 `Ready to merge`。这些剩余项是环境、部署与仓库全量 Gate，不是第十一轮仍未实现的代码修复。

<a id="m3-r12"></a>

## 第 12 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-20

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后当前未提交工作区中与第十一轮修复相关的 backend 代码、迁移、测试和文档
- 排除项：`config.yaml`、frontend 修改、图片以及既有临时目录等与本轮 M3 修复无关的工作区内容

---

### 1. 复审结论

第十一轮的以下修复已经实质生效：

- 新 POST/PATCH 路径使用数据库 secret-ingest owner；janitor 的旧枚举快照不能再删除已经由 binding 原子接管的 ref。
- AIO 周期性 `list_running()` 只观察未知实例，不再直接把其他 Gateway 的 sandbox 收入本地 warm pool。
- 过期的 `creating` lifecycle record 可以被新 provider fencing 为 `cleanup_pending` 并回收已 materialize 的 sandbox。
- cleanup 全局扫描在 8 个 daemon quarantine 后改用可终止子进程，10 个 hung path 后仍能推进到正常尾部。

但本轮仍发现 **2 个 P1、2 个 P2**：

1. Feishu runtime lease 被接管或清理后，旧 transport 可以继续运行，形成同一 binding 双实例或无租约幽灵实例。
2. AIO 普通 acquire/discovery 会无条件抢占未过期 live owner，随后可以销毁旧 Gateway 正在使用的 sandbox。
3. secret ingest 的数据库 grace 与进行中的文件写之间仍有竞争，可产生数据库不可枚举的永久孤儿密文。
4. DELETE 的 attachment backlog 安全扫描未使用可终止 reader，单个挂死文件读取可令请求永久不返回并耗尽线程池。

Standards 轴另有 **2 个 Important、1 个 Minor**：新增迁移状态缺少完整 schema 断言；M3/全量 backend Gate 仍未闭环；focused regression 文档漏掉 SecretStore 和 migration 测试。

**Ready to merge：No。** 两个 P1 直接破坏 F3.2 的单 binding 生命周期和跨 Gateway failure isolation；修复并补齐确定性并发回归前不应进入 M3 Review Gate。

---

### 2. 第十一轮问题关闭状态

| 第十一轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：租约释放/过期不能证明 Feishu transport 已停止 | **部分关闭** | stop 失败时本地 running entry/token 通常会保留，但 lease expiry/takeover、lost-token monitor 和 unpublished cleanup 仍能留下活 transport |
| P1：pending-secret janitor 的 owner-check/delete TOCTOU | **原时序已关闭，出现新窗口** | DB claim/transfer 关闭了“枚举快照后 binding 接管”竞态；但 janitor 仍可在 ciphertext 写入完成前删除 ingest owner，写者随后落出孤儿密文 |
| P1：AIO 周期 reconcile 收养并销毁其他 Gateway sandbox | **部分关闭** | passive reconcile 已关闭；普通 acquire 的 explicit discovery/adoption 仍会抢占未过期 live owner |
| P2：10 个 hung reader 后正常尾部永久饥饿 | **主扫描路径已关闭** | 第 9 个以后使用 killable child process；10-hung 与 Windows spawn 回归通过 |
| P2：进程 kill 于 `creating` 后不恢复 | **已关闭** | lease 过期后可在 file lock 内转为 `cleanup_pending`，且 `idle_timeout=0` 仍执行 reconcile |
| P2：POST `SecretStore.put → DB create` 无 durable owner | **部分关闭** | DB owner 已先于 ciphertext；但 owner 的固定 grace 没有覆盖仍在进行的文件写，详见 P2-1 |

---

### 3. Spec / 正确性发现

#### 3.1 P1-1：runtime lease 被接管后旧 transport 不会自我停止

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L456)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L444)
- [README.md](../../../backend/README.md#L210)
- [CLAUDE.md](../../../backend/CLAUDE.md#L526)

`_monitor_runtime_lease()` 在数据库异常时只记录日志并继续使用本地 runtime。此时数据库 lease 会自然过期，另一 Gateway 的 `claim_runtime()` 可以覆盖旧 token 并启动同一 binding。旧 Gateway 恢复数据库连接后，`renew_runtime()` 因 token 不匹配返回 false，随后 `renew_quiescing_runtime()` 又因 row 不是 `deleting/runtime_stop_requested` 返回 false；当前代码在该分支直接退出 monitor，没有调用 `_stop_runtime()`。

因此确定性时序为：

1. Gateway A 已持有 binding runtime，随后到数据库的连接暂时失败，但 Feishu WebSocket 线程仍正常收事件。
2. A 的数据库 lease 过期；Gateway B 在启动新 transport 后 claim 过期 token 成功。
3. A 恢复数据库连接，发现 token 已变化，却直接退出 heartbeat monitor。
4. A、B 的 transport 均继续运行，且 A 再无 stop retry owner。

独立复现结果为：

```text
old_still_running=True
new_running=True
old_stop_count=0
```

另有两个同根路径：

- `_await_runtime_quiesced()` 会把时间戳到期当作 stop acknowledgement，清 token 并允许 STOP/DELETE 继续；本轮临时回归确定性得到“DB 已为 `inactive` 且 token 为空，但 owner channel 仍为 running”。
- `_discard_unpublished_runtime()` 即使 `channel.stop()` 抛错，仍无条件 release provisional claim；启动/确认竞争失败后可留下不再受 Supervisor 管理的无租约 transport。

这与 README/CLAUDE 当前写出的“lease expiry alone cannot authorize replacement or physical delete”相矛盾，也违反 F3.2 的 stop/restart/DELETE 生命周期语义。

**建议修复：**

- 把“丢失 matching token”本身视为本地 transport 必须停止的 fence，不要要求先取得 `renew_quiescing_runtime()` 才执行 local stop。
- stop 未确认时保留独立的 process-local retry owner；不能因 DB token 已被接管而放弃停止旧 transport。
- 不要在打开 WebSocket 后才 claim provisional lease；先取得 durable generation/lease，再启动 transport，并在 readiness 后 CAS confirm。
- unpublished cleanup 只有在 transport 实际退出后才 release；stop 失败必须进入可恢复状态。
- 用多 Supervisor 测试覆盖 DB partition → lease expiry → 新 owner claim → 旧 owner恢复，以及 remote STOP 等待期间 owner event loop/stop 卡住的时序。

#### 3.2 P1-2：AIO explicit discovery 会抢占未过期 live owner 并销毁其 sandbox

**相关文件：**

- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py#L995)
- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py#L1042)
- [aio_sandbox_provider.py](../../../backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py#L1338)

本轮给 periodic reconcile 增加了 owner lease 检查，但同步和异步普通 acquire 路径在 `backend.discover(sandbox_id)` 命中后都会直接调用 `_mark_durable_sandbox_adopted()`。该方法不检查 lifecycle record 是否为另一个 provider 的 `active/adopted + 未过期 lease`，而是在 file lock 内无条件把 owner 改成当前 provider。

于是 Gateway B 请求与 Gateway A 相同的 thread 时，可以取得 A 的 live sandbox owner；B 后续 `destroy()`、warm idle eviction 或 shutdown 会以新 owner 身份销毁 backend target，而 A 仍在 `_sandboxes` 中把它当作活跃实例使用。确定性复现结果为：

```text
a_still_tracking_active=True
backend_destroyed=[sandbox_id]
```

这违反多租户 failure isolation，也说明第十一轮 AIO P1 只关闭了 passive reconcile，未关闭正常流量路径。

**建议修复：**

- explicit discovery 必须在 sandbox file lock 内读取 lifecycle record；对其他 provider 的未过期 live lease拒绝 takeover，或建立有完成语义的共享 use lease/交接协议。
- 只有 lease 已过期，或旧 owner 明确完成 handoff/release，才允许 CAS 增加 generation 并转移 owner。
- 增加双 provider 回归：A active 时 B acquire 不得改 owner；B 的 release/idle/shutdown 不得 destroy A 的 target；过期或明确 handoff 后才允许 B 接管。

#### 3.3 P2-1：janitor 可在 ciphertext 写入中删除 ingest owner，留下永久孤儿密文

**相关文件：**

- [published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py#L192)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L85)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L143)
- [secret_store.py](../../../backend/packages/harness/deerflow/publishing/secret_store.py#L140)

`_put_database_owned_secret()` 先创建 `pending` ingest，再调用 `put_reserved()`，这是正确方向；但 ingest 只有固定 120 秒 `not_before`，没有 `writing` claim 或 heartbeat。慢文件系统、线程池拥塞或进程长暂停可产生如下时序：

1. route reserve ingest 后开始写密文，但在 atomic replace 前暂停超过 grace。
2. janitor claim 到期 ingest；此时目标密文尚不存在，`delete()` 返回 false，janitor 仍删除 ingest row。
3. route 恢复并完成 atomic replace，密文文件现在存在。
4. `create_from_secret_ingest()` 因 ingest row 已消失而失败；route compensation 也无法再 claim 已删除的 row。

最终 `binding_created=False`、`due_ingests=[]`，但 ciphertext 仍可读取，形成数据库和 `.pending` 都无法枚举的永久孤儿文件。固定 grace 只能降低概率，不能提供所有权不变量。

**建议修复：**

- reserve 后先 CAS 为带 lease 的 `writing` 状态，并在可能超过 grace 的写入期间续租；janitor 只能 claim 明确过期且无活跃 writer 的 generation。
- 写入完成后用 matching token 将状态转为 `ready_to_transfer`；transfer/compensation/janitor 都比较同一 token/generation。
- 增加确定性测试：写者停在 atomic replace 前、janitor 到期执行完成、写者恢复；最终必须由 binding 或 cleanup owner 二者之一持有 ref，不能留下不可枚举密文。

#### 3.4 P2-2：DELETE 的 attachment backlog 检查仍可无限阻塞

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L242)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L909)

全局 cleanup janitor 已把不可信 job 读取放入带 deadline 的 thread quarantine/killable child process，但 `has_published_attachment_cleanup_backlog()` 仍对每个 outbox path 直接执行无大小上限、无 deadline 的 `Path.read_text()` 和 `json.loads()`。`delete_binding()` 只用 `asyncio.to_thread()` 调用它，没有 `wait_for`，因此不会终止挂死的底层文件读取。

单个阻塞 path 会让 DELETE 永久不返回；重复 DELETE 还能持续占用默认 executor worker，最终影响同进程其他异步 offload。该问题绕过了第十一轮新增的可终止 reader boundary。

**建议修复：**

- DELETE 的安全扫描复用同一个有文件大小限制、deadline 和 killable process fallback 的 reader。
- 给整个 backlog scan 设置总预算；超时应 fail closed 为 retryable `409`，同时不能留下永久占用线程。
- 增加 DELETE + hung path 回归，并断言多次请求后正常 offload 仍可执行。

#### 3.5 条件性迁移风险：旧 `.pending` 协议在滚动升级期间仍有原 TOCTOU

新版本自身不再创建 `.pending` 文件，因此不把此项计入正式 P2 数量。但若部署允许新旧 Gateway 滚动共存，旧版本 PATCH 仍可能在新版本 janitor 完成 owner 快照后接管 ref；兼容恢复路径随后会依据旧快照直接删除 ciphertext。若生产发布不是 stop-the-world，应把 legacy `.pending` 恢复也纳入 DB claim/CAS，或在升级窗口暂停该 janitor。

---

### 4. Standards 轴

#### 4.1 Important-1：新增 migration 状态没有完整 schema Gate

**相关文件：**

- [2026_07_17_channel_deletion_state.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_17_channel_deletion_state.py#L19)
- [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py#L120)

SQLite/PostgreSQL upgrade/downgrade 测试仍未断言本轮新增的 `runtime_stop_requested`，也没有检查 `agent_channel_secret_ingests` 的列、三个索引、downgrade 后表消失和 re-upgrade 后恢复。测试当前可以通过，但不能证明第十一轮修复报告所称的完整 schema Gate。

建议补齐 SQLite 双向断言；PostgreSQL Gate 同样检查 boolean default、时间列类型、字符串长度、索引和 table lifecycle，并在 CI 使用 `REQUIRE_POSTGRES_TESTS=1`。

#### 4.2 Important-2：M3 与全量 backend Review Gate 仍未闭环

第十一轮修复报告记录 M3 聚焦集合为 `376 passed, 9 skipped, 5 failed`，全量 `pytest tests -q` 在 300 秒、36% 时超时，真实 PostgreSQL、多 Gateway、进程 kill、remote AIO 和双 Feishu App Gate 均未执行。本轮 7 个直接相关测试文件同样在 304 秒上限内未生成最终汇总。

这不满足开发计划 M3 Review Gate 的 `make test` 全绿要求。已通过的拆分回归不能替代完整 Gate，最终合并结论仍应以 Linux/CI、真实 PostgreSQL 和多 Gateway 集成结果为准。

#### 4.3 Minor-1：focused regression 文档漏掉本轮关键测试

**相关文件：**

- [README.md](../../../backend/README.md#L220)
- [CLAUDE.md](../../../backend/CLAUDE.md#L535)

两处 M3 focused regression 命令都漏掉 `tests/test_secret_store.py` 和 `tests/test_user_model_capabilities_migration.py`，因此照文档执行无法复现本轮 secret-ingest 与 migration Gate。应把两文件加入命令，并在 PostgreSQL CI 说明 `REQUIRE_POSTGRES_TESTS=1`。

---

### 5. 验证记录

#### 5.1 拆分专项回归

runtime stop/lease 与 DB secret snapshot 五个定向用例：

```text
5 passed, 2 warnings in 3.39s
```

AIO lifecycle、10-hung/spawn reader、secret-ingest route 与 migration 定向集合：

```text
15 passed, 1 skipped, 2 warnings in 19.47s
```

唯一 skip 为本地 PostgreSQL 不可用。

#### 5.2 确定性时序复现

- remote STOP 在 owner heartbeat 未运行时等待 lease expiry：复现测试通过，观测到 DB 为 `inactive`、token 已清，但 owner channel 和 Supervisor registration 均仍为 running。
- DB partition → lease takeover → owner恢复：观测到 old/new transport 同时 running，old stop count 为 0。
- AIO live-owner explicit adoption：观测到旧 owner 仍登记 active，而 backend 已被新 owner destroy。
- secret writer 与 janitor claim：观测到 binding 未创建、ingest row 已无、ciphertext 仍可读取。

临时复现测试未保留在工作区。

#### 5.3 静态与差异检查

```text
ruff check <16 个相关 Python target>: All checks passed!
ruff format --check <16 个相关 Python target>: 16 files already formatted
git diff --check HEAD -- backend: passed
```

#### 5.4 未完成 Gate

7 个直接相关测试文件的整组执行在 304 秒达到命令上限，pytest 未输出最终汇总；因此不把该次运行声明为通过或失败。第十一轮报告所列全量 backend、真实 PostgreSQL 和部署 Gate 仍保持未闭环状态。

---

### 6. 最终判定

第十一轮六项问题中，DB owner-transfer、被动 AIO reconcile、stale `creating` recovery 和 cleanup 主扫描 liveness 已有实质进展；但 runtime lease fencing 与 AIO active ownership 仍存在可确定性复现的 P1，secret 写入所有权及 DELETE cleanup scan 仍存在 P2。

**Ready to merge：No。**

建议修复顺序：

1. 先关闭 runtime lost-token/expiry 的旧 transport 自我 fencing，并把 provisional claim 移到 transport start 之前。
2. 再关闭 AIO live-owner 的无条件 explicit adoption。
3. 为 secret writer 引入 generation/lease，并统一 DELETE 与 janitor 的可终止 reader。
4. 补齐 migration schema 断言和 focused regression 文档，最后在 PostgreSQL、多 Gateway 与 Linux 全量 CI 中关闭 Review Gate。

<a id="m3-r13"></a>

## 第 13 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-20

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；排除无关的 `config.yaml`、frontend、图片和临时目录改动
- 重点：第十二轮 2 个 P1、2 个 P2、迁移/测试 Gate 的关闭情况，以及修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十二轮的 AIO live-owner 抢占和 secret writer/janitor 竞争已经实质关闭；Feishu runtime 也已改为先 claim 再打开 transport，lost-token/续租异常会 fail closed，本地 stop 未确认时不再用时间戳冒充退出确认。DELETE 的单文件 JSON reader 已进入可 kill 的子进程，迁移与 focused regression 文档也有明显补强。

但本轮仍发现 **Spec 轴 2 个 P1、1 个 P2**：

1. runtime token 只允许原 owner 显式释放，导致 Gateway 硬崩溃后 active binding 永久无法恢复、停止或删除；
2. 真实 `FeishuChannel.stop()` 会先把 `is_running` 置为 false，再可能因 SDK session/thread 未退出而抛错；下一次 start 会弹出唯一重试句柄，使活 transport 失去 Supervisor 管理；
3. DELETE 虽隔离了文件读取，但目录枚举和 `multiprocessing.Process.start()` 仍在可终止边界之外，挂死后会永久持有全局扫描锁。

Standards 轴另有 **2 个 Important**：migration Gate 对 ingest 表只比较列名/索引名集合，无法捕获主键、类型、nullable/default、索引列顺序或 unique 属性错误；AIO cancellation/adoption 测试还以 1 秒墙钟作为并发正确性断言，超时时未释放阻塞 worker，使聚合测试出现 1 个失败并额外挂住约 300 秒。

**结论：Ready to merge：No。** 两个 P1 都破坏 F3.2 的动态生命周期完成语义；需先补齐 crash recovery authority、stop retry ownership 和确定性回归，再进入 M3 Review Gate。

---

### 2. 第十二轮问题关闭状态

| 第十二轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：runtime lease 接管/释放后旧 transport 继续运行 | **部分关闭** | claim 已前移，lost-token/续租异常会停止本地 transport，stop 未确认也不再按 expiry 放行；但硬崩溃 token 永久占用，且 `is_running=False` 的 stop 失败会丢唯一重试句柄 |
| P1：AIO explicit discovery 抢占未过期 live owner | **已关闭** | 同步/异步 discovery 均在 sandbox lock 内拒绝其他 provider 的未过期 live lease；过期 owner 才可推进 generation |
| P2：secret writer 与 janitor 竞争产生孤儿密文 | **已关闭** | `reserved → writing(token,generation,lease) → ready` 已落库并续租；过期 writer 在密文尚未出现时保留 DB cleanup owner，迟到密文可在后续 janitor pass 被擦除 |
| P2：DELETE 使用无界、不可终止 JSON reader | **部分关闭** | 单文件 `stat/read_text/json` 已置于 killable child；但目录枚举和 child `start()` 仍可在父线程永久阻塞并占住全局锁 |
| Important：迁移 schema Gate 不完整 | **部分关闭** | 已覆盖列名、三个索引名、downgrade 删除和 re-upgrade 恢复；尚未验证完整 schema 语义 |
| focused regression 文档漏测 | **已关闭** | README/CLAUDE 已加入 secret store、migration 和 `REQUIRE_POSTGRES_TESTS=1` 说明 |
| M3 Review Gate | **未关闭** | 9 个直接修复回归、SQLite migration 与 harness boundary 已通过；7 文件聚合集合为 `1 failed, 140 passed, 1 skipped`，且真实 PostgreSQL、多 Gateway/process-kill、双飞书 App 和全量 `make test` 仍未闭环 |

---

### 3. Spec 轴

#### 3.1 P1-1：Gateway 硬崩溃后 active binding 的 runtime token 永久不可恢复

**相关文件：**

- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L538)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L623)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1048)
- [test_agent_channel_repo.py](../../../backend/tests/test_agent_channel_repo.py#L257)

`claim_runtime()` 现在把 lease 时间戳明确降级为诊断信息：只要 row 中存在另一个 token，即使 `runtime_lease_expires_at` 已过期也拒绝新 owner。`_await_runtime_quiesced()` 同样只接受匹配 owner 的显式 `release_runtime()`。这关闭了“旧 transport 还活着时仅凭超时接管”的双实例风险，却没有提供能证明旧进程已经死亡的恢复 authority。

确定时序如下：

1. Gateway A claim runtime，并已打开或即将打开 WebSocket；
2. A 被硬 kill，transport 随进程退出，但来不及执行 `release_runtime()`；
3. 数据库保留 active row 和旧 token；
4. Gateway B 启动执行 F3.2 要求的 `load_active_bindings()`，新 token 永远 claim 失败；
5. STOP/DELETE 在 B 上也没有本地 `_running` owner 可以显式 release，只能持续返回 cleanup pending。

现有 `test_expired_runtime_timestamp_does_not_authorize_takeover()` 只锁定了“不能按时间戳直接抢占”，没有覆盖进程死亡后的安全恢复。F3.2 明确要求 Gateway 启动加载全部 active binding；当前状态需要手工改库，active binding 在正常 crash/restart 后不可用。

建议不要退回“仅凭 expiry 覆盖 token”。开发计划第一版若坚持单实例 Supervisor，应先取得数据库 advisory lock/单实例 leader fence，再由新 leader 清理已确认无旧进程的 token；若保留多 Gateway 支持，则需要持久化 supervisor instance identity、存活 membership/epoch，并只回收已被可靠判死的 owner generation。增加真实子进程 `claim → hard kill → new Gateway load_active/STOP/DELETE` 回归，验证既不双开，也能最终恢复。

#### 3.2 P1-2：stop 失败后 `is_running=False` 会让下一次 start 丢掉唯一 transport 句柄

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L1271)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L250)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L439)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L793)

真实 `FeishuChannel.stop()` 在调用 `session.stop()` 和等待 worker thread 退出之前，先执行 `_running = False`。随后 `session.stop()` 返回 false，或 thread 在 5 秒后仍存活，方法会抛错。Supervisor 的 unpublished cleanup 会正确保留 `_RunningChannel`、数据库 token，并安排 `_retry_local_runtime_stop()`；问题出在下一次 start：`_start_row()` 看到 `existing.channel.is_running == False` 就立即从 `_running` 弹出并 unregister，既不等待/取消原 retry task，也不再次确认底层 session/thread 已退出。

之后新 claim 被旧 token 拒绝，而旧 retry task 醒来后因 `_running` entry 已消失直接返回。结果是仍可能存活的 SDK session/thread 已无任何可达句柄，数据库却永久保留旧 token；既不能继续 stop，也不能安全 replacement。

本轮 fake 回归通过 `fail_stop_running_app_ids` 刻意让 stop 抛错时 `is_running` 仍为 true，没有覆盖真实 channel 的“先 false、后抛错”语义。

建议把“连接是否 ready/running”与“transport 是否已确认退出”分成两个状态。只要 stop/release retry 仍持有 generation，`_start_row()` 就不得 pop 该 entry；应返回 retryable cleanup pending，并让唯一 quiescing owner 持续重试。增加使用真实 stop 顺序的 fake：先置 `is_running=False`、保留 live session/thread、再抛错；并发/后续 start 后必须仍只有一个可达 retry owner，最终退出后才 release token。

#### 3.3 P2-1：DELETE 的目录枚举和 child 启动仍在可终止边界之外

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L244)
- [feishu.py](../../../backend/app/channels/feishu.py#L409)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L966)

`has_published_attachment_cleanup_backlog()` 已把每个候选文件的 `stat/read_text/json.loads` 放到可 kill 的 spawn child，这关闭了第十二轮最直接的无界 reader。但“整个扫描 2 秒有界”仍不成立：

- `outbox_dir.glob("*.json")` 的目录枚举在父 `to_thread` 中执行；网络盘、故障挂载或文件系统驱动异常时不可终止；
- `_read_attachment_cleanup_job_isolated()` 的 `process.start()` 在 `poll(timeout)` 之前执行，spawn/OS 创建进程若卡住，同样没有 deadline；
- 外层 `asyncio.wait_for(asyncio.to_thread(...))` 只取消等待，不能终止线程；该线程会永久持有 `_ATTACHMENT_BACKLOG_SCAN_LOCK`，后续所有 binding DELETE 都 fail closed 为 409，直至 Gateway 重启。

建议把“枚举 + 大小检查 + 读取 + 解析”作为一次完整的 killable worker operation，父进程只负责 deadline、terminate/kill/join；不要在受保护线程内再 spawn child。至少补两个确定性回归，分别令目录枚举和 worker start 永不返回，断言首个 DELETE 在 deadline 后结束、执行资源被回收，后续健康扫描仍可成功。

本项不泄漏或误删数据，因此定为 P2；但它仍阻断 owner 删除和 M3 的生命周期 liveness。

---

### 4. Standards 轴

#### 4.1 Important：migration schema Gate 仍只验证名称，不验证契约

**相关文件：**

- [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py#L121)
- [2026_07_17_channel_deletion_state.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_17_channel_deletion_state.py#L19)
- [model.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/model.py#L57)

`_channel_ingest_schema()` 只返回 table name、column name set 和 index name set。于是以下错误仍会通过 SQLite/PostgreSQL migration Gate：

- `secret_ref` 不是主键，或字符串长度错误；
- 必填字段被迁移为 nullable；
- `state` / `writer_generation` 默认值错误或缺失；
- due index 的列顺序错误，或单列索引被错误建成 unique；
- `runtime_stop_requested` 缺少 false server default（当前测试只断言 boolean + non-null）。

第十二轮要求的表存在、列、三个索引、downgrade/re-upgrade 已补齐，但测试尚不能证明 ORM 与 Alembic schema 一致。仓库要求 bug fix 具备可证明修复的单元测试，且 feature 完成前测试必须通过。

建议让 helper 返回 `get_columns()`、`get_pk_constraint()`、`get_indexes()` 的结构化结果；在 SQLite 和 PostgreSQL upgrade/re-upgrade 都断言类型/长度、nullable/default、PK、索引列顺序和 `unique=False`，downgrade 继续断言表/新增列消失。

#### 4.2 Important：AIO cancellation/adoption 回归用墙钟判正确性，失败时泄漏阻塞 worker

**相关文件：**

- [test_aio_sandbox_provider.py](../../../backend/tests/test_aio_sandbox_provider.py#L730)

`test_cancelled_create_does_not_destroy_sandbox_adopted_by_second_provider` 在 backend create worker 被 `release_create` 阻塞时，要求 provider B 的完整 acquire/file-lock release 必须在 1 秒内完成；只有该断言成功后才会 `release_create.set()`。Windows/聚合负载下 B 的同一路径可能略超 1 秒，`wait_for()` 随即取消并抛错，测试跳过 release，导致 provider A 的默认-executor worker 永久阻塞。事件循环关闭会继续等待 executor 约 300 秒，测试失败因此同时退化为 suite hang。

本轮聚合集合确定得到：

```text
FAILED tests/test_aio_sandbox_provider.py::test_cancelled_create_does_not_destroy_sandbox_adopted_by_second_provider[asyncio]
1 failed, 140 passed, 1 skipped, 2 warnings in 349.49s
RuntimeWarning: The executor did not finishing joining its threads within 300 seconds.
```

单独重跑该 node 也在 121 秒外层上限内无法退出。使用同一时序但在 `finally` 中无条件 release worker、把观测窗口放宽到 5 秒的诊断脚本可完成，B acquire 实测约 0.75 秒，说明原来的 1 秒阈值把机器负载误当成语义失败。

建议用事件/状态断言 ownership handoff，而不是把 1 秒当 correctness contract；`release_create.set()` 和 cleanup-task drain 必须放在 `finally`，确保任何 assertion/cancellation 分支都不会泄漏 executor worker。若仍需防死锁，外层 timeout 可保留为较宽的测试保险，但不应替代确定性同步。

#### 4.3 判断性维护项

- `supervisor.py` 已超过 1200 行，同时协调 runtime、secret ingest、删除 tombstone 和 attachment recovery，存在 **Divergent Change**；建议后续拆出 runtime lifecycle coordinator 与 secret cleanup coordinator。
- AIO lifecycle 仍以 `dict[str, object]` 和重复字符串状态传递 owner/generation/lease，属于 **Primitive Obsession / Data Clumps**；建议引入 typed lifecycle record 和状态枚举。

这两项不单独阻塞本轮合并；本轮未发现新增的类型标注、公开 docstring、harness→`app.*` 边界或格式违规。

---

### 5. 验证记录

#### 5.1 第十二轮直接修复回归

runtime fencing、AIO live owner、secret writer/janitor 与 DELETE isolated reader 的 9 个测试实例：

```text
9 passed, 1 warning in 9.77s
```

warning 为 LangGraph `allowed_objects` 待弃用提示，不是本轮失败。

SQLite migration 双向测试与 harness boundary：

```text
2 passed, 1 warning in 4.33s
```

#### 5.2 静态检查

```text
ruff check --no-cache <本轮 16 组相关 Python 路径>
All checks passed!

ruff format --no-cache --check <本轮 16 组相关 Python 路径>
16 files already formatted

git diff --check HEAD -- backend
通过
```

#### 5.3 未关闭 Gate

- 本机未配置/未强制执行真实 PostgreSQL Gate；合并前需以 `REQUIRE_POSTGRES_TESTS=1` 运行。
- 未执行多 Gateway + process hard-kill 集成 Gate，P1-1 当前也没有相应测试。
- 未执行真实双飞书 App 冒烟。
- 7 个相关测试文件的聚合集合生成了失败汇总后，因上述阻塞 worker 未退出而被 601 秒外层上限终止；pytest 自身汇总为 `1 failed, 140 passed, 1 skipped, 2 warnings in 349.49s`。因此 focused Gate 当前明确不绿，M3 要求的全量 `make test` 也未在本轮独立复现。

---

### 6. 最终结论

第十二轮四个核心修复方向都取得了实质进展，其中 AIO live-owner 和 secret writer/janitor 已关闭；但 runtime 当前在“绝不错误接管”与“崩溃后可恢复”之间缺少可靠的 owner-death fence，且 stop retry ownership 会被 `is_running` 这个 readiness 标志错误驱逐。这两个 P1 使 active binding 在正常故障恢复或 stop 异常后永久不可管理。

建议优先顺序：

1. 引入可证明旧 owner 死亡的 runtime recovery authority，并补 process-kill/restart 测试；
2. 将 quiescing/retry ownership 与 `is_running` 解耦，任何 replacement 前必须确认底层 transport 已退出；
3. 把 DELETE 整体扫描收进单一可 kill worker；
4. 修正 AIO cancellation/adoption 测试的确定性同步和失败清理；
5. 补完整 migration schema 断言，最后执行 PostgreSQL、多 Gateway/process-kill、双飞书 App 和全量 `make test` Gate。

**Ready to merge：No。**

<a id="m3-r13-fix"></a>

## 第 13 轮修复报告

**日期：** 2026-07-20

**关联 Review：** [2026-07-20-m3-feishu-channel-partial-code-thirteenth-review.md](#m3-r13)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十三轮列出的 2 项 P1、1 项 P2、2 项 Standards Important 已完成代码修复和本地自动化回归。Review 指定的 7 文件聚合集已由上一轮的失败/挂起恢复为 `145 passed, 1 skipped`。真实 PostgreSQL、真实双 Feishu App 和全量 backend 仍属于部署/环境 Gate。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：Gateway 硬退出后 runtime token 永久阻塞 | 已修复 | 按开发计划的 v1 单实例约束新增 OS leader fence。Supervisor 只有取得 `${DEER_FLOW_HOME}/published-feishu-supervisor.lock` 后才能执行启动恢复；新 leader 取得锁即证明旧进程已退出，此时才以 system scope 清理 crash-orphaned token 并加载 active binding。普通 lease expiry 仍不授权接管 | 真实子进程持有 fence + 数据库残留 token；活进程期间新 Supervisor 被拒绝，hard terminate 后新 Supervisor 成功恢复并只启动一个 runtime |
| P1：stop 先清 `is_running` 后失败会丢失唯一 retry owner | 已修复 | `_RunningChannel` 分离 ready 与 `quiescing`/confirmed-exit 状态。stop/release 未确认时不再 pop entry；heartbeat owner 转为唯一 cleanup retry task，所有 start/restart replacement 返回 cleanup pending。只有 transport stop 返回且 durable release 完成后才移除 generation | fake 按真实顺序先令 `is_running=False` 再抛错；后续 start 未创建第二实例，原 retry owner 保留 token，stop 成功后才 release，随后可正常新建一个 runtime |
| P2：DELETE 的 glob 与 `Process.start()` 仍在可终止边界外 | 已修复 | Gateway 请求 admission 前预启动两个 disposable scanner。目录枚举、stat、大小检查、读取和 JSON 解析作为一个 worker operation 执行；DELETE 只做 IPC deadline、terminate/kill/join，请求内不再 spawn 或扫描文件系统。首个 worker 卡死后被回收，standby 继续服务后续扫描 | 未启动 scanner 时 DELETE fail closed 且不会调用 `Process.start()`；whole-scan hang 到 deadline 后 worker 被 terminate，第二个预启动 worker 的健康扫描成功 |
| Important：migration Gate 只比较名称 | 已修复 | `_channel_ingest_schema()` 现在结构化读取 columns、PK 和 indexes；SQLite/PostgreSQL upgrade/re-upgrade 均验证类型/长度、nullable/default、`secret_ref` PK、due index 列顺序及所有索引 `unique=False`，并验证 `runtime_stop_requested` 的 false server default | SQLite upgrade → downgrade → re-upgrade 精确契约通过；PostgreSQL 使用同一断言，当前环境无 PostgreSQL 因而按 Gate 规则 skip |
| Important：AIO cancellation/adoption 测试以 1 秒作正确性判定并泄漏 worker | 已修复 | 以 create-published 状态和 provider B adoption 结果作为确定性同步；5 秒仅作为外层死锁保险。`release_create`、pending task cancel/drain 和 late cleanup drain 全部进入 `finally` | 单项回归通过；7 文件聚合不再出现 300 秒 executor join hang |

---

### 2. 最终运行时不变量

#### 2.1 单实例 crash recovery authority

- M3 v1 只支持一个 Gateway 进程运行 Published Feishu Supervisor，这是开发计划中已明确的第一版部署约束。
- Supervisor 在 `load_active_bindings()` 的任何恢复动作之前取得进程级文件锁；第二个活进程不能进入 runtime recovery，也不能清理第一个进程的 token。
- runtime timestamp 只用于 heartbeat 诊断，expiry 本身仍不能证明 transport 已退出，也不能授权 replacement、STOP 或 DELETE。
- 进程被 hard kill 后 OS 自动释放 fence；新进程取得 fence 后，才允许通过 system-only repository API 清理旧进程遗留的 runtime token。
- graceful shutdown 只有在所有本地 runtime 都确认退出后才主动释放 fence；若 stop 失败，fence 保留到进程实际退出，避免新旧 transport 重叠。
- 从没有 leader fence 的旧版本滚动升级时，必须先停止所有旧 Gateway，再启动本版本。

#### 2.2 Stop/release ownership

- `channel.is_running` 只表示 ready/running 可见状态，不再被当作底层 SDK session/thread 已退出的证据。
- 任一 generation 一旦进入 stop，就标记为 `quiescing` 并从动态发送 registry 注销；replacement 一律返回 retryable cleanup pending。
- stop 抛错、stop 超时或 durable release 异常都会保留同一个 `_RunningChannel` 和 token，并确保至多一个 cleanup retry task。
- 只有 `channel.stop()` 返回、matching token release 不再处于未知状态后，Supervisor 才会移除本地 generation。

#### 2.3 DELETE scan liveness

- 两个 scanner 都在 Supervisor 构造/请求 admission 前完成 spawn 和 ready handshake；`scan()` 本身不会调用 `Process.start()`。
- `exists/glob/stat/read/parse` 全部位于 scanner 子进程；Gateway 请求线程只传入 base path 和 binding ID，并等待带 request ID 的结果。
- 2 秒无响应即 fail closed，关闭 IPC 并 terminate/kill/join 当前 worker；不会留下持有全局扫描锁的不可终止线程。
- 预启动 standby 允许一个永久挂起 worker 被回收后，下一次健康扫描仍能成功；后续 Supervisor 初始化会补足失效 worker。

#### 2.4 Migration 与 AIO 测试 Gate

- ingest schema Gate 不再使用 column/index 名称集合替代契约；主键、类型、长度、nullable、server default、索引顺序和 unique 属性均被验证。
- SQLite 与 PostgreSQL 共享同一规范化 ingest schema 断言，且 downgrade/re-upgrade 后必须与首次 upgrade 完全相等。
- AIO cancellation 测试的阻塞 backend worker 无论断言、timeout 或 cancellation 如何结束都会在 `finally` 中释放，测试失败不会退化为 suite hang。

---

### 3. 主要代码变更

- `backend/app/channels/supervisor.py`
  - 新增 `_FileRuntimeLeaderFence`、leader acquire/release 生命周期和 startup orphan-token recovery。
  - `_RunningChannel` 新增 `quiescing` 与独立 `cleanup_task`；统一 stop retry owner 的建立与 confirmed-exit 移除。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - 新增 system-scope-only `recover_orphaned_runtime_leases()`，清理 token 时推进 runtime generation。
- `backend/app/channels/feishu.py`
  - 新增预启动双 worker backlog scanner；whole-scan 操作完全位于可 kill 子进程。
- `backend/app/gateway/app.py`
  - Gateway shutdown 有界停止全局 attachment backlog scanner。
- `backend/tests/test_feishu_supervisor.py`
  - 新增真实 hard-kill/fence recovery 和真实 stop 顺序的唯一 retry-owner 回归。
- `backend/tests/test_feishu_parser.py`
  - 新增请求内禁止 worker start、whole-scan hang 回收与 standby 后续成功回归。
- `backend/tests/test_user_model_capabilities_migration.py`
  - 新增 SQLite/PostgreSQL 完整 schema contract 与 re-upgrade 等价断言。
- `backend/tests/test_aio_sandbox_provider.py`
  - 修正 cancellation/adoption 测试的确定性同步和无条件资源释放。
- `backend/README.md`、`backend/CLAUDE.md`
  - 记录 v1 单实例部署、leader fence/升级要求、quiescing ownership 和 DELETE 预启动扫描池。

---

### 4. 自动化验证

#### 4.1 TDD 专项

本轮新增用例先证明旧行为失败，再完成实现：

- stop 已令 `is_running=False` 后抛错：旧实现会丢 entry 并尝试新 claim；修复后保留唯一 cleanup owner。
- stale token + 活进程 fence：第二个 Supervisor 被拒绝；真实 hard kill 后 fence 自动释放并恢复 active binding。
- DELETE scanner 未预启动：fail closed，且请求路径不会尝试 `Process.start()`。
- whole-scan 永久挂起：deadline 后 worker 被终止，standby 的下一次扫描成功。
- migration 精确 schema 与 AIO finally cleanup 均已加入直接回归。

#### 4.2 Review 指定 7 文件聚合 Gate

```text
145 passed, 1 skipped, 2 warnings in 58.15s
```

覆盖：

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_secret_store.py
tests/test_aio_sandbox_provider.py
tests/test_user_model_capabilities_migration.py
```

唯一 skip 是当前环境没有真实 PostgreSQL。warnings 为 LangGraph pending deprecation 与本地 pytest cache 权限提示，不是功能失败。

#### 4.3 受影响核心模块聚合

在修正 worker readiness 和跨线程 file-lock release 后，repository、Supervisor、parser、AIO 和 migration 的顺序聚合结果：

```text
131 passed, 1 skipped, 2 warnings in 46.23s
```

#### 4.4 静态、格式、编译与差异检查

```text
ruff check --no-cache <17 related Python targets>: All checks passed!
ruff format --check <17 related Python targets>: passed after formatting 2 files
python -m compileall app packages/harness/deerflow <7 review test files>: passed
git diff --check -- backend docs: passed
```

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 中设置 `REQUIRE_POSTGRES_TESTS=1`，执行 upgrade/downgrade/re-upgrade 精确 schema Gate。
2. 使用两个真实 Feishu App 验证 WebSocket ready、credential rotation、stop failure、进程重启和 attachment recovery。
3. 在生产同构环境确认 Published Feishu Supervisor 使用单 Gateway 进程，并在从旧版本升级时先停止所有旧 Gateway。
4. 在 Linux CI 或修复既存 Windows LocalSandbox 基线后执行完整 M3 focused Gate。
5. 在可完成的 runner 上取得全量 backend `pytest tests -q` / `make test` 最终汇总。

---

### 6. 最终判定

**第十三轮 Review 指出的 2 项 P1、1 项 P2 和 2 项 Standards Important 已在代码侧关闭，当前没有已知的第十三轮未修复 P1/P2。**

Review 中失败并额外挂起约 300 秒的 7 文件聚合集已经全绿（PostgreSQL 环境项除外）。M3 可以进入真实 PostgreSQL、真实 Feishu 和完整仓库 Gate；在这些外部 Gate 完成前，本报告不宣称最终生产发布完成。

<a id="m3-r14"></a>

## 第 14 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-21

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；排除无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十三轮 2 个 P1、1 个 P2、2 个 Standards Important 的关闭情况，以及本轮修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十三轮报告中的原问题本体大多已经实质关闭：新 leader 取得 OS fence 后可安全清理 hard-kill 遗留 token；stop 失败后 quiescing runtime 仍保留唯一 cleanup retry owner；DELETE 的完整文件系统扫描已进入预启动、可 kill 的子进程；AIO cancellation/adoption 用例也已改为确定性同步并在 `finally` 中释放 worker。7 个直接相关测试文件本轮复跑为 `145 passed, 1 skipped`。

但本轮仍发现 **Spec 轴 1 个 P1、2 个 P2**：

1. provisional runtime lease 与真实 Feishu ready timeout 同为 15 秒，慢但成功的启动会在 confirm 时过期；该 `BindingStartError` 还会中止整个 `load_active_bindings()`，使已经启动的其他 transport 继续运行，却从 Gateway 管理入口消失；
2. leader fence 的阻塞获取被取消时，后台线程仍可能稍后取得 OS 锁，但 `_held` 永远保持 false，锁无法由 Supervisor 释放；
3. 两个 DELETE scanner worker 先后超时后都会被永久移出池，运行期没有非请求路径补员，后续 DELETE 将持续返回 409，直至重启 Gateway。

Standards 轴另有 **1 个 Important**：migration Gate 虽已读取类型、默认值、主键和索引结构，但类型规范化会把 Boolean/Float 等所有非 string/int 类型都归为 datetime，默认值又只做子串判断，仍可误放行错误 schema。

**结论：Ready to merge：No。** P1 直接违反 F3.2“单绑定 start 失败不抛出、不影响其他绑定”的契约，并会形成活 transport 不可管理的状态；两个 P2 也会让无需重启的动态生命周期在取消或连续 worker 故障后失去活性。

---

### 2. 第十三轮问题关闭状态

| 第十三轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：hard-kill 后 runtime token 永久阻塞 | **原问题已关闭，发现新边界** | 真实子进程持锁/kill 回归通过，新 leader 可恢复 orphan token；但 acquire 被取消时可能产生同进程未跟踪 fence，见 3.2 |
| P1：stop 先清 `is_running` 后失败会丢 retry owner | **已关闭** | `_RunningChannel.quiescing` 与独立 cleanup task 保留唯一 generation；transport stop 和 durable release 确认前 replacement 被拒绝 |
| P2：DELETE glob/process start 不在可终止边界内 | **原问题已关闭，发现新活性问题** | whole-scan 已完全位于预启动 worker；但 timeout 会永久消耗 slot，两个 slot 后扫描池无法自恢复，见 3.3 |
| Important：migration schema Gate 只验证名称 | **部分关闭** | 已加入 columns/PK/indexes 结构比较，但类型与 default 规范化仍可误放行错误契约，见 4.1 |
| Important：AIO cancellation/adoption 测试泄漏 worker | **已关闭** | 5 秒只作为 watchdog；`finally` 无条件释放阻塞 create、取消并 drain pending/cleanup tasks；聚合执行未再挂起 |
| 7 文件 focused regression | **已关闭** | 本轮复跑 `145 passed, 1 skipped, 1 warning in 60.03s` |
| M3 部署/完整 Review Gate | **未关闭** | 本机无真实 PostgreSQL；真实双 Feishu App 冒烟仍未执行；全量 backend 结果见第 5 节 |

---

### 3. Spec 轴

#### 3.1 P1：慢但成功的 Feishu 启动会中止整个 Supervisor，并留下不可管理的 peer runtime

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L28)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L354)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L394)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1147)
- [feishu.py](../../../backend/app/channels/feishu.py#L1325)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L571)
- [app.py](../../../backend/app/gateway/app.py#L289)

`RUNTIME_LEASE_TTL_SECONDS` 是 15 秒。Supervisor claim provisional token 之后才调用 `channel.start()`；真实 `FeishuChannel.start()` 先投影本地 attachment cleanup health，然后最多等待 15 秒 WebSocket ready。也就是说，一次仍处于合法 ready 窗口内的慢启动，连同 cleanup 投影和数据库调度开销，完全可能在 `confirm_runtime()` 前超过 provisional TTL。

`confirm_runtime()` 对 `runtime_lease_expires_at <= now` 返回 `None`。此时 `_start_row()` 抛出专门的 `BindingStartError`，该异常不会进入普通 start-failure 的 unhealthy 降级分支，而会在清理后继续抛出；`load_active_bindings()` 的 `asyncio.gather()` 又没有逐绑定异常隔离，因此一个慢 binding 会中止整个 Supervisor 启动。

确定性短 TTL + 慢成功 fake 复现得到：slow binding 抛出 `BindingStartError: Feishu runtime lease was revoked before registration completed`，而 fast peer 已经注册并处于 running。Gateway lifespan 随后把 `app.state.feishu_supervisor` 置为 `None`，管理 API 返回 503，但 fast transport 仍由局部 Supervisor 对象持有并继续运行，且 cleanup janitor 因 gather 提前退出尚未启动。

这直接违反开发计划 F3.2 第 781、786、795 行：单绑定 start 失败应只记录 unhealthy，不抛出、不影响其他绑定，单绑定生命周期也不应让 peer 失去管理入口。

建议：

1. 为 provisional startup 使用独立且覆盖 `cleanup projection + ready timeout + DB margin` 的 TTL，或在 claim 后立即启动 provisional renewal，并在成功 confirm/失败收敛时终止；
2. `load_active_bindings()` 对每一行隔离除任务取消以外的 start 异常，持久化 unhealthy 后继续 peers，并保证 janitor 初始化不会因单行失败跳过；
3. 增加短 TTL + 慢成功 binding + 快 peer 回归，断言 load 不抛出、快 peer 仍可经管理 API 操作、慢 binding 最终 unhealthy 且 transport/token 收敛。

#### 3.2 P2：leader fence 获取被取消后可能泄漏未跟踪的 OS 锁

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L71)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1120)

`_FileRuntimeLeaderFence.acquire()` 直接等待 `asyncio.to_thread(self._lock.acquire, timeout=2.0)`。取消 asyncio waiter 并不能停止已经运行的线程：如果外部 holder 在剩余窗口内释放，后台线程仍会取得 file lock，但协程已不会执行 `_held = True`。之后 `release()` 因 `_held == False` 直接返回，Supervisor 无法释放实际已经持有的 OS fence。

确定性 fake-lock 时序可得到 `underlying_acquired=True, tracked_held=False`；调用当前 `release()` 后 underlying lock 仍保持 acquired。只要该 Supervisor/fence 对象仍被引用，同进程后续 load/retry 就会被阻塞到进程退出。

建议把 acquisition 变成可 drain 的显式 future：收到取消后仍等待 worker 收敛，并在 worker 最终成功时立即 release，再重新传播 `CancelledError`；也可使用 `filelock` 的 `cancel_check` 配合线程事件，但仍需 drain worker。增加“阻塞 acquire → 取消 waiter → 原 holder 释放”的回归，断言没有遗留 lock、下一 Supervisor 可取得 fence。

#### 3.3 P2：两个 DELETE scanner timeout 后池永久耗尽

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L290)
- [feishu.py](../../../backend/app/channels/feishu.py#L345)
- [feishu.py](../../../backend/app/channels/feishu.py#L398)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1099)

`scan()` 在 timeout、IPC error 或非法 response 时终止当前 slot 并直接返回 fail closed，却不会补回 slot。补员只发生在 `start()`，而生产路径仅在 Supervisor 构造时调用一次。现有回归只证明“第一个 worker 挂起后，第二个预启动 standby 可以成功一次”，没有覆盖第二个 worker 也出现瞬时/永久故障的情况。

因此运行期两个 slot 依次超时后 `_slots` 变为空；即使文件系统和后续 worker 条件已经恢复，所有 DELETE scan 仍从空池直接返回 `True`，owner 持续收到 retryable 409，只有重新构造 Supervisor/重启 Gateway 才会补池。这违反 F3.2 的动态 DELETE 与“不重启 Gateway”生命周期语义。

建议在非请求路径增加 scanner pool manager，以有界 backoff 补足失效 slot；请求线程仍只做 IPC deadline，不直接 `Process.start()`。增加“两个 slot 依次 hang → 后台补员 ready → 健康 scan 成功”的回归，并覆盖部分 prestart 失败回滚和 Gateway shutdown。

---

### 4. Standards 轴

#### 4.1 Important：migration schema Gate 的类型与默认值断言仍可误放行

**相关文件：**

- [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py#L129)
- [2026_07_17_channel_deletion_state.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_17_channel_deletion_state.py#L19)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L669)

本轮 helper 已从“只比较名称”进步到返回 columns、PK 和 indexes，但仍没有精确证明 ORM/Alembic 契约：

- 类型规范化只区分“有 length 的 string”和类名包含 `int` 的 integer，其余一律标为 `datetime`；因此 Boolean、Float 等错误类型也会满足所有 datetime 字段断言；
- `state` 默认值只要求字符串包含 `reserved`，错误的 `unreserved` 也会通过；
- `writer_generation` 默认值只要求包含字符 `0`，错误的 `10` 也会通过。

当前 migration 实现本身未观察到上述 schema 错配，但第十三轮所称的“精确契约 Gate”仍未成立；这不满足 `backend/CLAUDE.md` 第 673–677 行“bug fix 必须有能证明修复的单测、完成前完整测试通过”的要求。

建议按 SQLAlchemy type affinity/真实类型类精确规范化，并把 server default 去除方言包装、引号和 cast 后做等值比较，而非子串判断。SQLite 与 PostgreSQL upgrade/re-upgrade 应继续复用同一严格断言。

#### 4.2 非阻塞维护判断

- `supervisor.py` 同时协调 runtime、leader、secret ingest、删除 tombstone 与 attachment recovery，`feishu.py` 同时承载渠道、cleanup outbox 和 worker pool，存在 **Divergent Change**；后续可拆出 runtime lifecycle 与 cleanup/scanner coordinator。
- AIO sandbox 生命周期仍以 `dict[str, object]` 和字符串状态传播 owner/generation/lease，存在 **Primitive Obsession / Data Clumps**。两项均不单独阻塞本轮修复。

---

### 5. 验证记录

#### 5.1 直接相关测试

```text
145 passed, 1 skipped, 1 warning in 60.03s
```

唯一 skip 是本机没有 `TEST_POSTGRES_URL`；warning 为 LangGraph `allowed_objects` pending deprecation，不是本轮失败。

Harness 分层边界：

```text
1 passed, 1 warning in 2.18s
```

#### 5.2 静态检查

```text
ruff check --no-cache <17 个相关 Python 文件>
All checks passed!

ruff format --check --no-cache <17 个相关 Python 文件>
17 files already formatted

git diff --check <固定点> -- backend
通过
```

首次未带 `--no-cache` 的 Ruff 因工作区既有 `.ruff_cache` 目录权限被拒绝，改用官方无缓存模式后检查通过；不属于源码失败。

#### 5.3 尚未关闭的 Gate

- 本机未配置 `TEST_POSTGRES_URL` / `DATABASE_URL` / `POSTGRES_URL`，真实 PostgreSQL migration contract 仍需在 `REQUIRE_POSTGRES_TESTS=1` 的 CI 中执行。
- 尚未执行两个真实 Feishu App 的 WebSocket ready、轮换、stop failure 和 attachment recovery 冒烟。
- 全量 backend `pytest tests -q` 运行 601 秒后到达命令上限，只推进到约 63%，没有生成最终汇总；超时前已出现多项失败，但安静模式没有给出失败归属。命令结束后确认没有残留 Python/pytest 进程。本报告不把未完成运行中的 failure 数量或归属作为稳定结论，也不声明全量 Gate 通过。

---

### 6. 最终结论

第十三轮的 hard-kill recovery、quiescing retry owner、whole-scan killable boundary 和 AIO 测试泄漏问题已经关闭；migration Gate 也有明显补强。但新的 startup lease/异常隔离组合问题可以让一个慢 binding 撤销整个 Supervisor 的管理入口，同时留下仍在运行的 peer transport，属于必须先修复的 P1。

建议优先顺序：

1. 修正 provisional startup lease 与逐 binding startup isolation，并补双 binding 确定性回归；
2. 让 leader acquire 对取消安全，确保后台锁获取必然被 drain/release；
3. 为 DELETE scanner 增加非请求路径的自动补员和完整生命周期测试；
4. 收紧 migration 类型/default 断言；
5. 最后完成真实 PostgreSQL、双 Feishu App 和全量 backend Gate。

**Ready to merge：No。**

<a id="m3-r14-fix"></a>

## 第 14 轮修复报告

**日期：** 2026-07-21

**关联 Review：** [2026-07-21-m3-feishu-channel-partial-code-fourteenth-review.md](#m3-r14)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十四轮列出的 1 项 P1、2 项 P2 和 1 项 Standards Important 已完成代码修复及本地自动化回归。评审指定 7 文件聚合结果为 `161 passed, 1 skipped`；真实 PostgreSQL、真实双 Feishu App 和全量 backend 仍属于外部/完整 Gate。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：慢启动租约过期会中止整个 Supervisor | 已修复 | 将 provisional startup lease 独立为 30 秒，不再复用 15 秒运行期心跳租约；`load_active_bindings()` 对每个 binding 隔离除 cancellation 外的异常，失败行持久化 unhealthy，peer 与 cleanup janitor 保持可管理 | 短运行期 TTL + 慢成功启动可正常 confirm；强制 runtime confirm 失败时 load 不抛出，失败 token/transport 收敛，快 peer 保持 healthy/running，janitor 已启动 |
| P2：取消 leader fence acquire 会泄漏晚到 OS 锁 | 已修复 | acquire 使用显式 task + `shield`；收到取消后不可中断地 drain 阻塞 worker，若 worker 晚到成功则先完成跨线程 release，再传播 `CancelledError` | 阻塞 fake lock → 取消 waiter → 允许后台 acquire，断言 underlying lock 已释放、`_held=False` 且 release 恰好执行一次 |
| P2：两个 DELETE scanner timeout 后池永久耗尽 | 已修复 | scanner 新增进程级后台 pool manager；失效 slot 通过事件立即触发补员，并以 0.1–5 秒有界 backoff 重试；spawn/readiness 全部位于非请求线程，部分 spawn 失败只回滚新 slot；shutdown 先停止 manager 再清理 worker | 两个预启动 slot 依次 hang 后后台补回 2 个 healthy slot，后续 scan 成功；部分 prestart 失败无残留 slot；manager 与 worker 在 stop 后全部退出 |
| Important：migration 类型/default 断言可误放行 | 已修复 | 按 SQLAlchemy `_type_affinity` 精确规范化类型；未知 Boolean/Numeric 不再伪装成 datetime；server default 去除外层括号、引号和 PostgreSQL cast 后做精确相等比较 | `Boolean → boolean`、`Float → numeric`；`unreserved` 与 `10` 不再满足 `reserved`/`0`；SQLite upgrade → downgrade → re-upgrade 严格契约通过，PostgreSQL 复用同一断言 |

---

### 2. 最终运行时不变量

#### 2.1 启动租约与逐绑定收敛

- `RUNTIME_STARTUP_LEASE_TTL_SECONDS=30` 只保护 claim 到 WebSocket ready、runtime confirm 和 health projection 的启动阶段；ready 后仍使用 15 秒运行期 lease 与 5 秒 heartbeat。
- 一个 binding 的 secret、claim、ready、confirm、registry 或 health 异常不会再使 `asyncio.gather()` 撤销整个 startup。除任务取消外，异常会被当前 binding 的收敛函数吸收并尝试持久化 unhealthy。
- 失败启动仍先停止未发布 transport、释放匹配 token；若 stop/release 本身失败，既有 quiescing retry-owner 语义继续保留唯一 owner，不会允许 replacement 重叠。
- 其他已 ready binding 继续保留在同一个 Supervisor 与动态 registry 中；`app.state.feishu_supervisor` 不会因单行失败变成 `None`，cleanup janitor 也会正常启动。

#### 2.2 cancellation-safe leader fence

- `asyncio.to_thread(FileLock.acquire)` 的线程不会因外层 task 取消而停止，因此外层不再直接遗弃该 future。
- 首次 cancellation 到达后，Supervisor 持续 shield/drain acquire task；重复 cancellation 也不会打断清理。
- acquire 最终 timeout 时不做 release；最终成功时先完整 drain 跨线程 release，再重新传播原始 cancellation。
- `_held` 只在未取消的正常 acquire 成功后置为 true，因此追踪状态与底层 OS lock 不再分叉。

#### 2.3 DELETE scanner pool 活性与生命周期

- `scan()` 仍只尝试非阻塞取得已有 slot、发送 IPC 并等待 deadline；请求线程不会调用 `Process.start()`。
- timeout、IPC error、非法 response 或 dead worker 会终止当前 slot，并通知后台 manager 补足目标容量。
- manager 每秒健康检查一次；补员失败从 0.1 秒开始指数退避，最大 5 秒。spawn 与 ready wait 不持有请求侧 scanner lock，健康 slot 可继续服务。
- 一次 replenish 只发布全部 ready 的新 slot；部分失败回滚本批新进程，不销毁原有健康 peer。
- Gateway 原有 shutdown hook 调用全局 scanner `stop()`；stop 先通知并 join manager，再发送 worker stop，必要时 terminate/kill/join，避免后台补员与关停相互复活。

#### 2.4 migration 严格 Gate

- String、Integer、DateTime 通过 SQLAlchemy type affinity 映射；Boolean、Numeric 等其他 affinity 保留真实名称，不能误通过 datetime 断言。
- SQLite 的 `'reserved'`/`0` 与 PostgreSQL 的 `'reserved'::character varying`/`0` 被规范化为相同语义值，但 `unreserved`、`10` 仍保持不同。
- `state` 必须精确等于 `("string", false, "reserved", 16)`，`writer_generation` 必须精确等于 `("integer", false, "0", null)`；其他 nullable、length、PK 和 index 契约保持严格比较。
- SQLite 与 PostgreSQL upgrade/re-upgrade 继续复用 `_assert_channel_ingest_contract()`，避免不同方言 Gate 漂移。

---

### 3. 主要代码变更

- `backend/app/channels/supervisor.py`
  - 新增独立 startup lease TTL。
  - 修复 `_FileRuntimeLeaderFence.acquire()` cancellation drain/release。
  - `load_active_bindings()` 增加逐 binding 异常隔离与 unhealthy 投影。
- `backend/app/channels/feishu.py`
  - scanner 拆出 `_replenish()` 与 `_maintain()`，新增失效通知、有界 backoff、部分 spawn 回滚和 manager shutdown。
- `backend/tests/test_feishu_supervisor.py`
  - 新增慢 ready、confirm 失败 peer 隔离和 fence cancellation 回归。
- `backend/tests/test_feishu_parser.py`
  - 新增双 slot 连续失败后自愈、部分 prestart 回滚和 manager shutdown 回归。
- `backend/tests/test_user_model_capabilities_migration.py`
  - 新增 type affinity/default normalization 单测并收紧共享 schema contract。
- `backend/README.md`、`backend/CLAUDE.md`
  - 记录 startup lease、逐 binding 收敛、cancellation-safe fence 与 scanner manager 运维不变量。

---

### 4. 自动化验证

#### 4.1 TDD 专项

本轮先建立失败用例，再完成实现：

- 取消 fence waiter 后旧实现得到 `underlying acquired=true`、`_held=false`，修复后晚到锁必然释放。
- 两个 scanner slot 依次 timeout 后旧实现永久返回 fail closed，修复后 manager 补池并恢复 healthy scan。
- runtime confirm 专用 `BindingStartError` 原本逸出 startup gather；修复后失败 binding unhealthy，快 peer 与 janitor 均保留。
- 旧 migration helper 没有可验证 Boolean/Numeric 与精确 default 的规范化入口；新增严格 helper 与反例用例后，SQLite 完整迁移契约通过。

#### 4.2 核心三文件

```text
105 passed, 1 skipped, 1 warning in 27.62s
```

覆盖：

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_user_model_capabilities_migration.py
```

#### 4.3 Review 指定 7 文件聚合 Gate

```text
161 passed, 1 skipped, 1 warning in 50.28s
```

覆盖：

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_secret_store.py
tests/test_aio_sandbox_provider.py
tests/test_user_model_capabilities_migration.py
```

唯一 skip 是当前环境没有真实 PostgreSQL；warning 是 LangGraph `allowed_objects` pending deprecation，不是本轮功能失败。

#### 4.4 Gateway shutdown 与 harness 边界

```text
2 passed, 1 warning in 11.77s
```

覆盖 `test_gateway_lifespan_shutdown.py` 和 `test_harness_boundary.py`。

#### 4.5 静态、格式、编译与差异检查

```text
ruff check --no-cache <5 个本轮 Python 文件>: All checks passed!
ruff format --check --no-cache <5 个本轮 Python 文件>: 5 files already formatted
python -m compileall <本轮生产代码与测试>: passed
git diff --check -- backend docs: passed
```

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，执行共享的 upgrade/downgrade/re-upgrade 严格 schema Gate。
2. 使用两个真实 Feishu App 验证接近 ready deadline 的 WebSocket 启动、credential rotation、stop failure、进程重启和 attachment recovery。
3. 在生产同构环境确认 M3 v1 仍只运行一个 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 第十四轮没有重新执行此前 601 秒仍未完成的全量 backend suite；进入合并前仍需在可完成的 CI runner 取得完整 `pytest tests -q` / `make test` 汇总。

---

### 6. 最终判定

**第十四轮 Review 指出的 1 项 P1、2 项 P2 与 1 项 Standards Important 已在代码侧关闭，当前没有已知的第十四轮未修复 P1/P2。**

当前状态可以进入复审；但真实 PostgreSQL、双 Feishu App 与完整 backend suite 仍是合并/发布前 Gate，因此本报告不宣称最终生产发布完成。

<a id="m3-r15"></a>

## 第 15 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-21

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；排除无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十四轮 1 个 P1、2 个 P2、1 个 Standards Important 的关闭情况，以及本轮修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十四轮的 fence acquire cancellation 与 migration 精确 Gate 已实质关闭：取消中的阻塞 worker 会被 drain，晚到 OS lock 会在传播 `CancelledError` 前释放；migration helper 也能区分 Boolean/Numeric 与 DateTime，并对 `reserved`/`0` 做精确 default 比较。scanner manager 可以在两个 slot 连续失败后补足容量，`_start_row()` 内的 confirm/start 等异常也已进入逐 binding 收敛。7 个直接相关测试文件本轮复跑为 `161 passed, 1 skipped`。

但本轮仍发现 **Spec 轴 2 个 P1、1 个 P2**：

1. `load_active_bindings()` 的逐 binding 首次 DB 重读仍在异常隔离之外；一个 row 的读取异常会让整个 load 抛出，另一个 binding 已经 running，但 Gateway 会移除 Supervisor 管理入口且 janitor 不启动；
2. 30 秒 provisional startup lease 仍不是实际启动上界：claim 后的 cleanup 索引投影没有 deadline，随后 WebSocket ready 还可合法等待 15 秒；一个慢/挂起的投影仍可让合法启动过期或让整个 Gateway startup 无限等待；
3. scanner manager 可在 readiness `poll(15s)` 中阻塞，而 `stop()` 只 join 1 秒便返回，因此 Gateway shutdown 可能在 manager 和新 child 仍存活时完成。

Standards 轴发现 **1 个 Important、1 个 Minor**：scanner shutdown 的真实行为与 README/CLAUDE 的“先停止 manager，再终止全部 worker”不一致，也缺少阻塞 replenish 回归；三个 scanner 测试重复定义相同 process/connection fake，属于非阻塞的 Duplicated Code。

**结论：Ready to merge：No。** 两个 P1 都继续违反 F3.2“单个绑定失败不抛出、不影响其他绑定”和“不重启 Gateway”的生命周期契约；需把整个逐 binding startup convergence 纳入异常和 deadline 边界，而不是只包裹 `_start_row()` 的后半段。

---

### 2. 第十四轮问题关闭状态

| 第十四轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：慢启动租约过期会中止整个 Supervisor | **部分关闭** | `_start_row()` 的异常已逐 binding 吸收，steady/startup TTL 已分离；但首次 row 重读在隔离外，30 秒也未覆盖无 deadline 的 cleanup 投影，见 3.1、3.2 |
| P2：取消 leader fence acquire 泄漏晚到 OS lock | **已关闭** | acquire task 使用 shield/drain；取消后成功取得的底层锁先跨线程 release，再传播 cancellation；直接回归通过 |
| P2：两个 DELETE scanner timeout 后池永久耗尽 | **部分关闭** | manager 可补足两个失败 slot；但 shutdown 只等 manager 1 秒，阻塞 readiness 时会带着 manager/child 返回，见 3.3 |
| Important：migration 类型/default Gate 可误放行 | **已关闭** | SQLAlchemy type affinity 保留 Boolean/Numeric；server default 去方言包装后精确比较；反例与 SQLite 双向迁移通过 |
| 7 文件 focused regression | **已关闭** | 本轮复跑 `161 passed, 1 skipped, 1 warning in 47.79s` |
| M3 部署/完整 Review Gate | **未关闭** | 本机无真实 PostgreSQL；真实双 Feishu App 与全量 backend 最终汇总仍未完成 |

---

### 3. Spec 轴

#### 3.1 P1-1：逐 binding 的首次 DB 重读仍可撤销整个 Supervisor 管理入口

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L1150)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1177)
- [app.py](../../../backend/app/gateway/app.py#L289)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L240)

`start_row()` 只对 `_start_row(current)` 及其后的异常做隔离。进入该 `try` 之前，代码先执行 `current = await self._binding(binding_id)`；这里除了 `BindingNotFoundError` 外的数据库/仓储异常会直接逸出 `start_row()`，继而让 `asyncio.gather()` 和 `load_active_bindings()` 整体抛错。

确定性诊断令第一个 binding 的 `_binding()` 抛 `RuntimeError`、第二个保持正常，得到：

```text
load_outcome = RuntimeError: one row read failed
running = (<second binding>,)
janitor_started = False
```

FastAPI lifespan 会捕获该异常并把 `app.state.feishu_supervisor` 置为 `None`。于是第二个 transport 已经 running，却无法再通过管理 API 启停/删除，cleanup janitor 也没有启动。这与第十四轮 P1 的最终失管形态相同，只是触发点从 confirm 移到了被遗漏的首次 row 重读。

开发计划 F3.2 第 781、786、795 行要求单 binding start 失败只标记 unhealthy，不抛出、不影响 peers。建议把“重读 row → 检查状态 → `_start_row` → unhealthy 投影”的整个单行 convergence 放在同一异常边界内；除 task cancellation 外，任一行失败都只记录并返回。补一个仓储 read 对单 binding 失败的双 binding 回归，断言 load 返回、peer 仍可管理且 janitor 已启动。

#### 3.2 P1-2：固定 30 秒 startup lease 仍未覆盖无 deadline 的 cleanup 投影

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L31)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L384)
- [feishu.py](../../../backend/app/channels/feishu.py#L103)
- [feishu.py](../../../backend/app/channels/feishu.py#L1413)
- [feishu.py](../../../backend/app/channels/feishu.py#L2062)
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L571)

claim 现在使用 30 秒 startup TTL，修复了“cleanup + 15 秒 ready 在正常情况下略超 15 秒”的直接问题，但 30 秒不是由代码保证的启动上界。claim 后，真实 `FeishuChannel.start()` 会先调用 `_refresh_attachment_cleanup_health()`；其 `to_thread(_binding_cleanup_index_has_backlog)` 执行 `exists/glob/read_text/unlink`，没有 timeout 或可 kill 边界。投影完成后，WebSocket ready 还可合法等待 15 秒，最后才调用 `confirm_runtime()`；confirm 会拒绝已经过期的 provisional token。

因此有两种仍合法可达的失败形态：

1. cleanup 投影约 15 秒、ready 接近 15 秒，再加调度/数据库开销，ready transport 会被 confirm 判为 lease revoked 并停止；
2. 文件系统调用永久阻塞时，该 binding 的 `start_row()` 永不返回，外层 gather 没有 per-binding deadline，整个 Gateway lifespan 永远不能进入 request admission。

现有 `test_slow_ready_start_uses_provisional_lease_budget` 只把 steady-state TTL 缩短到 0.02 秒，启动仅 sleep 0.05 秒；它证明两个常量已分离，但没有越过 startup TTL，也没有覆盖 projection hang。

建议在 claim 后立即启动 provisional renewal，或为完整的 `projection + ready + confirm` 建立明确 deadline，并让投影进入可取消/可终止边界；无论选哪种方式，单 binding deadline 都必须收敛为 unhealthy 而不阻断 peers。补“短 startup TTL + 慢投影 + 慢但成功 ready”和“投影永久阻塞”两条确定性回归。

#### 3.3 P2：scanner shutdown 会在 manager/child 仍存活时返回

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L323)
- [feishu.py](../../../backend/app/channels/feishu.py#L384)
- [feishu.py](../../../backend/app/channels/feishu.py#L463)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1172)

manager 补员时，单个新 worker 的 readiness `parent.poll()` 最长等待 15 秒；`stop()` 设置 stop event 后只执行 `maintenance_thread.join(timeout=1.0)`，无论 manager 是否退出都会继续清空当前已发布 slots 并返回。stop event 无法中断已经进行中的 `parent.poll()`。

确定性阻塞 replenish 诊断得到：

```text
stop_elapsed = 1.016s
manager_alive_after_stop = True
```

真实路径中，未发布的新 child 也会跟随 manager 继续存活，直至 readiness wait 完成后才因 `_stopping` 被回滚。若同一进程在此窗口重新启动 lifespan，`start()` 还会清除 stop event 并把 `_stopping` 复位，形成旧 manager/新生命周期交叉。

建议让 in-flight spawn/readiness 可被 stop event 唤醒，或在一个明确的总 shutdown deadline 内 drain 当前 replenish 并终止 unpublished children；`stop()` 返回前应验证 manager 已退出。补“manager 正阻塞 readiness → stop → manager/所有 child 均退出”的回归，并覆盖同进程 stop/start。

---

### 4. Standards 轴

#### 4.1 Important：scanner shutdown 实现、文档与测试不一致

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L463)
- [README.md](../../../backend/README.md#L216)
- [CLAUDE.md](../../../backend/CLAUDE.md#L530)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1172)

README 和 CLAUDE 明确描述 Gateway shutdown 会先停止 manager，再终止所有剩余 workers；当前实现只等待 1 秒，3.3 已证明返回时 manager 仍可存活。文档因此没有与代码保持准确同步，违反 `backend/CLAUDE.md` 第 70–77 行 Documentation Update Policy。

新增 manager lifecycle 测试使用立即 ready 的 fake，只覆盖正常 stop，没有覆盖本次新增异步 manager 最关键的 blocked replenish teardown。按照 `backend/CLAUDE.md` 第 671–677 行 Mandatory TDD，新 bug fix 必须有能证明故障边界的单元测试；应增加阻塞 readiness 并在 `finally` 中释放 fake worker 的回归。

#### 4.2 Minor：scanner 测试重复 process/connection fake

**相关文件：**

- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1099)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1172)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1265)

三个相邻 scanner 测试分别重复定义 `FakeProcess`、parent/child connection 及 start/terminate/kill/join 形状，属于 **Duplicated Code** 判断项。建议提取一个可配置的 process/pipe fixture，使 ready、hang、spawn failure 与 teardown 状态通过参数表达，避免后续某条 fake 忘记模拟 close/join 语义。

该项不改变运行时正确性，不单独阻塞合并。本轮未发现新增公开 API 的类型/docstring、migration 精确反例、harness→`app.*` 边界或 Ruff/format 违规。

---

### 5. 验证记录

#### 5.1 直接相关测试

7 个 review 相关文件：

```text
161 passed, 1 skipped, 1 warning in 47.79s
```

Gateway shutdown 与 harness boundary：

```text
2 passed, 1 warning in 10.17s
```

唯一 skip 是本机没有 `TEST_POSTGRES_URL`；warning 为 LangGraph `allowed_objects` pending deprecation，不是本轮失败。

#### 5.2 静态检查

```text
ruff check --no-cache <5 个第十四轮修复 Python 文件>
All checks passed!

ruff format --check --no-cache <同 5 个文件>
5 files already formatted

git diff --check <固定点> -- backend
通过
```

#### 5.3 尚未关闭的 Gate

- 本机未配置 `TEST_POSTGRES_URL` / `DATABASE_URL` / `POSTGRES_URL`，真实 PostgreSQL migration contract 仍需在 `REQUIRE_POSTGRES_TESTS=1` 的 CI 中执行。
- 尚未执行两个真实 Feishu App 的接近 ready deadline 启动、轮换、stop failure、进程重启和 attachment recovery 冒烟。
- 本轮未重复执行第十四轮已运行 601 秒、到约 63% 仍无最终汇总的全量 backend suite；进入合并前仍需在可完成的 CI runner 取得完整 `pytest tests -q` / `make test` 结果。

---

### 6. 最终结论

第十四轮的 cancellation-safe leader fence、migration 严格 Gate，以及 scanner 运行期补员均已取得实质修复；`_start_row()` 内部异常也不再直接撤销 peers。但 startup convergence 的边界仍不完整：首次 DB 重读可逸出，cleanup 投影可无限等待，固定 30 秒 TTL 不能替代明确的完整启动 deadline 或 provisional renewal。

建议优先顺序：

1. 将逐 binding 的首次重读也纳入隔离，确保任何单行异常都不会让 Gateway 丢失 Supervisor；
2. 为完整 startup 建立可证明的 deadline/renewal 与可终止 projection，补慢投影和永久阻塞回归；
3. 让 scanner stop 确认 manager 与 unpublished/published workers 全部退出，并补阻塞 replenish teardown；
4. 整理重复 scanner fake；
5. 最后完成真实 PostgreSQL、双 Feishu App 和全量 backend Gate。

**Ready to merge：No。**

<a id="m3-r15-fix"></a>

## 第 15 轮修复报告

**日期：** 2026-07-21

**关联 Review：** [2026-07-21-m3-feishu-channel-partial-code-fifteenth-review.md](#m3-r15)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十五轮列出的 2 项 P1、1 项 P2、1 项 Standards Important 和 1 项 Standards Minor 已完成代码修复、文档同步及本地自动化回归。评审指定 7 文件聚合结果为 `164 passed, 1 skipped`；真实 PostgreSQL、真实双 Feishu App 和全量 backend 仍属于外部/完整 Gate。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1-1：首轮 binding DB 重读可撤销整个 Supervisor 管理入口 | 已修复 | 将“初始重读 → 状态检查 → 启动 → 失败健康投影”纳入同一个逐 binding 异常与 deadline 边界；除 cancellation 外，单行读取或启动失败只收敛当前 binding | 首个 binding 的 `get_for_supervisor()` 强制抛错后 `load_active_bindings()` 正常返回，第二个 binding 仍 healthy/running，失败 binding 为 unhealthy，cleanup janitor 已启动 |
| P1-2：固定 startup lease 不是完整启动上界，无 deadline cleanup 投影可挂死 startup | 已修复 | provisional token 在 transport ready 前持续续期；正常逐 binding convergence 具有 25 秒 deadline，超时后的 unhealthy 投影另有 2 秒上限；真实 Feishu startup cleanup-health 改用预启动、可 kill、2 秒请求预算的 scanner，不再直接执行无上界 binding-index 文件系统投影 | `0.1s` startup TTL 下模拟慢 projection + 慢 ready，总时长超过 TTL 仍成功 confirm；永久阻塞旧 binding-index 投影不再阻止 WebSocket ready；永久阻塞单 binding start 超时收敛，peer 与 janitor 不受影响 |
| P2：scanner stop 可在 manager/unpublished child 仍存活时返回 | 已修复 | readiness 以 50ms stop-aware 分片等待；stop 唤醒并在明确 shutdown budget 内 join manager，成功返回前清理全部 published/unpublished child，manager 未退出则抛错；旧 manager 活着且处于 stopping 时禁止新 lifecycle 清除 stop fence | manager 正阻塞于新 worker readiness 时调用 stop，耗时小于 0.75 秒，manager 与所有 fake child 均退出；同一 scanner 实例随后可重新 start/stop，旧/新 lifecycle 无重叠 |
| Important：scanner 行为、文档与关键 teardown 测试不一致 | 已修复 | README/CLAUDE 明确 startup projection、stop-aware readiness、成功 shutdown 的退出保证及失败显式上报；新增 blocked replenish teardown + same-process restart 回归 | scanner teardown 回归及 Gateway lifespan shutdown 测试通过；文档描述与实际成功/失败语义一致 |
| Minor：scanner 测试重复 process/connection fake | 已修复 | 抽取可配置 `_ScannerFakeProcess`、`_ScannerFakeConnection`、`_ScannerFakeChildConnection`、`_ScannerFakeContext`，统一 ready、hang、spawn failure、terminate/kill/join/close 语义 | 相邻 hung scan、双 slot 补员、部分 prestart 回滚和 blocked readiness teardown 共用同一套 fake；parser 全文件回归通过 |

---

### 2. 最终运行时不变量

#### 2.1 完整逐 binding startup convergence

- `load_active_bindings()` 的每个 row 在独立 lifecycle lock 中执行；首轮 `_binding()` 重读本身也位于逐行 `try` 和 timeout 内，不再成为 `asyncio.gather()` 的遗漏异常出口。
- 正常路径从初始重读、secret decode、runtime claim、cleanup-health projection、WebSocket ready、runtime confirm 到最终 health projection，共用 25 秒启动 deadline。
- deadline 到达后，取消未发布 transport、释放匹配 fencing token，并用独立的 2 秒预算尝试持久化 unhealthy；若该投影本身失败，仍在 Supervisor 内存 health 中保留 fail-closed 状态，不无限等待数据库。
- 除 `CancelledError` 外，一个 binding 的读取、claim、transport、confirm 或 health 失败只影响当前 binding；其他 ready peer 继续受同一 Supervisor 管理，所有 startup row 收敛后 cleanup janitor 仍会启动。

#### 2.2 provisional lease 与可终止 startup projection

- claim 后立即并行运行 transport start 与 provisional lease renewal；续期间隔不超过 startup TTL 的三分之一，默认仍受 steady heartbeat 上限约束。
- transport ready 前的任一次续期异常、返回 false 或 token revocation 都 fail closed：取消 start、停止未发布 transport并释放当前 generation，而不是等待最终 confirm 才发现过期。
- ready 后仍由 `confirm_runtime()` 原子校验 token、expiry、desired state 和 deletion fence；确认成功后才注册动态 channel 并切换到 steady-state lease monitor。
- Dynamic Feishu startup 不再直接调用 `_binding_cleanup_index_has_backlog()`。它通过 Gateway 已预启动的 scanner 做完整目录/索引扫描；scanner 不可用、超时、非法响应或无空闲 worker 时统一返回 backlog=true，使 binding 启动但保持 cleanup unhealthy，等待后台恢复。
- 即便旧的直接 binding-index 投影永久阻塞，也不会占用 startup request admission 或阻止 WebSocket ready。

#### 2.3 scanner shutdown 与同进程重启

- background manager 的 worker readiness wait 每次最多阻塞 50ms，然后重新检查 shutdown event；stop 可以唤醒正在 replenishing 的 manager。
- replenish 期间创建但尚未发布的 children 由 manager 在失败/停止 unwind 中统一 terminate/kill/join；已发布 slots 在 manager 退出后收到 stop，未退出者同样强制终止。
- `stop()` 只有在 manager 已退出并清空 worker pool 时正常返回；超过 manager shutdown budget 会抛出 `RuntimeError`，不会把仍存活 manager 错报为已关闭。
- 同一实例只有在上一生命周期成功停止后才能清除 stop event；若旧 manager 仍 alive 且 scanner 处于 stopping，`start()` 明确拒绝，避免两个 manager/child generation 交叉。

#### 2.4 测试与文档单一语义

- scanner fake 的 process 生命周期、pipe readiness、scan response、close、terminate、kill 和 join 语义集中在共享 helper，所有相邻 scanner 回归使用同一实现。
- `backend/README.md` 与 `backend/CLAUDE.md` 明确记录 25 秒正常 startup deadline、2 秒失败健康投影、provisional renewal、scanner-backed startup projection，以及成功 scanner shutdown 的 manager/child 退出保证。

---

### 3. 主要代码变更

- `backend/app/channels/supervisor.py`
  - 新增逐 binding startup convergence deadline 与失败健康投影 deadline。
  - 将 initial DB re-read 纳入 `load_active_bindings()` 的逐行隔离。
  - 新增 provisional lease renewal 与 start/renewal 竞争收敛。
- `backend/app/channels/feishu.py`
  - startup cleanup-health 切换到 deadline-bound scanner。
  - scanner readiness 改为 stop-aware 分片等待；stop 验证 manager 退出并清理 in-flight child；start 增加跨生命周期保护。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - 明确 `renew_runtime()` 同时服务 active provisional/confirmed runtime claim 的文档语义。
- `backend/tests/test_feishu_supervisor.py`
  - 新增 initial repository read 隔离、跨 startup TTL 续期和永久阻塞单 binding deadline 回归；SQLite fixture 改为文件数据库以覆盖并发 renewal session。
- `backend/tests/test_feishu_websocket_lifecycle.py`
  - 新增永久阻塞旧 binding-index projection 不影响 ready 的真实 `FeishuChannel.start()` 回归。
- `backend/tests/test_feishu_parser.py`
  - 抽取共享 scanner fakes；新增 blocked readiness stop/drain 与同实例 restart 回归。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步 startup 与 scanner 的真实 deadline、fail-closed 和 shutdown 不变量。

---

### 4. 自动化验证

#### 4.1 TDD 专项

本轮先复现评审边界，再完成实现：

- initial repository read 旧实现直接向上抛出 `RuntimeError`；修复后只标记对应 binding unhealthy，peer 与 janitor 保持可用。
- `0.1s` startup TTL 下，慢 projection + 慢 ready 的总耗时超过 token TTL；修复后 provisional renewal 保持 fencing ownership并成功 confirm。
- 永久阻塞 startup 旧实现无法完成 load；修复后逐 binding deadline 取消并清理失败 runtime，另一个 binding 正常启动。
- 旧的直接 binding-index projection 会阻止 WebSocket session start；修复后 startup 只使用 bounded scanner，阻塞函数不再位于启动路径。
- scanner manager 阻塞于 readiness 时，旧实现约 1 秒返回但 manager 仍 alive；修复后 stop-aware wait 在 0.75 秒内完成 manager 与全部 child drain，并可在同实例重新启动。

#### 4.2 Supervisor 全文件

```text
43 passed, 1 warning in 19.95s
```

#### 4.3 Feishu parser 与 WebSocket lifecycle

```text
54 passed, 5 warnings in 27.70s
```

永久阻塞 projection 最终单测复跑：

```text
1 passed, 6 deselected, 5 warnings in 18.52s
```

#### 4.4 Review 指定 7 文件聚合 Gate

```text
164 passed, 1 skipped, 1 warning in 70.59s
```

覆盖：

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_secret_store.py
tests/test_aio_sandbox_provider.py
tests/test_user_model_capabilities_migration.py
```

唯一 skip 是当前环境没有真实 PostgreSQL；warning 是 LangGraph `allowed_objects` pending deprecation，不是本轮功能失败。

#### 4.5 Gateway shutdown 与 harness 边界

```text
2 passed, 1 warning in 10.97s
```

覆盖 `test_gateway_lifespan_shutdown.py` 和 `test_harness_boundary.py`。

#### 4.6 静态、格式、编译与差异检查

```text
ruff check --no-cache <6 个本轮 Python 文件>: All checks passed!
ruff format --check --no-cache <6 个本轮 Python 文件>: 6 files already formatted
python -m compileall <本轮生产代码与测试>: passed
git diff --check -- backend docs: passed
```

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，执行共享的 upgrade/downgrade/re-upgrade 严格 schema Gate。
2. 使用两个真实 Feishu App 验证接近 startup deadline 的 WebSocket ready、provisional renewal、credential rotation、stop failure、进程重启和 attachment recovery。
3. 在生产同构环境确认 M3 v1 仍只运行一个 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 本轮未重新执行此前长时间未完成的全量 backend suite；进入合并前仍需在可完成的 CI runner 取得完整 `pytest tests -q` / `make test` 汇总。

---

### 6. 最终判定

**第十五轮 Review 指出的 2 项 P1、1 项 P2、1 项 Standards Important 和 1 项 Standards Minor 已在代码、测试和文档侧关闭；当前没有已知的第十五轮未修复 P1/P2。**

当前状态可以进入下一轮复审；但真实 PostgreSQL、双 Feishu App 与完整 backend suite 仍是合并/发布前 Gate，因此本报告不宣称最终生产发布完成。

<a id="m3-r16"></a>

## 第 16 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-21

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十五轮 2 个 P1、1 个 P2、1 个 Standards Important、1 个 Standards Minor 的关闭情况，以及本轮修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十五轮修复已经实质关闭了首次 binding DB 重读逃逸、provisional lease 在 ready 前不续期、startup 直接执行无上界 binding-index 投影、scanner manager readiness 长时间不响应 stop，以及 scanner 测试 fake 重复等问题。正式相关回归本轮复跑为 `99 passed`，Ruff 与格式检查通过。

但本轮仍发现 **Spec 轴 1 个 P1、1 个 P2**：

1. 25 秒 startup convergence timeout 触发后，取消路径会无上界等待 start task drain 和 `channel.stop()`；一个 transport 的 teardown 仍能永久阻塞 `load_active_bindings()`，使 cleanup janitor 无法启动；
2. scanner 对 child 执行 `terminate → kill → join` 后不复核其是否已经退出，`stop()` 会在 child 仍 alive 时正常返回并丢失对该 slot 的跟踪。

Standards 轴发现 **1 个 Important、1 个 Minor**：README/CLAUDE 声明“成功 shutdown 前全部 child 已退出”，但实现和测试尚不能保证该契约；startup convergence 的 timeout/失败投影在两个入口重复展开，存在后续语义漂移风险。

**结论：Ready to merge：No。** P1 仍直接违反 F3.2“单个 binding 启动失败不影响其他 binding”和 startup 不阻断 Gateway 的生命周期目标。P2 会把不完整的 scanner drain 错报为成功，并允许后续生命周期遗忘仍存活的旧 worker。

---

### 2. 第十五轮问题关闭状态

| 第十五轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1-1：首次 binding DB 重读可撤销整个 Supervisor 管理入口 | **已关闭** | 初始 `_binding()` 重读、状态判断、启动及失败投影已进入逐 binding 的异常和 timeout 边界；单行读取失败不再逃逸 `gather()` |
| P1-2：固定 startup lease 不是完整启动上界 | **部分关闭** | provisional token 已续期，startup cleanup-health 已改用 scanner；但 timeout 取消后的 start drain/`channel.stop()` 仍无上界，见 3.1 |
| P2：scanner stop 可在 manager/unpublished child 存活时返回 | **部分关闭** | readiness 已 stop-aware，manager 超时会显式抛错；但 child 强制终止后未验证退出，见 3.2 |
| Important：scanner shutdown 行为、文档与测试不一致 | **部分关闭** | 文档和 blocked-readiness 测试已补充；stubborn child 反例仍能推翻成功退出保证，见 4.1 |
| Minor：scanner 测试重复 process/connection fake | **已关闭** | 相邻 scanner 回归已共用可配置的 `_ScannerFakeProcess`、connection 与 context helpers |
| M3 部署/完整 Review Gate | **未关闭** | 真实 PostgreSQL、双 Feishu App 和全量 backend 最终汇总仍未在本轮完成 |

---

### 3. Spec 轴

#### 3.1 P1：startup deadline 可被无上界 teardown 绕过

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L330)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L524)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L643)
- [feishu.py](../../../backend/app/channels/feishu.py#L1530)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L383)
- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L746)

`_start_row()` 与 `load_active_bindings()` 的逐行任务都使用 `asyncio.timeout(25s)`。deadline 到达时，timeout 先向当前任务注入 `CancelledError`；它只有在退出 timeout context 后才会转换成可由外层处理的 `TimeoutError`。

当前取消会先进入 `_start_channel_with_provisional_lease()` 的 `finally`，取消 `start_task` 后无界 `gather()`；随后 `_start_row_once()` 又捕获 `CancelledError` 并等待 `_discard_unpublished_runtime()`。后者直接 `await channel.stop()`，没有独立 deadline。真实 `FeishuChannel.stop()` 也会无界等待已取消的 `_background_tasks` 汇总。因此，只要 start task 不响应取消，或 transport 的 stop/背景任务 drain 不返回，timeout context 就永远无法退出，25 秒并不是完整 convergence 上界。

本轮增加并运行了一个临时诊断：把 startup timeout 缩短为 `0.1s`，令第一个 binding 的 `start()` 可取消、但 `stop()` 等待未释放事件，第二个 binding 正常。`0.6s` 后 `load_active_bindings()` 仍 pending 于最终 `gather()`；只有释放 `stop()` 后才能返回。由于 janitor 仅在该 `gather()` 之后创建，该 binding 仍能阻止全局 janitor 启动。临时探针已在验证后移除，现有正式测试未被改动。

这继续违反开发计划 F3.2 的以下要求：单 binding start 失败只标记自身 unhealthy、不抛出、不影响 peers；动态 binding 生命周期不得要求或阻塞 Gateway 重启/启动。现有 `test_hung_binding_start_times_out_without_blocking_peer_or_janitor` 只模拟了挂起的 `start()`，其 fake `stop()` 立即返回，因此没有覆盖真正的取消清理边界。

建议把 teardown 也纳入可证明的总 deadline。若 transport 无法在预算内确认退出，不应丢弃 fencing ownership：把对应 `_RunningChannel` 转为 quiescing、保留 lease/token 并交给后台 cleanup retry，同时让当前 binding 先收敛为 unhealthy，使 peer startup 和 janitor 可以继续。`_start_channel_with_provisional_lease()` 的 start-task drain 也应采用相同的有界、保留所有权语义。补充至少两条双 binding 回归：不响应取消的 start task，以及可取消 start + 永久阻塞 stop；两者都应断言 load 有界返回、peer healthy、janitor 已启动、失败 generation 在确认退出前不能被替换。

#### 3.2 P2：scanner 会在 child 仍存活时把 shutdown 报告为成功

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L436)
- [feishu.py](../../../backend/app/channels/feishu.py#L488)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1099)
- [README.md](../../../backend/README.md#L216)
- [CLAUDE.md](../../../backend/CLAUDE.md#L530)

`_terminate_slot()` 在 `terminate()`、`join(0.5)`、`kill()`、再次 `join(0.5)` 后直接返回，没有最后一次检查 `process.is_alive()`。`stop()` 只验证 maintenance manager 是否退出，并且已经把 published slots 从 `self._slots` 中清空；所以 child 即使仍 alive，shutdown 也会正常返回，而且 scanner 不再保存可供后续 retry/拒绝 restart 的 slot ownership。

本轮使用共享 fake 派生 stubborn process，使 `terminate()` 和 `kill()` 只记录调用但保持 `alive=True`。诊断结果为：`scanner.stop()` 正常返回，随后 `process.is_alive() is True`；期望的“成功 stop 后 child 已退出”断言失败。临时探针已移除。真实 OS 上 `kill()` 通常有效，但实现既然声明的是确认退出契约，就不能把发出 kill 信号等同于已经退出。

这会让成功 Gateway shutdown 遗忘旧 worker；同进程再次 start 时可建立新池，与仍存活的旧 child generation 重叠。建议让 `_terminate_slot()` 在最后一次 join 后复核退出状态并返回/抛出明确失败；`stop()` 在任何 child 未退出时必须保留可重试的 tracking/stop fence 并显式失败，不能正常返回后清空所有权。回归应覆盖 terminate 无效但 kill 有效，以及 terminate/kill 后仍 alive 两种情况。

---

### 4. Standards 轴

#### 4.1 Important：scanner 的文档、实现和 teardown 测试仍不一致

**相关文件：**

- [CLAUDE.md](../../../backend/CLAUDE.md#L530)
- [README.md](../../../backend/README.md#L216)
- [feishu.py](../../../backend/app/channels/feishu.py#L436)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1115)

README 与 CLAUDE 明确写明，scanner shutdown 正常返回只发生在 manager 和所有 published/unpublished child 均退出之后。这是比“已发送 terminate/kill”更强的可观察保证，而 3.2 的确定性反例证明当前实现尚未满足。

共享 `_ScannerFakeProcess.terminate()` 当前总会把 `alive` 置为 false，导致 kill fallback 本身以及 kill 后仍存活的失败路径都不可测试。按仓库 Documentation Update Policy 和 Mandatory TDD，修复应先加入 stubborn-child 红测，再让实现与文档契约一致；若产品只承诺 best-effort kill，则必须同步收窄 README/CLAUDE 描述并明确后续 restart fence，但这会弱化第十五轮已声明的不变量，不建议采用。

#### 4.2 Minor：startup convergence 的 deadline/失败投影存在双份实现

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L330)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1303)

显式 start/restart 使用 `_start_row()` 包装 timeout 和 `_record_startup_failure()`；startup load 又在内嵌 `start_row()` 中重新展开一次“重读 → timeout → start → 失败投影”。两条入口本来就需要不同的 strict/not-found 策略，但完整 convergence 边界和失败语义应只有一个实现。本轮 P1 正好同时影响这两个入口，后续若只修一处会再次产生行为漂移。

建议提取单一的 per-binding convergence helper，让显式操作与 startup load 只传入 strict、是否重读以及 not-found 策略。该项属于 **Duplicated Code**，不单独决定合并结论。

本轮未发现新增公开 API 的类型/docstring、harness→`app.*` 反向依赖、Ruff/format 或新的 scope creep 问题。

---

### 5. 验证记录

#### 5.1 确定性诊断

两个临时红测均在验证后移除，未写入业务代码或正式测试集：

```text
startup teardown probe:
0.1s convergence timeout；0.6s 后 load_task 仍 pending
期望的有界返回断言失败

scanner stubborn-child probe:
stop_returned = True
child_alive_after_stop = True
期望的 child 已退出断言失败
```

#### 5.2 正式相关测试

```text
pytest tests/test_feishu_supervisor.py \
       tests/test_feishu_parser.py \
       tests/test_feishu_websocket_lifecycle.py \
       tests/test_gateway_lifespan_shutdown.py \
       tests/test_harness_boundary.py -q

99 passed, 6 warnings in 46.46s
```

warning 为 LangGraph/Lark/WebSocket deprecation 及当前环境 pytest cache 写入警告，不是功能失败。

#### 5.3 静态、格式与差异检查

```text
ruff check --no-cache <6 个第十五轮修复相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 6 个文件>
6 files already formatted

git diff --check
通过（仅有无关 config.yaml 的 CRLF 提示）
```

#### 5.4 尚未关闭的 Gate

- 当前环境未配置真实 PostgreSQL；migration upgrade/downgrade/re-upgrade 严格 Gate 仍需在 `REQUIRE_POSTGRES_TESTS=1` 的 CI 中执行。
- 尚未执行两个真实 Feishu App 的 near-deadline ready、rotation、stop failure、process restart 和 attachment recovery 冒烟。
- 本轮未执行完整 `pytest tests -q` / `make test`；正式合并仍需完整 CI 汇总。

---

### 6. 最终结论

第十五轮已经补齐 startup 首次重读隔离、provisional renewal、scanner-backed projection、stop-aware manager drain 和共享测试 fake；这些修复方向正确且正式回归通过。但 25 秒 deadline 仍会在取消 teardown 中失效，scanner 也仍会把未确认 child 退出的 drain 报告为成功。

建议优先顺序：

1. 将 start-task drain 与 `channel.stop()` 纳入有界且保留 fencing ownership 的 quiescing cleanup；
2. scanner 强制终止后复核 child 退出，失败时保留 tracking/stop fence 并抛错；
3. 补齐 hung-stop/non-cooperative-start 与 stubborn-child 红测；
4. 收敛两套 startup convergence 包装；
5. 最后完成真实 PostgreSQL、双 Feishu App 与全量 backend Gate。

**Ready to merge：No。**

<a id="m3-r16-fix"></a>

## 第 16 轮修复报告

**日期：** 2026-07-21

**关联 Review：** [2026-07-21-m3-feishu-channel-partial-code-sixteenth-review.md](#m3-r16)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十六轮列出的 1 项 P1、1 项 P2、1 项 Standards Important 和 1 项 Standards Minor 已完成代码修复、正式红绿回归、文档同步及本地自动化验证。第十六轮正式相关 5 文件结果为 `104 passed`；上一轮 7 文件广覆盖 Gate 拆分结果合计 `169 passed, 1 skipped`。真实 PostgreSQL、真实双 Feishu App 和全量 backend 仍属于外部/完整 Gate。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：startup deadline 可被无上界 start-task drain / `channel.stop()` 绕过 | 已修复 | `_RunningChannel` 显式跟踪 start、provisional renewal、stop 和 release task；timeout teardown 共用一个 2 秒绝对 deadline。未确认退出的 task 不再被当前 startup 无界 await，而是保留 token 并转入 quiescing cleanup retry；failure health projection也改为显式 task deadline | 双 binding 下分别令 start、stop、unhealthy projection永久吞取消；三条 load 均有界返回，失败 binding unhealthy、peer healthy、janitor 已启动；transport未退出时 DB token保留且 replacement被拒绝 |
| P2：scanner terminate/kill 后不复核 child 退出，成功 stop 会遗忘 live worker | 已修复 | `_terminate_slot()` 最后再次检查 `is_alive()` 并返回确认结果；stop、scan timeout、IPC/response failure、replenish rollback 和 partial spawn 均保留未退出 slot。stubborn child 使 stop 显式失败、保持 stop fence并拒绝 restart | terminate 无效但 kill 有效时 stop 正常返回且 child 已死；terminate/kill 均无效时 stop 抛错，slot 仍 tracked、restart 被拒绝，后续确认 child 退出后才能清空 |
| Important：scanner 文档保证强于实现和测试 | 已修复 | README/CLAUDE 与实现统一为“最终 liveness check 后才算成功”；补充 kill fallback 与 stubborn child 两个确定性回归 | scanner 专项、parser 全文件以及 Gateway shutdown Gate 均通过；文档不再把发出 kill 信号描述为已退出 |
| Minor：startup convergence timeout/失败投影双份实现 | 已修复 | 提取 `_converge_startup()`；显式 start/restart 与 startup reload 只传入 strict、reread、isolate 和 not-found 策略，共用同一 deadline、timeout、日志与 failure projection | initial DB read、hung start、non-cooperative start/stop、slow lease、explicit start 及完整 Supervisor 45 项均通过 |

---

### 2. 最终运行时不变量

#### 2.1 有界 startup teardown 与 fencing ownership

- 正常 startup convergence 仍以 25 秒为上界；deadline 到达后，start、provisional renewal、transport stop 和 release task 使用同一个 2 秒 teardown deadline，而不是每个阶段重新获得一份无界等待。
- task cancellation 使用 `cancel + asyncio.wait(deadline)`；不会使用可能等待被取消协程自行结束的无界 `gather()` / `wait_for()` 作为退出证明。
- 若 start task 不响应取消，Supervisor 保留该 task、`_RunningChannel` generation 和数据库 lease token，不会调用可能被晚到 start 反向复活的 replacement transport。
- 若 stop task 不响应取消，Supervisor 保留同一个 stop task供后台重试，不会重复创建并发 stop，也不会释放 fencing token或从 `_running` 中移除 generation。
- runtime claim 成功后立即建立 process-local `_RunningChannel` owner，再执行最终 row re-read；因此 deletion 在 claim 后提交时，异常清理仍有可跟踪 owner，不会遗漏 token release。
- transport exit 确认后，release 写入也按 deadline 跟踪；未完成 release task由同一个 quiescing owner继续收敛。
- background cleanup 使用短周期、有界 stop/release 尝试；成功后才移除 generation。其间 `start_binding()` 只能得到 cleanup-pending，无法重叠创建 replacement。
- unhealthy failure projection 使用独立 task和硬 `asyncio.wait` deadline；投影不响应取消时立即采用内存 fallback health，迟到 task仅后台收尾，不会阻止 peer gather或 janitor创建。

#### 2.2 单一 startup convergence 策略

- `_converge_startup()` 是 initial re-read、desired-state 检查、25 秒 timeout、超时日志、unhealthy projection 和 strict/not-found 策略的唯一实现。
- `_start_row()` 用于显式生命周期操作，保留原有 strict/domain exception 行为。
- `load_active_bindings()` 只负责逐 binding lifecycle lock，并以 `reread=True`、`isolate_failures=True`、`skip_not_found=True` 调用共享 helper。
- 除外层 `CancelledError` 外，一个 row 的读取、启动、确认或 cleanup failure 不会逃逸 startup gather；所有 row 收敛后 cleanup janitor必然获得创建机会。

#### 2.3 scanner child 退出确认与 stop fence

- `_terminate_slot()` 执行 close、terminate、join、必要时 kill、再次 join，最后以 `not process.is_alive()` 作为唯一成功依据。
- terminate 无效但 kill 有效属于正常 fallback；kill 后仍 alive 属于明确 shutdown failure。
- published slot、scan 失败 slot、replenish 尚未发布 slot，以及 `Process.start()` 异常后实际存活的 child，都进入相同的退出确认和 tracking 语义。
- stubborn slot 保留在 scanner ownership 中，`_stopping=True` 且 maintenance stop event保持设置；request scan fail closed，Gateway scanner stop 抛错，同进程 restart被拒绝。
- child 后续真正退出后，下一次受锁保护的 lifecycle 检查才允许清理旧 slot并开启新 generation。

---

### 3. 主要代码变更

- `backend/app/channels/supervisor.py`
  - 新增共享 `_converge_startup()`，删除 load 内重复 timeout/failure 展开。
  - `_RunningChannel` 增加 start、startup lease、stop、release task tracking。
  - 新增有界 task cancellation、transport stop 和 runtime release helpers。
  - startup discard 使用单个绝对 teardown deadline；超时 task转入 quiescing cleanup retry。
  - runtime claim 后立即注册本地 fencing owner，关闭 claim→final re-read 的 tracking 空窗。
- `backend/app/channels/feishu.py`
  - `_terminate_slot()` 返回最终退出确认。
  - scan/replenish/partial spawn/stop 全路径保留 stubborn child tracking。
  - scanner 在未退出 child 存在时 fail closed并阻止同进程 restart。
- `backend/tests/test_feishu_supervisor.py`
  - 新增 non-cooperative start 和 permanent startup stop 双 binding 回归。
- `backend/tests/test_feishu_parser.py`
  - 扩展共享 fake，使 terminate/kill 是否生效可独立配置。
  - 新增 kill fallback success 与 stubborn child failure/restart fence 回归。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步共享 convergence helper、有界 quiescing cleanup、task ownership 和 scanner final liveness check。

---

### 4. 自动化验证

#### 4.1 TDD 红绿证据

本轮把 Review 中的临时诊断转为正式回归：

- non-cooperative start 红测：旧实现 1 秒后 `load_active_bindings()` 仍 pending于 start-task drain；修复后有界返回并保留 token/retry owner。
- non-cooperative stop 红测：旧实现 1 秒后 load仍 pending于 `_discard_unpublished_runtime()` 的 `channel.stop()`；修复后 stop task被跟踪并移交后台。
- non-cooperative failure projection 红测：旧实现的 `asyncio.timeout()` 会等待吞取消的投影，0.6 秒后 load仍 pending；修复后硬 deadline返回内存 unhealthy fallback。
- stubborn scanner child 红测：旧实现 `scanner.stop()` 正常返回且 child仍 alive；修复后抛出 `child worker did not stop`，slot和 stop fence均保留。
- kill fallback 回归：terminate 无效、kill 有效时最终 `is_alive()` 为 false，stop才正常返回。

#### 4.2 Supervisor 全文件

```text
46 passed, 1 warning in 22.91s
```

#### 4.3 第十六轮正式相关 5 文件 Gate

```text
104 passed, 5 warnings in 59.71s
```

覆盖：

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_lifespan_shutdown.py
tests/test_harness_boundary.py
```

warnings 为 LangGraph、Lark 和 WebSocket 依赖 deprecation，不是本轮功能失败。

#### 4.4 上一轮 7 文件广覆盖 Gate

单命令在本地 runner 的 120 秒命令上限被中止，只产生部分进度、没有失败汇总；随后按文件职责拆分完整复跑：

```text
Supervisor + parser:
95 passed, 1 warning in 30.97s

repository + router + secret + sandbox + migration:
74 passed, 1 skipped, 1 warning in 27.82s

合计：169 passed, 1 skipped
```

唯一 skip 是当前环境没有真实 PostgreSQL。

#### 4.5 静态、格式、编译与差异检查

```text
ruff check --no-cache <4 个本轮 Python 文件>: All checks passed!
ruff format --check --no-cache <4 个本轮 Python 文件>: 4 files already formatted
python -m compileall <本轮生产代码与测试>: passed
git diff --check -- backend docs: passed
```

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，执行共享的 upgrade/downgrade/re-upgrade 严格 schema Gate。
2. 使用两个真实 Feishu App 验证 near-deadline ready、non-cooperative/failed stop、credential rotation、进程重启和 attachment recovery。
3. 在生产同构环境确认 M3 v1 仍只运行一个 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 本轮未执行完整 `pytest tests -q` / `make test`；正式合并仍需完整 CI 汇总。

---

### 6. 最终判定

**第十六轮 Review 指出的 1 项 P1、1 项 P2、1 项 Standards Important 和 1 项 Standards Minor 已在代码、正式测试和文档侧关闭；当前没有已知的第十六轮未修复 P1/P2。**

当前状态可以进入下一轮复审；但真实 PostgreSQL、双 Feishu App 与完整 backend suite 仍是合并/发布前 Gate，因此本报告不宣称最终生产发布完成。

<a id="m3-r17"></a>

## 第 17 轮复审

**状态：** 已复审，仍有阻塞问题
**日期：** 2026-07-21

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十六轮 1 个 P1、1 个 P2、1 个 Standards Important、1 个 Standards Minor 的关闭情况，以及本轮修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十六轮针对 non-cooperative start/stop 的核心修复方向正确：start、startup renewal、stop 和 release task 现在有显式 tracking；transport 未确认退出时会保留 quiescing generation 与 fencing token；scanner 在 terminate/kill 返回但 child 仍 alive 时也会保留 slot、设置 stop fence并拒绝 restart。共享 `_converge_startup()` 已消除上一轮两套 startup deadline 包装。

但本轮仍发现 **Spec 轴 1 个 P1、2 个 P2**：

1. timeout 后 detached 的 health projection 如果已经持有全局 `_repository_projection_lock` 并吞掉取消，会继续永久阻塞其他 binding；迟到投影还缺少 generation/CAS 防护；
2. scanner 只处理“terminate/kill 正常返回但 child 仍 alive”，当 `terminate()`、`kill()`、`join()` 或 `is_alive()` 自身抛错时，scan/replenish 路径仍可遗忘已经 pop 的 live slot；
3. 为 fencing 而保留的 quiescing generation 仍被 `running_binding_ids` 与 `test_binding()` 对外报告为 running，与其 unhealthy/non-ready 状态矛盾。

Standards 轴发现 **3 个 Important、2 个 Minor**：scanner 文档保证仍强于异常路径实现；仓库强制要求的完整 `make test` 没有执行；本轮正式 parser Gate 在两个全文件运行中出现三个不同的时间敏感失败；此外 convergence 的五个布尔策略参数和分散的 quiescing 状态迁移分别属于 Primitive Obsession 与 Duplicated Code 判断项。

**结论：Ready to merge：No。**

- Spec 轴：共 3 项，最严重为 P1——单 binding 的 detached projection 仍能持全局锁阻塞 peers 与 janitor。
- Standards 轴：共 5 项，最严重级别为 Important——scanner shutdown 文档契约和测试 Gate 均未稳定满足。

---

### 2. 第十六轮问题关闭状态

| 第十六轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：startup deadline 可被无上界 teardown 绕过 | **部分关闭** | non-cooperative start/stop 已有界转入 quiescing retry；但 non-cooperative failure projection 可在持全局 lock 时被 detach，继续阻塞 peers，见 3.1 |
| P2：scanner stop 会遗忘仍 alive 的 child | **部分关闭** | terminate/kill 正常返回后的最终 liveness check 已补齐；process API 抛异常时 scan/replenish 仍可丢失 slot，见 3.2 |
| Important：scanner 文档保证强于实现/测试 | **部分关闭** | stubborn-child false-return 路径已与文档一致；termination exception 路径仍不满足“每条路径最终检查并保留”的描述，见 4.1 |
| Minor：startup convergence timeout/失败投影双份实现 | **已关闭** | `_converge_startup()` 已成为显式操作与 startup reload 的共享实现；本轮剩余的是策略参数建模问题，不是原重复包装 |
| M3 部署/完整 Review Gate | **未关闭** | 真实 PostgreSQL、双 Feishu App、完整 backend suite 以及稳定的 focused parser Gate 仍未完成 |

---

### 3. Spec 轴

#### 3.1 P1：detached failure projection 可持全局 lock 继续阻塞 peers

**置信度：** 高（确定性复现）

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L298)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L398)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L565)
- [第十六轮修复报告](#m3-r16-fix)
- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L746)

`_record_startup_failure()` 现在用 `asyncio.wait(2s)` 建立硬返回边界；projection 超时后会 `cancel()` 并通过 done callback 脱离。这只能保证父任务不再 await projection，不能释放 projection 自己已经持有的资源。

真实 `_record_health()` 在调用 repository 前先持有全局 `_repository_projection_lock`。如果 `repository.update_health()` 已进入该锁并吞掉 `CancelledError`，父 startup 虽然得到内存 fallback，但 detached task 会继续永久占锁。其他 binding 随后在 claim 或 health projection 时也需要同一把锁，最终 `load_active_bindings()` 仍卡在 `gather()`，janitor 无法创建。

本轮确定性诊断让第一个 binding 的 repository read 失败，再令其 `update_health()` 在已经拿到全局锁后吞掉取消；第二个 binding 等到该投影进入后再继续。projection timeout 为 `0.05s`，`0.6s` 后结果为：

```text
projection_cancelled = True
load_task_done = False
load_task pending at load_active_bindings():gather
```

释放 projection 后 load 才能完成。临时探针已移除。现有正式测试在调用原始 `_record_health()` 之前阻塞，因此从未持有全局锁，不能证明修复报告第 37 行“迟到 task 不会阻止 peer gather 或 janitor”的不变量。

此外，同一个 detached task 可能先在锁外吞取消；如果该 binding 随后成功启动并写入 healthy，迟到 projection 再恢复调用原始 `_record_health()`，会把新 generation 的健康状态覆写为旧 unhealthy。当前 health update 没有 expected generation/token 的 CAS。

建议不要让可脱离、不可取消的 repository task跨 deadline 持有全局应用锁：改为 per-binding serialization 或让父层只在有界协调阶段持锁；持久化 health 时携带 expected runtime generation/token 做 CAS，迟到任务不得覆盖新 generation。补两条正式回归：持锁 projection 吞取消时 peer/janitor仍有界完成；旧 projection 在新 generation healthy 后恢复时不能改写 DB 或内存 health。

#### 3.2 P2：scanner process API 抛错时仍会遗忘 live child

**置信度：** 高（确定性复现）

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L335)
- [feishu.py](../../../backend/app/channels/feishu.py#L443)
- [feishu.py](../../../backend/app/channels/feishu.py#L458)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1099)
- [第十六轮修复报告](#m3-r16-fix)

`_terminate_slot()` 只捕获 connection close 的 `OSError`；`process.terminate()`、`join()`、`kill()` 和最后的 `is_alive()` 都可以向外抛错。scan 已在调用该 helper 前从 `_slots` pop 当前 slot，异常逃逸后 finally 只设置 replenish event，不会重新插入 slot、设置 `_stopping` 或 stop event。manager 随后可以补充新 child，而旧 live child 已失去 tracking。

replenish rollback 也通过列表推导调用 `_terminate_slot()`；任何一次 termination API 异常都会中断整个推导，使尚未发布的 `new_slots` 随栈一起丢失。这与修复报告第 50～51 行“scan/replenish/partial spawn 全路径保留未退出 child”的声明不符。

本轮临时探针令 hung scan 的 fake process 在 `terminate()` 抛出 `RuntimeError("terminate failed")`。期望是 request fail closed并保留 slot；实际异常从 `scanner.scan()` 直接逃逸于 `_terminate_slot()`。临时探针已移除。

建议让 `_terminate_slot()` 无论 process API 成功或抛错都执行 best-effort 后续步骤和最终 liveness 判定；无法确认退出统一返回失败结果。所有调用方必须在 `finally`/统一 ownership helper 中把失败 slot放回 tracked 集合、设置 stop fence并 fail closed。补 terminate、join、kill、final `is_alive` 分别抛错的回归，并断言 restart始终被拒绝直到确认旧 child退出。

#### 3.3 P2：quiescing fencing owner 被对外误报为 running

**置信度：** 高（确定性复现）

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L280)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L398)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1630)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L429)
- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L771)

第十六轮有意把未退出 generation 留在 `_running`，用于 fencing ownership 和 cleanup retry；此时 `quiescing=True`，fallback health 也正确计算为 `running=False`。但 `running_binding_ids` 仍直接返回 `_running` 的所有 key，docstring 却声称返回“ready handshake completed”的 binding。`test_binding()` 也只检查 `binding_id in self._running`，会把 quiescing owner重新投影为 `running=True`。

在正式 non-cooperative start 场景中，失败 binding 已是 unhealthy、start task 已收到取消、cleanup janitor 已启动且 token被保留；本轮临时断言得到：

```text
running_binding_ids = (<failed quiescing binding>, <healthy peer>)
expected = (<healthy peer>,)
```

这不会丢失 fencing，但会让 Gateway startup 日志、内部运行态判断和 owner `test` 响应把“保留清理所有权”误当成“transport 正在服务”。建议统一一个 `is_serving` 判定：ready/`channel.is_running` 且 `not quiescing`；registry ownership 和 serving/runtime health 必须使用不同接口。补 non-cooperative start/stop 期间的 `running_binding_ids` 与 `test_binding().running` 回归。

本轮未发现超出 M3 范围的实质 scope creep。

---

### 4. Standards 轴

#### 4.1 Important-1：scanner 文档声明的“每条 termination 路径”仍未实现

**相关文件：**

- [CLAUDE.md](../../../backend/CLAUDE.md#L530)
- [README.md](../../../backend/README.md#L216)
- [feishu.py](../../../backend/app/channels/feishu.py#L443)

README/CLAUDE 声明每条 terminate/kill 路径都执行最终 `is_alive()` 检查，stubborn child 会保持 tracked/stop fence。3.2 证明 process API 抛异常时既没有最终检查，也没有统一 tracking；这是文档与实现的硬性不一致，也违反 Documentation Update Policy 的准确同步要求。

#### 4.2 Important-2：强制完整测试 Gate 未执行

**相关规范：**

- [CLAUDE.md](../../../backend/CLAUDE.md#L673)
- [第十六轮修复报告](#m3-r16-fix)

仓库 Mandatory TDD 明确要求每个 bug fix 前后执行完整 `make test`，且测试通过后功能才算完成。第十六轮修复报告第 146 行明确说明未执行完整 `pytest tests -q` / `make test`，因此该硬 Gate 仍未满足。本轮复审也没有获得可替代的完整 backend 汇总。

#### 4.3 Important-3：focused parser Gate 存在时间敏感不稳定

**相关文件：**

- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L708)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L889)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L991)

本轮相同工作区的 parser 全文件连续运行两次：第一次为 `47 passed, 2 failed`，第二次为 `48 passed, 1 failed`；三个失败用例各自单独复跑全部通过。失败分别是 45ms 目录扫描预算没有到达尾部、quarantine 峰值为 7 而断言精确等于 8，以及 100ms recovery 预算耗尽前 remote delete thread未启动。

这些测试使用极短 wall-clock deadline、真实 `sleep()` 和精确并发峰值断言，在受载 runner 上无法稳定充当合并 Gate。建议通过可控 clock、事件/barrier 或职责级状态断言替代调度时序猜测；若必须验证真实 deadline，应扩大预算与观察窗口并避免断言精确线程峰值。按 Mandatory TDD，“偶尔通过”不能作为功能完成证据。

#### 4.4 Minor-1：convergence 用五个布尔参数编码入口策略

**判断项：** Primitive Obsession / Speculative Generality（judgement call）

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L353)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L336)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1542)

`_converge_startup()` 接收 `strict`、`restore_deleting`、`reread`、`isolate_failures`、`skip_not_found` 五个布尔值，但当前只有“显式操作”和“startup reload”两组固定组合。无效组合可以被任意调用方构造，参数名也不能表达完整策略。建议使用具名策略对象/枚举，或保留两个薄入口调用一个不暴露布尔组合的内部 primitive。

#### 4.5 Minor-2：quiescing task ownership 状态转换仍分散重复

**判断项：** Duplicated Code（judgement call）

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L784)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L854)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L914)
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1029)

cancel/drain task、清空 task slot、转 quiescing、启动 cleanup retry 的状态迁移分别散落在 discard、replace、retry 和 normal stop 四处。它们虽然服务不同入口，但共享“task 未确认退出就保留 generation”的核心不变量；继续复制容易出现某条路径忘记保留 task或错误清空 ownership。建议收敛为一个返回明确状态的 transition helper。

本轮未发现新的公开 API type/docstring、harness→`app.*` 反向依赖或 Ruff/format 问题。

---

### 5. 验证记录

#### 5.1 确定性诊断

三个临时红测/断言均在验证后移除，未写入正式测试集：

```text
projection-lock probe:
projection_cancelled=True；0.6s 后 load_task 仍 pending

scanner termination-exception probe:
terminate() 的 RuntimeError 从 scanner.scan() 逃逸

quiescing serving-state probe:
running_binding_ids 同时包含 failed quiescing binding 与 healthy peer
```

#### 5.2 正式测试

第十六轮声明的 5 文件聚合命令：

```text
command timed out after 184.1s
无最终 passed/failed 汇总
```

拆分结果：

```text
tests/test_feishu_supervisor.py
46 passed, 3 warnings in 23.96s

tests/test_feishu_parser.py（第一次）
47 passed, 2 failed, 3 warnings in 10.57s

两个失败单独复跑
2 passed, 2 warnings in 3.40s

tests/test_feishu_parser.py（第二次）
48 passed, 1 failed, 3 warnings in 8.83s

该失败单独复跑
1 passed, 2 warnings in 1.56s

WebSocket lifecycle + Gateway shutdown + harness boundary
9 passed, 6 warnings in 35.19s
```

Supervisor 运行还出现一次 SQLAlchemy `non-checked-in connection` GC warning；其余 warning 为 LangGraph/Lark/WebSocket deprecation 与当前环境 pytest cache 写入警告。本轮未把 warning 计为功能失败，但建议在修复 cancellation ownership 时确认数据库 session 能稳定归还 pool。

#### 5.3 静态、格式与差异检查

```text
ruff check --no-cache <4 个第十六轮修复相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 4 个文件>
4 files already formatted

git diff --check
通过（仅有无关 config.yaml 的 CRLF 提示）
```

#### 5.4 尚未关闭的 Gate

- 当前环境未配置真实 PostgreSQL；migration upgrade/downgrade/re-upgrade 严格 Gate 仍需在 `REQUIRE_POSTGRES_TESTS=1` 的 CI 中执行。
- 尚未执行两个真实 Feishu App 的 near-deadline ready、non-cooperative/failed stop、rotation、process restart 和 attachment recovery 冒烟。
- 完整 `pytest tests -q` / `make test` 尚无最终汇总。
- focused parser 文件必须先消除时间敏感不稳定，再作为可信合并 Gate。

---

### 6. 最终结论

第十六轮已经实质修复了 non-cooperative start/stop 无界等待和 stubborn child 正常返回后仍 alive 的主路径，也正确保留了 quiescing fencing owner。但 hard deadline 不能自动隔离 detached task 已持有的全局资源；scanner 的异常路径尚未进入统一 ownership；registry ownership 与 serving 状态也仍混用。

建议优先顺序：

1. 让 detached health projection 无法跨 deadline 持有全局 lock，并用 runtime generation/token CAS拒绝迟到写；
2. scanner process API 的所有异常路径统一保留 live slot与 stop fence；
3. 将 quiescing ownership 与 serving/running 状态拆开；
4. 消除 parser 时间敏感 flaky tests并完成完整 `make test`；
5. 再整理 convergence 策略参数和 quiescing 状态迁移重复；
6. 最后完成真实 PostgreSQL、双 Feishu App 与生产同构 Gate。

**Ready to merge：No。**

<a id="m3-r17-fix"></a>

## 第 17 轮修复报告

**日期：** 2026-07-21

**关联 Review：** [2026-07-21-m3-feishu-channel-partial-code-seventeenth-review.md](#m3-r17)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十七轮列出的 1 项 P1、2 项 P2、3 项 Standards Important 和 2 项 Standards Minor 已完成代码、测试与文档修复。第十七轮 M3 正式 5 文件 Gate 为 `152 passed`，parser 全文件连续三次均为 `54 passed`。当前未发现仍属于本轮 M3 范围的 P1/P2。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P1：detached failure projection 可持全局 lock 阻塞 peers，并迟到覆盖新 generation | 已修复 | health persistence 不再持跨 binding lifecycle lock；所有 health 写携带 expected `runtime_generation + runtime_lease_token`，repository 在行锁内 CAS；只有 CAS 成功才更新内存 health。runtime release 返回真实持久化后的 generation，避免 stop/delete 已递增 generation 时用本地 `+1` 推算 | 真实进入 `repository.update_health()` 后吞取消：旧实现 peer load 0.6 秒仍 pending，修复后 peer healthy、janitor 已创建；旧 unhealthy projection 在新 generation healthy 后恢复时，DB 与内存均保持 healthy；repository generation/token 两类 stale 写均返回 `None` |
| P2：scanner process API 抛错时遗忘 live child | 已修复 | `_terminate_slot()` 对 `is_alive/terminate/join/kill` 全部 best-effort，异常只将退出状态视为 unknown；统一 `_retain_unconfirmed_slots()` 保留 slot、设置 stop fence 与 maintenance stop。scan、dead-slot cleanup、partial spawn rollback、replenish 和 stop 均使用同一 ownership 语义 | `terminate`、`join`、`kill`、最终 `is_alive` 分别抛错的 4 条回归均保留 slot 并拒绝 restart；partial prestart 后 termination 抛错仍保留未发布 child，后续确认退出后才能清空 |
| P2：quiescing fencing owner 被误报为 running | 已修复 | 新增统一 `_is_serving()`：`channel.is_running and not quiescing`；`running_binding_ids` 和 `test_binding().running` 只报告 serving。新增 `owned_binding_ids` 专用于 fencing/cleanup ownership 等待 | non-cooperative start 与 non-cooperative stop 两条回归中，失败 binding 仍被 `owned_binding_ids` 跟踪，但从 running 列表排除，`test_binding().running=False`；healthy peer 仍为 running |
| Important：scanner 文档强于异常路径实现 | 已修复 | README/CLAUDE 明确 process API exception 为 exit-unknown；实现保证所有异常路径继续 best-effort 并仅以最终确认退出为成功 | scanner 5 条新回归、parser 全文件和 Gateway shutdown 相关 Gate 通过 |
| Important：完整 `make test` 未执行 | 已执行并记录范围外阻塞 | Windows 无 `make`，已执行 Makefile 等价主体 `uv run pytest tests/`；仓库共有 4,544 条测试。详细 `-x` 运行在第 319 条遇到本轮未修改 auth 的稳定既有失败 | `318 passed` 后 `tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path` 失败；该用例单独复跑仍失败。M3 focused Gate 另有 5 个前几轮已记录的 Windows LocalSandbox 环境失败 |
| Important：parser focused Gate 时间敏感不稳定 | 已修复 | discovery cursor 使用可注入逻辑 clock；quarantine 测试通过职责 API 确定性填满 8 个 slot；真实 deadline 测试将 100ms 观察窗扩大为 500ms 并保留启动 event | parser 全文件连续三次：`54 passed`、`54 passed`、`54 passed` |
| Minor：convergence 五个布尔参数编码入口策略 | 已修复 | `_StartupPolicy` 将显式操作与 startup reload 建模为具名策略；`_converge_startup()` 不再暴露五个可任意组合的 bool | explicit start/restart、reload isolation、not-found 与 strict failure 全文件回归通过 |
| Minor：quiescing task ownership 状态转换分散 | 已修复 | `_enter_quiescing()`、`_drain_runtime_task()`、`_ensure_cleanup_retry()` 统一 serving→fence owner、cancel/drain/clear 与单 cleanup owner 迁移 | non-cooperative start/stop、stop failure、delete tombstone、renewal failure 与 cleanup retry 回归通过 |

---

### 2. 最终运行时不变量

#### 2.1 Health projection 隔离与 CAS

- `_repository_lifecycle_lock` 只协调 runtime claim/final re-read，不包裹可被 deadline detach 的 health repository 写。
- `_record_health()` 从产生 health 的 durable row/fence 获取 expected `runtime_generation` 与 `runtime_lease_token`。
- `AgentChannelRepository.update_health()` 在 owner-scoped row lock 内同时校验 generation 与 token；任一不匹配均不修改数据库。
- 内存 `_health` 只在 durable CAS 成功后更新；stale CAS 抛出内部 `_StaleHealthProjectionError`，detached callback只消费结果，不写内存 fallback。
- startup attempt 显式捕获 claim、confirm 和 release 后的实际 generation/token。`release_runtime()` 返回提交后的 row，而不是让 Supervisor 猜测 generation 增量。
- 一个 cancellation-resistant projection 即使永久存在，也不能持跨 binding 应用锁；peer startup、peer health 和 janitor 创建不再依赖它退出。

#### 2.2 Ownership 与 serving 分离

- `_running` 仍是 process-local fencing owner registry，包含 retained quiescing generation。
- `owned_binding_ids` 反映该 registry，用于 cleanup convergence、测试 teardown 和 replacement fencing。
- `running_binding_ids` 只返回 transport 已 running 且 `quiescing=False` 的 binding。
- `test_binding()` 的 credential health 与 transport service 状态分离；credential 可 healthy，但 quiescing owner 必须返回 `running=False`。
- 所有进入 stop/retry 的路径先调用 `_enter_quiescing()`，因此对外 running 会立即撤销，而 token/owner 在退出确认前继续保留。

#### 2.3 Scanner 异常路径 ownership

- `_process_liveness()` 返回 `True/False/None`；任何 `is_alive()` 异常均为 unknown，不等价于 exited。
- `_terminate_slot()` 即使某一步抛错，也继续执行后续 terminate/join/kill/final liveness 步骤。
- 只有最终明确 `is_alive() is False` 才允许遗忘 slot。
- `_retain_unconfirmed_slots()` 是 scan、replenish rollback、partial spawn 和 stop 的统一失败出口；它保留 slot、设置 `_stopping=True` 并保持 maintenance stop event。
- restart 仅在后续 lifecycle check 明确确认旧 child 已退出后才允许清理旧 slot并创建新 generation。

#### 2.4 确定性 parser Gate

- discovery cursor 测试通过注入的逻辑 clock 推进 deadline，不再依赖 `sleep(10ms)` 与 45ms wall-clock 预算。
- quarantine cap 测试先通过 `_read_cleanup_job_with_deadline()` 确定性建立 8 个 hung reader，再验证 isolated fallback 能到达正常 job。
- remote delete 总预算测试仍验证真实 deadline，但以 event 确认 delete thread 已开始，并使用适合受载 Windows runner 的 500ms/1.2s 观察预算。
- supervisor 测试模块显式停止自己启动的 process-owned scanner，避免 pytest 结束时依赖 multiprocessing interpreter finalizer而无汇总挂起。

---

### 3. 主要代码变更

- `backend/app/channels/supervisor.py`
  - health projection 与跨 binding lifecycle lock 分离。
  - 新增 runtime generation/token CAS 参数、stale projection 拒绝和真实 release generation 传播。
  - 新增 `_StartupPolicy` / `_StartupAttempt`。
  - 新增 `_is_serving()` 与 `owned_binding_ids`，拆分 serving 和 fencing ownership。
  - 新增统一 quiescing/task-drain/cleanup-retry transition helpers。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - `update_health()` 增加 expected runtime generation/token CAS。
  - `release_runtime()` 返回提交后的 durable row，供后续 health fencing 使用。
- `backend/app/channels/feishu.py`
  - scanner process API 全部异常安全。
  - 新增统一 unconfirmed slot retention/stop fence。
  - `_scan_all_cleanup_jobs()` 支持测试注入逻辑 clock。
- `backend/tests/test_feishu_supervisor.py`
  - 新增持锁 projection 吞取消、stale generation、serving/ownership 回归。
  - quiescing 测试改用 serving 与 ownership 两套明确断言。
  - module teardown 显式停止 process-owned scanner；renewal tests join lease task。
- `backend/tests/test_feishu_parser.py`
  - 新增四类 process API exception 与 replenish rollback ownership 回归。
  - 三个 wall-clock-sensitive 用例改为逻辑 clock、职责状态或扩大真实观察窗。
- `backend/tests/test_agent_channel_repo.py`
  - 新增 generation/token health CAS repository 回归。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步 health CAS、serving/ownership、scanner exception ownership 与 deterministic Gate。

---

### 4. 自动化验证

#### 4.1 TDD 红绿证据

```text
P1 projection/CAS 红测：3 failed
P1 projection/CAS 绿测：3 passed

Scanner exception/replenish 红测：5 failed
Scanner exception/replenish 绿测：5 passed

Quiescing serving-state 红测：2 failed
Quiescing serving-state 绿测：2 passed
```

#### 4.2 Supervisor + repository

```text
59 passed, 1 warning in 27.28s
```

#### 4.3 Parser 稳定性

```text
run 1: 54 passed in 9.84s
run 2: 54 passed in 9.17s
run 3: 54 passed in 8.75s
```

#### 4.4 第十七轮正式 5 文件 Gate

```text
152 passed, 5 warnings in 53.92s
```

覆盖：

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py
```

warnings 均为 LangGraph/Lark/WebSocket 第三方 deprecation；最终运行不再出现 SQLAlchemy connection GC 或 aiosqlite thread exception warning。

#### 4.5 M3 focused regression

```text
425 passed, 9 skipped, 5 failed in 141.32s
```

5 个失败与前几轮报告一致，均为当前 Windows runner 环境项：

1. 4 个 LocalSandbox Windows host path reverse mapping/roundtrip 断言；
2. 1 个测试强制使用本机不存在的 `/bin/sh`。

本轮修改涉及的 supervisor、parser、repository、router、Gateway lifecycle、secret、sandbox ownership 和 migration 相关用例均通过。9 个 skip 包含真实 PostgreSQL/环境条件用例。

#### 4.6 完整 backend suite

Windows 环境没有 `make` 可执行文件，已执行 Makefile `test` target 的等价 pytest 主体。仓库当前收集 `4544 items`；详细 fail-fast 运行结果：

```text
318 passed, 1 failed, 7 warnings in 87.21s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

该 auth 用例不在本轮修改范围，且单独复跑仍稳定失败：

```text
1 failed in 8.06s
```

因此“第十七轮未执行完整 suite”的 Standards finding 已关闭，但仓库级全绿 Gate 仍被一个范围外既有 auth 失败阻塞；本报告不把它误报为通过。

#### 4.7 静态、格式、编译与差异检查

```text
ruff check --no-cache <6 个本轮 Python 文件>: All checks passed!
ruff format --check --no-cache <同 6 个文件>: 6 files already formatted
python -m compileall <3 个本轮生产 Python 文件>: passed
git diff --check: passed（仅提示无关 config.yaml 后续可能发生 CRLF→LF）
```

---

### 5. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，执行 upgrade/downgrade/re-upgrade 以及 health generation/token CAS 并发验证。
2. 使用两个真实 Feishu App 验证 near-deadline ready、non-cooperative/failed stop、credential rotation、进程重启和 attachment recovery。
3. 在生产同构环境确认 M3 v1 只运行一个 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 仓库级完整 suite 需由 auth 所有者修复 `test_csrf_does_not_exempt_old_login_path` 后重新全量执行；Windows LocalSandbox 5 项需在对应平台契约下单独处理。

---

### 6. 最终判定

**第十七轮 Review 指出的 1 项 P1、2 项 P2、3 项 Standards Important 和 2 项 Standards Minor 已在代码、正式测试和文档侧完成修复；当前没有已知的第十七轮 M3 范围内未修复 P1/P2。**

当前状态可以进入第十八轮复审。由于真实 PostgreSQL、双 Feishu App、范围外 auth 全量失败以及 Windows LocalSandbox 平台项仍未关闭，本报告不宣称整个仓库已经满足最终生产发布/全量 merge Gate。

<a id="m3-r18"></a>

## 第 18 轮复审

**状态：** 已复审，第十七轮全部 findings 已关闭；本轮无新 P1/P2，仍有 Gate 级阻塞
**日期：** 2026-07-21

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后的当前未提交 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十七轮 1 个 P1、2 个 P2、3 个 Standards Important、2 个 Standards Minor 的关闭情况，以及本轮修复 diff 的 Spec/Standards 双轴符合性

---

### 1. 复审结论

第十七轮的修复方向全部落地：health projection 不再持跨 binding 锁，所有 health 写携带 expected `runtime_generation + runtime_lease_token` 并在 repository 行锁事务内 CAS；scanner 的 `is_alive/terminate/join/kill` 全部 best-effort，只有最终确认退出才允许遗忘 slot，scan/replenish/partial spawn/stop 共用统一 unconfirmed-slot retention；`running_binding_ids` 与 `test_binding().running` 只报告 serving，`owned_binding_ids` 专用于 fencing/清理收敛；`_StartupPolicy` 消除了五布尔组合；quiescing 状态迁移收敛到 `_enter_quiescing()` / `_drain_runtime_task()` / `_ensure_cleanup_retry()`；parser 三个时间敏感用例改为逻辑 clock/确定性填 slot/扩大观察窗后连续三次全绿。

本轮 **Spec 轴无新 P1/P2**，发现 **6 个 P3**（详见第 3 节）；**Standards 轴发现 1 个新 Important**：本机复现 `test_agent_channels_router.py` 与 `test_feishu_supervisor.py` 同进程聚合运行会无限挂起（3/3 复现），导致 CLAUDE.md 声明的 16 文件 M3 focused regression 聚合命令无法产出汇总；此外完整仓库级 `make test` 全绿 Gate 仍被范围外 auth 既有失败阻塞（延续项）。

**结论：Ready to merge：No（但阻塞项已从代码 P1/P2 降级为 Gate/环境层面）。**

- Spec 轴：第十七轮 3 项全部关闭；新增 0 P1、0 P2、6 P3。
- Standards 轴：第十七轮 4 项全部实质关闭；新增 1 Important（聚合测试挂起）、6 Minor；1 项延续 Important（完整 suite 全绿仍被范围外 auth 失败阻塞）。

---

### 2. 第十七轮问题关闭状态

| 第十七轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P1：detached failure projection 可持全局 lock 阻塞 peers + 迟到覆盖新 generation | **已关闭** | `_repository_projection_lock` 已删除；health 写不持共享锁并全部走 generation/token CAS；`release_runtime()` 返回真实提交后 generation；正式回归覆盖持锁吞取消与迟到覆盖两个场景，见 3.1 |
| P2：scanner process API 抛错时遗忘 live child | **已关闭** | `_terminate_slot()` 全步骤 best-effort、仅最终 `is_alive() is False` 允许遗忘；`_retain_unconfirmed_slots()` 统一 scan/replenish/partial spawn/stop 的失败出口；四路抛错 + replenish 回滚回归齐备，见 3.2 |
| P2：quiescing fencing owner 被误报为 running | **已关闭** | `_is_serving()` 统一 serving 判定；`running_binding_ids`/`test_binding().running` 只报 serving，`owned_binding_ids` 专用 fencing；调用方（gateway 日志、shutdown teardown、测试收敛）已全部换对接口，见 3.3 |
| Important：scanner 文档强于异常路径实现 | **已关闭** | README/CLAUDE 的 exit-unknown 描述与实现逐句一致，方向既不强也不弱，见 4.1 |
| Important：完整 `make test` 未执行 | **部分关闭（延续）** | 十七轮已执行 Makefile 等价主体并如实记录范围外 auth 失败；仓库级全绿 Gate 仍未达成，本轮另发现聚合运行挂起使该 Gate 更难关闭，见 4.2/4.3 |
| Important：parser focused Gate 时间敏感不稳定 | **已关闭（留 2 处 Minor 残留）** | 逻辑 clock 注入、确定性 quarantine 填 slot、500ms 观察窗均落地；本轮 parser 全文件连续三次 `54 passed`；残留 30ms 真实 deadline 与墙钟上界断言两处 Minor，见 4.4 |
| Minor：convergence 五布尔参数 | **已关闭** | `_StartupPolicy`（4 字段 frozen dataclass）+ `.explicit(strict=)` / `_STARTUP_RELOAD_POLICY` 两个具名入口，调用点不再拼布尔；构造器仍公开属措辞级残留 |
| Minor：quiescing 状态迁移分散 | **已关闭** | `quiescing = True` 全仓仅存在于 `_enter_quiescing()`，cleanup task 创建仅在 `_ensure_cleanup_retry()`；discard/replace/retry/normal stop 四处均经统一 helper，grep 无旁路赋值 |

---

### 3. Spec 轴

第十七轮 3 项 findings 的逐条核实与对抗性分析（置信度均为高）：

#### 3.1 P1 关闭核实：health projection 锁隔离 + generation/token CAS

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L363)（`_record_health`，L363–396）
- [supervisor.py](../../../backend/app/channels/supervisor.py#L575)（`_repository_lifecycle_lock` 唯一使用点，只包 claim/final re-read）
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L839)（`update_health` 行锁内双重 CAS）
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L638)（`release_runtime` 返回提交后行）
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L586)、[test_agent_channel_repo.py](../../../backend/tests/test_agent_channel_repo.py#L150)

核实要点：

1. 原 `_repository_projection_lock` 全仓无残留；`_record_health()` 不持任何共享锁，deadline detach（L488–500）不再可能带走全局资源。回归 `test_non_cooperative_failure_projection_cannot_block_peer_or_janitor` 复现了 round-17 探针条件（真实进入 `repository.update_health()` 后吞取消），断言 peer healthy、janitor 已创建。
2. `update_health()` 在 `with_for_update()` 行锁事务内同时校验 generation 与 token（L853），任一不匹配返回 `None` 不写库；PostgreSQL 为真行锁，SQLite 下校验与写在同一事务内由库级写锁串行，与仓库既有 mutator 约定一致。
3. stale 时 `_record_health` 先抛 `_StaleHealthProjectionError`（L386–387）再才可能写内存；detached 回调只消费结果。回归验证旧投影在新 generation healthy 后恢复时 DB 与内存均不被改写。
4. `release_runtime()` 提交后返回整行，supervisor 直接采用（L859–860），无本地 `+1` 推算残留。
5. 对抗性检查：cleanup/lease/janitor/startup-lease 等 background task 均只取 per-binding 锁或无锁，无 detached task 能触及 `_repository_lifecycle_lock`。

#### 3.2 P2 关闭核实：scanner 异常路径统一 ownership

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L449)（`_process_liveness`，异常→unknown）
- [feishu.py](../../../backend/app/channels/feishu.py#L466)（`_terminate_slot` 全步骤 best-effort）
- [feishu.py](../../../backend/app/channels/feishu.py#L458)（`_retain_unconfirmed_slots` 统一失败出口）
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1419)

核实要点：`_terminate_slot()` 对 close/is_alive/terminate/join/kill/post-kill join 每步独立 try/except 后继续，仅最终 `_process_liveness(slot) is False` 算确认退出（异常→`None`≠`False`→保留）；scan 的 dead-slot 清理与请求失败路径、replenish 的终止失败与 partial spawn 回滚（原列表推导已改为显式循环 + failure 收集）、stop 全部经 `_retain_unconfirmed_slots()`；`start()` 在任一 slot liveness 非 False 时拒绝重启。四路抛错回归（terminate/join/kill/最终 is_alive）与 replenish 回滚回归均断言保留 slot、置 stop fence、拒 restart。

#### 3.3 P2 关闭核实：serving 与 fencing ownership 拆分

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L336)（`running_binding_ids`/`owned_binding_ids`/`_is_serving`）
- [app.py](../../../backend/app/gateway/app.py#L303)（gateway 启动日志用 serving 计数）
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L438)

核实要点：`test_binding().running` 走 `_is_serving`（L1736/L1749）；`shutdown()` teardown 用 `set(self._binding_locks) | set(self._running)` 即 owned 语义；测试收敛等待已改用 `owned_binding_ids`；owner `test` 路由响应只回 `{health, detail}` 不含 running。non-cooperative start/stop 两条回归均断言失败 binding 从 running 排除、owned 仍跟踪、healthy peer 不受影响。

#### 3.4 新发现问题（6 个，均 P3）

**A-1（P3）stale/timeout fallback 仍写内存 `_health`，绕过"CAS 成功才写内存"不变量**
[supervisor.py](../../../backend/app/channels/supervisor.py#L499)：timeout detach 后写 `self._health[binding_id] = fallback`（L499）；投影 2s 内以异常完成——包括 `_StaleHealthProjectionError`——仍写内存 fallback（L506→L512）。与修复报告 2.1 及 CLAUDE.md "local health changes only after that CAS succeeds" 不符；因 per-binding 锁串行且无外部序列化出口，仅进程内快照失真。

**A-2（P3）同 generation 迟到投影可覆盖较新的健康写**
detached 投影若挂起 >2s 后成功（generation/token 未动，CAS 通过），其无锁的内存写（L395）+ DB 写会把期间 `test_binding`（L1725–1750，不取 binding 锁）写入的较新 healthy 回退为旧 unhealthy。CAS 只区分 generation，不区分同代内观察顺序；自愈型、低概率。

**A-3（P3）吞取消的 `claim_runtime` 仍可内联无界持有 `_repository_lifecycle_lock`**
[supervisor.py](../../../backend/app/channels/supervisor.py#L575)：在 `asyncio.timeout`（L433）内持锁调 claim/re-read；若 repository 调用吞掉 `CancelledError`，convergence deadline 永不触发，锁被无界持有，所有 peer claim 与 `load_active_bindings()` gather 阻塞、janitor 不建。与原 3.1 的区别：无 detach、挂起对外可见；真实 SQLAlchemy 会传播取消，故降为 P3。这是 round-17 威胁模型的最后残余。

**A-4（P3）`test_binding` 遇并发 restart 的 stale CAS 会以 500 逃逸**
[supervisor.py](../../../backend/app/channels/supervisor.py#L1728)：凭据探活期间若并发 restart 使 generation 前移，首次 `_record_health` 抛 stale 被 `except Exception` 捕获后，用同一 stale `row` 二次 `_record_health` 再抛 → router（[published_agent_channels.py](../../../backend/app/gateway/routers/published_agent_channels.py#L344)）无捕获 → HTTP 500 而非优雅响应。

**B-1（P3）`scan()` 的 recv 反序列化异常可让已 pop 的 live slot 逃出统一 retention**
[feishu.py](../../../backend/app/channels/feishu.py#L509)：请求 I/O 只捕 `EOFError/BrokenPipeError/OSError`；`connection.recv()`（L522）的 `UnpicklingError`/`MemoryError` 等会逃逸，此时 slot 已在 L499 pop、finally 不回插——live child 脱离 tracking。触发需管道数据损坏且不表现为 EOF，窄于原 3.2 场景。

**C-1（P3）`_handle_runtime_health` 未经 `_is_serving`，quiescing owner 可被内存重投为 running=True**
[supervisor.py](../../../backend/app/channels/supervisor.py#L1255)：写 `running=current.channel.is_running`。非合作 stop 保留的 quiescing owner 若 transport 尚未真正断开，在途附件清理健康回调可把内存 `_health` 的 running 重投为 True。router 不序列化 running、`health()` 仅测试消费，故仅内部快照失真。

#### 3.5 Scope creep

未发现新增。`secret_store.py`、`aio_sandbox_provider.py`、`published_agent_channels.py` 均为第 8–16 轮已复审的 M3 必需改动；`gateway/app.py` 仅 +7 行（shutdown 停 scanner 池），是 scanner 所有权设计的必需接线。第十七轮修复报告的改动文件清单与本轮 diff 核对一致。

---

### 4. Standards 轴

#### 4.1 已关闭：scanner 文档与异常路径实现一致

README（L216 起）与 CLAUDE.md（L530 起）新增的 exit-unknown、最终 `is_alive()` 检查、stubborn child 保持 tracked/stop fence 描述与 `feishu.py` 实现逐句一致，方向既不强也不弱。唯一措辞偏差：CLAUDE.md "use an injected logical clock **or event/barrier state** for deterministic merge gates" 轻微偏强——quarantine 两个用例实际仍依赖 30ms 真实 deadline + 重试，并非纯事件驱动（Minor）。

#### 4.2 新 Important-1：router + supervisor 同进程聚合运行确定性挂起，M3 focused 聚合 Gate 无法完成

**相关文件：**

- [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py#L99)（anyio 模式）
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py)
- [feishu.py](../../../backend/app/channels/feishu.py#L420)（`_maintain` 维护线程）
- [CLAUDE.md](../../../backend/CLAUDE.md#L539)（M3 focused regression 聚合命令）

本轮在当前 Windows 工作区 3/3 复现：

1. CLAUDE.md 声明的 16 文件 M3 focused regression 聚合命令挂起，faulthandler 显示卡在 `test_feishu_supervisor.py::test_non_cooperative_start_cannot_block_peer_startup_or_lose_fencing_owner` PASSED 之后的 pytest-asyncio fixture teardown（`asyncio.runners._cancel_all_tasks` 永不返回）；
2. 最小组合 `test_agent_channels_router.py + test_feishu_supervisor.py` 两次挂起，位置不同（一次在 router 文件内 anyio runner 关闭、一次在 supervisor teardown），共同特征是 event loop close 阶段有任务不响应取消，同时存活一个 `feishu.py` L425 的 scanner `_maintain` 线程与两个空闲 executor worker；
3. 两个文件各自单独运行全部通过（router 8 passed、supervisor 47 passed），疑似挂起用例单独复跑 2 passed。

这与第十七轮修复报告 4.5 节"425 passed in 141.32s"的一次性成功并存，说明聚合 Gate 存在环境/顺序敏感的挂起模式——比 flaky 失败更严重，因为没有汇总产出、CI 会超时。按 Mandatory TDD，"偶尔通过"不能作为 Gate 满足证据。根因未完全定位（不排除测试 fixture 清理顺序问题，也不排除生产代码存在吞取消后无界等待的任务）；建议：为 supervisor/router 测试模块补充确定性的 loop-close 前任务收敛断言，定位并修复不响应取消的任务，或在诊断期间给聚合 Gate 挂 per-test 超时插件以保证有汇总产出。

#### 4.3 延续 Important-2：仓库级完整 `make test` 全绿 Gate 未达成

十七轮已执行 Makefile 等价主体并如实记录 `tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path` 为范围外稳定既有失败——该项按十七轮口径视为"已执行并记录范围外阻塞"。但仓库级全绿仍未达成，且 4.2 的聚合挂起使完整 suite 在本机同样面临无汇总风险。此项继续保留为未关闭 Gate。

#### 4.4 已关闭（留残留）：parser 确定性

三个原用例的修复符合十七轮建议：discovery cursor 改注入逻辑 clock（`_scan_all_cleanup_jobs()` 新增 `clock` 参数）；quarantine 改确定性预填 8 slot 后断言 `== 8`；stalled delete 预算 0.1s→0.5s、观察窗 1.2s。本轮 parser 全文件连续三次 `54 passed`。残留两处 Minor：一个用例仍用 30ms 真实 deadline（有 6 次重试 + 命中即 break，容忍度足够）；`elapsed < 0.75` 墙钟上界断言在极端受载下仍可能波动。

#### 4.5 新 Minor 汇总（judgement call）

1. **Duplicated Code**：`scan()` 内 4 处相同的"terminate 失败→retain→return True"形状（feishu.py L503–530）；rotate 路由异常梯 4 个分支重复同参 `_discard_unstaged_secret(...)` 调用（published_agent_channels.py）。
2. **Data Clumps**：`(agent_id, binding_id, owner_user_id[, secret_ref])` 在路由帮助函数与 repository 约 40 个方法中反复结伴，可捆为 BindingKey 类型。
3. **Divergent Change**：`AgentChannelRepository` 约 44 个方法横跨 CRUD、ingest 状态机、runtime lease、cleanup outbox、删除 tombstone、health 六类变更原因，ingest 状态机适合拆独立 repository。
4. **Primitive Obsession 残留**：`_StartupPolicy` frozen dataclass 构造器仍公开，docstring "callers cannot assemble boolean combinations" 略强于 Python 可强制的程度。
5. **时序断言残留**：见 4.4。
6. **文档措辞**：见 4.1 的 deterministic Gate 描述偏强，与 3.4 A-1 的 "CAS 成功才写内存" 表述强于实现同类。

本轮未发现新的 harness→`app.*` 反向依赖（全 harness 目录 grep 为空）、公开 API 缺类型注解或 Ruff/format 问题。

---

### 5. 验证记录

#### 5.1 正式测试（本机 Windows，`.venv` 直跑 pytest）

```text
tests/test_feishu_supervisor.py
47 passed, 2 warnings in 25.32s

tests/test_agent_channel_repo.py
12 passed, 2 warnings in 2.37s

tests/test_feishu_supervisor.py + tests/test_agent_channel_repo.py（合跑）
59 passed, 2 warnings in 27.67s

tests/test_feishu_parser.py（连续三次）
54 passed in 10.28s / 54 passed in 9.16s / 54 passed in 9.19s

第十七轮 5 文件 Gate（supervisor + parser + websocket_lifecycle + gateway_services + harness_boundary）
152 passed, 6 warnings in 44.83s

M3 focused 其余 12 文件（分批）
304 passed, 9 skipped, 5 failed in 113.88s
5 个失败均为前几轮已记录的 Windows LocalSandbox 环境项（test_local_sandbox_provider_mounts.py）
```

#### 5.2 聚合挂起复现（对应 4.2）

```text
16 文件 M3 focused 聚合：faulthandler_timeout=120 触发
挂在 test_non_cooperative_start_... PASSED 之后的 pytest-asyncio teardown
_cancel_all_tasks 永不返回；feishu.py:425 _maintain 线程存活

router + supervisor 两文件聚合（两次）：faulthandler_timeout=90 触发
挂在 anyio runner 关闭 / event loop close；同样的线程特征

router 单独：8 passed, 2 warnings in 10.82s
supervisor 单独：47 passed
疑似挂起用例 test_owner_write_heartbeat_blocks_janitor_during_slow_secret_write 单独复跑：2 passed
```

#### 5.3 静态、格式与差异检查

```text
ruff check --no-cache <11 个本轮修复相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 11 个文件>
11 files already formatted
```

#### 5.4 尚未关闭的 Gate

- 聚合测试挂起（4.2）需先定位修复，M3 focused 16 文件聚合命令才能重新作为可信合并 Gate。
- 当前环境未配置真实 PostgreSQL；`REQUIRE_POSTGRES_TESTS=1` 的 migration 与 health CAS 并发严格 Gate 仍需在 CI 执行。
- 尚未执行两个真实 Feishu App 的 near-deadline ready、non-cooperative/failed stop、rotation、进程重启和 attachment recovery 冒烟。
- 仓库级完整 suite 全绿仍被范围外 auth 既有失败（`test_csrf_does_not_exempt_old_login_path`）阻塞。
- Windows LocalSandbox 5 项平台失败需在对应平台契约下单独处理。

---

### 6. 最终结论

第十七轮列出的 1 项 P1、2 项 P2、3 项 Standards Important、2 项 Standards Minor 在代码、正式测试与文档侧均已实质关闭；本轮对抗性复审未发现新的 P1/P2，剩余 6 个 P3 均为窄触发条件或仅进程内快照失真的残余项，可与后续轮次或收尾阶段一并处理。

建议优先顺序：

1. 定位并修复 router + supervisor 聚合运行的 event-loop-close 挂起（4.2）——这是当前唯一新增 Important，也是恢复 M3 focused 聚合 Gate 与完整 suite 可信运行的前提；
2. 收口 A-3（`_repository_lifecycle_lock` 内联持锁的吞取消残余）与 C-1（`_handle_runtime_health` 走 `_is_serving`），二者同属 round-17 威胁模型的尾巴；
3. 顺手修复 A-4（`test_binding` stale CAS 500）与 B-1（recv 反序列化异常漏 retention）；
4. A-1/A-2 的内存 fallback 语义与文档表述二选一对齐（改实现或改措辞）；
5. 最后完成真实 PostgreSQL、双 Feishu App 与仓库级全绿 Gate。

**Ready to merge：No（阻塞项为 Gate/环境层面；代码侧第十七轮 findings 已全部关闭，无新 P1/P2）。**

<a id="m3-r18-fix"></a>

## 第 18 轮修复报告

**日期：** 2026-07-22

**关联 Review：** [2026-07-21-m3-feishu-channel-partial-code-eighteenth-review.md](#m3-r18)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十八轮列出的 6 项 P3 与 1 项新增 Standards Important 已完成代码、测试和文档修复。正式 5 文件 Gate 为 `156 passed`；16 文件 M3 focused regression 能稳定产出汇总，其中 `431 passed / 9 skipped`，仅保留 5 个既有 Windows LocalSandbox 平台失败。当前未发现仍属于本轮 M3 范围的 P1/P2。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| A-1 P3：stale/timeout fallback 绕过 CAS 写共享 `_health` | 已修复 | `_record_startup_failure()` 的超时、异常和 stale fallback 只作为本次调用返回值，不再写共享 health；共享快照仍只允许 durable CAS 成功后更新 | cancellation-resistant health writer 超时后，调用方收到 unhealthy fallback，但 `supervisor.health()` 不发布未持久化值；peer 与 janitor 不受影响 |
| A-2 P3：同 generation 的迟到 health 覆盖较新结果 | 已修复 | 新增持久化 `health_revision`；Supervisor 为每次观察分配单调 revision，repository 在 generation、token、revision 三重 fence 下只接受严格更新的观察；内存写还需保持 process-local latest | repository 先写 revision 2 再写 revision 1，旧写返回 `None`；runtime 回调和公开 `test_binding()` 并发时，DB/内存均保留较新 healthy |
| A-3 P3：吞取消的 runtime claim 可阻塞 peers/janitor | 已修复 | 删除跨 binding repository lifecycle lock；claim 成为 deadline-owned 独立 task。超时/取消时 detach，迟到成功的 claim 按精确 token 与最新 durable generation 补偿释放 | non-cooperative claim 吞取消时，peer 正常 ready、janitor 正常创建；释放阻塞后迟到 claim 最终被清除，没有残留 token |
| A-4 P3：`test_binding` 与 restart 并发时 stale CAS 逃逸为 500 | 已修复 | credential probe 遇 `_StaleHealthProjectionError` 后重读当前 durable row，返回当前 health/serving 状态，不再用旧 row 二次写入 | restart 推进 generation 后释放 probe，公开 `test_binding()` 正常返回当前 healthy，不抛 stale/500 |
| B-1 P3：scanner `recv()` 反序列化异常遗忘已 pop live slot | 已修复 | scanner 请求 I/O 捕获完整异常边界；send/poll/recv、非法响应和 dead-slot 全部进入 `_fail_scan_slot()`，仅最终确认退出才遗忘，否则统一 retain + stop fence | `recv()` 抛反序列化错误时 live child 仍保留在 tracked slots，scanner fail closed，确认退出后方可重启 |
| C-1 P3：quiescing runtime health callback 重投 `running=True` | 已修复 | `_handle_runtime_health()` 与查询/列表统一使用 `_is_serving()`，quiescing owner 只保留 fencing ownership，不再对外报告 serving | stop 失败且 transport 仍存活时触发 runtime health callback，`health().running` 仍为 `False` |
| Standards Important：router + supervisor 聚合运行挂起 | 已修复 | router 测试从 AnyIO runner 统一到 pytest-asyncio；所有 barrier 在 `finally` 释放并 join 请求 task；Supervisor 与 process-owned scanner 在模块边界确定性 shutdown | repository + router + supervisor 同进程 `72 passed` 并正常退出；正式 5 文件 `156 passed`；16 文件聚合正常产出 `431 passed / 9 skipped / 5 known Windows failures` |

聚合回归还暴露并关闭了一个释放确认边界：远端 STOP/DELETE 会在保留同一 runtime token 时推进 generation。owner 现在先读取该 token 对应的最新 durable generation 再精确释放；release deadline 超时后保留唯一数据库写 task，而不是取消并猜测提交是否成功。这样既不会误释放其他 runtime，也不会在“提交成功、返回被取消”时永久保留本地 cleanup owner。

---

### 2. 最终运行时不变量

#### 2.1 Health 投影顺序与可见性

- `agent_channels.health_revision` 是每个 runtime generation 内的单调观察序号；所有 generation/token 生命周期切换都将它重置为 0。
- `AgentChannelRepository.update_health()` 在 owner-scoped 行锁事务中同时校验 `runtime_generation`、`runtime_lease_token` 和严格递增的 `health_revision`。
- Supervisor 只有在 durable CAS 成功且该 revision 仍是进程内最新观察时才更新共享 `_health`。
- 超时、持久化异常和 stale CAS 的 fallback 仅返回当前调用方，不污染共享快照。
- runtime health callback、startup projection 与 `test_binding()` 共享同一顺序规则；同代迟到结果和旧代结果都无法覆盖新结果。

#### 2.2 Claim、release 与跨 binding 隔离

- runtime claim 不再持有跨 binding 应用锁；每个 claim task 有独立 deadline 和 ownership。
- deadline 到期后，不合作的 claim task 被 detach；如果它稍后提交，done callback 创建精确 token/generation 的补偿释放 task。
- STOP/DELETE 在保留 token 的情况下可推进 generation；实际 transport owner 在释放前读取同 token 的最新 durable generation。
- release writer 超时后保留为该 `_RunningChannel` 的唯一 task，cleanup retry 继续观察同一结果，不重复写、不取消提交中的事务。
- transport `stop()` 与 durable release 都确认后才删除 process-local owner；任何不确定状态都保持 quiescing fence。

#### 2.3 Scanner slot ownership

- scan 已 pop 的 slot 在请求 transport、反序列化、响应校验或 liveness 任一异常时都经 `_fail_scan_slot()` 收敛。
- `is_alive/terminate/join/kill` 异常仍表示 exit unknown；只有最终明确 exited 才允许丢弃 slot。
- exit unknown 的 child 保持 tracked，设置 stop fence 并拒绝新 scanner generation，避免 live subprocess 逃逸管理。

#### 2.4 Serving 与 ownership 分离

- `owned_binding_ids` 表示仍持有 fencing/cleanup 责任的 generation。
- `running_binding_ids`、`test_binding().running` 和 runtime health callback 都使用 `_is_serving()`。
- 一个 quiescing transport 即使底层 `is_running=True`，也只能是 owner，不能被报告为 serving。

---

### 3. Standards Minor 收口

本轮同步处理了复审中与当前修复直接相关的 Minor：

1. scanner 重复异常出口收敛为 `_fail_scan_slot()`；
2. `_StartupPolicy` 从可任意实例化的 frozen dataclass 改为封闭 enum，调用方只能选择 explicit、explicit-strict 或 reload；
3. slow-ready 测试改为等待真实 lease renewal event，不再依赖两段 80ms sleep；
4. router slow-writer 测试使用 event/barrier、`finally` 释放、请求 task join；
5. README/CLAUDE 的 deterministic Gate、fallback 可见性、scanner 反序列化和 `health_revision` 迁移描述已与实现对齐。

以下两项属于非阻塞结构性债务，本轮未做高风险的大范围拆分：

- 将反复出现的 `(agent_id, binding_id, owner_user_id[, secret_ref])` 引入 `BindingKey` 值对象；
- 将约 44 个方法的 `AgentChannelRepository` 按 ingest/runtime/cleanup/health 职责拆分。

它们不改变当前 runtime 正确性，也不是 P1/P2；建议在 M3 合并后单独设计、迁移和回归，避免与并发/fencing 修复混合。

---

### 4. 主要代码变更

- `backend/app/channels/supervisor.py`
  - 新增 health revision 分配、三重 CAS 与 call-local fallback。
  - claim 改为 deadline-owned task，并补齐迟到 claim 的精确补偿释放。
  - `test_binding()` stale probe 改为返回当前 durable state。
  - runtime callback 统一 serving 判定。
  - release 使用同 token 最新 generation，并保留 deadline 后未决 writer。
  - `_StartupPolicy` 改为封闭 enum。
- `backend/packages/harness/deerflow/persistence/agent_channel/model.py`
  - 新增 `health_revision` 持久化字段。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - health 更新增加 revision fence；生命周期转换重置 revision。
  - release 增加 expected generation 和精确幂等确认。
- `backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_17_channel_deletion_state.py`
  - upgrade/downgrade 纳入 `agent_channels.health_revision`。
- `backend/app/channels/feishu.py`
  - scanner response deserialization 纳入统一 fail-closed slot retention。
- `backend/tests/test_agent_channel_repo.py`
  - 新增同代 health 顺序和 release acknowledgement 回归。
- `backend/tests/test_feishu_supervisor.py`
  - 新增/加强 claim 隔离、fallback 可见性、同代 health 顺序、restart stale probe、quiescing callback、远端 generation release 回归。
- `backend/tests/test_feishu_parser.py`
  - 新增损坏 scanner response 的 live-slot retention 回归。
- `backend/tests/test_agent_channels_router.py`
  - 统一 pytest-asyncio runner，补齐 Supervisor/scanner/task teardown。
- `backend/tests/test_user_model_capabilities_migration.py`
  - SQLite/PostgreSQL migration 合同加入 `health_revision`。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步新的 health、claim/release、scanner、serving 和测试 Gate 不变量。

---

### 5. 自动化验证

#### 5.1 TDD 红绿证据

```text
第十八轮 6 个 P3 定向红测：7 failed
对应实现后定向绿测：7 passed

聚合回归额外暴露 remote generation / release acknowledgement：2 failed
修复后定向复跑：2 passed
release 幂等 + slow-ready + non-cooperative startup：3 passed
```

#### 5.2 核心同进程聚合 Gate

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py

72 passed, 1 warning in 81.87s
```

该命令正常退出并产出汇总，未再出现 AnyIO/pytest-asyncio runner teardown 的无限等待。

#### 5.3 第十八轮正式 5 文件 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

156 passed, 5 warnings in 76.97s
```

warnings 均来自 LangGraph/Lark/WebSocket 第三方 deprecation。

#### 5.4 M3 focused regression（16 文件、单进程）

```text
431 passed, 9 skipped, 5 failed, 6 warnings in 188.38s
```

聚合命令稳定结束。5 个失败与前几轮一致，均来自 `test_local_sandbox_provider_mounts.py` 的 Windows 平台差异：4 个 POSIX 容器路径反向映射/roundtrip 断言，以及 1 个强制调用本机不存在 `/bin/sh` 的用例。本轮修改涉及的 Supervisor、scanner、repository、router、Gateway lifecycle、migration 与 secret/sandbox ownership 用例均通过。

#### 5.5 完整 backend suite（fail-fast）

Windows 环境没有 `make` 可执行文件，执行 Makefile `test` target 的等价 pytest 主体：

```text
320 passed, 1 failed, 7 warnings in 122.76s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

失败点与第十七、十八轮 Review 记录一致，属于本轮未修改的 auth 行为；本报告不将仓库级全绿 Gate 误报为通过。

#### 5.6 静态、格式、编译与差异检查

```text
ruff format --check <10 个本轮 Python 文件>: 10 files already formatted
ruff check --no-cache <同 10 个文件>: All checks passed!
python -m compileall <5 个本轮生产/迁移 Python 文件>: passed
git diff --check: passed（仅提示无关 config.yaml 后续可能 CRLF→LF）
```

---

### 6. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，执行 upgrade/downgrade/re-upgrade，并验证 generation/token/revision 三重 health fence。
2. 使用两个真实 Feishu App 验证 near-deadline ready、non-cooperative/failed stop、credential rotation、进程重启、scanner child failure 和 attachment recovery。
3. 在生产同构环境确认 M3 v1 只运行一个 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 仓库级完整 suite 仍需由 auth 所有者处理 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 5 项需按其平台契约单独处理。

---

### 7. 最终判定

**第十八轮 Review 的 6 项 P3 和新增聚合测试 Important 已全部关闭；第十八轮没有发现、当前实现也没有已知未修复的 M3 P1/P2。**

就第十八轮代码修复与本地 M3 focused Gate 而言，可以进入下一轮复审/合并准备。真实 PostgreSQL、双 Feishu App、范围外 auth 全量失败及 Windows LocalSandbox 平台项仍是最终生产发布 Gate，因此本报告不宣称整个仓库已经满足生产发布条件。

<a id="m3-r19"></a>

## 第 19 轮复审

**状态：** 已复审；第十八轮多数问题已关闭，但发现 1 个 P2、1 个 P3，仓库级全绿 Gate 仍未关闭
**日期：** 2026-07-22

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后当前未提交的 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- 重点：第十八轮 6 个 P3、聚合测试 Important 的关闭情况，以及本轮 claim 补偿、health ordering、scanner ownership、serving/ownership 和 shutdown 的对抗性复核

---

### 1. 复审结论

第十八轮的 A-1、A-4、B-1、C-1 已实质关闭；router + repository + supervisor 同进程聚合测试也已恢复为可确定结束。A-2 与 A-3 的主路径已经修复，但各自仍留下一个未被现有回归覆盖的并发边界：

1. **P2：deadline claim 没有形成可证明收敛的补偿 ownership。** `claim_task.cancel()` 后，只要数据库提交已经生效而协程最终以 `CancelledError` 结束，done callback 就直接返回，不会重读 token 或补偿释放。即使 callback 收到了成功行，补偿 release 也是一次性 best-effort；异常或 CAS miss 被吞掉后任务即被遗忘。`shutdown()` 也不会等待两个 late-task 集合，就可以标记完成并释放 leader fence。该路径能永久保留一个 runtime token，令单个 binding 的 start/stop/delete 一直失败，直至 Gateway 重启后的 leader recovery。
2. **P3：凭据轮换未切换 health fencing epoch。** `update_credentials()` 在 `runtime_generation` 和 `runtime_lease_token` 都不变时把 `health_revision` 重置为 0。并发的旧凭据 `test_binding()` 随后会分配 revision 1，并通过 generation/token/revision CAS，把新凭据对应的健康态写成旧凭据的探测结果。inactive binding 没有后续 restart health projection，因此错误状态可以持久保留。

Standards 轴另有 1 个延续 Important：完整 backend suite 仍在范围外 auth 用例首先失败，仓库级全绿 Gate 未满足；另记录 3 个不影响本轮 correctness 的结构性 Minor。

**Ready to merge：No。** P2 必须先关闭；P3 应与之一起补回归。真实 PostgreSQL、真实双 Feishu App 和完整 suite 全绿仍是最终发布 Gate。

---

### 2. 第十八轮问题关闭状态

| 第十八轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| A-1 P3：fallback 绕过 CAS 写共享 `_health` | **已关闭** | timeout / persistence failure fallback 只作为当次调用返回值；共享 `_health` 仍只在 durable CAS 成功且 revision process-locally latest 时更新 |
| A-2 P3：同 generation 迟到 health 覆盖较新结果 | **部分关闭** | 同一 credential/runtime epoch 内的 revision ordering 已正确；但 `update_credentials()` 清零 revision 而不切换 generation/token，使旧 credential probe 可进入新凭据健康态，见 3.2 |
| A-3 P3：吞取消 claim 阻塞 peers/janitor | **部分关闭** | claim 已移出 binding lifecycle lock，peer/janitor 隔离成立；但提交结果不明、补偿失败和 shutdown 三条路径仍可遗留 token，见 3.1 |
| A-4 P3：`test_binding` 与 restart 并发时 stale CAS 逃逸为 500 | **已关闭** | `_StaleHealthProjectionError` 后重读当前 durable row 并返回当前 health/serving；正式回归通过 |
| B-1 P3：scanner `recv()` 反序列化异常遗忘 live slot | **已关闭** | send/poll/recv/响应校验均收敛到 `_fail_scan_slot()`；只在最终确认退出后遗忘，否则 retain + stop fence |
| C-1 P3：quiescing health callback 重投 `running=True` | **已关闭** | callback 使用 `_is_serving()`，quiescing transport 只保留 ownership，不再报告 serving |
| Standards Important：router + supervisor 聚合挂起 | **已关闭** | repository + router + supervisor 同进程 `72 passed` 并正常退出；正式 5 文件 Gate `156 passed` |
| Standards Important：完整 suite 未全绿 | **未关闭（延续）** | 本轮 fail-fast 仍为 `320 passed, 1 failed`，首个失败仍是范围外 auth 用例，见 4.1 / 5.3 |

---

### 3. Spec 轴

#### 3.1 P2：detached runtime claim 可在取消、补偿失败或 shutdown 边界遗留永久 token

**置信度：高**

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L531)：deadline claim、detach 和 late release
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1196)：`_release_runtime_claim()` 吞异常并以 `None` 表示未释放
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1897)：`shutdown()` 未处理 `_late_runtime_claim_tasks` / `_late_runtime_release_tasks`
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L541)：claim 在 `session.commit()` 后返回行
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L448)：现有用例只覆盖“吞取消后正常返回成功行”
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：文档要求迟到提交按 exact token 补偿释放

当前实现有三条未收敛路径：

1. `_detach_runtime_claim()` 先登记 task，再调用 `task.cancel()`。done callback 对 `CancelledError` 直接 `return`。数据库 commit 是具有结果不确定窗口的外部写：如果服务端已经提交，但客户端在 commit acknowledgement 返回前收到取消，持久 token 已存在，task 却只暴露 `CancelledError`，于是没有任何 release。
2. 对正常返回的迟到 claim，callback 只创建一次 `_release_late_runtime_claim()`。其下层 `_release_runtime_claim()` 会把 DB 异常记录后转换成 `None`；同 token 的 generation 在“重读 current”和真正 release 之间再次推进时也会 CAS miss 返回 `None`。上层不检查结果、不重试，done callback 随后从集合移除该任务。
3. `shutdown()` 只停止 janitor 和 `_running` 中的 owner；当 `_running` 为空时，即使 late claim/release 集合仍非空，也会释放 leader fence并设置 `_shutdown_complete=True`。lifespan 后续可继续关闭其余资源并结束 event loop，late callback 不再有可靠执行窗口。

本轮最小复现得到：

```text
claim-cancel outcome: durable token retained, compensation calls=0
shutdown outcome: complete=True, leader fence released, late claim still pending
```

这不是普通 30 秒 lease 过期即可自愈：`claim_runtime()` 明确不允许其他 token 依据过期时间接管，只有 matching explicit release 或新进程取得 OS leader fence 后的 orphan recovery 能清除。因此一个普通 deadline 事件即可让该 binding 在当前 Gateway 生命周期内持续不可管理，违反 F3.2“单绑定动态启停，不重启 Gateway”的核心契约。

**建议修复：**

1. 不要把 `CancelledError` 当作“确定未提交”。对 outcome-ambiguous 的 claim 按 exact token 重读并 reconcile；或者用数据库级 statement/transaction deadline 保证 repository 返回前提交结果已确定，避免直接取消未决 writer。
2. late release 的 `None` / 异常必须表示 cleanup 未收敛，保留一个可重试 owner；每次重读同 token 的最新 generation 后重试，直到 token 消失、变成其他 token或行被删除。
3. `shutdown()` 必须显式 drain late claim/release ownership，未收敛时不得宣称 shutdown complete 或提前释放 leader fence；同时保持 gateway shutdown 的总 deadline。
4. 新增正式回归：commit 生效后返回前取消、首次 release 异常、同 token generation 再推进导致首次 CAS miss、claim 阻塞时直接 shutdown。

#### 3.2 P3：凭据轮换清零 `health_revision`，但旧凭据 probe 仍拥有相同 generation/token

**置信度：高**

**相关文件：**

- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L693)：`update_credentials()` 清零 health/revision，但不推进 generation
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1429)：rotation 先更新 credentials，active binding 才 stop/start
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1851)：`test_binding()` 在 probe 前读取 row，probe 后才分配 health revision
- [supervisor.py](../../../backend/app/channels/supervisor.py#L367)：health CAS 只携带 generation/token/revision
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L853)：repository 不校验 secret/credential epoch

确定性时序如下：

1. inactive binding 的 `test_binding()` 读取 `secret_ref=old`、generation `N`、token `None`，随后用旧 secret 调用远端 probe。
2. 并发 PATCH 将 row 改为 `secret_ref=new`，但 generation/token 仍是 `N/None`，同时把 `health_revision` 重置为 0。
3. 旧 probe 返回 healthy；`_record_health()` 此时才分配 revision 1。
4. repository 看到 `N/None/1` 对当前 `N/None/0` 全部匹配，接受该写入，于是 new credential 被标成 old credential 的 healthy。

本轮最小复现输出：

```text
credential-race outcome: new-ref is reported healthy by old-secret probe
```

active rotation 通常会被后续 restart health 覆盖，但仍有错误可见窗口；inactive rotation 没有后续 restart，错误状态会一直保留。仅“不清零 revision”不足以解决，因为 revision 是 probe 完成后分配，旧 probe仍可能获得更大的序号。这里缺失的是 credential epoch fence。

**建议修复：** 在 credential update / rollback 时推进一个会被 health CAS 校验的 epoch。可以推进 `runtime_generation`，也可以新增独立 `credential_revision` / expected `secret_ref`；关键是旧 row 发起的 probe 必须在凭据切换后 CAS fail。补充 active 与 inactive 两条 rotation-vs-test 并发回归，并断言 DB 与 process-local health 都不发布旧凭据结果。

---

### 4. Standards 轴

#### 4.1 Important（延续）：仓库级完整测试 Gate 仍未全绿

[backend/CLAUDE.md](../../../backend/CLAUDE.md#L673) 要求每次 feature / bug fix 运行完整 suite 且全部通过；[backend/CONTRIBUTING.md](../../../backend/CONTRIBUTING.md) 的提交前检查也要求 tests pass。

本轮重新执行 fail-fast，首个失败与第十八轮报告一致：

```text
FAILED tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
1 failed, 320 passed, 7 warnings in 122.72s
```

该失败不属于当前 M3 diff，但硬 Gate 仍然是未通过状态，不能声明整个仓库 standards-ready。

#### 4.2 Standards Minor

| 类型 | 位置 | 说明与建议 |
|---|---|---|
| Duplicated Code | `supervisor.py:1866-1874`、`1887-1895` | stale probe 的两条分支重复重读 row 并构造 `BindingHealth`；抽出 `_current_binding_health(binding_id)` 可减少后续字段漂移 |
| Divergent Change / Data Clumps | `agent_channel/sql.py` 的 `AgentChannelRepository` | 单类混合 ingest、runtime、health、cleanup、delete 等约 44 个方法，`(agent_id, binding_id, owner_user_id)` 与 `dict[str, Any]` 反复传递；建议 M3 合并后以 `BindingKey`/typed row 和职责仓储分拆，避免与本轮 fencing 修复混改 |
| Repeated Switches / Primitive flag bundle | `supervisor.py:183-194`、`432-475` | enum 已封闭可选策略，但 value 仍是四布尔元组，行为分支散在 convergence 中；后续新增策略时可改为具名策略方法或按策略封装行为 |

这些 Minor 不单独阻塞本轮修复，但应登记为合并后维护项。

---

### 5. 验证记录

#### 5.1 核心聚合 Gate

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py

72 passed, 1 warning in 75.42s
```

命令正常退出，未复现第十八轮之前的 cross-runner / event-loop teardown 挂起。

#### 5.2 第十八轮正式 5 文件 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

156 passed, 5 warnings in 67.17s
```

#### 5.3 完整 backend suite（fail-fast）

```text
1 failed, 320 passed, 7 warnings in 122.72s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

失败与当前 M3 修改无关，但仓库级 Gate 不能记为通过。

#### 5.4 对抗性最小复现

```text
claim-cancel outcome: durable token retained, compensation calls=0
shutdown outcome: complete=True, leader fence released, late claim still pending
credential-race outcome: new-ref is reported healthy by old-secret probe
```

复现脚本仅用于本轮审计，运行后已删除，未写入产品代码或正式测试目录。

#### 5.5 静态、格式与差异检查

```text
ruff check --no-cache <10 个第十八轮直接相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 10 个文件>
10 files already formatted

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

uv 在命令结束时提示无法打开既有 `.venv/.lock`，但上述专项、聚合、ruff 和 format 命令均已实际运行并以 exit code 0 完成；完整 suite 的 exit code 1 来自已列明的 auth 断言失败。

---

### 6. 尚未关闭的环境 / 部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 migration upgrade/downgrade/re-upgrade，以及 claim/release 与 health fence 的真实事务取消/并发语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway 退出/重启、scanner child failure 与 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 既有平台差异继续按其独立契约处理。

---

### 7. 最终判定

第十八轮的 health fallback、restart stale probe、scanner response ownership、quiescing serving 语义和聚合测试挂起均已关闭；新 `health_revision` 也正确阻止了同一 runtime/credential epoch 内的乱序覆盖。

但是，deadline claim 的补偿仍没有覆盖提交结果不明、一次 release 失败和 supervisor shutdown 三个关键出口，能够留下需要 Gateway 重启才能恢复的 durable token，属于 **P2 阻塞项**。credential rotation 也尚未进入 health fence 的 epoch 模型，属于 **P3**。

**Ready to merge：No。** 建议先把 late claim 变成可重试、可 shutdown-drain 的显式 ownership，再让 credential update 推进 health 可校验的 epoch；新增上述四类 claim 回归和 active/inactive rotation-vs-test 回归后，重新执行三文件聚合 Gate、正式 5 文件 Gate、完整 suite 与 PostgreSQL CI Gate。

<a id="m3-r19-fix"></a>

## 第 19 轮修复报告

**日期：** 2026-07-22

**关联 Review：** [2026-07-22-m3-feishu-channel-partial-code-nineteenth-review.md](#m3-r19)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第十九轮列出的 1 项 P2、1 项 P3 已完成代码、测试和文档修复。核心三文件聚合为 `78 passed`，正式 5 文件 Gate 为 `162 passed`；16 文件 M3 focused regression 能正常汇总为 `437 passed / 9 skipped`，仅保留 5 个既有 Windows LocalSandbox 平台失败。当前未发现仍属于第十九轮 M3 范围的 P1/P2。

---

### 1. 修复结论

| Finding | 结果 | 主要修复 | 回归证据 |
|---|---|---|---|
| P2：detached runtime claim 在取消、release 失败/CAS miss、shutdown 边界遗留永久 token | 已修复 | deadline 后不再取消提交结果不明的 claim writer；claim task 始终保留在显式 ownership 集合。无论 task 返回成功、`None`、异常或取消态，完成回调都会启动 exact-token reconciliation。reconciler 重读同 token 的最新 durable generation，release 失败或 generation race 返回 `None` 时持续重试，直到 token 消失、改变或行删除 | 覆盖 commit 已生效但 acknowledgement 尚未返回、首次 release 异常、首次 release 前同 token generation 推进三条回归；均最终清除 token，且 transient/CAS race 至少发生两次 release attempt |
| P2：shutdown 未 drain late claim/release ownership | 已修复 | Supervisor shutdown 使用一个 20 秒总预算停止 janitor/runtime 并 drain late claim/release tasks。预算内不收敛时抛出明确错误，不设置 `_shutdown_complete`，也不释放 leader fence；后续 cleanup 收敛后可再次 shutdown | claim 阻塞时 shutdown 按缩短的测试预算失败且 fence 仍 held；放行 claim 后 token 被补偿清除，第二次 shutdown 成功释放 fence |
| P3：凭据轮换未切换 health fencing epoch | 已修复 | `AgentChannelRepository.update_credentials()` 在提交新 `app_id/secret_ref` 时推进 `runtime_generation`，随后清零 health/revision。旧 row 发起的 probe 即使在新 credential 提交后才分配 revision，也会因 generation 不匹配而 CAS fail | inactive rotation：旧 secret 的 healthy probe 不写 DB/内存，新 credential 保持 unknown；active rotation：在 credential commit 与 runtime stop/restart 之间放行旧 secret 的 unhealthy probe，DB/内存均不发布旧结果，restart 后恢复 healthy |
| Standards Minor：stale probe 两分支重复构造当前 health | 已修复 | 抽取 `_current_binding_health()`，统一 durable row 重读和 serving 状态构造 | concurrent restart 与 active/inactive rotation probe 回归通过 |
| Standards Minor：closed enum 仍以四布尔 tuple 编码 | 已修复 | `_StartupPolicy` value 改为具名字符串；行为通过只读 property 从明确枚举成员导出，不再存储 primitive flag bundle | explicit、strict restart、reload isolation 与完整 Supervisor 回归通过 |
| Standards Minor：Repository/Data Clumps 大范围结构债务 | 已登记，未混改 | `BindingKey`/typed row 与 ingest/runtime/health/cleanup repository 拆分属于跨模块迁移，不与本轮 fencing 修复混合 | 不影响本轮 correctness；建议 M3 合并后独立设计和回归 |

---

### 2. 最终运行时不变量

#### 2.1 Late claim 是显式 cleanup ownership

- `claim_runtime()` 仍在独立 deadline-owned task 中执行，不持跨 binding 应用锁。
- request deadline 到期只停止等待，不取消可能正在提交的数据库 writer；因此不会人为制造“已提交但 task 只暴露 CancelledError”的结果歧义。
- detached claim task 始终登记在 `_late_runtime_claim_tasks`，直到完成回调接管结果。
- 完成回调不把异常、取消态或 `None` 当作“确定未提交”；它一律启动 exact-token reconciliation。
- reconciliation 每轮先通过 system-scoped row read 确认 exact token，取得其最新 generation 后再 release。数据库异常、release `None` 和 generation CAS race 都保留同一个 retry owner。
- 行删除、token 已清除或 token 已变化时，旧 claim ownership 才可视为收敛。

#### 2.2 Shutdown 不提前宣称完成

- shutdown 关闭新 runtime admission 后，在一个 `RUNTIME_SUPERVISOR_SHUTDOWN_TIMEOUT_SECONDS=20` 的总 deadline 内停止 janitor、收敛 process-local runtime，并 drain late claim/release 集合。
- shutdown 等待的是原 task，不取消未决 claim/release writer。
- deadline 到期而 ownership 仍未收敛时，shutdown 抛出错误；`_shutdown_complete` 保持 false，leader fence 保持 held。
- cleanup 稍后收敛后允许再次调用 shutdown，并且只有 late ownership 为空且现有 leader release 条件满足时才释放 fence。

#### 2.3 Credential replacement 是新的 health epoch

- `runtime_generation` 同时 fence runtime lifecycle 与生成 health 观察所使用的 credential authority。
- credential update 和 rotation rollback 每次都会推进 generation，再将 health/revision 重置为 unknown/0。
- probe 持有的旧 generation 无法跨 credential commit 写入，即使 runtime token 没变或 binding 处于 inactive。
- active rotation 的 stop/release 会读取同 token 的最新 durable generation，因此 credential epoch 推进不会阻断旧 transport 的精确退出确认。

---

### 3. 聚合 Gate 稳定性补强

第十九轮第一次 16 文件聚合在 router `slow_secret_write[patch]` 用例失败后未能清理结束。定位结果是测试自身仍保留两个负载敏感点：

1. 60ms writer lease 在受载 Windows runner 上可能在首次 20ms heartbeat 获得调度前失效；
2. timing assertion 失败会跳过函数末尾的 Supervisor shutdown 与 engine dispose，使 `-x` 停在异步 teardown。

修复后测试仍以真实 `writer_renewed` event 作为验收，不使用 sleep 推断；lease 调整为 3 秒，仅提供受载调度余量。整个 HTTP/断言区域置于外层 `try/finally`，任何异常都执行 Supervisor shutdown 和 engine dispose，请求 barrier 也始终释放并 join。router 全文件和后续 16 文件单进程聚合均正常结束。

---

### 4. 主要代码变更

- `backend/app/channels/supervisor.py`
  - deadline claim 不再主动取消未决数据库 writer。
  - late claim 完成回调对所有 outcome 启动 exact-token reconciliation。
  - late release 对数据库异常和 generation race 持续重试。
  - 新增 shutdown 总 deadline 与 late ownership drain；未收敛时保留 leader fence。
  - stale credential probe 统一经 `_current_binding_health()` 返回当前 durable state。
  - `_StartupPolicy` 去除四布尔 tuple value。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - `update_credentials()` 推进 `runtime_generation`，将 credential replacement 纳入 health fence。
- `backend/tests/test_feishu_supervisor.py`
  - 新增 acknowledgement 未返回、release transient failure、generation CAS race、shutdown drain 四条 claim 回归。
  - 新增 inactive/active rotation-vs-test 两条 credential epoch 回归。
  - 公共 fixture helper 通过 owner-scoped repository/SecretStore seam 准备 credential ingest并观察 token 收敛。
- `backend/tests/test_agent_channel_repo.py`
  - credential update 合同增加 generation 递增与 health revision 重置断言。
- `backend/tests/test_agent_channels_router.py`
  - slow writer heartbeat 使用有余量的事件驱动租约，并保证所有失败路径执行请求、Supervisor 和 engine 清理。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步 late claim retry ownership、shutdown drain deadline、credential health epoch 与具名 startup policy。

---

### 5. 自动化验证

#### 5.1 TDD 红绿证据

```text
第十九轮 P2/P3 对抗性红测：6 failed
实现 late ownership / credential epoch 后：6 passed
```

六条正式回归覆盖：

1. claim commit 已生效、acknowledgement 返回前 deadline；
2. late release 首次数据库异常；
3. latest-generation read 与 release 之间 generation 再推进；
4. late claim 未决时直接 shutdown；
5. inactive credential rotation 与旧 probe 并发；
6. active credential commit 和 runtime restart 之间的旧 probe 窗口。

#### 5.2 Supervisor + repository

```text
70 passed, 1 warning in 29.13s
```

#### 5.3 核心同进程聚合 Gate

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py

78 passed, 1 warning in 70.30s
```

命令正常退出，没有 event-loop teardown 挂起。

#### 5.4 第十九轮正式 5 文件 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

162 passed, 5 warnings in 67.54s
```

#### 5.5 Router 稳定性复跑

```text
tests/test_agent_channels_router.py
8 passed, 1 warning in 20.72s
```

#### 5.6 M3 focused regression（16 文件、单进程）

```text
437 passed, 9 skipped, 5 failed, 6 warnings in 213.69s
```

命令正常结束。5 个失败与前几轮一致，均为 `test_local_sandbox_provider_mounts.py` 在当前 Windows runner 上的既有平台差异：4 个 POSIX container path reverse mapping/roundtrip 断言，以及 1 个调用本机不存在 `/bin/sh` 的用例。第十九轮新增 6 条、Supervisor、repository、router、parser、Gateway lifecycle、migration 与 secret/sandbox ownership 相关用例均通过。

#### 5.7 完整 backend suite（fail-fast）

Windows 环境没有 `make` 可执行文件，执行 Makefile `test` target 的等价 pytest 主体：

```text
320 passed, 1 failed, 7 warnings in 124.47s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

失败点与第十八、十九轮 Review 记录一致，属于本轮未修改的 auth 行为；本报告不将仓库级全绿 Gate 误报为通过。

#### 5.8 静态、格式、编译与差异检查

```text
ruff format --check <5 个本轮 Python 文件>: 5 files already formatted
ruff check --no-cache <同 5 个文件>: All checks passed!
python -m compileall <2 个本轮生产 Python 文件>: passed
git diff --check: passed（无关 config.yaml 仍有 CRLF→LF 提示）
```

---

### 6. 尚未关闭的环境/部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim commit cancellation、release retry、shutdown drain 和 credential epoch 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 仓库级完整 suite 仍需由 auth 所有者处理 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 5 项按其独立平台契约处理。

---

### 7. 最终判定

**第十九轮 Review 的 1 项 P2 与 1 项 P3 已全部关闭；当前没有已知未修复的第十九轮 M3 P1/P2。**

late runtime claim 现在是可重试、可由 shutdown 有界 drain、不会提前释放 leader fence 的显式 ownership；credential update 也已成为 health CAS 可识别的新 epoch。就第十九轮代码修复与本地 M3 focused Gate 而言，可以进入下一轮复审/合并准备。

真实 PostgreSQL、双 Feishu App、范围外 auth 全量失败及 Windows LocalSandbox 平台项仍是最终生产发布 Gate，因此本报告不宣称整个仓库已经满足生产发布条件。

<a id="m3-r20"></a>

## 第 20 轮复审

**状态：** 已复审；第十九轮 P3 已关闭，P2 主路径已修复但仍有 2 个 P2 边界，仓库级全绿 Gate 继续未关闭
**日期：** 2026-07-22

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后当前未提交的 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 实际 diff 命令：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe -- backend`
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和临时目录改动
- Spec 来源：开发计划 M3/F3.1-F3.2、第十九轮 review/fix，以及 `backend/CLAUDE.md` 的已声明运行时不变量；提交消息无 issue 引用

---

### 1. 复审结论

第十九轮修复的主体方向正确：

- deadline 后不再取消未决 claim writer；detached task 会转交 exact-token reconciliation，release 异常和同 token generation race 均会保留 retry owner；
- Supervisor 自身能在 20 秒总预算内 drain late claim/release，超时不会设置 `_shutdown_complete` 或释放 leader fence；
- credential update 推进 `runtime_generation`，active/inactive binding 的旧 secret probe 都无法跨 epoch 写入；
- stale health helper 与具名 `_StartupPolicy` 已消除第十九轮两个局部 Standards Minor；
- 三文件聚合和正式五文件 Gate 均正常结束。

但本轮发现 **2 个 P2**：

1. **Gateway 生产 lifespan 用 5 秒外层 `wait_for()` 提前取消 Supervisor 声明的 20 秒 drain。** 5–20 秒内本可收敛的 claim/release 会被生产 wrapper 截断，lifespan 仅记录 warning 后继续 teardown；新增 Supervisor 单测没有覆盖真实 wrapper。
2. **claim 在 request deadline 之前以异常/自取消结束时不会进入 reconciliation。** `asyncio.wait()` 把 task 放入 done 集合后，代码直接 `return await claim_task`；如果 DB commit 已生效但 acknowledgement 以异常结束，`lease_claimed` 仍为 false，late ownership 集合也为空，token 可一直阻塞该 binding。即使是已 detached 的异常结果，reconciler 也以一次非锁定“token 当前不存在”读取作为终态，仍未严格排除服务端 commit 稍后可见的结果不确定窗口。

Standards 轴另有 1 个延续 Important（完整 backend suite 的 auth 失败）和 2 个非阻塞 Minor。

**Ready to merge：No。** 两个 P2 均属于第十九轮 claim/shutdown ownership 契约的剩余出口，应补正式回归并关闭后再合并。

---

### 2. 第十九轮问题关闭状态

| 第十九轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P2：detached claim 在取消、release 失败/CAS miss 时遗留 token | **部分关闭** | deadline 后的正常迟到、release transient failure 和 generation race 已可重试收敛；但 deadline 前异常/自取消不会 detach，且异常后的单次非锁定空读不足以证明 commit 不会稍后可见，见 3.2 |
| P2：shutdown 未 drain late ownership | **部分关闭** | Supervisor 直接调用时的 20 秒 drain 与 leader fence 保留成立；Gateway 生产 wrapper 5 秒即取消该 drain，见 3.1 |
| P3：credential rotation 未切换 health epoch | **已关闭** | `update_credentials()` 推进 generation 后清零 health/revision；active/inactive 并发 probe 使用真实 repository seam 验证，DB 与内存均不发布旧 secret 结果 |
| Standards Minor：stale probe 重复构造 health | **已关闭** | `_current_binding_health()` 统一当前 durable health 与 serving 构造 |
| Standards Minor：startup enum 四布尔 tuple | **已关闭** | enum value 已改为具名字符串，行为从明确成员导出 |
| Standards Minor：Repository / Data Clumps | **未关闭（已登记）** | 属于跨模块结构债务，不阻塞本轮 correctness，建议 M3 合并后独立拆分 |
| Standards Important：完整 suite 未全绿 | **未关闭（延续）** | 本轮 fail-fast 仍为 `320 passed, 1 failed`，首个失败仍是范围外 auth 用例 |

---

### 3. Spec 轴

#### 3.1 P2：Gateway 的 5 秒 hook timeout 会取消 Supervisor 的 20 秒 ownership drain

**置信度：高**

**相关文件：**

- [app.py](../../../backend/app/gateway/app.py#L64)：所有 shutdown hook 共用 5 秒上限
- [app.py](../../../backend/app/gateway/app.py#L314)：生产 lifespan 以 `asyncio.wait_for(..., 5s)` 包装 Supervisor shutdown
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1942)：Supervisor 内部声明并执行 20 秒总预算
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L703)：新增 shutdown 回归只直接调用 Supervisor，并把内部预算缩到 50ms
- [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py)：现有 lifespan 测试只验证普通 channel service 的统一 5 秒上限
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：已声明 shutdown 在一个 20 秒 Supervisor budget 内 drain late ownership

`FeishuSupervisor.shutdown()` 在 20 秒 deadline 内等待 runtime 与 late claim/release；只有内部 deadline 到期才抛错并保留 fence。生产接线却在 5 秒调用 `wait_for()`：外层 deadline 先到时，shutdown 收到外部 `CancelledError`，内部的“未收敛则明确失败”路径甚至不会执行。Gateway 捕获外层 `TimeoutError` 后只写 warning，继续停止 scanner、channel service 和其余 lifespan 资源。

本轮缩短比例后的最小复现为：

```text
outer shutdown timeout: complete=False fence_held=True late_claims=1
```

leader fence 在进程退出前仍能避免并发接管，但 graceful cleanup 已不再拥有 20 秒窗口；reconciler 可能随 event loop teardown 被取消，持久 token 只能依赖下次 Gateway 启动的 orphan recovery。该行为直接弱化了第十九轮修复报告 §2.2 和 CLAUDE 的 shutdown 契约。

**建议修复：** 为 Feishu Supervisor 使用独立的外层 timeout，至少大于内部 20 秒预算并留少量调度余量，或移除这一层更短的重复 deadline，保留其他普通 hook 的 5 秒上限。新增真实 lifespan 回归：让 late claim 在 5 秒之后、20 秒之前收敛，断言 reconciliation 完成、token 清除、shutdown complete 且 fence 正常释放；另保留超过内部预算时的有界退出测试。

#### 3.2 P2：deadline 前结束的 outcome-ambiguous claim 未转交 reconciliation

**置信度：高**

**相关文件：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L543)：`_claim_runtime_before_deadline()`
- [supervisor.py](../../../backend/app/channels/supervisor.py#L562)：只有 caller cancellation 或 task 未在 deadline 内完成时调用 `_detach_runtime_claim()`
- [supervisor.py](../../../backend/app/channels/supervisor.py#L569)：task 已 done 时直接 `await` 并传播异常
- [supervisor.py](../../../backend/app/channels/supervisor.py#L606)：reconciliation 只服务已经 detach 的 task
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L465)：reconciler 的首次检查是普通 system-scoped SELECT，不持行锁
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L541)：claim 在 `session.commit()` acknowledgement 后才返回行
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L572)：现有 acknowledgement 用例刻意让 task 超过 deadline，未覆盖 deadline 前异常完成

当前 ownership 转移由“是否超时”决定，而不是由“claim commit outcome 是否确定”决定。确定性时序如下：

1. repository 发出 claim commit；数据库已持久化 token，但客户端在 request deadline 前丢失 commit acknowledgement并抛异常。
2. `asyncio.wait()` 返回时 task 已在 done 集合，故不会调用 `_detach_runtime_claim()`。
3. `return await claim_task` 抛出；`_start_row_once()` 中 `lease_claimed` 仍为 false，discard 路径不会 release。
4. claim/release ownership 两个集合均为空，shutdown 也没有对象可 drain；该 binding 的 token 只能在 Gateway 重启 recovery 时清除。

本轮最小复现输出：

```text
predeadline failure: token=predeadline-token release_calls=0 late_claims=0 late_releases=0
```

此外，detached claim 若以网络异常结束，服务端 transaction 仍可能在 task 完成后短暂处于结果不确定状态。当前 reconciler 第一次普通 SELECT 看不到 exact token 就立即返回；该读取不与原 claim transaction 串行，不能严格证明 token 不会稍后变为可见。第十九轮测试是在原 repository commit 已完全返回后才释放 barrier，因此没有覆盖这个窗口。

**建议修复：**

1. task 在 deadline 前以异常或取消态完成时，也必须在向调用方传播前转交 exact-token reconciliation；不要把“done”误当成“确定未提交”。
2. 将 reconciliation 下沉为 repository 的原子 exact-token 操作，通过行锁或条件写与可能仍在完成的 claim transaction 串行；不要仅凭一次非锁定空读宣称收敛。至少应在结果不确定时要求稳定观测/有界重试。
3. 新增正式回归：commit 生效后立即在 deadline 前抛异常、task 自取消，以及异常返回时 token 延迟可见；断言最终 release、late ownership 可 drain，且 peer 不受影响。

---

### 4. Standards 轴

#### 4.1 Important（延续）：仓库级完整测试 Gate 仍未全绿

[backend/CLAUDE.md](../../../backend/CLAUDE.md#L673) 要求每次 feature / bug fix 运行完整 suite 且全部通过；[backend/CONTRIBUTING.md](../../../backend/CONTRIBUTING.md#L240) 的 Before Submitting 也要求 `uv run pytest` 全绿。

本轮重新执行 fail-fast：

```text
FAILED tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
1 failed, 320 passed, 7 warnings in 93.28s
```

失败不属于当前 M3 diff，但硬 Gate 仍未满足，不能声明整个仓库 standards-ready。

#### 4.2 Minor：router 清理仍可能在 shutdown 抛错时跳过 engine dispose

**相关文件：** [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py#L223)

第十九轮修复报告称 slow-writer 测试的任意异常都会执行 Supervisor shutdown 和 engine dispose；但 `finally` 中仍是两个顺序 await：

```python
await supervisor.shutdown()
await engine.dispose()
```

本轮恰好让 `shutdown()` 在 late ownership 未收敛时主动抛错，因此第一行异常会跳过第二行，仍可能在失败复现时遗留数据库资源并干扰 event-loop teardown。建议用嵌套 `try/finally` 保证 dispose 独立执行。该项属于测试清理可靠性，不影响生产路径定级。

#### 4.3 Minor（延续）：AgentChannelRepository 仍有 Divergent Change / Data Clumps

`AgentChannelRepository` 继续在单类中混合 ingest、runtime、health、credential、cleanup 和 delete 职责，并反复传递 `(agent_id, binding_id, owner_user_id)` 与 `dict[str, Any]`。第十九轮选择不在 fencing 修复中做大范围结构迁移是合理的；建议 M3 合并后用 `BindingKey`、typed row 及职责仓储独立重构。

其余 smell baseline 未发现新的 actionable finding。

---

### 5. 验证记录

#### 5.1 Supervisor + repository

```text
70 passed, 1 warning in 31.26s
```

#### 5.2 核心三文件聚合 Gate

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py

78 passed, 1 warning in 71.45s
```

命令正常退出，未出现 router / event-loop teardown 挂起。

#### 5.3 正式 5 文件 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

162 passed, 5 warnings in 64.47s
```

#### 5.4 Gateway lifespan 既有回归

```text
tests/test_gateway_lifespan_shutdown.py
1 passed, 1 warning in 9.88s
```

该测试确认普通 channel service 的 5 秒 shutdown hook 仍有界，但未构造 Feishu Supervisor 的 20 秒 late-ownership drain，故不能关闭 3.1。

#### 5.5 完整 backend suite（fail-fast）

```text
1 failed, 320 passed, 7 warnings in 93.28s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

#### 5.6 对抗性最小复现

```text
predeadline failure: token=predeadline-token release_calls=0 late_claims=0 late_releases=0
outer shutdown timeout: complete=False fence_held=True late_claims=1
```

复现脚本仅用于本轮审计，运行后已删除，未写入产品代码或正式测试目录。

#### 5.7 静态、格式、编译与差异检查

```text
ruff check --no-cache <5 个第十九轮直接相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 5 个文件>
5 files already formatted

python -m compileall <2 个本轮生产 Python 文件>
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

uv 在命令结束时仍提示无法打开既有 `.venv/.lock`，但专项、聚合、ruff、format 和 compileall 均实际执行并按上述 exit code 完成；完整 suite 的 exit code 1 来自已列明的 auth 断言。

---

### 6. 尚未关闭的环境 / 部署 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 commit acknowledgement 丢失、异常返回、延迟可见、exact-token release retry 和 shutdown drain 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 5 项继续按其独立平台契约处理。

---

### 7. 最终判定

第十九轮修复已经关闭 credential health epoch，并使 deadline 后正常迟到的 claim、release transient failure、same-token generation race 和 Supervisor 直接 shutdown 主路径可重试收敛。新增回归、三文件聚合和正式五文件 Gate 均通过。

但生产 Gateway 会在 5 秒取消内部 20 秒 drain；deadline 前异常完成的 claim 也不会进入 reconciliation。这两条路径都可能让 durable token 脱离当前 Supervisor 的显式 ownership，属于 **2 个 P2 阻塞项**。

**Ready to merge：No。** 建议统一 production shutdown deadline 契约，并让所有 outcome-ambiguous claim（不只超时 task）通过事务串行的 exact-token reconciliation 收敛；补 lifespan、pre-deadline exception/self-cancel 和 delayed-visibility 回归后，重新执行三文件聚合、正式五文件、完整 suite 与 PostgreSQL CI Gate。

<a id="m3-r20-fix"></a>

## 第 20 轮修复报告

**日期：** 2026-07-22

**关联 Review：** [2026-07-22-m3-feishu-channel-partial-code-twentieth-review.md](#m3-r20)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第二十轮列出的 2 个 P2 已完成代码、回归测试和运行时契约文档修复；本轮没有遗留的已知 P1/P2。仓库级全绿、真实 PostgreSQL 和真实双 Feishu App 仍是独立 Gate，不能据此宣称整个仓库已经 production-ready。

---

### 1. 修复结论

| Finding | 结果 | 修复 | 回归证据 |
|---|---|---|---|
| P2：Gateway 的 5 秒外层 timeout 提前取消 Supervisor 的 20 秒 ownership drain | 已修复 | 普通 lifespan hook 继续使用 5 秒上限；仅 Feishu Supervisor 使用其内部 `RUNTIME_SUPERVISOR_SHUTDOWN_TIMEOUT_SECONDS` 加普通 hook 预算作为调度余量，生产值为 25 秒。Supervisor 仍在内部 20 秒到期时主动失败并保留 leader fence，外层不再提前取消该契约。 | 真实 Gateway lifespan 装配真实 `FeishuSupervisor`：late claim 在普通 5 秒等比例预算之后、Supervisor 预算之前提交；断言 token 清除、shutdown complete 且 fence 释放。修复前稳定得到 `_shutdown_complete=False`，修复后通过。 |
| P2：deadline 前异常/自取消的 outcome-ambiguous claim 未进入 reconciliation，普通空读还可能误判延迟可见提交 | 已修复 | `_claim_runtime_before_deadline()` 对 task 的异常和自取消结果也先登记 explicit reconciliation owner，再传播原异常/取消。Repository 新增 system-scoped `reconcile_runtime_claim()`：在单个行锁事务中与潜在 claim transaction 串行化，并只清除 exact token；Supervisor 对事务异常保留 retry owner。 | 覆盖 commit 后 deadline 前抛异常、commit 后 self-cancel、普通 Supervisor 读取返回滞后空快照、peer 正常启动、原子操作不清除不同 token、事务失败重试，以及同 token generation advance。所有用例最终清除 exact token。 |
| Standards Minor：router 测试中 Supervisor shutdown 抛错会跳过 engine disposal | 已修复 | 外层清理改为嵌套 `try/finally`，数据库 engine disposal 独立于 Supervisor shutdown 结果执行。 | router 参与 83-test 同进程聚合，命令正常退出，无 event-loop teardown 挂起。 |
| Standards Minor：`AgentChannelRepository` Divergent Change / Data Clumps | 已登记，未混改 | 本轮只增加最小、具名的原子 runtime reconciliation seam；`BindingKey`、typed row 和职责仓储拆分仍留作 M3 合并后的独立重构。 | 不影响本轮 fencing correctness；避免在 P2 修复中扩大迁移范围。 |
| Standards Important：完整 backend suite 未全绿 | 未关闭，范围外基线 | 未修改 auth 路径。 | fail-fast 为 `321 passed, 1 failed`；首个失败仍是 `test_csrf_does_not_exempt_old_login_path`。 |

---

### 2. 最终运行时不变量

#### 2.1 Gateway 不再削短 Supervisor 的清理契约

- 普通 channel service、scheduler、memory rollup 和 quota drain hook 仍受 `_SHUTDOWN_HOOK_TIMEOUT_SECONDS=5` 约束。
- Feishu Supervisor 自己拥有一个 20 秒总 deadline，用于停止 janitor/runtime 并 drain late claim/reconciliation ownership。
- Gateway 对该 hook 的外层上限是 Supervisor 内部预算加 5 秒调度余量；内部失败会先发生，外层只防御 Supervisor 实现本身失去有界性。
- 内部 deadline 到期时，Supervisor 仍抛出明确错误，不设置 `_shutdown_complete`，也不释放 leader fence。

#### 2.2 task done 不等于 claim 确定回滚

- request deadline、repository 异常、task self-cancel 和 caller cancellation 都可能对应“服务端已经提交、客户端没有得到确认”。
- 所有这些 outcome-ambiguous task 都会先进入 `_late_runtime_claim_tasks`，完成回调再把 exact token 交给 reconciliation owner。
- 调用方仍观察原有异常或取消语义；cleanup ownership 不会把失败伪装成启动成功。
- peer binding 不等待该 reconciliation，也不会共享 binding lifecycle lock。

#### 2.3 exact-token 收敛是单个数据库事务

- `AgentChannelRepository.reconcile_runtime_claim()` 只接受 `SYSTEM_CHANNEL_SUPERVISOR_SCOPE`。
- 它按 binding id 对 runtime row 执行 `SELECT ... FOR UPDATE`；可能仍在完成的 claim transaction 必须先与该行锁串行化。
- token 不匹配时不写入；exact token 匹配时在同一事务内清除 lease、推进 generation、重置 health revision 并提交。
- Supervisor 不再用“普通 SELECT 看不到 token”作为最终收敛证据，也不再在 SELECT 与 release 之间暴露 generation race。
- 数据库/连接瞬态异常不会丢失 owner；reconciliation 按短 backoff 重试，并由 shutdown 的 20 秒总 deadline 有界 drain。

---

### 3. 主要代码变更

- `backend/app/gateway/app.py`
  - Feishu Supervisor shutdown 使用独立外层预算；其他 hook 的 5 秒边界保持不变。
- `backend/app/channels/supervisor.py`
  - deadline 前异常和 self-cancel claim 也进入 reconciliation。
  - late claim cleanup 改用 Repository 原子 exact-token seam，并对瞬态失败持续持有 retry ownership。
  - 日志统一描述为 outcome-ambiguous claim，不再误称为只发生于 deadline 之后。
- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - 新增 system-scoped、row-locked `reconcile_runtime_claim()`。
- `backend/tests/test_gateway_lifespan_shutdown.py`
  - 新增真实 lifespan + 真实 Supervisor 的跨普通 hook 预算 drain 回归。
- `backend/tests/test_feishu_supervisor.py`
  - 新增 pre-deadline exception、self-cancel 和 delayed-read-visibility 回归。
  - 原 transient/generation 测试改为验证新的原子 reconciliation seam。
- `backend/tests/test_agent_channel_repo.py`
  - 新增 exact-token 原子清除与 foreign-token 保留测试。
- `backend/tests/test_agent_channels_router.py`
  - Supervisor shutdown 与 engine disposal 使用嵌套清理。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步 Gateway/Supervisor 双层 deadline、全 outcome reconciliation 和 row-lock exact-token 不变量。

---

### 4. 自动化验证

#### 4.1 TDD 红绿证据

```text
Gateway lifespan：修复前 shutdown_complete=False；修复后 1 passed
deadline 前异常：修复前 runtime token 在 1 秒内未收敛；修复后 1 passed
Repository 原子 seam：修复前 AttributeError；实现后 1 passed
滞后普通读取：修复前 runtime token 在 1 秒内未收敛；改用行锁事务后 1 passed
self-cancel claim：1 passed
claim 对抗集：6 passed, 52 deselected
```

#### 4.2 Repository + router + Supervisor + Gateway lifespan 同进程聚合

```text
83 passed, 1 warning in 93.67s
```

命令正常退出，没有 router / event-loop teardown 挂起。一次先导聚合曾在受载 SQLite 上让既有 non-cooperative transport 用例的 2 秒 failure-health projection 超时；该用例单独复跑通过，随后完整 83-test 聚合通过，未形成可重复的本轮回归。

#### 4.3 正式 5 文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

164 passed, 5 warnings in 59.77s
```

#### 4.4 16 文件 M3 focused Gate（Windows）

```text
334 passed, 9 skipped, 7 failed, 5 warnings in 148.39s
```

命令正常结束；本轮改动涉及的 Gateway lifespan、Supervisor、Repository、router、parser、WebSocket、migration、secret 和 AIO ownership 用例均通过。7 个失败均在本轮未修改的 Windows 平台边界：

- `test_channel_file_attachments.py` 2 项：当前账户没有 Windows symlink 创建权限（`WinError 1314`）。
- `test_local_sandbox_provider_mounts.py` 5 项：4 个 POSIX container path reverse mapping/roundtrip 断言，以及 1 个强制调用本机不存在 `/bin/sh` 的用例。

#### 4.5 完整 backend suite（fail-fast）

Windows 环境没有 `make` 可执行文件，执行 Makefile `test` target 的等价 pytest 主体：

```text
321 passed, 1 failed, 7 warnings in 85.06s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

首个失败与第十八至第二十轮 Review 记录一致，属于本轮未修改的 auth 行为。本报告不把仓库级全绿 Gate 误报为通过。

#### 4.6 静态、格式、编译与差异检查

```text
ruff check --no-cache <7 个本轮直接相关 Python 文件>: All checks passed!
ruff format --check --no-cache <同 7 个文件>: 7 files already formatted
python -m compileall <3 个本轮生产 Python 文件>: passed
git diff --check 044fa174... -- backend docs/superpowers/specs: passed
```

---

### 5. 尚未关闭的环境 / 发布 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 commit acknowledgement 丢失、异常返回、行锁串行化、exact-token reconciliation retry 和 shutdown drain 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 和 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows symlink 与 LocalSandbox 平台用例按其独立平台契约处理。
5. `AgentChannelRepository` 的 `BindingKey`、typed row 和职责拆分作为 M3 合并后的独立架构任务处理。

---

### 6. 最终判定

**第二十轮 Review 的 2 个 P2 已关闭；当前没有已知、仍未修复的第二十轮 M3 P1/P2。**

Gateway 现在不会用普通 hook 的 5 秒预算取消 Supervisor 的 20 秒 ownership drain；deadline 前异常、自取消和延迟可见的 claim 也不会脱离显式 cleanup ownership。exact-token 判定与清除已经下沉为行锁事务，普通空读不再被当作最终收敛证明。

就第二十轮代码修复和本地 M3 Gate 而言，可以进入下一轮复审/合并准备；真实 PostgreSQL、双 Feishu App、范围外 auth 全量失败及 Windows 平台项仍是最终生产发布 Gate。

<a id="m3-r21"></a>

## 第 21 轮复审

**状态：** 已复审；第二十轮 2 个原 P2 主路径已关闭，但本轮确认 2 个新的 P2 状态收敛缺口，仓库级全绿 Gate 继续未关闭
**日期：** 2026-07-23

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后当前未提交的 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 实际 diff 命令：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe -- backend`
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和历史临时目录
- Spec 来源：开发计划 M3/F3.1-F3.2/M3 Review Gate、第二十轮 review/fix，以及 `backend/CLAUDE.md` 的 Published Feishu 运行时不变量；提交消息无 issue 引用

---

### 1. 复审结论

第二十轮两项修复的主体实现正确：

- Gateway 不再用普通 hook 的 5 秒预算提前取消 Supervisor 的 20 秒 shutdown drain；生产外层预算现在为 `20 + 5 = 25` 秒，并有真实 lifespan 回归覆盖 5–20 秒之间的 late claim；
- request deadline 前异常或自取消的 claim 也会转交 explicit reconciliation owner；
- Repository 的 `reconcile_runtime_claim()` 使用 system scope 和 `SELECT ... FOR UPDATE` 与潜在 claim transaction 串行，只清除 exact token；瞬态失败保留 retry owner；
- router slow-writer 测试的 Supervisor shutdown 与 engine disposal 已改为嵌套清理；
- repository/router/Supervisor/lifespan 聚合和正式五文件 Gate 均通过。

但围绕新 reconciliation 与既有 shutdown 状态机，本轮确认 **2 个高置信 P2**：

1. **claim commit 后 acknowledgement 丢失时，exact token 虽能清除，但启动失败 health 会使用旧 generation 做 CAS，最终既没有持久化 `unhealthy`，也没有写入进程内 health。** `load_active_bindings()` 看似隔离了失败，Owner 看到的却仍可能是 `unknown`；这不满足 F3.2 对单绑定启动失败可观测性的要求。
2. **shutdown 会吞掉 quiescing runtime 的 stop/release 失败，只 drain late claim 集合，随后在 `_running` 仍有 owner 时仍设置 `_shutdown_complete=True` 并正常返回。** leader fence 虽被保留，但 Gateway 会继续 teardown，第二次 shutdown 又直接 no-op，违反已声明的“unresolved ownership 必须抛错且不得完成 shutdown”契约。

Standards 轴另有 1 个延续 Important（完整 backend suite 未全绿）和 3 个非阻塞 Minor，其中 Repository 结构债务为前轮延续项。

**Ready to merge：No。** 第二十轮两个原 P2 的直接路径已经关闭，但 health 与 shutdown completion 仍会把未收敛状态误报为可观测成功/完成，需补正式回归并修复后再合并。

---

### 2. 第二十轮问题关闭状态

| 第二十轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P2：Gateway 5 秒 timeout 提前取消 Supervisor 20 秒 drain | **已关闭** | `app.py` 为 Supervisor 使用内部 20 秒预算加普通 hook 5 秒余量；真实 lifespan 回归覆盖 late claim 在两者之间收敛 |
| P2：deadline 前异常/自取消 claim 未进入 reconciliation，普通空读误判延迟可见 commit | **主问题已关闭，存在派生 P2** | 所有 ambiguous task 均转交 owner，Repository 用行锁 exact-token 事务收敛；但收敛推进 generation 后失败 health 未切换到新 epoch，见 3.1 |
| Standards Minor：router cleanup 可跳过 engine disposal | **已关闭** | 指出的 slow-writer fixture 已使用嵌套 `try/finally` |
| Standards Minor：AgentChannelRepository Divergent Change / Data Clumps | **未关闭（已登记）** | 本轮继续控制修改范围，建议 M3 合并后独立重构 |
| Standards Important：完整 suite 未全绿 | **未关闭（延续）** | 本轮 fail-fast 为 `321 passed, 1 failed`，首个失败仍是范围外 auth 用例 |

---

### 3. Spec 轴

#### 3.1 P2：ambiguous claim 收敛后启动失败 health 丢失

**置信度：高**

**Spec 依据：**

- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L781)：单个绑定 start 失败必须记录 `health=unhealthy`，不影响其他绑定
- [开发计划 F3.2 测试要求](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L786)：`load_active_bindings` 中失败 binding 必须标记 unhealthy
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：timeout、数据库失败、renewal 失败或 token mismatch 只应使该 binding unhealthy，ready peer 继续受管

**相关代码：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L543)：deadline 前异常 task 被登记为 ambiguous owner
- [supervisor.py](../../../backend/app/channels/supervisor.py#L720)：`attempt.capture_row(claimed)` 只会在 claim 正常返回后执行
- [supervisor.py](../../../backend/app/channels/supervisor.py#L849)：启动异常 health 使用旧 `attempt.runtime_generation` / token 做 CAS
- [supervisor.py](../../../backend/app/channels/supervisor.py#L489)：reload fallback 再次使用同一旧 epoch；持久化失败时只返回 fallback，不写 `_health`
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L670)：reconciliation 清 token并再次推进 generation，但不投影失败 health
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1816)：reload caller 忽略 `_converge_startup()` 返回的 fallback

确定性时序如下：

1. `attempt` 从 claim 前的 row 捕获 generation G、token `None`。
2. `claim_runtime()` 提交 exact token并把 generation 推进到 G+1，但 acknowledgement 丢失，task 在 deadline 前抛异常。
3. `_start_row_once()` 的 `lease_claimed` 仍为 false，`attempt.capture_row()` 未执行；异常路径用 G/`None` 写 `unhealthy`，CAS 必然 stale。
4. detached reconciler 用行锁清除 token并把 generation 推进到 G+2。
5. reload fallback 仍使用 G/`None`，第二次 CAS 同样 stale；fallback 只作为返回值存在，而 `load_active_bindings()` 不保存它。

本轮使用真实 SQLite Repository 和生产 Supervisor seam 的期望行为回归稳定得到：

```text
health=unknown local={}
FAILED: expected durable and local health to be unhealthy
```

这说明第二十轮确实解决了 durable token orphan，但没有让“cleanup ownership”与“失败状态 ownership”一起收敛。Owner API/诊断可能继续看到 `unknown`，进程内 `health()` 甚至没有该 binding；显式 start 还可能传播内部 stale-projection 异常，而不是稳定的生命周期结果。

**建议修复：** 让 exact-token reconciliation 返回具名结果与最新 durable epoch，或在同一个行锁事务中仅当本次 exact token 被清除且 binding 仍属于该失败 attempt 时原子投影 `unhealthy`。不同 token/新 owner 已存在时不得覆盖 successor health。随后只在 durable 写成功且本地 revision 仍最新时更新 `_health`。新增 commit-after-ack-loss + reload 回归，断言 token 清除、DB/local 均为 unhealthy、peer 正常运行；同时覆盖 foreign token 不被旧失败写覆盖。

#### 3.2 P2：shutdown 吞掉 quiescing stop/release 失败并误设 complete

**置信度：高**

**Spec 依据：**

- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：unresolved ownership 必须抛错，不得标记 shutdown complete 或释放 leader fence；stop/release 失败的 transport 必须保留 quiescing retry owner
- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L748)：单 binding 生命周期失败不能破坏 Supervisor 的动态生命周期隔离

**相关代码：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L1293)：`_stop_runtime()` 在 stop/release 未收敛时保留 retry owner 并抛错
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1960)：shutdown 的 `stop_one()` 捕获并吞掉所有 stop 异常
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1969)：20 秒 drain 只观察 `_late_runtime_claim_tasks` / `_late_runtime_release_tasks`，不观察 `_running` 中的 quiescing cleanup owner
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1983)：`_running` 非空时只是不释放 fence
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1986)：即使仍有 owner，也无条件设置 `_shutdown_complete=True`
- [supervisor.py](../../../backend/app/channels/supervisor.py#L1948)：后续 shutdown 因 complete 直接返回，无法再次收敛或释放 fence

本轮让一个已 ready binding 的 `channel.stop()` 稳定失败，期望 shutdown 报告未收敛。实际输出为：

```text
shutdown_complete=True owned=('ach_…',) fence=True
FAILED: shutdown did not raise RuntimeError
```

这不是单纯的日志问题：Gateway 认为 Supervisor hook 已成功，继续停止 scanner/channel service 并结束 lifespan；quiescing cleanup task 可能在数据库/event loop teardown 时失去执行机会，durable token 只能留给下次 startup orphan recovery。fence 保留避免了同进程错误接管，但“正常返回 + complete”错误声明了 graceful shutdown 已结束，也永久禁用了同一对象上的 retry。

**建议修复：** 在同一个 20 秒 deadline 内同时 drain late claim/reconciliation 与 `_running` 中的 quiescing cleanup ownership。`stop_one()` 可收集异常，但只有 `_running`、late claim 和 late release 全部清空后才能设置 complete 并释放 fence；deadline 到期或 owner 仍存在时必须抛出明确错误，保留 `_shutdown_complete=False` 和 fence，使后续调用可重试。新增 stubborn stop、release transient/permanent failure 以及真实 lifespan 回归，断言未收敛时 Gateway 收到失败、complete 为 false、fence 保留；放开 barrier 后第二次 shutdown 能完成并释放 fence。

---

### 4. Standards 轴

#### 4.1 Important（延续）：仓库级完整测试 Gate 仍未全绿

[backend/CLAUDE.md](../../../backend/CLAUDE.md#L675) 要求每项 bug fix 带单测、运行完整 suite 且测试通过；[backend/CONTRIBUTING.md](../../../backend/CONTRIBUTING.md#L240) 的 Before Submitting 同样要求 `uv run pytest` 全绿。

本轮完整 backend fail-fast：

```text
FAILED tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
1 failed, 321 passed, 9 warnings in 168.53s
```

失败仍不属于当前 M3 diff，但硬 Gate 没有关闭，不能声明整个仓库 standards-ready。

#### 4.2 Minor：Gateway lifespan 新回归的补偿 shutdown 仍可跳过 engine disposal

**相关文件：** [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py#L213)

新测试的 `finally` 中，补偿 `await supervisor.shutdown()` 与 `await engine.dispose()` 仍是顺序执行。如果断言提前失败且补偿 shutdown 正好报告 unresolved ownership，engine disposal 会被跳过。第二十轮已在 router slow-writer 测试中采用嵌套 `try/finally`，这里应使用同一模式。该项只影响失败诊断与测试资源清理，不改变生产 finding 定级。

#### 4.3 Minor / Duplicated Code：runtime lease 清除字段更新重复

[sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L662)、[sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L684) 与 [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L704) 重复更新 token、expiry、generation、health revision 与 timestamp。建议抽取只操作已加锁 row 的私有 helper，调用方继续保留各自的 owner/token 条件与事务边界，降低后续 fencing 字段扩展时漏改某一出口的风险。这是判断性 smell，不是硬规范违例。

#### 4.4 Minor（延续）：AgentChannelRepository 仍有 Divergent Change / Data Clumps

Repository 继续混合 ingest、runtime、health、credential、cleanup 和 delete 职责，并反复传递 binding/owner 标识与动态 row dict。第二十轮只加入最小原子 seam、避免在 P2 中扩大重构是合理选择；建议 M3 合并后独立引入 `BindingKey`、typed row 和职责仓储。

README/CLAUDE 已同步本轮 runtime 不变量，未发现新的 harness → app 反向依赖或其他 actionable smell。

---

### 5. 验证记录

#### 5.1 Repository + router + Supervisor + Gateway lifespan 聚合

```text
83 passed, 2 warnings in 80.48s
```

命令正常退出；第二十轮新增的 Gateway 预算、pre-deadline exception/self-cancel、row-lock exact-token 和 router cleanup 回归均通过。

#### 5.2 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

164 passed, 6 warnings in 69.05s
```

#### 5.3 对抗性期望行为回归

使用真实 SQLite Repository、生产 Supervisor seam 与 fake transport 补了两个仅用于本轮审计的临时测试：

```text
commit acknowledgement loss:
health=unknown local={}
FAILED: expected health=unhealthy

quiescing stop failure:
shutdown_complete=True owned=('ach_…',) fence=True
FAILED: expected shutdown RuntimeError
```

两个测试均按正确契约失败，分别验证 3.1 和 3.2。临时测试文件随后已删除，未在产品代码或正式测试目录中留下改动。

#### 5.4 完整 backend suite（fail-fast）

```text
1 failed, 321 passed, 9 warnings in 168.53s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

#### 5.5 静态、格式、编译与差异检查

```text
ruff check --no-cache <7 个第二十轮直接相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 7 个文件>
7 files already formatted

python -m compileall <3 个生产 Python 文件>
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

pytest 仍提示当前 Windows 账户不能写既有 `.pytest_cache`，但专项、正式 Gate 和完整 fail-fast 均实际执行；完整 suite 的 exit code 1 来自已列明的 auth 断言。

---

### 6. 尚未关闭的环境 / 发布 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 commit acknowledgement 丢失、行锁 exact-token reconciliation、失败 health epoch 和 shutdown retry 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 和 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows symlink 与 LocalSandbox 平台项继续按独立平台契约处理。
5. `AgentChannelRepository` 的 `BindingKey`、typed row 和职责拆分作为 M3 合并后的独立架构任务处理。

---

### 7. 最终判定

第二十轮的 Gateway shutdown 外层预算和全 outcome-ambiguous claim reconciliation 已正确落地；聚合、正式五文件和静态 Gate 均通过，未发现 scope creep 或分层倒置。

但 exact-token 清理完成后失败 health 仍可能停在 `unknown`，quiescing stop/release 未收敛时 shutdown 又会误设 complete 并正常返回。这两个问题分别破坏 F3.2 的失败可观测性和 CLAUDE 已声明的 ownership shutdown 契约，属于 **2 个 P2 阻塞项**。

**Ready to merge：No。** 建议把 failure-health projection 纳入 exact-token 收敛结果，并让 shutdown 在同一 20 秒预算内 drain 所有 quiescing runtime owner；补对应正式回归后，重新执行聚合、正式五文件、完整 suite 与 PostgreSQL Gate。

<a id="m3-r21-fix"></a>

## 第 21 轮修复报告

**日期：** 2026-07-23

**关联 Review：** [2026-07-23-m3-feishu-channel-partial-code-twenty-first-review.md](#m3-r21)

**开发计划：** [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第二十一轮列出的 2 个 P2 已完成代码修复、对抗回归、聚合验证和运行时契约文档更新。本轮没有遗留的已知 P1/P2。仓库级全绿、真实 PostgreSQL、真实双 Feishu App 和既有 Windows 平台项仍是独立 Gate，不能据此宣称整个仓库已经 production-ready。

---

### 1. 修复结论

| Finding | 结果 | 修复 | 回归证据 |
|---|---|---|---|
| P2：claim commit 成功但 acknowledgement 丢失后，exact token 虽被清除，启动失败 health 仍停留在 `unknown`，进程内 health 也缺失 | 已修复 | `reconcile_runtime_claim()` 返回具名 `RuntimeClaimReconciliation`，在 exact-token 行锁事务中清除 lease、推进 generation，并且仅当 expected claim generation 仍属于该失败 attempt、binding 仍 active 且没有 stop fence 时，把 `unhealthy` 原子投影到新 health epoch。Supervisor 只在重新读取的 generation/token/revision/health/detail 指纹仍与事务结果一致时更新本地 health。 | 真实 SQLite Repository + 生产 Supervisor seam 覆盖 claim commit 后抛出 acknowledgement-lost、startup reload、DB/local 均 unhealthy、exact token 清除和 peer 正常运行；另有 foreign successor 不被旧失败覆盖、generation advance 不投影旧失败的 Repository/Supervisor 回归。 |
| P2：shutdown 吞掉 quiescing runtime 的 stop/release 失败，只 drain late claim，仍错误设置 complete | 已修复 | shutdown 在同一个 20 秒总 deadline 内同时 drain late claim/reconciliation ownership 和 `_running` 中全部 quiescing stop/release owner。只有所有 ownership 集合清空后才释放 leader fence 并设置 `_shutdown_complete=True`；超时会抛出明确错误、保持 complete=false 和 fence，并允许同一 Supervisor 后续重试。 | 覆盖 stubborn stop、release 瞬态失败、release 永久失败、既有 stop-failure 契约以及真实 Gateway lifespan；断言首次未收敛时失败并保留 owner/fence，解除故障后第二次 shutdown 成功。 |
| Standards Minor：Gateway lifespan 回归的补偿 shutdown 可能跳过 engine disposal | 已修复 | 两处 lifespan 测试清理均使用嵌套 `try/finally`，即使补偿 `supervisor.shutdown()` 再次失败也会执行 `engine.dispose()`。 | Gateway lifespan 测试参与 89-test 同进程聚合并正常退出。 |
| Standards Minor：runtime lease 清除字段重复 | 已修复 | 提取只接收已加锁 row 的 `_clear_locked_runtime_lease()`；`release_runtime()`、`reconcile_runtime_claim()` 和 orphan recovery 保留各自 owner/token 条件与事务边界，只复用字段状态转换。 | Repository exact-token、successor、release、recovery 用例及聚合 Gate 通过。 |
| Standards Minor：`AgentChannelRepository` Divergent Change / Data Clumps | 已登记，未混改 | 本轮保留最小原子 seam；`BindingKey`、typed row 和职责仓储拆分继续作为 M3 合并后的独立架构任务。 | 避免在 correctness 修复中扩大数据迁移和调用面。 |
| Standards Important：完整 backend suite 未全绿 | 未关闭，范围外基线 | 未修改 auth 路径。 | fail-fast 为 `322 passed, 1 failed`；首个失败仍是 `test_csrf_does_not_exempt_old_login_path`。 |

---

### 2. 最终运行时不变量

#### 2.1 ambiguous claim 的 ownership 与失败 health 一起收敛

- request timeout、repository 异常、task self-cancel 和 caller cancellation 都可能发生在数据库 commit 之后，因此仍按 outcome-ambiguous claim 管理。
- Supervisor 把 exact lease token 和预期 claim generation 一起交给 system-scoped reconciliation。
- Repository 使用 `SELECT ... FOR UPDATE` 与潜在 claim transaction 串行化。
- exact token 命中时，在同一事务中清除 token/expiry、推进 runtime generation、重置 health revision；只有该 token 的 generation 仍等于 expected claim generation，且 binding 仍 active、没有 stop request，才把启动失败写到新 epoch。
- token 不同、generation 已推进或 successor 已存在时，旧失败不得修改 successor token 或 health。
- reconciliation acknowledgement 自身丢失时，具名结果可以通过“token 已清除、generation 恰好推进一次、失败 health/detail 完全匹配”幂等识别当前 durable 结果。
- 本地 `_health` 只在 durable 写成功后更新；更新前在 binding lifecycle lock 下重新读取并核对 generation、token、health revision、health 和 detail，避免 DB commit 后出现的新 successor 被旧本地结果覆盖。
- peer binding 不等待该 binding 的 reconciliation，也不共享生命周期锁。

#### 2.2 shutdown completion 等价于 ownership 全部收敛

- `_shutting_down=True` 后不再接受新 runtime admission。
- shutdown 使用一个总 deadline，先停止已知 runtime，再 drain late claim/release task，最后持续观察并推动所有 quiescing cleanup task。
- stop/release 瞬态失败保留原 `_RunningChannel`、exact lease token 和唯一 cleanup retry task；成功后才从 `_running` 删除 owner。
- deadline 到期且任一 late claim、late release 或 runtime owner 尚存时，shutdown 抛出 `RuntimeError`。
- 失败路径不设置 `_shutdown_complete`，也不释放 leader fence；解除外部故障后，同一 Supervisor 的下一次 shutdown 会继续收敛。
- 只有所有 ownership 集合都为空时，才退休 lifecycle lock、释放 leader fence 并标记 complete。

#### 2.3 Gateway 清理仍可诊断

- Gateway 对 Supervisor hook 保留其内部预算加普通 hook 调度余量，不会提前取消 Supervisor 的 ownership drain。
- Supervisor 报告 quiescing owner 未收敛时，Gateway 能记录该失败；Supervisor 状态仍是 complete=false 且 fence held。
- 测试补偿清理与数据库 engine disposal 使用嵌套 `try/finally`，失败诊断不会再制造测试资源泄漏。

---

### 3. 主要代码变更

- `backend/packages/harness/deerflow/persistence/agent_channel/sql.py`
  - 新增具名 `RuntimeClaimReconciliation`。
  - `reconcile_runtime_claim()` 接受 expected claim generation 和失败 health，原子返回 exact-token release 与 failure-health 是否仍为当前结果。
  - 提取 `_clear_locked_runtime_lease()`，统一 fenced lease 清除字段转换。
- `backend/packages/harness/deerflow/persistence/agent_channel/__init__.py`
  - 导出具名 reconciliation 结果。
- `backend/app/channels/supervisor.py`
  - ambiguous claim cleanup 使用 expected attempt generation。
  - durable reconciliation 成功后按完整指纹安全发布本地失败 health。
  - 新增 quiescing runtime ownership drain；shutdown 只有在 late ownership 和 `_running` 全部清空后才完成。
- `backend/tests/test_agent_channel_repo.py`
  - 覆盖 exact-token 原子失败投影和 foreign successor 保留。
- `backend/tests/test_feishu_supervisor.py`
  - 覆盖 acknowledgement-lost reload 的 DB/local health 与 peer 隔离。
  - 覆盖 stubborn stop、release transient/permanent failure 和 generation advance。
  - 把既有 stop-failure 用例更新为新的“失败、保留、重试成功”shutdown 契约。
- `backend/tests/test_gateway_lifespan_shutdown.py`
  - 新增真实 Repository + 真实 Supervisor 的 quiescing-owner lifespan 回归。
  - 两处补偿 shutdown 与 engine disposal 改为嵌套清理。
- `backend/README.md`、`backend/CLAUDE.md`
  - 同步 failure-health epoch、foreign-successor fencing、durable fingerprint 和完整 shutdown ownership drain 不变量。

---

### 4. 自动化验证

#### 4.1 TDD 红绿证据

```text
acknowledgement-lost reload（修复前）：
durable health=unknown, local health={}
FAILED: expected durable/local unhealthy

quiescing stop failure（修复前）：
shutdown_complete=True, owner retained, fence held
FAILED: expected shutdown RuntimeError

实现后最小对抗集：
8 passed, 1 warning in 14.93s

关闭路径组合：
5 passed, 1 warning in 12.81s
```

最小对抗集同时覆盖 exact failure epoch、foreign successor、generation advance、stubborn stop、transient/permanent release 和真实 Gateway lifespan。

#### 4.2 Repository + Router + Supervisor + Gateway lifespan 同进程聚合

```text
89 passed, 1 warning in 82.10s
```

首次聚合暴露一个既有 stop-failure 测试仍期望旧的“shutdown 正常返回”契约，已改为断言首次失败、保留 owner、解除故障后重试成功。另一次受载聚合显示 50ms 的第二次重试预算不足以区分 SQLite 调度延迟；失败窗口仍保持 50ms，解除故障后的重试预算调整为 1 秒。最终聚合正常退出，没有 event-loop 或 engine teardown 泄漏。

#### 4.3 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

168 passed, 5 warnings in 45.36s
```

#### 4.4 16 文件 M3 focused Gate（Windows）

```text
445 passed, 9 skipped, 5 failed, 6 warnings in 129.11s
```

本轮 Repository、Router、Supervisor、parser、WebSocket、AIO ownership、secret 和 migration 路径均通过。5 个失败全部位于本轮未修改的 `test_local_sandbox_provider_mounts.py` Windows 平台边界：

- 4 个 POSIX container path reverse mapping / write-read roundtrip 断言；
- 1 个强制调用当前 Windows 环境不存在的 `/bin/sh`。

#### 4.5 完整 backend suite（fail-fast）

```text
322 passed, 1 failed, 7 warnings in 70.83s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

首个失败与第十八至第二十一轮 Review 基线一致，属于本轮未修改的 auth 行为。本报告不把仓库级全绿 Gate 误报为通过。

#### 4.6 静态、格式与编译

```text
ruff check --no-cache <6 个本轮直接相关 Python 文件>: All checks passed!
ruff format --check --no-cache <同 6 个文件>: 6 files already formatted
python -m compileall <3 个本轮生产 Python 文件>: passed
```

---

### 5. 尚未关闭的环境 / 发布 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim commit acknowledgement 丢失、`SELECT ... FOR UPDATE` 串行化、failure-health epoch、foreign successor 和 shutdown retry 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 和 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 平台用例按其独立平台契约处理。
5. `AgentChannelRepository` 的 `BindingKey`、typed row 和职责拆分作为 M3 合并后的独立架构任务处理。

---

### 6. 最终判定

**第二十一轮 Review 的 2 个 P2 已关闭；当前没有已知、仍未修复的第二十一轮 M3 P1/P2。**

ambiguous claim 现在不仅会清除 exact token，还会在同一原子收敛中把启动失败写入正确的新 health epoch，并在完整 durable 指纹仍匹配时同步进程内 health；旧 attempt 不会覆盖 foreign successor。shutdown 也不再把 quiescing stop/release owner 误报为完成：未收敛时会失败、保留 leader fence 和 retry owner，解除故障后同一 Supervisor 可以再次完成。

就第二十一轮代码修复和本地 M3 Gate 而言，可以进入下一轮复审/合并准备；真实 PostgreSQL、双 Feishu App、范围外 auth 全量失败及 Windows 平台项仍是最终生产发布 Gate。

<a id="m3-r22"></a>

## 第 22 轮复审

**状态：** 已复审；第二十一轮 2 个 P2 已关闭，Spec 轴无新 finding；仓库级全绿 Gate 及 2 个 Standards Minor 仍未关闭
**日期：** 2026-07-23

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审对象：固定点之后当前未提交的 backend 工作区；`HEAD` 相对固定点仍无新增 commit
- 实际 diff 命令：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe -- backend`
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和历史临时目录
- Spec 来源：开发计划 M3/F3.1-F3.2/M3 Review Gate、第二十一轮 review/fix，以及 `backend/CLAUDE.md` 的 Published Feishu 运行时不变量；提交消息无 issue 引用

---

### 1. 复审结论

第二十一轮的两项 P2 已完成代码侧关闭：

- ambiguous claim reconciliation 现在返回具名 `RuntimeClaimReconciliation`，在 exact-token 行锁事务中清除 lease、推进 generation，并且只在 expected claim generation 仍属于失败 attempt 时原子投影 `unhealthy`；
- local health 发布前会在 binding lifecycle lock 下重新读取并核对 generation、token、health revision、health 和 detail，foreign successor 或更新 epoch 不会被旧失败覆盖；
- shutdown 在同一个 20 秒总预算内同时 drain late claim/release 与 `_running` 中的 quiescing transport/release owner；
- ownership 未收敛时，shutdown 抛错并保持 `_shutdown_complete=False`、leader fence held；解除故障后同一 Supervisor 可继续完成；
- 第二十一轮指出的 Gateway lifespan 测试清理和 runtime lease 字段重复均已修复；README/CLAUDE 已同步最终契约；
- 89 项聚合、168 项正式五文件 Gate、Ruff、format、compileall 和 diff check 均通过。

**Spec 轴：0 个 finding。** 未发现缺失/部分实现、scope creep 或“看似实现但行为错误”。

**Standards 轴：1 个 Important、2 个 Minor。** Important 是延续的完整 backend suite auth 失败；一个新 Minor 是 Router 测试中仍有 6 处非失败安全的 Supervisor/engine 顺序清理；另一个 Minor 是已登记的 Repository 结构债务。

**第二十一轮代码修复本身：Pass。仓库级 Ready to merge：No。** 当前没有未关闭的 M3 Spec P1/P2，但仓库强制全绿 Gate 仍失败；在该 Gate 关闭前不能声明整体可合并。

---

### 2. 第二十一轮问题关闭状态

| 第二十一轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| P2：ambiguous claim 清 token 后失败 health 仍停留 `unknown` | **已关闭** | exact-token 清除与 failure health 在同一行锁事务收敛；具名结果经完整 durable fingerprint 复核后才发布到本地 health；foreign successor/generation advance 均受保护 |
| P2：shutdown 吞掉 quiescing stop/release 失败并误设 complete | **已关闭** | late claim/release 与全部 quiescing owner 在同一总 deadline 内 drain；未收敛时 complete=false/fence held，后续 shutdown 可重试 |
| Standards Minor：Gateway lifespan 补偿 shutdown 可跳过 engine disposal | **已关闭** | 两处 lifespan 测试均使用嵌套 `try/finally` |
| Standards Minor：runtime lease 清除字段重复 | **已关闭** | `_clear_locked_runtime_lease()` 统一已锁 row 的字段转换，各调用方保留自己的条件与事务边界 |
| Standards Minor：AgentChannelRepository Divergent Change / Data Clumps | **未关闭（已登记）** | 继续作为 M3 合并后的独立架构重构，不在 correctness 修复中扩大范围 |
| Standards Important：完整 suite 未全绿 | **未关闭（延续）** | 本轮 fail-fast 为 `322 passed, 1 failed`，首个失败仍是范围外 auth 用例 |

---

### 3. Spec 轴

#### 3.1 ambiguous claim failure-health epoch：已关闭

**Spec 依据：**

- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L781)：单个 binding start 失败记录 `health=unhealthy`，且不影响 peer
- [开发计划 F3.2 回归要求](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L786)：startup reload 的失败 binding 必须可观测为 unhealthy
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：exact-token reconciliation 必须收敛失败 epoch，同时不得覆盖 foreign successor

**复核结果：**

- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L689) 的 `reconcile_runtime_claim()` 使用 `SELECT ... FOR UPDATE`，只在 exact token 命中时清除 lease；
- `expected_claim_generation` 与实际 claim generation 匹配、binding 仍 active 且无 stop fence 时，清 lease、推进 generation 和 failure health 在同一 commit 完成；
- token 已变化、generation 已推进或 successor 已存在时，不修改 successor token/health；
- reconciliation commit acknowledgement 丢失后的重试可通过 token 已清除、generation 恰好推进一次和 health/detail 指纹识别幂等结果；
- [supervisor.py](../../../backend/app/channels/supervisor.py#L619) 持有 cleanup owner直到 durable reconciliation 和必要的 local publication 完成；
- [supervisor.py](../../../backend/app/channels/supervisor.py#L658) 在 lifecycle lock 内重新读取完整 fingerprint，只有仍匹配才更新 `_health`。

Repository exact-token/foreign-successor 回归和 Supervisor acknowledgement-lost reload/peer 隔离回归均通过。本轮未找到可使旧 attempt 覆盖 successor 或再次丢失 local health 的路径。

#### 3.2 shutdown ownership completion：已关闭

**Spec 依据：**

- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L526)：所有 ownership 未收敛前不得设置 complete 或释放 leader fence；失败后必须允许同一 Supervisor 重试
- [开发计划 F3.2](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md#L748)：单 binding 生命周期失败不能破坏其他 binding 或 Gateway 生命周期契约

**复核结果：**

- [supervisor.py](../../../backend/app/channels/supervisor.py#L714) 会为每个 retained `_RunningChannel` 保证唯一 cleanup retry owner，并在总 deadline 内持续观察；
- [supervisor.py](../../../backend/app/channels/supervisor.py#L2016) 先关闭 admission，再停止已知 runtime，随后依次 drain late claim/release 和 quiescing owner；
- deadline 到期时抛出明确 `RuntimeError`，不执行 lock retirement、fence release 或 `_shutdown_complete=True`；
- 解除 stop/release 故障后，下一次 shutdown 继续沿原 exact token 收敛；
- 只有 `_running` 和 late ownership 全空时才释放 leader fence并设置 complete。

stubborn stop、transient/permanent release、既有 stop-failure 以及真实 Gateway lifespan 回归均锁定了失败、保留与重试成功三个状态。本轮未发现新的 ownership 漏口。

#### 3.3 Spec 轴汇总

```text
缺失或部分实现：0
Scope creep：0
实现错误：0
最严重 Spec finding：无
```

真实 PostgreSQL 和双 Feishu App 仍是 M3 发布 Gate，不属于本轮本地代码 finding，也不能由 SQLite/fake transport 结果替代。

---

### 4. Standards 轴

#### 4.1 Important（延续）：仓库级完整测试 Gate 仍未全绿

[backend/CLAUDE.md](../../../backend/CLAUDE.md#L675) 要求每项 bug fix 带单测、运行完整 suite 且测试通过；[backend/CONTRIBUTING.md](../../../backend/CONTRIBUTING.md#L240) 的 Before Submitting 也要求 `uv run pytest` 全绿。

本轮重新执行完整 backend fail-fast：

```text
FAILED tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
1 failed, 322 passed, 9 warnings in 76.08s
```

失败不属于本轮 M3 diff，但仓库级硬 Gate 仍未满足。因此可以判定第二十一轮 M3 修复通过代码复审，不能判定整个工作区 standards-ready 或 Ready to merge。

#### 4.2 Minor / Duplicated Code：Router 测试仍有多处非失败安全的资源清理

**相关文件：** [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py#L411)

第二十一轮已修复 slow-writer fixture 和两处 Gateway lifespan 清理，但 Router 文件中仍有 6 处重复：

```python
await supervisor.shutdown()
await engine.dispose()
```

对应当前行号为 `411-412`、`462-463`、`524-525`、`581-582`、`659-660`、`719-720`。这些调用不在覆盖整个测试主体的 `finally` 中：前置断言失败时两项清理都不执行；新 shutdown 契约抛错时 engine disposal 也会跳过。失败复现可能因此遗留 scanner/runtime task、数据库连接或 event-loop 资源，掩盖原始断言并污染同进程聚合。

建议把 Router 的 engine/repository/Supervisor 生命周期收敛到 async fixture，或至少统一使用覆盖完整测试主体的外层 `try/finally`，并在其中嵌套 shutdown/dispose。该项属于测试可靠性与 Duplicated Code smell，不影响本轮生产 Spec 判定。

#### 4.3 Minor（延续）：AgentChannelRepository 仍有 Divergent Change / Data Clumps / Primitive Obsession

[sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L59) 已超过一千行并包含约 40 个方法，继续混合 secret ingest、runtime lease/health、credential rotation、cleanup 与 delete 职责。`dict[str, Any]` row 以及 binding/owner/token/generation 参数也持续成组跨方法传播。

第二十一轮使用具名 `RuntimeClaimReconciliation` 和私有 lease helper 是局部改善，但没有关闭整体 Divergent Change、Data Clumps 与 Primitive Obsession。建议 M3 合并后独立引入 `BindingKey`、typed row/result，并按 runtime/secret/delete 职责拆分仓储；不建议在当前 fencing 修复中混入大范围迁移。

README/CLAUDE 已同步最终不变量，未发现 harness → app 反向依赖或其他新的 hard violation。

#### 4.4 Standards 轴汇总

```text
Important：1（完整 suite Gate，延续）
Minor：2（Router 测试清理；Repository 结构债务）
最严重 Standards finding：完整 backend suite 未全绿
```

---

### 5. 验证记录

#### 5.1 Repository + Router + Supervisor + Gateway lifespan 聚合

```text
89 passed, 2 warnings in 83.91s
```

命令正常退出，没有 event-loop 或 engine teardown 挂起。第二十一轮新增的 failure-health、foreign successor、quiescing stop/release 和真实 lifespan 回归均通过。

#### 5.2 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

168 passed, 6 warnings in 54.52s
```

#### 5.3 完整 backend suite（fail-fast）

```text
1 failed, 322 passed, 9 warnings in 76.08s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

#### 5.4 静态、格式、编译与差异检查

```text
ruff check --no-cache <6 个第二十一轮直接相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 6 个文件>
6 files already formatted

python -m compileall <3 个生产 Python 文件>
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

pytest 仍提示当前 Windows 账户不能写既有 `.pytest_cache`，但聚合、正式 Gate 和完整 fail-fast 均实际执行；完整 suite 的 exit code 1 来自已列明的 auth 断言。

---

### 6. 尚未关闭的环境 / 发布 Gate

1. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim commit acknowledgement 丢失、row-lock failure-health epoch、foreign successor 和 shutdown retry 的真实事务语义。
2. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 和 attachment recovery。
3. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
4. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`；Windows LocalSandbox 平台项继续按独立平台契约处理。
5. 在合并后的独立架构任务中拆分 `AgentChannelRepository`，不要把该迁移混入当前 fencing correctness 修复。

---

### 7. 最终判定

第二十一轮的 failure-health epoch 与 shutdown ownership 两个 P2 已正确关闭：代码、聚合回归、正式五文件和静态 Gate 均通过，Spec 轴没有新的 actionable finding。

Standards 轴仍有 1 个延续 Important 和 2 个 Minor。Router 测试清理与 Repository 结构债务不改变生产 correctness 判定，但完整 backend suite 未全绿是仓库明确的合并硬 Gate。

**第二十一轮 M3 修复代码复审：Pass。**
**仓库级 Ready to merge：No。** 在 auth 全量失败关闭并完成 PostgreSQL/双 Feishu App 发布验证前，不应把本轮代码复审通过解释为整个 M3 已完成生产验收。

<a id="m3-r22-fix"></a>

## 第 22 轮修复报告

**日期：** 2026-07-23

**关联 Review：** [2026-07-23-m3-feishu-channel-partial-code-twenty-second-review.md](#m3-r22)

**开发计划：** [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**分支：** `codex/m3-feishu-supervisor`

**固定点：** `044fa17489b1d064286b97ea88dee65ed08060fe`

**状态：** 第二十二轮 Spec 轴没有新的 finding；本轮指出的 Router 测试资源清理 Minor 已修复并完成回归。当前没有已知、仍未修复的第二十二轮 M3 P1/P2。完整 backend suite 的范围外 auth 失败和 `AgentChannelRepository` 结构债务仍是未关闭 Gate。

---

### 1. 修复结论

| Finding | 结果 | 修复 | 回归证据 |
|---|---|---|---|
| Standards Minor：Router 中 6 个测试使用裸 `await supervisor.shutdown()` 后顺序执行 `await engine.dispose()`，断言或 shutdown 失败会跳过资源清理 | 已修复 | 新增 `_RouterTestResources` 与 `router_test_resources` async fixture。每个 engine 在创建时立即登记，每个 Supervisor 在实例化时立即登记；fixture teardown 覆盖完整测试主体，并用嵌套 `try/finally` 保证 shutdown 抛错时仍执行 engine disposal。6 个用例全部迁移并移除顺序清理。 | 新增 shutdown 失败仍 dispose 的直接回归；迁移用例 7 项通过，Router 文件 9 项全绿，四文件同进程聚合 90 项通过。多行静态检索确认不再存在不安全的裸顺序。 |
| Standards Important：完整 backend suite 未全绿 | 未关闭，范围外基线 | 未修改 auth 路径。 | fail-fast 为 `323 passed, 1 failed`；首个失败仍是 `test_csrf_does_not_exempt_old_login_path`。 |
| Standards Minor：`AgentChannelRepository` Divergent Change / Data Clumps / Primitive Obsession | 已登记，未混改 | 本轮没有生产 Spec finding，不在测试可靠性修复中引入仓储大迁移。`BindingKey`、typed row/result 和职责拆分继续作为 M3 合并后的独立任务。 | 避免扩大 fencing correctness 变更面。 |

---

### 2. 测试资源生命周期不变量

#### 2.1 资源从创建时开始受 fixture 管理

- 数据库 engine 创建后立即通过 `own_engine()` 登记，后续 schema、session、route setup 或断言失败都不会绕过 fixture teardown。
- Supervisor 创建后立即通过 `own_supervisor()` 登记，测试主体不再负责尾部顺序清理。
- pytest-asyncio fixture 的 teardown 覆盖完整测试调用，因此 HTTP 断言、Repository 断言或辅助恢复步骤抛错后仍会进入资源回收。

#### 2.2 shutdown 失败不能跳过数据库回收

- `_RouterTestResources.close()` 首先尝试 `FeishuSupervisor.shutdown()`。
- engine disposal 位于 `finally`，因此 unresolved runtime ownership 导致 shutdown 抛错时，数据库连接池仍会释放。
- shutdown 原始异常继续传播，不会把未收敛 ownership 伪装成成功。
- 直接回归记录调用顺序为 `shutdown → dispose`，并断言 shutdown 异常仍对测试可见。

#### 2.3 同进程聚合保持确定性

- Router module 继续在模块边界停止 process-owned attachment scanner。
- slow-writer 用例原有的 barrier release、request task join 和嵌套清理保持不变。
- 其余 6 个 Router 用例不再依赖正常走到测试函数末尾，因此失败复现不会遗留 engine、Supervisor task 或跨 event-loop 状态。

---

### 3. 主要代码变更

- `backend/tests/test_agent_channels_router.py`
  - 新增统一 `_RouterTestResources` owner 和 pytest-asyncio fixture。
  - 新增 Supervisor shutdown 失败时 engine 仍 dispose 的回归测试。
  - 将第二十二轮指出的 6 个 Router 用例迁移到 fixture，并删除裸顺序清理。
- `backend/README.md`
  - 明确 Router engine/Supervisor 从创建时登记，并由 fixture 执行失败安全 teardown。
- `backend/CLAUDE.md`
  - 同步 Router 聚合测试的 async resource ownership 与嵌套清理契约。

本轮没有修改生产 runtime、Repository、Router endpoint 或数据库 schema。

---

### 4. 自动化验证

#### 4.1 红绿证据

修复前静态审计在 Router 文件中确认 6 处不安全顺序：

```text
411-412
462-463
524-525
581-582
659-660
719-720
```

修复后：

```text
shutdown 失败仍 dispose + 6 个迁移用例：
7 passed, 1 warning in 12.91s

Router 文件全量：
9 passed, 1 warning in 13.76s

裸 shutdown/dispose 多行检索：0 处
```

#### 4.2 Repository + Router + Supervisor + Gateway lifespan 聚合

```text
90 passed, 1 warning in 87.01s
```

命令正常退出，没有 scanner、event-loop、Supervisor task 或 engine teardown 挂起。

#### 4.3 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

168 passed, 5 warnings in 67.95s
```

#### 4.4 完整 backend suite（fail-fast）

```text
323 passed, 1 failed, 7 warnings in 91.96s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

新增 Router cleanup 回归在 auth 失败之前通过。首个失败与前轮 Review 基线一致，属于本轮未修改的 auth 行为；本报告不把仓库级全绿 Gate 误报为通过。

#### 4.5 静态、格式、编译与差异检查

```text
ruff check --no-cache tests/test_agent_channels_router.py: All checks passed!
ruff format --check --no-cache tests/test_agent_channels_router.py: 1 file already formatted
PYTHONPYCACHEPREFIX=<workspace temp> python -m compileall tests/test_agent_channels_router.py: passed
```

默认 `tests/__pycache__` 在当前 Windows 账户下不可写，因此 compileall 使用工作区临时 pycache 路径；编译本身正常通过。

---

### 5. 尚未关闭的环境 / 发布 Gate

1. 由 auth 所有者关闭 `test_csrf_does_not_exempt_old_login_path`，使仓库完整 backend suite 全绿。
2. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，继续验证 claim reconciliation、failure-health epoch 和 shutdown retry 的真实事务语义。
3. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 和 attachment recovery。
4. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
5. `AgentChannelRepository` 的 `BindingKey`、typed row/result 和 runtime/secret/delete 职责拆分作为 M3 合并后的独立架构任务处理。

---

### 6. 最终判定

**第二十二轮指出的 Router 测试资源清理 Minor 已关闭；当前没有已知、仍未修复的第二十二轮 M3 P1/P2。**

6 个 Router 用例现在从 engine/Supervisor 创建时就由统一 async fixture 接管。测试主体断言失败会进入 teardown，Supervisor shutdown 抛出 unresolved ownership 时也不会跳过 engine disposal；原始 shutdown 错误仍会传播，避免掩盖真实 fencing 问题。

第二十二轮 M3 代码修复可以进入下一轮复审。仓库级 Ready to merge 仍为 **No**：必须先关闭范围外 auth 全量失败，并完成 PostgreSQL、真实双 Feishu App 等发布 Gate。

<a id="m3-r23"></a>

## 第 23 轮复审

**状态：** 已复审；第二十二轮 Router 资源清理问题已关闭，Spec 轴无新 finding；仓库级完整测试 Gate、聚合测试稳定性及 2 个 Standards Minor 仍未关闭
**日期：** 2026-07-23

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- `HEAD` 相对固定点没有新增 commit；复审对象仍是固定点之后当前未提交的 backend 工作区
- 实际 diff：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe -- backend`
- 本轮重点：第二十二轮指出的 6 处 Router 测试资源清理，以及修复中新引入的 `_RouterTestResources` / `router_test_resources`
- Spec 来源：开发计划 M3/F3.1-F3.2/M3 Review Gate、设计文档及 `backend/CLAUDE.md` Published Feishu 运行时不变量
- Standards 来源：`backend/AGENTS.md`、`backend/CLAUDE.md`、`backend/CONTRIBUTING.md` 与 code-review smell baseline
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和历史临时目录

---

### 1. 复审结论

第二十二轮指出的 6 处 Router 顺序清理已实质关闭：

- engine 在创建时立即交给 `router_test_resources.own_engine()`；
- Supervisor 在创建时立即交给 `router_test_resources.own_supervisor()`；
- fixture teardown 覆盖完整测试主体，断言或 route setup 失败不会绕过清理；
- `close()` 使用 `try/finally`，Supervisor shutdown 抛错时仍会执行 engine disposal；
- 旧的 6 处裸 `shutdown → dispose` 已全部移除；
- 新增直接回归锁定了 shutdown 失败时仍调用 dispose 的基本行为。

**Spec 轴：0 个 finding。** 未发现缺失/部分实现、scope creep 或看似实现但行为错误。

**Standards 轴：2 个 Important、2 个 Minor。**

1. 完整 backend suite 仍因范围外 auth 用例失败，仓库强制全绿 Gate 未关闭。
2. 本轮首次运行四文件聚合和正式五文件 Gate 时分别出现 SQLite 锁竞争与 Windows cursor replace 竞争；隔离及重跑均恢复全绿，说明 Gate 存在可观测的非确定性。
3. `_RouterTestResources.close()` 在 shutdown 与 dispose 同时失败时会由 dispose 异常覆盖更关键的 shutdown/ownership 异常，新增测试没有覆盖双失败。
4. `AgentChannelRepository` 与 `FeishuSupervisor` 继续承载过多职责，属于已登记的结构债务。

**第二十二轮针对性修复：Pass。仓库级 Ready to merge：No。** 原 Router finding 已关闭，但完整 suite 与聚合稳定性仍不满足仓库 Gate。

---

### 2. 第二十二轮问题关闭状态

| 第二十二轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| Standards Minor：Router 6 个测试的顺序清理不具备失败安全性 | **已关闭** | 6 个用例从资源创建起交给统一 async fixture；测试主体失败仍 teardown，shutdown 失败仍尝试 dispose |
| Standards Important：完整 backend suite 未全绿 | **未关闭（延续）** | fail-fast 仍为 `323 passed, 1 failed`，失败仍是 `test_csrf_does_not_exempt_old_login_path` |
| Standards Minor：`AgentChannelRepository` Divergent Change / Data Clumps / Primitive Obsession | **未关闭（已登记）** | 未在测试资源修复中混入生产仓储迁移，继续作为独立架构任务 |

---

### 3. Spec 轴

#### 3.1 Router fixture 不改变 M3 生产契约

[test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py#L108) 的新增内容只管理测试侧 engine/Supervisor 生命周期，没有修改生产 runtime、Repository、owner API、SecretStore 或数据库 schema。

6 个迁移用例保留了原有业务断言，fixture 只取代测试尾部清理。Router 全文件、四文件聚合重跑和正式五文件重跑均通过，未发现资源 fixture 改变绑定创建、凭据探活、生命周期、crash recovery 或 delete fencing 行为。

#### 3.2 M3 契约抽查

对开发计划 F3.1/F3.2 及 `backend/CLAUDE.md` Published Feishu 不变量抽查结果：

- 密钥仍只通过 SecretStore opaque ref 持久化；
- owner API 仍不回显明文凭据；
- 单 binding 生命周期继续与 peer 隔离；
- runtime claim、health epoch、quiescing ownership 和 shutdown fence 契约未被本轮测试修复改动；
- harness → app 依赖方向没有新增逆向导入。

#### 3.3 Spec 轴汇总

```text
缺失或部分实现：0
Scope creep：0
实现错误：0
最严重 Spec finding：无
```

真实 PostgreSQL 与双 Feishu App 仍是发布 Gate，不能由 SQLite/fake transport 结果替代，但不计为本轮代码 finding。

---

### 4. Standards 轴

#### 4.1 Important（延续）：完整 backend suite 仍未全绿

`backend/CLAUDE.md` 的 TDD 规则要求完整测试通过后功能才算完成；`backend/CONTRIBUTING.md` 的 Before Submitting 同样要求 `uv run pytest` 全绿。

本轮完整 backend fail-fast：

```text
FAILED tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
1 failed, 323 passed, 7 warnings in 95.24s
```

该失败不属于本轮 M3 diff，但它仍是仓库级硬 Gate。第二十二轮 Router 修复通过不能替代完整 suite 全绿。

#### 4.2 Important：M3 聚合 Gate 存在可观测的非确定性

本轮首次执行四文件同进程聚合时：

```text
FAILED tests/test_feishu_supervisor.py::test_stop_failure_preserves_active_runtime_and_status
sqlite3.OperationalError: database is locked
1 failed, 89 passed, 1 warning in 101.88s
```

[test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L1747) 把 lease heartbeat 压到 `0.01s`、shutdown budget 压到 `0.05s`，随后在 quiescing cleanup retry 仍并发写库时直接调用 runtime health callback。此次 health commit 与后台 cleanup transaction 发生 SQLite 锁竞争。该用例隔离运行 3 次均通过，四文件聚合重跑为 `90 passed`，因此是时序相关 flake，而非稳定功能失败。

本轮首次执行正式五文件 Gate 时：

```text
FAILED test_global_cleanup_discovery_cursor_reaches_slow_directory_tail
FAILED test_cleanup_discovery_reaches_normal_job_after_ten_hung_paths
PermissionError: [WinError 5] ... .discovery-cursor-global.<uuid>.tmp
  -> .discovery-cursor-global
2 failed, 166 passed, 5 warnings in 66.96s
```

[feishu.py](../../../backend/app/channels/feishu.py#L681) 使用临时文件 `replace()` 推进 discovery cursor；本轮 Windows 聚合运行曾在该原子替换处失败。两个用例隔离重跑均通过，正式五文件重跑为 `168 passed`。

两组失败都不证明新的生产 Spec 缺陷，但它们证明当前 Gate 不是确定性全绿。建议：

- Supervisor stop-failure 回归改用明确 barrier 暂停 cleanup retry 的写事务，再触发 health projection，避免用 10ms/50ms 常量制造未受控竞争；
- cursor 写入抽取可单测的原子 helper，并在 Windows 对共享/扫描器短暂占用使用 deadline 内有界重试，或在测试中显式收敛 process-owned scanner 后再检查 cursor 公平性；
- 保留“首次失败 + 隔离结果 + 聚合重跑”记录，不能只报告最后一次绿跑。

#### 4.3 Minor：shutdown 与 dispose 双失败时会覆盖原 ownership 异常

**相关文件：** [test_agent_channels_router.py](../../../backend/tests/test_agent_channels_router.py#L123)

当前实现：

```python
try:
    await self.supervisor.shutdown()
finally:
    await self.engine.dispose()
```

它正确保证了 dispose 一定被尝试；但如果 shutdown 与 dispose 都抛错，Python 最终向 pytest 暴露的是 dispose 异常，关键的 unresolved runtime ownership 只留在 exception context。第二十二轮修复报告声称“shutdown 原始异常继续传播”，而 [新增回归](../../../backend/tests/test_agent_channels_router.py#L145) 只覆盖 shutdown 失败、dispose 成功，没有锁定双失败语义。

建议捕获两个异常并使用 `ExceptionGroup` 或等价聚合，至少保证 shutdown/ownership 错误不会被数据库清理错误覆盖；增加 shutdown + dispose 同时失败的直接回归。这是测试诊断可靠性问题，不影响生产 M3 Spec 判定。

#### 4.4 Minor（判断项）：Repository 与 Supervisor 继续存在 Divergent Change

- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L59) 约 1015 行，继续混合 secret ingest、runtime lease/health、credential rotation、cleanup 与 delete，并反复传播 binding/owner/token/generation 参数组，属于 **Divergent Change / Data Clumps / Primitive Obsession**。
- [supervisor.py](../../../backend/app/channels/supervisor.py#L293) 约 2069 行，同时承担 runtime、health、secret cleanup、janitor、delete 与 shutdown ownership，属于 **Divergent Change** 判断项。

建议在 M3 correctness 合并后独立引入 typed binding/runtime key/result，并按 runtime lifecycle、health projection、secret/delete cleanup 拆分；不要把大范围重构混入当前 fencing 修复。

#### 4.5 Standards 轴汇总

```text
Important：2（完整 suite Gate；聚合测试非确定性）
Minor：2（双失败异常覆盖；Repository/Supervisor 结构债务）
最严重 Standards finding：仓库完整 suite 与聚合稳定性 Gate 均未关闭
```

---

### 5. 验证记录

#### 5.1 Router 全文件

```text
9 passed, 1 warning in 14.86s
```

旧的 6 处裸 `await supervisor.shutdown()` 后紧跟 `await engine.dispose()` 的多行检索为 0。

#### 5.2 Repository + Router + Supervisor + Gateway lifespan 聚合

首次：

```text
1 failed, 89 passed, 1 warning in 101.88s
failed: test_stop_failure_preserves_active_runtime_and_status
```

失败用例隔离重复：

```text
3/3 passed
```

聚合重跑：

```text
90 passed, 1 warning in 93.14s
```

#### 5.3 正式五文件 M3 Gate

首次：

```text
2 failed, 166 passed, 5 warnings in 66.96s
failed: 2 个 cleanup discovery cursor Windows replace 用例
```

失败用例隔离重跑：

```text
2 passed, 1 warning in 3.20s
```

正式 Gate 重跑：

```text
168 passed, 5 warnings in 56.41s
```

#### 5.4 完整 backend suite（fail-fast）

```text
1 failed, 323 passed, 7 warnings in 95.24s
failed: tests/test_auth_type_system.py::test_csrf_does_not_exempt_old_login_path
```

#### 5.5 静态、格式、编译与差异检查

```text
ruff check --no-cache tests/test_agent_channels_router.py
All checks passed!

ruff format --check --no-cache tests/test_agent_channels_router.py
1 file already formatted

python -m compileall tests/test_agent_channels_router.py
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

---

### 6. 尚未关闭的环境 / 发布 Gate

1. 关闭 `test_csrf_does_not_exempt_old_login_path`，使完整 backend suite 全绿。
2. 将 Supervisor SQLite 并发回归和 Windows discovery cursor 回归改成确定性 Gate，并在同进程聚合中重复验证。
3. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim reconciliation、failure-health epoch 与 shutdown retry 的真实事务语义。
4. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
5. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
6. Repository/Supervisor 职责拆分作为合并后的独立架构任务处理。

---

### 7. 最终判定

第二十二轮指出的 Router 资源清理问题已关闭：6 个用例从资源创建起由统一 async fixture 管理，测试主体失败会进入 teardown，Supervisor shutdown 失败不会跳过 engine disposal。Spec 轴没有新的 actionable finding。

Standards 轴仍有 2 个 Important 与 2 个 Minor。尤其是本轮在真实执行中分别观察到 SQLite lock 与 Windows cursor replace 的首次聚合失败，即使隔离及重跑恢复全绿，也不能把当前 Gate 描述为确定性通过。

**第二十二轮针对性修复：Pass。**
**仓库级 Ready to merge：No。** 在 auth 全量失败、M3 聚合非确定性及发布环境 Gate 关闭前，不应声明整个工作区已满足合并条件。

<a id="m3-r23-fix"></a>

## 第 23 轮修复报告

**日期：** 2026-07-23
**基线：** `044fa17489b1d064286b97ea88dee65ed08060fe`
**对应 Review：** `2026-07-23-m3-feishu-channel-partial-code-twenty-third-review.md`

### 1. 结论

第二十三轮 Review 的三个可执行代码/测试问题已经修复：

1. Supervisor stop-failure 回归不再依赖 SQLite 写事务的毫秒级竞速；
2. discovery cursor 在 Windows 原子替换遇到瞬时 sharing violation 时会在 deadline 内有界重试；
3. Router 测试资源 teardown 在 Supervisor shutdown 与 engine disposal 同时失败时会保留两个异常。

Review 记录的统一登录 auth 首失败也已关闭。`/api/v1/auth/login` 是当前真实存在的统一首次登录路由，不是已移除的旧路径；测试已改为断言其 public/CSRF-exempt 契约，并与认证中间件现有行为对齐。

本轮 M3 Spec 轴没有新增 P1/P2，第二十三轮指出的聚合不确定性和双失败异常覆盖均已关闭。完整 backend suite 在当前 Windows 账户上仍不能判定全绿：auth 失败之后的首个失败是长期记录的符号链接权限限制 `WinError 1314`，发生在测试 setup，尚未进入业务代码；不使用 fail-fast 的运行还显示了其他失败标记，但在 10 分钟命令上限前没有生成可归因的最终列表。因此仓库级 Ready to merge 仍为 **No**，不能把本轮聚焦 Gate 全绿表述成所有仓库或发布 Gate 已关闭。

---

### 2. Review finding 处理结果

| Finding | 状态 | 修复 | 验证 |
|---|---|---|---|
| Standards Important：完整 suite 首先失败于 `test_csrf_does_not_exempt_old_login_path` | auth 首失败已关闭；完整仓库 Gate 仍受平台基线阻塞 | 核对真实 Router、CSRF middleware 与 Auth middleware 后，确认 `/api/v1/auth/login` 是统一首次登录入口。将陈旧的“旧路径不得豁免”测试改为统一登录必须免 CSRF。没有移除生产豁免。 | auth 两文件 `98 passed`；完整 fail-fast 越过 auth，达到 `409 passed, 3 skipped` 后才在 Windows symlink setup 失败。 |
| Standards Important：Supervisor/SQLite 聚合非确定性 | 已关闭 | stop-failure 用例用两个 `asyncio.Event` 明确阻塞 cleanup retry，并验证 runtime health callback 在 lifecycle lock 后等待；释放屏障后再断言 health 与 shutdown retry。测试不再靠 10ms heartbeat 与 50ms shutdown 自然碰撞。 | 修改后的用例连续 `3/3 passed`；四文件同进程聚合 `91 passed`。 |
| Standards Important：Windows discovery cursor replace 首轮偶发 `PermissionError` | 已关闭 | 新增 `_replace_cleanup_state_with_deadline()`；只对瞬时 `PermissionError` 重试，同时受调用方逻辑 deadline 与真实 monotonic wall deadline 双重限制，成功后仍保持临时文件到 cursor 的原子替换。 | 新回归先复现直接失败，再验证前两次 `PermissionError`、第三次成功；正式五文件 Gate `169 passed`。 |
| Standards Minor：Router teardown 双失败时 dispose 异常覆盖 shutdown ownership 异常 | 已关闭 | fixture teardown 始终尝试 shutdown 和 dispose；单失败保持原异常，双失败用 grouped exception 同时暴露 shutdown 与 dispose 两个 cause，并保持顺序。 | 新双失败回归与原单失败回归合计 `2 passed`；Router 随四文件聚合通过。 |
| Standards Minor：Repository/Supervisor 结构债务 | 已登记，未混改 | 本轮只处理 correctness 与测试确定性，没有在 fencing 收敛修复中引入 `BindingKey`、typed row/result 或 Repository 大拆分。 | 作为 M3 correctness 合并后的独立架构任务继续跟踪。 |

---

### 3. 关键不变量

#### 3.1 Supervisor 测试必须控制并发顺序

- 第一次 `stop_binding()` 失败后，cleanup retry 进入 `channel.stop()` 并由 barrier 明确暂停。
- runtime health callback 在 cleanup retry 持有 lifecycle lock 时启动，测试先确认 callback 尚未完成。
- 释放 barrier 后 cleanup retry 与 callback 按受控顺序收敛。
- 首次 shutdown 仍验证 unresolved ownership 不会被伪装成成功；解除 stop 故障后，同一 Supervisor 可重试 shutdown 并完成。
- `finally` 始终释放 barrier、排空 health task 并恢复可清理状态，断言失败也不会遗留后台 owner。

#### 3.2 Cursor 原子替换必须有界

- discovery progress 仍先写入唯一临时文件，再用 `Path.replace()` 原子发布到 `.discovery-cursor-global`。
- Windows antivirus/indexer/其他短暂文件句柄导致的 `PermissionError` 可以重试。
- 重试时间不能超过扫描逻辑 deadline；即使测试注入的逻辑 clock 不推进，也会受到真实 monotonic wall deadline 限制。
- deadline 耗尽继续抛出原始 `PermissionError`，不会把 cursor 未落盘误报成扫描成功。
- `finally` 继续删除未发布的临时文件。

#### 3.3 Router teardown 不能丢失任一失败

- 只有 shutdown 失败时，engine 仍会 dispose，原 shutdown 异常继续传播。
- 只有 dispose 失败时，dispose 异常继续传播。
- 两者都失败时，pytest 同时看到 runtime ownership failure 与 database disposal failure；后一个异常不再覆盖前一个异常。

#### 3.4 统一登录是首次请求入口

- `POST /api/v1/auth/login` 是当前 Router 的统一登录入口。
- `POST /api/v1/auth/login/local` 是显式 local-provider 入口。
- 登录前不存在认证会话或 CSRF token，因此两个入口及 trailing-slash 形式必须保持 public/CSRF-exempt。

---

### 4. 代码与文档变更

- `backend/app/channels/feishu.py`
  - 新增 deadline-bound cursor replace helper；
  - discovery cursor 发布改用有界 Windows sharing-violation retry。
- `backend/tests/test_feishu_parser.py`
  - 新增 transient Windows cursor replace contention 回归。
- `backend/tests/test_feishu_supervisor.py`
  - stop-failure/health callback 用例改用显式 cleanup retry barrier。
- `backend/tests/test_agent_channels_router.py`
  - Router fixture teardown 改为保留单失败、聚合双失败；
  - 新增 shutdown + dispose 双失败回归。
- `backend/tests/test_auth_type_system.py`
  - 删除与真实统一登录路由矛盾的旧断言，锁定统一入口免 CSRF 契约。
- `backend/README.md`
  - 记录统一登录、cursor replace deadline 与双失败 teardown 契约。
- `backend/CLAUDE.md`
  - 同步开发约束与聚合测试确定性要求。

---

### 5. 自动化验证

#### 5.1 红绿证据

```text
Router 双失败（修复前）：
最终只暴露 OSError("database disposal failed")，shutdown ownership error 被覆盖

Router 单失败 + 双失败（修复后）：
2 passed, 1 warning in 3.58s

Cursor transient replace（修复前）：
Path.replace() 第一次 PermissionError 直接逃逸

Cursor transient replace + 既有 slow-tail / hung-path（修复后）：
3 passed, 1 warning in 3.80s

上述 cursor 三用例重复：
3/3 轮通过（每轮 3 passed）

Supervisor 显式屏障用例：
3/3 passed
```

#### 5.2 Auth 契约

```text
tests/test_auth_type_system.py
tests/test_auth_middleware.py

98 passed, 5 warnings in 40.93s
```

#### 5.3 Repository + Router + Supervisor + Gateway lifespan 聚合

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py
tests/test_gateway_lifespan_shutdown.py

91 passed, 1 warning in 83.76s
```

没有再次出现 `sqlite3.OperationalError: database is locked`，也没有 event-loop、Supervisor owner 或 engine teardown 挂起。

#### 5.4 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

169 passed, 5 warnings in 67.04s
```

两个原先首轮偶发失败的 discovery cursor 用例与新增 transient replace 回归均通过。

#### 5.5 完整 backend suite

不使用 fail-fast 的完整运行在 10 分钟命令上限内达到 96%，运行中出现了多组失败标记，但进程超时前没有生成最终 node id/traceback 汇总，因此既不作为“通过”证据，也不对未归因失败作已修复声明。随后使用 fail-fast 精确定位当前第一个失败：

```text
409 passed, 3 skipped, 1 failed, 10 warnings in 112.38s

failed:
tests/test_channel_file_attachments.py::
  TestInboundFileIngestion::
  test_rejects_preexisting_symlink_destination

setup error:
OSError: [WinError 1314] 客户端没有所需的特权
```

该失败发生在 `Path.symlink_to()` 创建测试夹具时，未执行到附件业务代码；同类限制已在既有 M1/M3 报告中持续记录。它证明 auth 首失败已经关闭，但也证明当前 Windows 账户不能为仓库完整 suite 提供全绿证据。96% 运行中的其他失败仍需在允许完整执行并输出最终 summary 的环境中分类，不能仅凭第一个 symlink 失败推断它们全部属于同一原因。

#### 5.6 静态、格式与编译

```text
ruff check（5 个本轮 Python 文件）：
All checks passed!

ruff format --check（5 个本轮 Python 文件）：
5 files already formatted

compileall（5 个本轮 Python 文件）：
passed
```

---

### 6. 尚未关闭的环境 / 发布 Gate

1. 在具备 symlink 权限的 Windows 环境或 Linux CI 运行完整 backend suite，取得未超时的最终 failure summary，并逐项关闭或登记当前平台测试基线。
2. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim reconciliation、failure-health epoch、shutdown retry 和 row-lock 事务语义。
3. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
4. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
5. 将 Repository/Supervisor typed key/result 与职责拆分作为 M3 correctness 合并后的独立架构任务处理。

---

### 7. 最终判定

**第二十三轮 Review 的可执行问题已经全部修复；当前没有已知、仍未修复的第二十三轮 M3 P1/P2。**

Supervisor 与 cursor 聚合失败已有确定性机制和回归覆盖，Router teardown 不再丢失 shutdown ownership 错误，统一登录测试也已与真实 API 契约一致。聚焦 Gate、四文件聚合和正式五文件 Gate 均全绿。

**仓库级 Ready to merge：No。** 已确认本轮 auth 与 M3 聚合问题不再是首个阻塞；当前至少仍有 Windows symlink 权限、完整 suite 未归因失败列表，以及真实 PostgreSQL、双 Feishu App 等发布环境 Gate。在这些 Gate 完成前，不应声明整个 M3 已达到无条件生产发布状态。

<a id="m3-r24"></a>

## 第 24 轮复审

**状态：** 已复审；第二十三轮 Supervisor、Router 与 auth 修复已关闭，cursor retry 仍有 1 个 P2 deadline 边界错误；仓库完整测试与发布 Gate 未关闭
**日期：** 2026-07-23

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`044fa17489b1d064286b97ea88dee65ed08060fe`
- `HEAD` 相对固定点仍无新增 commit；复审对象是固定点之后当前未提交的 backend 工作区
- 实际 diff：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe -- backend`
- 本轮重点：第二十三轮指出的 Supervisor/SQLite race、Windows cursor replace、Router teardown 双失败与 auth 首失败
- Spec 来源：开发计划 M3/F3.1-F3.2/M3 Review Gate、设计文档及 `backend/CLAUDE.md` Published Feishu 不变量
- Standards 来源：`backend/AGENTS.md`、`backend/CLAUDE.md`、`backend/CONTRIBUTING.md` 与 code-review smell baseline
- 排除：无关的 `config.yaml`、frontend、图片、旧 review 文档和历史临时目录

---

### 1. 复审结论

第二十三轮的四组针对性处理结果：

- **Supervisor/SQLite 聚合不稳定：已关闭。** stop-failure 回归使用明确 barrier 控制 cleanup retry 与 health callback 顺序，`finally` 释放屏障并重试 shutdown；四文件聚合本轮一次通过。
- **Router teardown 双失败：已关闭。** shutdown 与 dispose 都失败时通过 grouped exception 同时保留两个 cause，单失败仍原样传播。
- **auth 首失败：已关闭。** `/api/v1/auth/login` 是生产代码中真实存在的统一首次登录入口，AuthMiddleware 与 CSRFMiddleware 本来就把它列为 exact public/exempt path；修改测试是在纠正陈旧断言，不是删除安全边界。
- **Windows cursor replace：部分关闭。** transient `PermissionError` 已有有界 retry 和成功路径回归，但 helper 在第一次或下一次 `replace()` 前不重新检查 deadline，仍可在预算耗尽后发布 durable cursor。

**Spec 轴：1 个 P2。** `_replace_cleanup_state_with_deadline()` 允许 deadline 之后的 late cursor publication。

**Standards 轴：1 个 Important、2 个 Minor。**

1. 完整 backend suite 仍未全绿，当前本机首先被 Windows symlink privilege 阻塞。
2. cursor helper 缺少 deadline 已过及 wall-deadline 耗尽的负向回归。
3. `feishu.py`、`supervisor.py` 与 `AgentChannelRepository` 的结构债务继续登记。

**第二十三轮修复：Partial Pass。仓库级 Ready to merge：No。** 必须先关闭 cursor deadline P2；完整 suite、PostgreSQL 与真实双 Feishu App Gate 仍需完成。

---

### 2. 第二十三轮问题关闭状态

| 第二十三轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| Important：Supervisor stop-failure 回归出现 SQLite lock race | **已关闭** | 显式 barrier 控制 cleanup retry/health callback 顺序；直接回归及 91 项聚合通过 |
| Important：Windows discovery cursor replace 偶发 `PermissionError` | **部分关闭** | transient retry 成功路径通过，但 deadline 前置/重试边界仍错误，详见 Spec P2 |
| Minor：Router shutdown + dispose 双失败时覆盖 ownership 异常 | **已关闭** | `BaseExceptionGroup` 同时保留两个异常；单失败保持原类型 |
| Important：完整 suite 首先失败于陈旧 auth 断言 | **auth 首失败已关闭；完整 Gate 未关闭** | 生产统一登录路由与 middleware 契约证明测试原断言错误；auth 两文件 98 项通过；完整 suite 继续运行到 symlink 权限失败 |
| Minor：Repository/Supervisor 结构债务 | **未关闭（已登记）** | 未在 correctness 修复中混入职责拆分 |

---

### 3. Spec 轴

#### 3.1 P2：cursor helper 仍可能在 deadline 到期后成功发布

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L80)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L948)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L534)

`backend/CLAUDE.md` 要求 discovery cursor replacement 同时受调用方逻辑 deadline 与 monotonic wall deadline 约束。当前 helper：

```python
while True:
    try:
        source.replace(target)
        return
    except PermissionError:
        remaining = min(
            deadline - clock(),
            wall_deadline - time.monotonic(),
        )
        if remaining <= 0:
            raise
        time.sleep(min(RETRY_SECONDS, remaining))
```

存在两个越界路径：

1. `_scan_all_cleanup_jobs()` 写临时文件后才调用 helper；如果临时文件写入已耗尽预算，helper 仍会先执行一次 `replace()`，成功时完全不检查 deadline。
2. `PermissionError` 后若 sleep 恰好消耗全部 remaining，下一轮仍直接执行 `replace()`，没有在 retry 前重新检查两个 deadline。

本轮使用确定性探针把 `deadline=0.5`、`clock()=1.0`，即 helper 入口时预算已经过期；结果仍为：

```text
replace_after_expired_deadline_attempts=1
```

这不只是测试计时问题。生产调用在 `asyncio.to_thread()` 中运行，外层 `wait_for()` 超时不能终止 worker thread；因此调用方已经返回 timeout 后，旧 worker 仍可能晚到修改 `.discovery-cursor-global`，影响下一轮扫描的 durable 起点。

现有回归只覆盖“两次 `PermissionError`，第三次在预算内成功”，没有覆盖：

- helper 入口时 deadline 已过；
- sleep 推进到 deadline 后不得再次 `replace()`；
- frozen logical clock 下由 wall deadline 终止永久 `PermissionError`。

建议在每次 `replace()` 前同时检查逻辑与 wall deadline；首次尝试前已超时应抛明确 `TimeoutError`，已有 `PermissionError` 的 retry 耗尽时应保留最后一个文件错误或按统一契约转换。新增确定性负向测试，断言 deadline 后 attempt count 不再增加、target 不被发布。

#### 3.2 其余 Spec 抽查

- Supervisor barrier 仍验证 stop failure 保留 active desired status、quiescing ownership、首次 shutdown 失败及同一 Supervisor 后续重试成功，没有通过移除并发行为换绿。
- Router teardown 始终尝试 shutdown 与 dispose，双失败均可见。
- `/api/v1/auth/login` 在 [auth.py](../../../backend/app/gateway/routers/auth.py#L448) 中是现行统一登录端点，并被 Auth/CSRF middleware 精确豁免；测试修改符合真实生产契约。
- 本轮未发现其他缺失/部分实现、scope creep 或实现错误。

#### 3.3 Spec 轴汇总

```text
缺失或部分实现：0
Scope creep：0
实现错误：1（P2 cursor deadline late publication）
最严重 Spec finding：P2
```

---

### 4. Standards 轴

#### 4.1 Important（延续）：完整 backend suite 仍未全绿

`backend/CLAUDE.md` 的 TDD 规则与 `backend/CONTRIBUTING.md` 的 Before Submitting 均要求完整 `uv run pytest` 全绿。

本轮完整 fail-fast 已越过原 auth 失败：

```text
1 failed, 409 passed, 3 skipped, 10 warnings in 130.67s

failed:
tests/test_channel_file_attachments.py::
  TestInboundFileIngestion::
  test_rejects_preexisting_symlink_destination

setup:
OSError: [WinError 1314] 客户端没有所需的特权
```

临时 deselect 该用例后，下一个失败仍是同类平台问题：

```text
1 failed, 409 passed, 3 skipped, 1 deselected, 10 warnings in 129.50s

failed:
test_rejects_dangling_symlink_destination

setup:
OSError: [WinError 1314] 客户端没有所需的特权
```

两项都在创建测试 symlink fixture 时失败，尚未进入业务代码；它们不构成本轮 M3 生产 finding，但当前 Windows 账户不能提供仓库全绿证据。第一个失败被排除后仍未执行到 suite 尾部，因此也不能据此声明其他未归因失败已全部消失。

#### 4.2 Minor：cursor deadline 的耗尽分支缺少负向测试

[test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L948) 只验证 transient `PermissionError` 后成功，没有锁定 helper 声明的双 deadline 语义。该缺口直接允许 3.1 的 P2 通过聚焦 Gate。

建议至少增加：

- expired-before-first-attempt；
- retry sleep reaches deadline；
- frozen logical clock + advancing wall clock；
- target 在 timeout 后保持未发布。

这是测试完整性判断项；生产行为错误仍归入独立 Spec 轴，不在 Standards 轴重复定级。

#### 4.3 Minor（延续）：Channel/Repository 模块继续存在 Divergent Change

- [feishu.py](../../../backend/app/channels/feishu.py#L1) 约 3321 行，同时承担 transport、消息/附件处理、cleanup outbox、scanner/process pool 与 cursor 状态。
- [supervisor.py](../../../backend/app/channels/supervisor.py#L293) 约 2069 行，同时承担 runtime lifecycle、health、secret/delete cleanup、janitor 与 shutdown ownership。
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L59) 约 1015 行，继续混合 secret ingest、runtime lease/health、credential rotation、cleanup/delete；binding/owner/token/generation 参数组仍属于 Data Clumps / Primitive Obsession。

建议在 M3 correctness 合并后独立拆分 cleanup store/scanner、runtime lifecycle 与 typed binding/runtime key/result，不要混入当前 deadline 修复。

#### 4.4 Standards 轴汇总

```text
Important：1（完整 suite Gate）
Minor：2（deadline 负向测试缺口；结构债务）
最严重 Standards finding：完整 backend suite 未全绿
```

README 与 CLAUDE 已同步第 23 轮行为；Ruff 等自动化检查未发现新的文档标准违规。

---

### 5. 验证记录

#### 5.1 本轮直接回归

```text
Router 单失败 + 双失败
cursor transient retry + slow tail + hung paths
Supervisor barrier
unified login CSRF

7 passed, 1 warning in 12.70s
```

#### 5.2 Repository + Router + Supervisor + Gateway lifespan 聚合

```text
91 passed, 1 warning in 85.60s
```

没有再次出现 SQLite `database is locked`、event-loop teardown 或 Supervisor ownership 挂起。

#### 5.3 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

169 passed, 5 warnings in 54.53s
```

#### 5.4 Auth 契约

```text
tests/test_auth_type_system.py
tests/test_auth_middleware.py

98 passed, 5 warnings in 41.48s
```

#### 5.5 完整 backend suite

```text
fail-fast:
1 failed, 409 passed, 3 skipped, 10 warnings in 130.67s
first failure: preexisting symlink fixture WinError 1314

deselect first symlink test, fail-fast:
1 failed, 409 passed, 3 skipped, 1 deselected, 10 warnings in 129.50s
next failure: dangling symlink fixture WinError 1314
```

#### 5.6 Deadline 确定性探针

```text
deadline=0.5
clock()=1.0

replace_after_expired_deadline_attempts=1
```

期望为 0；该结果直接复现 3.1 的 deadline 前置检查缺失。

#### 5.7 静态、格式、编译与差异检查

```text
ruff check --no-cache <5 个本轮相关 Python 文件>
All checks passed!

ruff format --check --no-cache <同 5 个文件>
5 files already formatted

python -m compileall <同 5 个文件>
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe -- backend
passed
```

---

### 6. 尚未关闭的环境 / 发布 Gate

1. 修复 cursor helper 的 pre-attempt deadline 检查并增加耗尽边界回归，确保 timeout 后没有 late durable publication。
2. 在具备 symlink 权限的 Windows 环境或 Linux CI 运行完整 backend suite，取得未截断的最终 summary。
3. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim reconciliation、failure-health epoch、shutdown retry 与 row-lock 事务语义。
4. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
5. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
6. Channel/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 7. 最终判定

第二十三轮中的 Supervisor barrier、Router 双失败和 auth 修正均已正确关闭；cursor transient contention 的成功路径也已实现并通过回归。但 `_replace_cleanup_state_with_deadline()` 仍允许 deadline 后执行并成功发布 cursor，属于新的 P2 实现边界错误。

**第二十三轮修复：Partial Pass。**
**仓库级 Ready to merge：No。** 在 cursor deadline P2、完整 suite、PostgreSQL 与真实双 Feishu App Gate 关闭前，不应开始依赖 M3 完成态的正式 M4 实现或声明 M3 已完成验收。

<a id="m3-r24-fix"></a>

## 第 24 轮修复报告

**日期：** 2026-07-24
**基线：** `044fa17489b1d064286b97ea88dee65ed08060fe`
**对应 Review：** `2026-07-23-m3-feishu-channel-partial-code-twenty-fourth-review.md`

### 1. 结论

第二十四轮唯一 Spec P2 已关闭。Discovery cursor helper 现在会在每一次 `Path.replace()` 前同时检查调用方逻辑 deadline 与真实 monotonic wall deadline：

- 入口时预算已经耗尽：不执行 replace，抛出明确 `TimeoutError`；
- transient `PermissionError` 后预算耗尽：不再发起下一次 replace，并保留最后一个文件错误；
- 注入的逻辑 clock 冻结：真实 wall deadline 仍会终止永久 contention；
- 所有 timeout 路径都保留 source 临时文件且不发布 target，调用方 `finally` 负责清除 source。

验证过程中，四文件聚合首轮还暴露了一个既有 Supervisor release-failure 测试竞速：空载单测 5/5 通过，但聚合负载下后台 cleanup retry 可能在第二次 shutdown 时仍持有 lifecycle lock。该用例已改为显式 barrier，并等待 durable runtime token 与 process-local owner 都收敛后再重试 shutdown；原聚合重跑全绿。

**第二十四轮 Review 的 P2 已修复；当前没有已知、仍未关闭的第二十四轮 M3 P1/P2。**

仓库级 Ready to merge 仍为 **No**：当前 Windows 环境仍存在 symlink privilege、LocalSandbox POSIX/path 与 live bash 目录权限等范围外平台 Gate；真实 PostgreSQL 与双 Feishu App 发布验证也尚未完成。

---

### 2. Finding 处理结果

| Finding | 状态 | 修复 | 回归证据 |
|---|---|---|---|
| Spec P2：helper 入口 deadline 已过仍执行一次 replace | 已关闭 | 首次 attempt 前检查逻辑预算；已过期直接 `TimeoutError`。 | 新回归断言 attempt count 为 0、target 不存在。 |
| Spec P2：retry sleep 耗尽预算后仍进行下一次 replace | 已关闭 | while loop 顶部在每次 replace 前重新检查逻辑与 wall deadline；记录最后一个 `PermissionError`。 | 新回归断言仅一次 replace、一次 sleep，并重新抛出原文件错误。 |
| Standards Minor：frozen logical clock 缺少 wall deadline 负向覆盖 | 已关闭 | wall deadline 独立使用 `time.monotonic()`，不依赖测试注入的逻辑 clock 推进。 | 新确定性回归模拟 wall clock 两次 10ms 推进，attempt count 固定为 2，第三次不得执行。 |
| Standards Important：完整 backend suite 未全绿 | 未关闭，平台/环境 Gate | 本轮未修改 symlink、LocalSandbox 或 live client。 | symlink 两项 deselect 后，完整 fail-fast 达到 `785 passed, 15 skipped`，首失败为 live bash 工作目录 `WinError 5`。 |
| Standards Minor：Channel/Repository 结构债务 | 已登记，未混改 | 本轮没有在 deadline correctness 修复中拆分大模块。 | cleanup store/scanner、runtime lifecycle 与 typed key/result 留作独立架构任务。 |

---

### 3. Deadline 契约

#### 3.1 首次尝试

Helper 进入时先计算 `deadline - clock()`。结果小于等于 0 时：

1. 不调用 `Path.replace()`；
2. 不修改 durable cursor target；
3. 抛出 `TimeoutError("Cleanup cursor replacement deadline expired")`。

#### 3.2 contention retry

第一次 replace 在预算内遇到 `PermissionError` 时：

1. 保存该异常；
2. 按逻辑与 wall 两个 remaining 的较小值决定 sleep；
3. 下一轮在 replace 前再次检查两个 deadline；
4. 任一 deadline 耗尽就重新抛出最后一个 `PermissionError`，不再启动新的 filesystem mutation。

#### 3.3 wall deadline

真实 wall deadline 在 helper 入口按初始逻辑 remaining 建立。即使注入的逻辑 clock 永远返回相同值，sleep 和后续 attempt 仍受 `time.monotonic()` 约束，永久 Windows sharing violation 不会形成无限 retry。

---

### 4. 聚合测试确定性补强

`test_shutdown_remains_retryable_while_runtime_release_keeps_failing` 原先只把 repository release 从永久失败直接切回成功，没有确认后台 quiescing cleanup retry 是否已经离开 binding lifecycle lock。聚合负载下，第二次 shutdown 偶发在 1 秒内拿不到该锁，`finally` 又可能用另一次 shutdown 覆盖原始失败。

修复后的用例：

1. 第二次 failed release 进入后设置 `cleanup_retry_started` 并由 barrier 暂停；
2. 首次 shutdown 按契约失败，保留 owner 与 leader fence；
3. repository 切换为 recovering release 后才释放 barrier；
4. 等待 recovering release、durable token clear 与 `owned_binding_ids == ()`；
5. 调用同一 Supervisor 的第二次 shutdown，验证完成态与 leader fence 释放；
6. `finally` 始终释放 barrier，并在 owner 已收敛时执行有界 shutdown，避免清理异常覆盖断言。

---

### 5. 代码与文档变更

- `backend/app/channels/feishu.py`
  - 每次 cursor replace 前执行双 deadline 检查；
  - 区分首次超时与已有 contention 后耗尽；
  - retry 耗尽时保留最后一个 `PermissionError`。
- `backend/tests/test_feishu_parser.py`
  - 新增 expired-before-first-attempt；
  - 新增 retry-sleep reaches deadline；
  - 新增 frozen logical clock + wall deadline；
  - 保留 transient contention 成功路径。
- `backend/tests/test_feishu_supervisor.py`
  - release-failure shutdown 回归加入显式 cleanup barrier 与 owner/token 收敛等待。
- `backend/README.md`
  - 记录 cursor late-publication 防线及 shutdown release-failure 测试契约。
- `backend/CLAUDE.md`
  - 同步双 deadline、异常语义和聚合测试确定性要求。

---

### 6. 自动化验证

#### 6.1 红绿证据

```text
expired-before-first-attempt（修复前）：
Failed: DID NOT RAISE TimeoutError
replace attempts = 1

retry sleep reaches deadline（仅首次前置检查后）：
assert 2 == 1

三个负向边界 + transient success（最终）：
4 passed, 1 warning in 1.26s

上述四项重复：
3/3 轮通过（每轮 4 passed）
```

#### 6.2 Supervisor release-failure

```text
聚合首轮：
1 failed, 90 passed
failed: test_shutdown_remains_retryable_while_runtime_release_keeps_failing

显式 barrier 单测：
3/3 passed

四文件聚合重跑：
91 passed, 1 warning in 68.65s
```

#### 6.3 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

172 passed, 5 warnings in 51.76s
```

#### 6.4 完整 M3 focused regression

```text
451 passed, 9 skipped, 5 failed in 150.98s
```

5 个失败全部位于未修改的 `tests/test_local_sandbox_provider_mounts.py`，表现为 Windows 路径反向映射预期 POSIX separator，或在 Windows 上强制 `/bin/sh`。本轮 M3生产/Review Gate 文件均通过；该结果不被误报为 focused suite 全绿。

#### 6.5 完整 backend fail-fast

先 deselect 两个当前账户无法创建 symlink 的 fixture 后：

```text
1 failed, 785 passed, 15 skipped, 2 deselected, 11 warnings in 229.19s

failed:
tests/test_client_live.py::TestLiveToolUse::test_agent_uses_bash_tool

environment:
WinError 5 on backend/.deer-flow/users/test-user-autouse/threads/<id>
```

该失败依赖真实模型与本机 bash/目录权限，不在 M3 diff 中。它证明完整仓库 Gate 仍未关闭，也证明 auth、cursor 与正式 M3 Gate 已越过。

#### 6.6 静态、格式与编译

```text
ruff check（20 个 M3 Python 文件）：All checks passed!
ruff format --check（同 20 个文件）：20 files already formatted
compileall（M3 production/tests）：passed
```

---

### 7. 尚未关闭的发布 Gate

1. 在 Linux CI 或具备 Windows symlink、POSIX shell 与可写 live-test 目录的环境执行完整 backend suite，取得全绿或完整分类结果。
2. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim reconciliation、failure-health epoch、shutdown retry 与 row-lock 事务语义。
3. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
4. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
5. Channel/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 8. 最终判定

**第二十四轮 cursor deadline P2：Pass。**
**第二十四轮 M3 代码可以本地提交。**
**仓库级 Ready to merge / production release：No。**

本地提交只应包含 M3 backend、M3 测试、迁移及 M3 Review 文档；当前工作区中的 `config.yaml`、M1/M4 backend/frontend、图片和历史测试临时目录不属于本次提交。

<a id="m3-r25"></a>

## 第 25 轮复审

**状态：** 已复审；第二十四轮 cursor deadline P2 已关闭，发现 1 个新的 Standards Important 聚合测试确定性问题；仓库完整测试与发布 Gate 未关闭
**日期：** 2026-07-24

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点：`044fa17489b1d064286b97ea88dee65ed08060fe`
- 复审提交：`cc4c3eaeb6f0abc5d6c8a2314005edc32014fa9c`（`fix(m3): finalize Feishu supervisor correctness gates`）
- 实际 diff：`git diff 044fa17489b1d064286b97ea88dee65ed08060fe...cc4c3eaeb6f0abc5d6c8a2314005edc32014fa9c -- backend`
- 提交范围：22 个 backend 文件，`9933 insertions(+), 644 deletions(-)`
- 测试方式：从复审提交生成独立 Git archive 快照；关键生产、测试和文档文件的 blob hash 与提交逐项一致
- Spec 来源：开发计划 M3/F3.1-F3.4/M3 Review Gate、设计文档及 `backend/CLAUDE.md` Published Feishu 不变量
- Standards 来源：`backend/AGENTS.md`、`backend/CLAUDE.md`、`backend/CONTRIBUTING.md` 与 code-review smell baseline
- 排除：当前工作区中尚未提交的 M4 backend/frontend、`config.yaml`、图片、验收草稿和历史测试临时目录

---

### 1. 复审结论

第二十四轮唯一的 Spec P2 已正确关闭：

- `_replace_cleanup_state_with_deadline()` 在每次 `Path.replace()` 前同时检查逻辑 deadline 与 monotonic wall deadline；
- 首次进入已过期时不执行 replace 并抛出 `TimeoutError`；
- transient `PermissionError` 后耗尽预算时不再 replace，并保留最后一个文件错误；
- frozen logical clock 仍由 wall deadline 终止；
- 三个负向边界和 transient success 均有直接回归，timeout 路径不发布 target。

本轮 **Spec 轴没有新的 finding**，未发现缺失需求、scope creep 或明确生产行为错误。

Standards 轴发现 **1 个新的 Important**：`test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner` 在解除 stop 故障后，未等待后台 cleanup retry、durable runtime token 与 process-local owner 收敛，就立即以 1 秒预算再次调用 `shutdown()`。该用例隔离重复 5 次均通过，但 91 项同进程聚合首轮出现 `1 failed, 90 passed`，原样重跑又 `91 passed`，证明 Review Gate 仍受真实调度时序影响。

此外继续保留：

1. **Important Gate（延续）：** 完整 backend suite 尚无全绿证据；
2. **Minor（延续）：** Channel/Supervisor/Repository 的 Divergent Change、Data Clumps 与 Primitive Obsession 结构债务。

**第二十四轮 cursor 修复：Pass。M3 聚合 Review Gate：Partial Pass。仓库级 Ready to merge：No。** 应先关闭本轮聚合测试确定性问题，再把 M3 标记为完成态。

---

### 2. 第二十四轮问题关闭状态

| 第二十四轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| Spec P2：helper 入口 deadline 已过仍执行 replace | **已关闭** | 首次 attempt 前检查逻辑预算；确定性回归验证 attempt count 为 0、source 保留、target 不存在 |
| Spec P2：retry sleep 耗尽后仍继续 replace | **已关闭** | 每次 attempt 前重算逻辑与 wall remaining；耗尽后重抛最后一个 `PermissionError` |
| Standards Minor：frozen logical clock 缺少 wall deadline 覆盖 | **已关闭** | wall clock 推进后固定在第二次 attempt 终止，不会形成无限 retry |
| Standards Important：Supervisor release-failure 测试依赖自然时序 | **已关闭** | 用例已使用显式 barrier，并等待 durable token 与 process-local owner 同时收敛 |
| Standards Important：完整 backend suite 未全绿 | **未关闭，平台/环境 Gate** | 本轮未重跑完整 suite；第二十四轮修复报告记录的 symlink、LocalSandbox 与 live bash 环境失败仍有效 |
| Standards Minor：Channel/Repository 结构债务 | **未关闭（已登记）** | correctness 提交未混入大规模职责拆分 |

---

### 3. Spec 轴

#### 3.1 Cursor deadline P2 关闭复核

**相关文件：**

- [feishu.py](../../../backend/app/channels/feishu.py#L80)
- [test_feishu_parser.py](../../../backend/tests/test_feishu_parser.py#L1001)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L534)

当前 helper 的行为与文档契约一致：

1. 入口先用 `deadline - clock()` 建立逻辑预算，已过期时明确抛出 `TimeoutError`；
2. wall deadline 由初始 remaining 与 `time.monotonic()` 建立，不受注入 clock 冻结影响；
3. while loop 顶部在每次 replace 前取逻辑与 wall remaining 的较小值；
4. 首次过期与 contention 后过期保持不同异常语义；
5. 所有过期路径都不会开始新的 filesystem mutation。

定向测试验证了首次过期、sleep 到期、冻结逻辑时钟和 transient success；同时断言 attempt 数量、source/target 状态及异常类型。未发现第二十四轮 P2 的残留路径。

#### 3.2 Supervisor release-failure 修复复核

[test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L989) 已通过 `cleanup_retry_started`、`release_cleanup_retry` 与 `release_recovered` 三个显式事件控制并发顺序；第二次 shutdown 前同时等待 durable token clear 与 `owned_binding_ids == ()`。`finally` 始终释放 barrier，并只在 owner 已收敛时补做 shutdown。

这组修复保留了生产契约：首次 shutdown 必须失败并保留 owner/fence；故障解除后，同一 Supervisor 可以完成重试。本轮直接回归通过，没有发现为了测试变绿而削弱生产语义的情况。

#### 3.3 Spec 轴汇总

```text
缺失或部分实现：0
Scope creep：0
实现错误：0
最严重 Spec finding：无
```

完整 suite、真实 PostgreSQL 与双 Feishu App 属于 Review/发布 Gate，不能用聚焦测试替代；但现有证据不足本身不重复登记为生产 Spec finding。

---

### 4. Standards 轴

#### 4.1 Important：Gateway lifespan stop-failure 回归仍依赖调度时序

**相关文件：**

- [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py#L365)
- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L1032)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L534)

`test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner` 先用 50ms shutdown deadline 制造 stop failure，验证 Supervisor 保留 owner 与 leader fence。随后测试只执行：

```python
channel.fail_stop = False
RUNTIME_SUPERVISOR_SHUTDOWN_TIMEOUT_SECONDS = 1.0
await supervisor.shutdown()
```

这里没有确认后台 `_retry_local_runtime_stop()` 是否已经：

1. 进入或离开 binding lifecycle lock；
2. 完成成功的 channel stop；
3. 清除 durable runtime token；
4. 清除 process-local `owned_binding_ids`。

聚合负载下，cleanup retry 可能仍持有 lifecycle lock 或正在做 SQLite 持久化。第二次 shutdown 同样等待该锁，1 秒预算耗尽后抛出 `RuntimeError("...timed out...")`。测试的 `finally` 又在 owner 尚未收敛时无条件再次调用 shutdown，因此还可能用清理异常覆盖测试主体的首个失败。

本轮确定性证据：

```text
隔离重复：
5/5 passed

四文件同进程聚合首轮：
1 failed, 90 passed, 1 warning in 89.07s
failed:
tests/test_gateway_lifespan_shutdown.py::
  test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner

相同四文件聚合原样重跑：
91 passed, 1 warning in 71.02s
```

这不是稳定的生产错误复现，而是 Review Gate 测试同步不完整。仓库文档已经要求 Supervisor contention 使用显式 barrier，并要求 release-failure 在重试 shutdown 前等待 durable token 和 local owner 收敛；当前 Gateway lifespan 用例没有遵循同一标准。

建议参考已修复的 Supervisor release-failure 用例：

1. 给 stop recovery/cleanup retry 增加显式 entered/release/recovered barrier；
2. 故障解除后等待 durable runtime token clear；
3. 等待 `owned_binding_ids == ()` 后再调用第二次 shutdown；
4. `finally` 始终释放 barrier，但只在 ownership 已收敛时补做 shutdown；若主体和 cleanup 同时失败，应同时保留两个 cause；
5. 修复后重复运行该用例，并至少连续运行两轮 91 项同进程聚合。

该问题会让 M3 Review Gate 偶发红并削弱 shutdown retry 回归的可信度，定级为 **Standards Important**。

#### 4.2 Important Gate（延续）：完整 backend suite 尚未全绿

`backend/CLAUDE.md` 的 TDD 规则要求变更前后运行完整 suite，`backend/CONTRIBUTING.md` 的 Before Submitting 也要求 `uv run pytest` 通过。

本轮为了严格排除未提交 M4 改动，只在 `cc4c3eae` 的干净快照执行定向与 M3 Gate，没有重新运行完整 backend suite。第二十四轮修复报告的最近证据仍是：

```text
1 failed, 785 passed, 15 skipped, 2 deselected

first remaining failure:
tests/test_client_live.py::TestLiveToolUse::test_agent_uses_bash_tool
WinError 5 on live bash working directory
```

此前两个 deselected 项是在当前 Windows 账户创建 symlink fixture 时失败；完整 M3 focused regression 另有 5 个未修改 LocalSandbox Windows/POSIX 兼容失败。这些不构成本轮 M3 生产 finding，但仓库级完成态仍不能声明全绿。

#### 4.3 Minor（延续）：Channel/Supervisor/Repository 结构债务

- [feishu.py](../../../backend/app/channels/feishu.py#L1) 约 3334 行，混合 transport、消息/附件、cleanup outbox、scanner/process pool 与 cursor 状态。
- [supervisor.py](../../../backend/app/channels/supervisor.py#L293) 约 2069 行，混合 runtime lifecycle、health、secret/delete cleanup、janitor 与 shutdown ownership。
- [sql.py](../../../backend/packages/harness/deerflow/persistence/agent_channel/sql.py#L59) 约 1015 行，约 40 个 public async method，跨 secret、runtime lease/health、rotation、cleanup/delete 职责。
- Repository 继续以 `dict[str, Any]` 和 `agent_id/binding_id/owner_user_id/token/generation` 原语组表达多个生命周期操作。

该项属于 **Divergent Change / Data Clumps / Primitive Obsession** 判断项。建议在 M3 correctness Gate 关闭后独立引入 typed binding/runtime key/result，并拆分 cleanup scanner/store 与 runtime lifecycle；不要混入当前测试确定性修复。

#### 4.4 Standards 轴汇总

```text
新增 Important：1（Gateway lifespan 聚合测试非确定性）
延续 Important Gate：1（完整 suite 未全绿）
延续 Minor：1（Channel/Supervisor/Repository 结构债务）
新增 Standards 生产代码 finding：0
```

README 与 CLAUDE 已同步第二十四轮 cursor deadline 行为；本轮未发现新增文档、类型或格式硬性违规。

---

### 5. 验证记录

#### 5.1 干净提交快照

测试对象由 `git archive cc4c3eae` 生成。以下文件的快照 blob hash 与提交一致：

```text
backend/app/channels/feishu.py
backend/app/channels/supervisor.py
backend/tests/test_feishu_parser.py
backend/tests/test_feishu_supervisor.py
backend/CLAUDE.md
```

因此测试结果不包含当前工作区尚未提交的 M4 修改。

#### 5.2 第二十四轮直接回归

```text
cursor transient success
cursor expired before first attempt
cursor retry sleep reaches deadline
cursor frozen logical clock
Supervisor release-failure shutdown retry

5 passed, 1 warning in 7.32s
```

#### 5.3 Gateway lifespan 非确定性探针

```text
目标用例隔离重复 5 次：
5/5 passed

Repository + Router + Supervisor + Gateway lifespan 聚合首轮：
1 failed, 90 passed, 1 warning in 89.07s

相同聚合原样重跑：
91 passed, 1 warning in 71.02s
```

首轮失败发生在解除 stop 故障后的第二次 shutdown；等待 binding lifecycle lock 超过测试设置的 1 秒 deadline。首轮失败、隔离通过、原样聚合重跑通过的组合证明该 Gate 仍依赖调度时序。

#### 5.4 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

172 passed, 5 warnings in 54.85s
```

正式五文件 Gate 不包含本轮失败的 `test_gateway_lifespan_shutdown.py`，因此其全绿不能关闭 4.1。

#### 5.5 静态、格式、编译与差异检查

```text
ruff check <20 个 M3 Python 文件>
All checks passed!

ruff format --check <同 20 个文件>
20 files already formatted

python -m compileall <同 20 个文件>
passed

git diff --check 044fa17489b1d064286b97ea88dee65ed08060fe...cc4c3eae -- backend
passed
```

---

### 6. 尚未关闭的 Review / 发布 Gate

1. 为 Gateway lifespan stop-failure 回归增加显式 cleanup barrier，并在第二次 shutdown 前等待 durable token 与 process-local owner 收敛。
2. 修复后重复运行目标用例，并至少连续运行两轮 Repository + Router + Supervisor + Gateway lifespan 91 项同进程聚合。
3. 在 Linux CI 或具备 Windows symlink、POSIX shell 与可写 live-test 目录的环境执行完整 backend suite，取得全绿或完整分类结果。
4. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 claim reconciliation、failure-health epoch、shutdown retry 与 row-lock 事务语义。
5. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
6. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
7. Channel/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 7. 最终判定

第二十四轮 cursor deadline P2 已正确关闭；对应直接回归、正式五文件 M3 Gate、Ruff、格式、编译与差异检查均通过。本轮没有新的 Spec finding，也没有新的生产代码 Standards finding。

但 Gateway lifespan stop-failure 回归仍缺少与 Supervisor release-failure 用例等价的显式同步：隔离测试稳定通过，而同一 91 项聚合在两次运行间发生一次失败、一次全绿。该问题必须先修复，否则 M3 shutdown retry Review Gate 仍不可重复。

**第二十四轮 cursor 修复：Pass。**
**M3 聚合 Review Gate：Partial Pass。**
**仓库级 Ready to merge / production release：No。**

当前工作区尚未提交的 M4 改动不在本轮范围内，也不能用来覆盖或解释本轮 M3 结论。

<a id="m3-r25-fix"></a>

## 第 25 轮修复报告

**日期：** 2026-07-24
**分支：** `codex/m3-feishu-supervisor`
**Review 提交：** `cc4c3eaeb6f0abc5d6c8a2314005edc32014fa9c`
**对应 Review：** `2026-07-24-m3-feishu-channel-partial-code-twenty-fifth-review.md`

### 1. 结论

第二十五轮新增的 Standards Important 已关闭。

`test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner` 不再依赖“解除 stop 故障后立即再次 shutdown”的自然调度时序。测试现在显式控制 cleanup retry 的 entered/release/recovered 三个阶段，并在第二次 shutdown 前依次确认：

1. 后台 cleanup retry 已成功完成 transport stop；
2. durable `runtime_lease_token` 已清除；
3. process-local `owned_binding_ids` 已收敛为空；
4. 同一 Supervisor 的 shutdown retry 才被允许完成并释放 leader fence。

验证过程中，review 要求的 91 项聚合还暴露了两个使用相同旧模式的 Supervisor 回归。它们已按同一标准同步修复，避免只修 Gateway 用例、却让同根因竞态从另一条测试路径继续出现。

**第二十五轮没有 Spec P1/P2；本轮 Standards Important 已关闭，当前范围内没有已知未关闭的 M3 生产代码 P1/P2。**

仓库级 Ready to merge / production release 仍为 **No**：完整 backend suite 的平台失败、真实 PostgreSQL Gate 和双 Feishu App Gate 尚未关闭。

---

### 2. Finding 处理结果

| Finding | 状态 | 修复 | 回归证据 |
|---|---|---|---|
| Standards Important：Gateway lifespan stop-failure 回归依赖后台调度时序 | 已关闭 | 增加 cleanup entered/release/recovered barrier；等待 durable token 和 local owner 收敛后再 retry shutdown。 | 目标用例连续 5 次通过；最终 shutdown 竞态三用例共同通过。 |
| Standards Important：`finally` 可能用 cleanup shutdown 覆盖主体失败 | 已关闭 | `finally` 始终释放 barrier；只在 ownership 已收敛时补做 shutdown；主体与 cleanup 同时失败时使用 `BaseExceptionGroup` 保留两者。 | 最终定向回归及 91 项聚合通过。 |
| 同根因残留：Supervisor quiescing transport shutdown retry 仍立即重试 | 已关闭 | 使用同样的 stop barrier、token/owner 收敛等待和双错误保留。 | `test_shutdown_remains_retryable_while_quiescing_transport_cannot_stop` 通过。 |
| 同根因残留：active runtime stop-failure 用例仍立即重试 | 已关闭 | 增加 recovered 事件；故障解除后等待 stop、durable release、local owner 全部完成。 | `test_stop_failure_preserves_active_runtime_and_status` 通过。 |
| Standards Important Gate：完整 backend suite 未全绿 | 未关闭，平台/环境 Gate | 本轮不修改 symlink、LocalSandbox 或 live bash 环境。 | 沿用第二十四轮完整 suite 分类结果。 |
| Standards Minor：Channel/Supervisor/Repository 结构债务 | 已登记，未混改 | correctness 测试同步不引入大规模职责拆分。 | 留作独立架构任务。 |

---

### 3. 确定性同步契约

#### 3.1 首轮 shutdown

测试先让 transport stop 明确失败，等待后台 cleanup retry 进入 barrier，再断言：

- `_shutdown_complete is False`；
- 对应 binding 仍属于 `owned_binding_ids`；
- Gateway lifespan 场景的 leader fence 仍被持有。

这保证测试确实覆盖“shutdown 失败但 ownership 不能丢失”的生产契约，而不是仅断言一个偶然异常。

#### 3.2 故障恢复

故障解除后按固定顺序执行：

1. 释放 cleanup retry barrier；
2. 等待 stop recovery 事件；
3. 轮询数据库直到精确 runtime token 被清除；
4. 轮询 Supervisor 直到 process-local owner 被移除；
5. 执行同一 Supervisor 的 shutdown retry；
6. 断言 shutdown complete、owner 为空、leader fence 已释放。

第二次 shutdown 不再与后台 lifecycle lock 或 SQLite durable release 竞争。

#### 3.3 失败清理

三个相关测试的 cleanup 遵循以下规则：

- 无论主体是否通过，都先释放 barrier 并解除注入故障；
- 只在 `owned_binding_ids == ()` 后调用补偿 shutdown；
- ownership 尚未收敛时不启动另一个会竞争 lifecycle lock 的 shutdown；
- 主体失败和 cleanup 失败同时发生时，使用 `BaseExceptionGroup` 同时保留两个 cause；
- Gateway lifespan 用例无论如何都会尝试 dispose database engine。

---

### 4. 代码与文档变更

- `backend/tests/test_gateway_lifespan_shutdown.py`
  - 为 Gateway lifespan stop-failure 增加显式 cleanup retry barrier；
  - 等待 durable token 与 local owner 收敛；
  - cleanup 只在 ownership 收敛后 shutdown，并保留双错误。
- `backend/tests/test_feishu_supervisor.py`
  - 同步修复两个同根因 shutdown/stop-failure 回归；
  - 复用已有 `_wait_for_runtime_token_clear()` 契约。
- `backend/README.md`
  - 记录 stop/release-failure 测试的 entered/release/recovered、token/owner 收敛和 cleanup 错误保留要求。
- `backend/CLAUDE.md`
  - 将上述确定性测试要求固化为后端 M3 维护规范。

本轮没有修改 M3 生产实现。工作区中原本存在的未提交 `backend/app/channels/supervisor.py` 差异没有被本轮覆盖或归入本修复。

---

### 5. 自动化验证

#### 5.1 Review 目标用例

```text
test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner

首次修复：1 passed
连续重复：5/5 passed
```

#### 5.2 最终 shutdown 竞态定向回归

```text
test_shutdown_remains_retryable_while_quiescing_transport_cannot_stop
test_stop_failure_preserves_active_runtime_and_status
test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner

3 passed, 1 warning in 12.60s
```

#### 5.3 91 项同进程聚合

聚合文件：

```text
tests/test_agent_channel_repo.py
tests/test_agent_channels_router.py
tests/test_feishu_supervisor.py
tests/test_gateway_lifespan_shutdown.py
```

最终连续两轮：

```text
round 1: 91 passed, 1 warning in 80.69s
round 2: 91 passed, 1 warning in 73.53s
```

两轮均在 150 秒外层硬超时内完成。唯一 warning 是既有的 LangChain `allowed_objects` pending deprecation。

#### 5.4 修复过程中的额外红信号

在只修 Gateway 用例后，第二轮聚合暴露：

```text
1 failed, 90 passed
failed:
test_shutdown_remains_retryable_while_quiescing_transport_cannot_stop
```

继续按同根因扫描后，另一轮聚合还暴露：

```text
2 failed, 89 passed
failed:
test_non_cooperative_startup_stop_cannot_block_peer_or_janitor
test_stop_failure_preserves_active_runtime_and_status
```

其中 `test_stop_failure_preserves_active_runtime_and_status` 确认存在相同的立即重试缺口并已修复；`test_non_cooperative_startup_stop_cannot_block_peer_or_janitor` 随后与该用例隔离同跑全绿，最终两轮 91 项聚合也均全绿，因此按聚合负载瞬态记录，没有为它改变生产语义或放宽断言。

#### 5.5 静态、格式、编译与差异检查

```text
ruff check:
All checks passed!

ruff format --check:
2 files already formatted

compileall:
test_feishu_supervisor.py passed
test_gateway_lifespan_shutdown.py passed

git diff --check:
passed
```

---

### 6. 尚未关闭的发布 Gate

1. 在 Linux CI 或具备 Windows symlink、POSIX shell 与可写 live-test 目录的环境执行完整 backend suite。
2. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 runtime claim/release、shutdown retry 和 row-lock 事务语义。
3. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
4. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
5. 将 Channel/Supervisor/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 7. 最终判定

**第二十五轮 Standards Important：Pass。**
**第二十五轮范围内已知 M3 P1/P2：0。**
**M3 聚合 Review Gate：Pass（连续两轮 91/91）。**
**仓库级 Ready to merge / production release：No，仍受上述平台与真实环境 Gate 限制。**

<a id="m3-r26"></a>

## 第 26 轮复审

**状态：** 已复审；第二十五轮正常恢复路径的调度竞态已关闭，但两个异常 cleanup 分支仍会在 ownership 未收敛时手工释放 leader fence；仓库完整测试与发布 Gate 未关闭
**日期：** 2026-07-24

**复审范围：**

- 分支：`codex/m3-feishu-supervisor`
- 固定点 / 当前 `HEAD`：`cc4c3eaeb6f0abc5d6c8a2314005edc32014fa9c`
- `HEAD` 之后无新增 commit；第二十五轮修复位于未提交工作区
- 本轮可执行 diff：`git diff HEAD -- backend/tests/test_gateway_lifespan_shutdown.py backend/tests/test_feishu_supervisor.py`
- 修复规模：两个测试文件，`185 insertions(+), 19 deletions(-)`
- 测试方式：从 `cc4c3eae` 生成 Git archive，并只叠加上述两个测试文件的 patch；快照文件 hash 与工作区逐项一致
- Spec 来源：开发计划 M3/F3.1-F3.4/M3 Review Gate、设计文档、第二十五轮 Review/修复报告及 `backend/CLAUDE.md`
- Standards 来源：`backend/AGENTS.md`、`backend/CLAUDE.md`、`backend/CONTRIBUTING.md` 与 code-review smell baseline
- 排除：工作区内所有 M4 变更，尤其 `backend/app/channels/supervisor.py`、Published Agent owner API、usage/quota/audit、frontend、`config.yaml` 和 M4 验收文件

---

### 1. 复审结论

第二十五轮指出的自然调度竞态在正常恢复路径上已经关闭：

- Gateway lifespan 用例显式控制 cleanup retry 的 entered/release/recovered 三阶段；
- 两个同根因 Supervisor 用例也增加了对应 barrier；
- 第二次 shutdown 前等待 transport stop、durable runtime token clear 与 process-local owner clear；
- 测试主体错误与实际 cleanup 异常可通过 `BaseExceptionGroup` 同时保留；
- 目标用例连续重复、91 项同进程聚合连续两轮及正式五文件 M3 Gate 全绿。

本轮 **Spec 轴无 finding**。修复没有改变生产实现、放宽 ownership/fencing 断言或引入范围外行为。

Standards 轴发现 **1 个新的 Important**：Gateway lifespan 用例和 quiescing transport Supervisor 用例在 `finally` 等待 owner 收敛失败时执行 `await fence.release()`，没有把未收敛 ownership 记录为 cleanup error。这样会在 Supervisor 仍持有 binding、`_shutdown_complete` 仍为 `False` 时人为解除 leader fence；Gateway 用例随后还会 dispose engine。该分支违反 `backend/CLAUDE.md` 刚固化的“未解决 ownership 不释放 fence”“cleanup 只在 ownership 收敛后 shutdown”“主体与 cleanup 双错误同时保留”契约。

另有 **1 个 Minor 判断项**：entered/release/recovered、token/owner 轮询和错误聚合在两个文件中大段重复，并已出现三个同根因用例中一个正确、两个错误的分支漂移。

**第二十五轮正常恢复路径：Pass。第二十五轮完整 Standards Important：Partial Pass。M3 聚合正常路径 Gate：Pass。仓库级 Ready to merge：No。**

---

### 2. 第二十五轮问题关闭状态

| 第二十五轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| Gateway lifespan stop-failure 回归依赖后台调度时序 | **正常路径已关闭** | entered/release/recovered barrier 生效；token 与 owner 收敛后才 retry shutdown；目标用例连续 5 次通过 |
| `finally` 可能覆盖主体失败 | **部分关闭** | 实际抛出的 cleanup 异常会参与 `BaseExceptionGroup`；但 owner 未收敛时只手工 release fence，不生成 cleanup error |
| Supervisor quiescing transport 用例立即 retry shutdown | **正常路径已关闭，异常 cleanup 未关闭** | barrier 与收敛等待正确；未收敛分支仍手工释放 fence |
| Active runtime stop-failure 用例立即 retry | **已关闭** | 正常路径等待 recovery/token/owner；cleanup 未收敛时明确抛 `AssertionError`，没有手工释放 fence |
| 完整 backend suite 未全绿 | **未关闭，平台/环境 Gate** | 本轮未修改 symlink、LocalSandbox 或 live bash 环境 |
| Channel/Supervisor/Repository 结构债务 | **未关闭（已登记）** | 测试同步修复未混入生产模块拆分 |

---

### 3. Spec 轴

#### 3.1 第二十五轮行为要求复核

第二十五轮 Review 要求：

1. cleanup retry 使用 entered/release/recovered barrier；
2. 第二次 shutdown 前等待 durable runtime token 与 process-local owner 收敛；
3. 首次 shutdown 失败时仍保留 owner 与 leader fence；
4. `finally` 始终释放测试 barrier；
5. 主体与 cleanup 同时失败时不能互相覆盖。

Gateway 用例在 [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py#L287) 中完整实现前三项正常路径要求：首次 lifespan shutdown 后验证 `_shutdown_complete is False`、owner 仍存在、fence 仍持有；故障恢复后依次等待 recovered、durable token clear 与 owner clear，最后才调用同一 Supervisor 的 shutdown retry。

两个 Supervisor 用例在 [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L890) 和 [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L1839) 中保留相同生产不变量。额外修复这两个用例来自 91 项聚合暴露的同根因，不构成 scope creep。

#### 3.2 Spec 轴汇总

```text
缺失或部分实现：0
Scope creep：0
实现错误：0
最严重 Spec finding：无
```

本轮 finding 位于测试 teardown 对仓库 fencing 标准的违反，不重复登记为生产 Spec finding。

---

### 4. Standards 轴

#### 4.1 Important：ownership 未收敛时 cleanup 手工释放 leader fence

**相关文件：**

- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L977)
- [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py#L424)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L555)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md#L561)

两个用例的 cleanup 都采用以下结构：

```python
if supervisor.owned_binding_ids == () and not supervisor._shutdown_complete:
    await supervisor.shutdown()
elif fence.held:
    await fence.release()
```

当 100 次轮询后 owner 仍未清除时，第二个分支会：

1. 跳过 Supervisor shutdown；
2. 不把“ownership 未收敛”加入 `cleanup_errors`；
3. 在 owner 仍存在时直接释放 leader fence；
4. 使最终错误列表只包含测试主体错误，掩盖独立的 cleanup/fencing 失败。

Gateway 用例之后无条件尝试 `engine.dispose()`；如果后台 `_retry_local_runtime_stop()` 仍在访问 repository，还可能把活跃 cleanup owner 留给已 dispose 的数据库引擎。

这与生产及测试文档契约冲突：

- `backend/CLAUDE.md` 规定 unresolved ownership 必须抛错，不能标记 shutdown complete，也不能释放 leader fence；
- 同一文件又明确规定 stop/release-failure cleanup 只在 ownership 收敛后调用 shutdown，并在主体与 cleanup 同时失败时聚合两个错误；
- 第二十五轮修复报告 §3.3 也声明 ownership 未收敛必须作为 cleanup 失败保留。

同一提交范围内的 `test_stop_failure_preserves_active_runtime_and_status` 已采用正确模式：

```python
elif supervisor.owned_binding_ids != ():
    raise AssertionError(
        "Supervisor ownership did not converge during test cleanup"
    )
```

建议让另外两个用例使用相同 fail-closed 分支：owner 未收敛时抛出明确 `AssertionError` 并追加到 `cleanup_errors`，禁止手工 release fence。Gateway 仍应在独立 `try` 中尝试 dispose engine，以便主体、ownership cleanup 和 dispose 错误都可见。

该问题会让失败路径伪造“fence 已清理”状态、隐藏 cleanup 根因并可能污染后续聚合测试，定级为 **Standards Important**。

#### 4.2 Minor：并发测试支撑逻辑出现 Duplicated Code

**相关文件：**

- [test_feishu_supervisor.py](../../../backend/tests/test_feishu_supervisor.py#L919)
- [test_gateway_lifespan_shutdown.py](../../../backend/tests/test_gateway_lifespan_shutdown.py#L287)

两个文件重复了约 70 行同形逻辑：

- stop attempt 计数；
- entered/release/recovered 三事件；
- durable token 与 local owner 轮询；
- retry shutdown 条件；
- test/cleanup error 收集与 `BaseExceptionGroup` 构造。

重复已经产生可观察的规则漂移：active runtime 用例在 owner 未收敛时抛错，另外两个用例却手工 release fence。建议提取测试专用的小型 barrier/controller 与 cleanup helper，使三个业务场景继续保留独立断言，但共享同一 fencing-safe teardown。

该项属于 **Duplicated Code** 判断项，不是硬性违规；可与 Important 一起小范围整理，也可在正确性修复后单独处理。

#### 4.3 Important Gate（延续）：完整 backend suite 尚未全绿

`backend/CLAUDE.md` 的 TDD 规则和 `backend/CONTRIBUTING.md` 的 Before Submitting 要求完整 `uv run pytest` 通过。

本轮为排除 M4 污染，只在“`cc4c3eae` + 两个 M3 测试 patch”的快照运行定向与 M3 Gate，没有重新执行完整 backend suite。最近完整分类仍来自第二十四轮修复报告：两个 Windows symlink fixture 被 deselect 后，suite 达到 `785 passed, 15 skipped`，随后在依赖真实模型、本机 bash 与目录权限的 live test 发生 `WinError 5`。完整 M3 focused regression 另有 5 个未修改 LocalSandbox Windows/POSIX 失败。

这些环境失败不构成本轮 M3 生产代码 finding，但仓库完成态仍不能声明全绿。

#### 4.4 Minor（延续）：Channel/Supervisor/Repository 结构债务

`feishu.py`、`supervisor.py` 与 `AgentChannelRepository` 继续存在此前登记的 Divergent Change、Data Clumps 与 Primitive Obsession。该债务不应混入本轮测试 teardown 修复；在 M3 correctness Gate 关闭后独立拆分 cleanup scanner/store、runtime lifecycle 与 typed binding/runtime key/result。

#### 4.5 Standards 轴汇总

```text
新增 Important：1（owner 未收敛时手工释放 fence）
新增 Minor：1（并发测试支撑逻辑重复）
延续 Important Gate：1（完整 suite 未全绿）
延续 Minor：1（Channel/Supervisor/Repository 结构债务）
新增生产代码 finding：0
```

---

### 5. 验证记录

#### 5.1 干净合成快照

测试基线为 `cc4c3eae` 的 Git archive，仅叠加：

```text
backend/tests/test_feishu_supervisor.py
backend/tests/test_gateway_lifespan_shutdown.py
```

两个快照文件的 blob hash 分别与当前工作区一致：

```text
test_feishu_supervisor.py:
96a0954978538e47bb4ac49c9fa0b1ca3fb82a4d

test_gateway_lifespan_shutdown.py:
498333614c0149d3a8d3d3cbb56ffc1527e7a6c6
```

生产 `supervisor.py` 及其他 M4 工作区差异均未进入测试。

#### 5.2 Shutdown 竞态定向回归

```text
test_shutdown_remains_retryable_while_quiescing_transport_cannot_stop
test_stop_failure_preserves_active_runtime_and_status
test_lifespan_does_not_mark_supervisor_complete_with_quiescing_owner

3 passed, 1 warning in 11.15s
```

Gateway 目标用例隔离重复：

```text
5/5 passed
```

这些测试覆盖正常 recovery 分支，不会进入 owner 永不收敛的错误 cleanup 分支，因此不能关闭 4.1。

#### 5.3 Repository + Router + Supervisor + Gateway lifespan 聚合

```text
round 1: 91 passed, 1 warning in 65.77s
round 2: 91 passed, 1 warning in 67.70s
```

连续两轮证明第二十五轮的正常调度竞态已关闭。

#### 5.4 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

172 passed, 5 warnings in 40.49s
```

#### 5.5 静态、格式、编译与差异检查

```text
ruff check <两个修复测试文件>
All checks passed!

ruff format --check <两个修复测试文件>
2 files already formatted

python -m compileall <两个修复测试文件>
passed

git diff --check HEAD -- <两个修复测试文件>
passed

git diff --check -- <第二十五轮修复报告>
passed
```

---

### 6. 尚未关闭的 Review / 发布 Gate

1. 删除两个 cleanup 分支中的手工 `fence.release()`；owner 未收敛时抛出明确 cleanup error，并与主体错误一起保留。
2. 最好增加或抽取可直接验证“owner 未收敛时不得 release fence”的测试 helper/负向回归，避免仅靠正常 recovery 测试。
3. 修复后重跑三个 shutdown 竞态用例、连续两轮 91 项同进程聚合及正式五文件 M3 Gate。
4. 在 Linux CI 或具备 Windows symlink、POSIX shell 与可写 live-test 目录的环境执行完整 backend suite。
5. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 runtime claim/release、shutdown retry 与 row-lock 事务语义。
6. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
7. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
8. Channel/Supervisor/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 7. 最终判定

第二十五轮修复已经消除正常恢复路径的自然调度竞态：目标重复、连续两轮 91 项聚合和正式 M3 Gate 均全绿。本轮 Spec 轴没有 finding，生产实现也没有纳入新的修改。

但两个异常 cleanup 分支仍会在 Supervisor 保留 process-local owner 时手工释放 leader fence，并且不把 ownership 未收敛作为第二个 cleanup error。该行为违反 M3 fail-closed fencing 契约，也与第三个同根因测试的正确 cleanup 实现不一致。

**第二十五轮正常恢复路径：Pass。**
**第二十五轮完整 Standards Important：Partial Pass。**
**M3 聚合正常路径 Gate：Pass。**
**仓库级 Ready to merge / production release：No。**

当前 M4 工作区变更不在本轮范围内，不能用于覆盖或解释本轮 M3 结论。

<a id="m3-r26-fix"></a>

## 第 26 轮修复报告

**日期：** 2026-07-24
**分支：** `codex/m3-feishu-supervisor`
**基线 / 当前 HEAD：** `cc4c3eaeb6f0abc5d6c8a2314005edc32014fa9c`
**对应 Review：** `2026-07-24-m3-feishu-channel-partial-code-twenty-sixth-review.md`

### 1. 结论

第二十六轮新增的 Standards Important 已关闭：

- owner 未收敛时，测试 cleanup 不再调用 `shutdown()`；
- owner 未收敛时，禁止手工调用 `fence.release()`；
- cleanup 会抛出明确 `AssertionError`；
- 主体失败、ownership cleanup 失败与 Gateway engine dispose 失败会同时保留；
- leader fence 在 unresolved ownership 场景保持持有。

第二十六轮新增的 Duplicated Code Minor 也已同步处理。三个 shutdown/stop-failure 业务场景现在共享 barrier、durable token 等待、process-local owner 等待、条件 shutdown 和错误聚合实现，避免再次出现测试分支漂移。

**第二十六轮范围内没有未关闭的 M3 P1/P2 或 Standards Important。**

本轮没有修改生产实现。完整 backend suite、真实 PostgreSQL 与双 Feishu App 仍属于未关闭的仓库/发布环境 Gate。

---

### 2. Finding 处理结果

| Finding | 状态 | 修复 | 回归证据 |
|---|---|---|---|
| Standards Important：ownership 未收敛时 cleanup 手工释放 leader fence | 已关闭 | `finish_supervisor_cleanup()` 在 owner 未清除时 fail closed，抛出明确 `AssertionError`，不 shutdown、不 release fence。 | 新负向回归修复前稳定红、修复后连续 5 次通过。 |
| Standards Important：未收敛 ownership 未作为 cleanup error 保留 | 已关闭 | helper 异常进入 `cleanup_errors`；统一错误聚合保留主体与所有 cleanup cause。 | 新双错误回归通过；Gateway dispose 仍在独立 `try` 中执行。 |
| Standards Minor：并发测试支撑逻辑重复并发生规则漂移 | 已关闭 | 提取 `tests/support/feishu_shutdown.py`，统一 barrier、token/owner 等待、cleanup shutdown 和错误聚合。 | 三个业务回归共同通过；四文件聚合扩展为 93 项并连续两轮全绿。 |
| Important Gate：完整 backend suite 未全绿 | 未关闭，平台/环境 Gate | 本轮没有修改 symlink、LocalSandbox 或 live bash 环境。 | 沿用此前完整 suite 分类结果。 |
| Minor：Channel/Supervisor/Repository 结构债务 | 已登记，未混改 | 本轮只整理测试支撑，不拆分生产模块。 | 留作独立架构任务。 |

---

### 3. 红绿验证

#### 3.1 行为保持的 seam 提取

原错误逻辑嵌在两个测试的 `finally` 内，无法独立驱动。首先把现有行为原样提取为 `finish_supervisor_cleanup()`，两个调用方切换到 helper 后，三个正常 shutdown 业务回归仍通过：

```text
3 passed, 1 warning in 13.13s
```

这一步只建立测试 seam，没有改变 fail-open 行为。

#### 3.2 Red

新增负向回归构造永不清除 `owned_binding_ids` 的 Supervisor，并断言：

- cleanup 必须抛出 ownership convergence error；
- `shutdown_calls == 0`；
- leader fence 仍为 held。

修复前：

```text
FAILED test_shutdown_test_cleanup_preserves_fence_when_ownership_does_not_converge
Failed: DID NOT RAISE <class 'AssertionError'>
```

旧 helper 在该分支直接调用 `fence.release()` 并正常返回，精确复现第二十六轮 finding。

#### 3.3 Green

修复后：

```text
1 passed, 1 warning in 1.02s
```

负向用例连续重复：

```text
5/5 passed
```

---

### 4. 共享测试支撑契约

新增 `backend/tests/support/feishu_shutdown.py`：

#### 4.1 `CleanupRetryBarrier`

- 对第二次及后续 stop attempt 设置 `entered`；
- 只有测试显式设置 `release` 后才继续；
- delegate stop 成功后设置 `recovered`；
- 所有业务测试在 `finally` 无条件设置 `release`。

#### 4.2 `wait_for_runtime_token_clear`

- 通过 owner-scoped repository read 等待精确 durable token 清除；
- binding 意外消失或超时会抛明确 `AssertionError`；
- 第二次 shutdown 不能先于 durable fencing 收敛。

#### 4.3 `wait_for_supervisor_ownership`

- 等待 `owned_binding_ids == ()`；
- 超时必须抛出 `Supervisor ownership did not converge during test cleanup`；
- 不提供任何释放 leader fence 的能力。

#### 4.4 `finish_supervisor_cleanup`

- 先等待 process-local ownership；
- owner 未收敛：不 shutdown、不 release fence，直接失败；
- owner 已收敛且 shutdown 未完成：才调用同一 Supervisor 的 shutdown retry；
- 传入 fence 时仅检查其状态，不具备 `release()` 接口。

#### 4.5 `raise_test_cleanup_errors`

- 只有一个错误时保留原异常类型；
- 主体与 cleanup 同时失败时使用 `BaseExceptionGroup`；
- Gateway 用例会依次收集 ownership cleanup 和 engine dispose 错误。

---

### 5. 代码与文档变更

- `backend/tests/support/feishu_shutdown.py`
  - 新增共享 cleanup retry barrier；
  - 新增 durable token 与 local owner 收敛等待；
  - 新增 fail-closed cleanup shutdown；
  - 新增统一错误聚合。
- `backend/tests/test_feishu_supervisor.py`
  - 新增 unresolved ownership/fence 负向回归；
  - 新增主体与 cleanup 双错误回归；
  - 两个 stop/shutdown 场景改用共享 helper。
- `backend/tests/test_gateway_lifespan_shutdown.py`
  - Gateway lifespan 场景改用共享 helper；
  - engine disposal 继续独立执行并参与错误聚合。
- `backend/README.md`
  - 记录测试 cleanup 的 fail-closed fencing 契约。
- `backend/CLAUDE.md`
  - 固化共享 helper、禁止手工 release fence 和多错误保留要求。

本轮没有修改 `backend/app/channels/supervisor.py`。工作区原有的 M4 production/frontend、配置和验收改动均未纳入本轮修复。

---

### 6. 自动化验证

#### 6.1 干净合成快照

测试对象为 `cc4c3eae` Git archive，仅叠加：

```text
backend/tests/support/feishu_shutdown.py
backend/tests/test_feishu_supervisor.py
backend/tests/test_gateway_lifespan_shutdown.py
```

工作区与快照 SHA-256 一致：

```text
test_feishu_supervisor.py:
19BB2FAF4A7C814EF62B8905D1B326E3CF70201E63932884554D8214430F9294

test_gateway_lifespan_shutdown.py:
C18BE39D95F78B8DE33187A9CDFE8C5DACA817E50B4D6D42B575000226BCA10D

support/feishu_shutdown.py:
962F16617E93CA4A76D573DCE0CCE58661F1FA1997F2AD244FCC80F6A5EDEC7F
```

#### 6.2 关键定向回归

```text
unresolved owner must preserve fence
body + cleanup errors must both survive
quiescing transport shutdown retry
active runtime stop failure
Gateway lifespan quiescing owner

5 passed, 1 warning in 15.63s
```

#### 6.3 Repository + Router + Supervisor + Gateway lifespan 聚合

新增两个负向回归后，聚合从 91 项增加到 93 项。

最终源码连续两轮：

```text
round 1: 93 passed, 1 warning in 63.01s
round 2: 93 passed, 1 warning in 82.84s
```

#### 6.4 正式五文件 M3 Gate

```text
tests/test_feishu_supervisor.py
tests/test_feishu_parser.py
tests/test_feishu_websocket_lifecycle.py
tests/test_gateway_services.py
tests/test_harness_boundary.py

174 passed, 5 warnings in 50.71s
```

#### 6.5 静态、格式与编译

```text
ruff check <三个测试文件>:
All checks passed!

ruff format --check <三个测试文件>:
3 files already formatted

compileall <三个测试文件>:
passed
```

---

### 7. 尚未关闭的发布 Gate

1. 在 Linux CI 或具备 Windows symlink、POSIX shell 与可写 live-test 目录的环境执行完整 backend suite。
2. 在真实 PostgreSQL CI 设置 `REQUIRE_POSTGRES_TESTS=1`，验证 runtime claim/release、shutdown retry 与 row-lock 事务语义。
3. 使用两个真实 Feishu App 验证 near-deadline ready、failed/non-cooperative stop、credential rotation、Gateway shutdown/restart、scanner child failure 与 attachment recovery。
4. 生产同构环境继续保持 M3 v1 单 Published Feishu Supervisor Gateway，并遵守 pre-fence 版本停机升级要求。
5. Channel/Supervisor/Repository 职责拆分作为 correctness 合并后的独立架构任务处理。

---

### 8. 最终判定

**第二十六轮 Standards Important：Pass。**
**第二十六轮 Duplicated Code Minor：Pass。**
**第二十六轮范围内已知 M3 P1/P2：0。**
**M3 聚合 Review Gate：Pass（连续两轮 93/93）。**
**正式五文件 M3 Gate：Pass（174/174）。**
**仓库级 Ready to merge / production release：No，仍受平台与真实环境 Gate 限制。**

