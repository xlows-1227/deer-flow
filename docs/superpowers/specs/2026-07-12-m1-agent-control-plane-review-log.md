# 多租户 Agent 发布平台 — M1 控制平面代码复审记录（合并版）

**合并日期：** 2026-12-28
**说明：** 本文由 M1 控制平面的 16 轮历次代码复审合并而成，按轮次顺序完整保留每轮原文；重复的关联文档样板已上移到文首目录。

**关联文档：**

- 设计文档：[2026-07-12-multi-tenant-agent-publishing-design.md](./2026-07-12-multi-tenant-agent-publishing-design.md)
- 开发计划：[2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)
- 实现规格：[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md)

## 目录

- <a href="#m1-r1"></a>第 1 轮复审
- <a href="#m1-r2"></a>第 2 轮复审
- <a href="#m1-r3"></a>第 3 轮复审
- <a href="#m1-r4"></a>第 4 轮复审
- <a href="#m1-r5"></a>第 5 轮复审
- <a href="#m1-r6"></a>第 6 轮复审
- <a href="#m1-r7"></a>第 7 轮复审
- <a href="#m1-r8"></a>第 8 轮复审
- <a href="#m1-r9"></a>第 9 轮复审
- <a href="#m1-r10"></a>第 10 轮复审
- <a href="#m1-r11"></a>第 11 轮复审
- <a href="#m1-r12"></a>第 12 轮复审
- <a href="#m1-r13"></a>第 13 轮复审
- <a href="#m1-r14"></a>第 14 轮复审
- <a href="#m1-r15"></a>第 15 轮复审
- <a href="#m1-r16"></a>第 16 轮复审

<a id="m1-r1"></a>

## 第 1 轮复审

**状态：** 已评审，待修复
**日期：** 2026-07-12

**评审范围：**

- 分支：`feat/m1-agent-control-plane`
- 基线：`680507df45e1baccfe35e40177563fc612403033`
- 评审头：`262dc71aab38492e7a1e667f05a012bd68f48907`
- 范围：M1 控制平面与 Release 管理实现，包括持久化实体/仓储、草稿服务、发布服务、导入服务、Gateway 路由、对话式工具镜像写入，以及对应测试

---

### 1. 评审结论

本次 M1 实现的整体方向与设计文档一致，核心骨架已经搭建完成：

- 已引入 `published_agents` / `agent_drafts` / `agent_releases` / `skill_revisions` 等新实体；
- 已实现草稿编辑、发布校验、不可变 Release、回滚、导入旧 Agent 的主流程；
- 已补充较完整的单元测试与集成测试；
- 关键 M1 测试在本地抽样执行中通过。

但当前实现仍存在数项阻断性问题，尚不建议合并进入主干：

1. 存在会在 PostgreSQL 下直接失败的主键长度问题；
2. 真实 Gateway 启动链路未把新服务接通，控制平面接口在运行环境中不可用；
3. 草稿 PATCH 的并发冲突处理不是原子的，会出现“返回 409 但部分字段已经写入”的数据一致性问题。

除此之外，还存在若干重要但非立即阻断的问题，包括 Skill 可见性元数据不可信、并发发布下的唯一键竞争、以及对话式创建/更新与草稿事实来源未完全对齐。

**结论：当前 M1 不满足“Ready to merge”标准，建议先修复本文列出的 Critical 与 Important 问题后再进入下一里程碑。**

---

### 2. 做得好的部分

- 持久化模型、仓储、发布服务、导入服务和路由边界基本清晰，仍然遵守了 harness / app 分层约束。
- `agent_releases` 的“无 update API”设计与测试联动，较好地落实了 Release 不可变约束。
- `content_store` 抽象和 `LocalContentStore` 的原子写入思路合理，为后续对象存储替换预留了空间。
- 发布校验器单独拆出为纯函数，便于测试与后续扩展。
- M1 相关测试覆盖面较完整，尤其是 repo、draft service、publish service、import service 与 router 层都有专门用例。

---

### 3. 发现的问题

#### 3.1 Critical-1：ID 列长度与实际生成值不匹配，PostgreSQL 下会直接插入失败

**相关文件：**

- [published_agent/model.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/published_agent/model.py#L41)
- [published_agent/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/published_agent/sql.py#L89)
- [agent_release/model.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/agent_release/model.py#L39)
- [agent_release/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/agent_release/sql.py#L67)
- [skill_revision/model.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/model.py#L36)
- [skill_revision/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/sql.py#L58)

**问题说明：**

多个主键 / 外键列声明为 `String(32)`，但实际生成的 ID 为：

- `pa_` + 32 位 hex，长度 35
- `rel_` + 32 位 hex，长度 36
- `skr_` + 32 位 hex，长度 36

例如：

- `PublishedAgentRow.id` 是 `String(32)`，但 `PublishedAgentRepository.create_agent()` 生成 `pa_{uuid4().hex}`
- `AgentReleaseRow.id` 是 `String(32)`，但 `AgentReleaseRepository.create()` 生成 `rel_{uuid4().hex}`
- `SkillRevisionRow.id` 是 `String(32)`，但 `SkillRevisionRepository.get_or_create()` 生成 `skr_{uuid4().hex}`

SQLite 对字符串长度基本不做强校验，因此测试可以通过；PostgreSQL 会按列宽严格校验，插入时会直接报错。

**影响：**

- 违反 M1 规格中“SQLite / PostgreSQL 均可执行”的要求；
- 真实生产环境如果使用 PostgreSQL，将在创建 Agent、创建 Release 或写 Skill Revision 时直接失败；
- 同类问题还会连带影响 `current_release_id`、`agent_drafts.agent_id`、Release 子表引用等字段。

**建议修复：**

- 将相关 ID / FK 列统一扩为足以容纳当前 ID 格式的长度，例如 `String(40)` 或 `String(64)`；
- 同步修正 Alembic 迁移与测试断言；
- 补一个 PostgreSQL 真实写入测试，而不只是 SQLite create_all / migration 测试。

---

#### 3.2 Critical-2：真实 Gateway 启动链路没有把新服务挂到 `app.state`，控制平面接口实际不可用

**相关文件：**

- [published_agents.py](/D:/cursorcode/deer-flow/backend/app/gateway/routers/published_agents.py#L47)
- [app.py](/D:/cursorcode/deer-flow/backend/app/gateway/app.py#L176)
- [factory.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/factory.py#L17)
- [factory.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/factory.py#L56)

**问题说明：**

路由层明确依赖：

- `request.app.state.draft_service`
- `request.app.state.publish_service`
- `request.app.state.import_service`

但在 `app.gateway.app.lifespan()` 中并没有任何地方为这三个字段赋值。也就是说，测试里虽然通过 dependency override 可以跑通，但真实 Gateway 启动后，请求这些接口会直接走到：

- `503 Published-agent service not available`
- `503 Publish service not available`
- `503 Import service not available`

进一步看，`build_publish_service()` 本身也未完成 wiring：它只传了 repo 和 content_store，没有传 `PublishService.__init__()` 所需的 `skills_index`、`connector_repo`、`model_index`、`tool_group_whitelist` 等必需参数，因此就算接到启动链路里，也无法正确构造。

**影响：**

- M1 的核心交付“通过 Gateway API 完成创建 / 编辑 / 发布 / 回滚”在真实运行环境中并未成立；
- 当前 router 测试给出的是“伪接通”信号，无法代表生产可用性；
- 后续 M4 前端如果直接接这些接口，会立刻遇到运行时 503。

**建议修复：**

- 在 Gateway lifespan 或等价启动路径中，显式构建并挂载 `draft_service`、`publish_service`、`import_service`；
- 完成 `build_publish_service()` 依赖注入，包括：
  - 平台 Skill 索引
  - Connector repo 适配器
  - 可用模型索引
  - 平台 tool group 白名单
  - 平台 quota 默认值
- 增加一个真实 `create_app()` / lifespan 级测试，验证路由不依赖测试 override 也能获得 service。

---

#### 3.3 Critical-3：`PATCH /draft` 的 revision 冲突不是原子的，返回 409 时子表改动可能已经落库

**相关文件：**

- [published_agents.py](/D:/cursorcode/deer-flow/backend/app/gateway/routers/published_agents.py#L170)
- [draft_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/draft_service.py#L132)

**问题说明：**

当前 `PATCH /api/published-agents/{agent_id}/draft` 的执行顺序是：

1. 如果请求包含 `skills`，先执行 `service.set_skills(...)`
2. 如果请求包含 `connector_grants`，先执行 `service.set_connector_grants(...)`
3. 最后才执行带 `revision` 检查的 `service.update_draft(...)`

这意味着：

- 当 `revision` 已过期时，主 draft 行会因为 optimistic concurrency 返回 409；
- 但 `skills` / `connector_grants` 子表已经先被替换成功。

本地复现结果如下：

- 第二次 PATCH 返回 `409`
- 随后 GET draft，`skills` 已经变成新的值

也就是接口表现为“失败”，但数据已经部分生效。

**影响：**

- 违反 draft 更新的原子性预期；
- 会导致并发编辑下出现难以排查的数据错乱；
- 破坏 M1 规格中 revision 冲突用于防止覆盖写的语义。

**建议修复：**

- 将 draft 主表和子表的更新合并到同一个事务、同一个 revision 检查之下；
- 最好把 `skills` / `connector_grants` 的替换下沉到一个统一的 `update_draft_bundle(...)` 服务方法中；
- 增加回归测试：带过期 `revision` 的 PATCH 返回 409 后，draft 主表与子表都必须保持不变。

---

#### 3.4 Important-1：Skill 的 `source` / `visibility` 元数据目前信任调用方输入，导入流程还会误标私有 Skill

**相关文件：**

- [draft_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/draft_service.py#L132)
- [import_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/import_service.py#L152)
- [publish_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/publish_service.py#L168)
- [skills_index.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/skills_index.py#L16)

**问题说明：**

当前逻辑只验证“某个 skill 是否可被当前 owner 选择”，但不会重新推导该 skill 的真实来源分类：

- `DraftService.set_skills()` 直接接受请求里的 `source`
- `AgentImportService.import_agent()` 对所有可导入 skill 一律写成 `source="public"`
- `PublishService.publish()` 直接依据 `entry["source"]` 决定 `owner_user_id` 和 `visibility`

这会带来两个问题：

1. 客户端可以把本应为 public 的 skill 写成 private，或反之；
2. 导入旧 Agent 时，如果 skill 实际是当前用户的私有 skill，也会被误记成 public revision。

**影响：**

- 污染 `skill_revisions` 中的 ownership / visibility 元数据；
- 与设计文档中“平台自己记录 ownership/visibility 分类”的原则不一致；
- 为后续发布比对、权限审计、M2 resolver 及 M4 UI 带来隐性偏差。

**建议修复：**

- 不信任请求方传入的 `source`；
- 由 `SkillsIndex` 暴露更完整的元数据查询，例如 `resolve(name, owner_user_id) -> {visibility, owner}`；
- 导入流程和发布流程统一按平台解析结果写入，不从客户端或 legacy config 直接继承 `source`。

---

#### 3.5 Important-2：并发发布的唯一键竞争未处理，`release_no` 与 `skill_revision` 都可能在竞争下报 500

**相关文件：**

- [agent_release/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/agent_release/sql.py#L53)
- [skill_revision/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/sql.py#L38)
- [publish_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/publish_service.py#L179)

**问题说明：**

当前并发路径中存在两个典型的“先查后插”竞争窗口：

1. `next_release_no()` 用 `MAX(release_no)+1` 计算下一个号；
2. `SkillRevisionRepository.get_or_create()` 先查是否存在，再决定插入。

在并发 publish 场景下：

- 两个请求可能同时得到相同的 `release_no`；
- 两个请求也可能同时认为某个 skill revision 不存在，然后一起插入同一唯一键；
- 当前代码没有对 `IntegrityError` 做重试或转换，因此最终更可能变成 500。

**影响：**

- 不能稳定满足开发计划里“连续发布得到 1,2,3 且不重复”的要求；
- 生产环境中会出现偶发 publish 失败；
- 这类问题在单线程 SQLite 测试下不容易暴露。

**建议修复：**

- 为 `release_no` 分配引入数据库级并发保护，例如：
  - 在同一事务内锁定 agent 相关行后分配；
  - 或直接依赖唯一键冲突重试；
- 为 `skill_revisions.get_or_create()` 增加唯一键冲突后的重新读取逻辑；
- 补充并发测试，而不是只验证串行场景。

---

#### 3.6 Important-3：对话式 `setup_agent` / `update_agent` 没有把所有关键字段同步进 draft 事实来源

**相关文件：**

- [setup_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py#L16)
- [setup_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py#L101)
- [update_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py#L36)
- [update_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py#L277)

**问题说明：**

当前“文件系统写入后 best-effort 镜像到 draft”只同步了部分字段：

- `setup_agent` 只创建了 draft identity，没有把 `soul_markdown`、`description`、`skills` 同步进去；
- `update_agent` 只镜像了 `soul`、`model`、`tool_groups`，没有同步 `description` 和 `skills`。

这意味着对话式创建 / 更新一个 Agent 后，Studio 侧看到的 draft 可能和真实文件系统状态不一致。

**影响：**

- 不满足 M1 规格中“结构化编辑与对话式编写落到同一个事实来源”的目标；
- M4 Studio 上线后，用户可能看到缺字段、旧字段或错误字段；
- 后续 publish 可能基于不完整 draft 生成错误 Release。

**建议修复：**

- 将 `setup_agent` / `update_agent` 的镜像逻辑补全到和文件系统写入同等语义；
- 至少同步：
  - `soul_markdown`
  - `description`
  - `skills`
  - `tool_groups`
  - `model_name`
- 为这两条工具补单元测试，验证文件系统状态与 draft 状态一致。

---

#### 3.7 Important-4：部分路由的 HTTP 语义与实现规格不一致

**相关文件：**

- [publish_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/publish_service.py#L136)
- [published_agents.py](/D:/cursorcode/deer-flow/backend/app/gateway/routers/published_agents.py#L255)
- [published_agents.py](/D:/cursorcode/deer-flow/backend/app/gateway/routers/published_agents.py#L274)

**问题说明：**

当前有两处契约偏差：

1. `publish()` 找不到 agent 时抛 `PublishError(AGENT_NOT_FOUND)`，router 统一映射成 `422 publish_validation_failed`，而不是规格要求的 `404`；
2. `GET /{agent_id}/releases` 对跨 owner 或不存在的 agent 返回空数组，而不是 `404`。

**影响：**

- 前端很难区分“资源不存在”和“资源存在但当前没有历史”；
- 与 M1 实现规格中的 API 契约不一致；
- 会给 M4 前端和后续外部说明文档带来歧义。

**建议修复：**

- 将“找不到 agent”与“发布校验失败”分开建模；
- 对不存在或跨 owner 的 release history 查询返回明确 `404`；
- 补一组契约测试，锁定这些状态码行为。

---

### 4. 验证记录

本次评审执行了以下验证：

#### 4.1 M1 相关测试抽样

执行：

```powershell
$env:PYTHONPATH='.'
cd backend
uv run pytest tests/test_published_agent_repo.py tests/test_agent_release_repo.py tests/test_draft_service.py tests/test_publish_service.py tests/test_published_agents_router.py tests/test_agent_import.py -q
```

结果：

- `57 passed`

执行：

```powershell
$env:PYTHONPATH='.'
cd backend
uv run pytest tests/test_publish_validation.py tests/test_publishing_content_store.py tests/test_publish_instructions.py -q
```

结果：

- `30 passed`

#### 4.2 运行时接线验证

执行：

```python
from app.gateway.app import create_app
app = create_app()
print(hasattr(app.state, 'draft_service'), hasattr(app.state, 'publish_service'), hasattr(app.state, 'import_service'))
```

结果：

```text
False False False
```

说明真实 `create_app()` 结果中没有挂载这三个 service。

#### 4.3 PATCH 原子性复现

执行了一个最小复现脚本：

1. 创建 agent
2. 用 `revision=1` 成功更新一次 draft
3. 再用过期 `revision=1` 提交一个只改 `skills` 的 PATCH
4. 读取当前 draft

结果：

- PATCH 返回 `409`
- 但 `draft.skills` 已经被改成新值

说明当前冲突处理存在“失败但部分生效”的一致性问题。

#### 4.4 ID 长度验证

执行：

```python
print(len('pa_' + 'a'*32), PublishedAgentRow.__table__.c.id.type.length)
print(len('rel_' + 'a'*32), AgentReleaseRow.__table__.c.id.type.length)
print(len('skr_' + 'a'*32), SkillRevisionRow.__table__.c.id.type.length)
```

结果：

```text
35 32
36 32
36 32
```

说明列宽与实际生成值不一致。

---

### 5. 建议修复顺序

建议按以下顺序处理：

1. 修复所有 ID / FK 列宽问题，并同步更新 Alembic；
2. 打通真实 Gateway 启动链路，把 3 个 service 正确挂到 `app.state`，并补充非 override 的 app-level 测试；
3. 重构 draft PATCH 更新流程，保证主表与子表在 revision 约束下原子提交；
4. 收紧 Skill 来源元数据生成逻辑，不再信任客户端 `source`；
5. 为并发发布路径补唯一键冲突处理与测试；
6. 补齐 `setup_agent` / `update_agent` 与 draft 的字段对齐；
7. 收敛路由返回码，使其与 M1 实现规格一致。

---

### 6. 最终评审结论

**Ready to merge：No**

**原因：**

- 存在会在 PostgreSQL 下直接失败的 schema 问题；
- 真实运行环境中的 Gateway 路由尚未接通；
- 草稿 PATCH 存在明确的数据一致性缺陷。

在上述问题修复之前，不建议将本次 M1 作为可交付完成态推进到下一里程碑。

<a id="m1-r2"></a>

## 第 2 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-12

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第一轮评审头：`262dc71aab38492e7a1e667f05a012bd68f48907`
- 第二轮复审头：`f0e4c3d367bcffdd1ae69726fb13c8d7d1a9c739`
- 本轮重点：验证第一轮 Critical / Important 修复是否真实满足 M1 规格、开发计划和生产可合并标准
- 修复提交：
  - `c06641f5 fix(m1): PostgreSQL-safe ID widths + wire services into Gateway lifespan`
  - `4131c521 fix(m1): atomic draft PATCH — main + sub-tables under one revision check`
  - `178403bf fix(m1): authoritative skill metadata, publish races, tool mirror, status codes`
  - `f0e4c3d3 docs(m1): update impl spec with code-review fixes`

---

### 1. 复审结论

第一轮指出的部分问题已经有实质性改善：

- Gateway lifespan 已经挂载 draft / publish / import services；
- 过期 revision 的串行 PATCH 不再先写子表后返回 409；
- 发布时 Skill 的 source / visibility 已改为从平台索引推导；
- 缺失 agent 的发布与 release history 的 404 语义已经收敛。

但当前修复仍未达到可合并标准。第二轮复审仍发现 **2 个 Critical** 与 **5 个 Important** 问题，其中 Critical 问题分别会影响 PostgreSQL 迁移可用性和 draft 乐观并发的真实原子性。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Gateway 接线已打通**：真实 app lifespan 会构建并挂载控制平面服务，且工厂方法已补齐主要依赖。
- **串行 stale revision PATCH 已修复**：过期 revision 请求返回 409 时，已覆盖第一轮复现的“子表先被替换”场景。
- **发布侧 Skill 元数据不再信任客户端 source**：发布服务会基于 `SkillsIndex.get()` 的权威元数据写入 release / skill revision。
- **HTTP 404 语义修复**：缺失 agent 的发布请求与 release history 查询已按资源不存在返回 404。

---

### 3. 仍需修复的问题

#### 3.1 Critical-1：PostgreSQL ID 迁移仍不完整，且不具备升级安全性

**相关文件：**

- [2026_07_12_agent_releases.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_agent_releases.py#L35)
- [skill_revision/model.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/model.py#L36)

**问题说明：**

运行时 ORM 的 `SkillRevisionRow.id` 已扩为 `String(64)`，但 Alembic 迁移里 `skill_revisions.id` 仍是 `String(32)`。实际 ID 为 `skr_` + 32 位 hex，长度 36，PostgreSQL 会拒绝写入。

此外，修复是直接编辑既有迁移文件，而不是新增纠偏迁移。已经应用过第一版迁移的数据库仍会保留旧列宽，即使代码更新也不会自动变宽。

**影响：**

- 新库从迁移初始化时仍可能建出错误 schema；
- 已部署或已本地应用旧迁移的数据库无法被升级修复；
- 与 M1 “SQLite / PostgreSQL 均可执行”的验收目标不一致。

**建议修复：**

- 修正新建迁移中的 `skill_revisions.id` 列宽；
- 新增一个 Alembic revision，显式 widen 已存在库中的所有受影响 ID / FK 列；
- 增加 migrated-schema 写入测试，验证通过迁移链建库后可以插入 `skr_` 长 ID。

---

#### 3.2 Critical-2：Draft 乐观并发仍不是数据库级原子 CAS

**相关文件：**

- [published_agent/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/published_agent/sql.py#L292)
- [published_agent/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/published_agent/sql.py#L328)

**问题说明：**

`update_bundle()` 当前仍是：

1. 先加载 draft 行；
2. 在 Python 中判断 `draft.revision != revision`；
3. 修改主表与子表；
4. `commit()`。

这修复了“串行 stale revision”场景，但没有修复两个事务同时读取同一 revision 的并发场景。两个 session 都可以读到 revision=N，通过 Python 检查后分别写入并提交，最终都把 revision 写成 N+1，造成 lost update。

**影响：**

- M1 规格中“revision 防止并发覆盖写”的语义仍不成立；
- 用户在 Studio 或 API 并发编辑时仍可能悄悄覆盖对方修改；
- 现有测试只覆盖顺序过期请求，不覆盖真正同时读取同一 revision 的竞争窗口。

**建议修复：**

- 使用条件更新：`UPDATE agent_drafts SET ... WHERE agent_id = ? AND owner_user_id = ? AND revision = ?`；
- 通过 rowcount 判断是否抢到 revision；
- 只有抢到后才在同一事务中替换 skills / connector grants；
- 增加双 session 并发测试，证明同一 revision 只能有一个提交成功。

---

#### 3.3 Important-1：发布仍不是单一事务，可能产生孤儿 Release 或指针回退

**相关文件：**

- [publish_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/publish_service.py#L194)
- [publish_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/publish_service.py#L218)

**问题说明：**

`PublishService.publish()` 现在先通过 `AgentReleaseRepository.create()` 创建 release 并提交，再调用 `PublishedAgentRepository.set_current_release()` 更新当前指针。这两个动作不在同一个事务中。

并发 publish 下还存在顺序回退风险：较早分配的 release 可能较晚完成指针更新，从而把 `current_release_id` 指回更旧的 release。

**影响：**

- 指针更新失败会留下不可达的孤儿 release；
- 并发发布可能让当前指针不是最新 release；
- “发布即不可变快照 + 原子切换线上指针”的规格语义没有完全落地。

**建议修复：**

- 将 skill revision upsert、release row、release 子表、current pointer 切换放入同一 unit-of-work / session；
- 只针对 release_no 唯一键冲突重试整个事务；
- 增加发布过程中指针失败与并发发布乱序的回归测试。

---

#### 3.4 Important-2：公开 Skill revision 的并发去重仍不受唯一约束保护

**相关文件：**

- [skill_revision/model.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/model.py#L46)
- [skill_revision/sql.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/persistence/skill_revision/sql.py#L69)

**问题说明：**

`skill_revisions` 的唯一约束是 `(skill_name, owner_user_id, content_checksum)`，但公开 skill 的 `owner_user_id` 为 `NULL`。SQLite 与 PostgreSQL 默认都允许唯一约束列中的多个 `NULL`，因此两个公开 skill revision 可以拥有相同 `(skill_name, NULL, content_checksum)`。

当前 `IntegrityError` 重读逻辑对私有 skill 有帮助，但对公开 skill 不会触发，因为数据库不会认为它们冲突。

**本地验证：**

手工插入两个相同公开 skill revision 后，SQLite 返回：

```text
public_duplicate_rows=2
```

**影响：**

- 公开 skill 内容不变时可能产生多个 revision；
- Release 锁定的 skill revision 不再具备内容去重的不变量；
- 并发 publish 下会出现隐蔽的重复历史，而不是稳定复用。

**建议修复：**

- 将 scope 改为非空列，例如 `owner_scope='public'` 或 `owner_user_id_or_public`；
- 或使用兼容 PostgreSQL 的 `NULLS NOT DISTINCT` / coalesce 唯一索引方案，并明确 SQLite 测试策略；
- 增加 public/private 两类并发 get_or_create 测试。

---

#### 3.5 Important-3：生产可用性校验仍不准确

**相关文件：**

- [skills_index.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/skills_index.py#L38)
- [skills_index.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/skills_index.py#L56)
- [skills_index.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/skills_index.py#L106)
- [factory.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/factory.py#L47)
- [factory.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/factory.py#L137)

**问题说明：**

当前生产索引仍会把不可用资源视为可发布：

- `StorageSkillsIndex` 使用 `load_skills(enabled_only=False)`，`is_selectable_by()` 不检查 enabled；
- `ConnectorServiceRepo.get_instance()` 直接返回 connector 数据，不检查 active / enabled 状态；
- `build_publish_service()` 使用启动时静态读取的 app config 模型集，无法感知 `EffectiveConfigMiddleware` 合并后的用户自定义模型，也不能感知热更新。

**影响：**

- 被禁用的 skill 仍可能发布成功；
- 已禁用或不可用 connector 仍可能通过校验；
- 用户自定义模型可能被误报 `MODEL_NOT_AVAILABLE`。

**建议修复：**

- Skill 索引只暴露 enabled skill，或在 `is_selectable_by()` 显式检查 enabled；
- Connector adapter 按实例状态过滤，只返回 owner 有效且 active 的实例；
- 发布模型校验改为 owner/request-aware 的有效模型解析器，而不是启动时静态 set。

---

#### 3.6 Important-4：生产导入适配器仍会把私有 Skill 标成 public

**相关文件：**

- [factory.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/factory.py#L165)
- [import_service.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/publishing/import_service.py#L158)

**问题说明：**

`AgentImportService.import_agent()` 会在 `skills_index` 存在 `get()` 时读取 visibility；否则默认 public。生产工厂里的 `_OwnerAwareImportIndex` 只实现了 `is_selectable_by()`，没有实现 `get()`，因此实际生产导入路径仍会把 owner 私有 skill 写成 public。

**影响：**

- 第一轮 Important-1 在导入路径上仍未完全修复；
- 私有 skill 的 ownership / visibility 元数据会被污染；
- 后续权限审计和 Release 解析可能基于错误分类。

**建议修复：**

- 复用 `_OwnerAwareSkillsIndex`，或为 `_OwnerAwareImportIndex` 实现 `get()`；
- 增加真实 factory adapter 下的私有 skill 导入测试，而不是只测 fake index。

---

#### 3.7 Important-5：对话式 draft 镜像仍不完整

**相关文件：**

- [update_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py#L289)
- [setup_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py#L51)
- [setup_agent_tool.py](/D:/cursorcode/deer-flow/backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py#L63)

**问题说明：**

当前对话式工具镜像仍有三类缺口：

- `update_agent` 调用 `_persist_draft_update()` 时没有传 `description`；
- `setup_agent` 遇到重复 slug 会直接 return，导致重跑不会同步已有 draft；
- `setup_agent` 把 `soul_markdown` 与 `skills` 放在同一个 `update_draft_bundle()` 里，如果 legacy skill 不可解析，整个 bundle 被拒绝，soul 也不会落到 draft。代码注释说“identity + soul are still mirrored”，但实际没有保证。

**影响：**

- Studio 侧 draft 仍可能与文件系统 Agent 状态不一致；
- 用户重跑创建/更新工具时可能以为已同步，实际 draft 没变；
- 一个坏 skill 会阻断本应可以安全落库的 soul / identity 字段。

**建议修复：**

- 为 identity metadata 增加可更新路径，至少覆盖 description；
- duplicate slug 场景改为读取已有 agent 并同步草稿；
- 对不可解析 skill 做跳过和报告，不要阻断 soul / description / model 等有效字段写入；
- 测试不要只断言工具返回成功，还要断言 draft 最终状态。

---

### 4. 验证记录

#### 4.1 M1 与回归测试

执行：

```powershell
cd backend
$env:PYTHONPATH='.'
uv run pytest tests/test_published_agent_models.py tests/test_published_agent_repo.py tests/test_agent_release_models.py tests/test_agent_release_repo.py tests/test_skill_revision_repo.py tests/test_publishing_content_store.py tests/test_publish_instructions.py tests/test_draft_service.py tests/test_published_agents_router.py tests/test_publish_validation.py tests/test_publish_service.py tests/test_agent_import.py tests/test_published_agents_app_wiring.py tests/test_setup_agent_tool.py tests/test_update_agent_tool.py tests/test_harness_boundary.py tests/test_user_model_capabilities_migration.py -q
```

结果：

- `145 passed, 1 skipped`

#### 4.2 Ruff

对本分支变更的 Python 文件执行 Ruff，结果：

- `All checks passed!`

#### 4.3 公开 Skill revision NULL 唯一约束验证

在 SQLite 中直接构造相同 `(skill_name, owner_user_id=NULL, content_checksum)` 的两条公开 skill revision，结果：

```text
public_duplicate_rows=2
```

说明当前唯一约束不能保护公开 skill revision 去重。

#### 4.4 独立复核

第二 reviewer 独立执行重点测试，结果：

- `103 passed, 1 skipped`

独立复核结论与本轮主要发现一致。

---

### 5. 建议修复顺序

1. 先修复迁移链与 PostgreSQL schema 升级安全性；
2. 将 draft update bundle 改为数据库级 CAS，并补双 session 并发测试；
3. 重构 publish 为单一事务，覆盖 orphan release 与指针回退；
4. 修复 public skill revision 的 NULL 唯一约束问题；
5. 收紧生产可用性校验：enabled skill、active connector、owner-aware model；
6. 修复导入 factory adapter 的 `get()` 缺失；
7. 补齐 setup/update 工具镜像的 description、duplicate slug、unresolved skill 行为。

---

### 6. 最终复审结论

**Ready to merge：No**

本轮修复已经向正确方向推进，但仍有两个阻断项没有真正闭环：PostgreSQL 迁移仍可能建出错误 schema，draft 乐观并发仍不是数据库级原子写。建议完成上述 Critical 与 Important 修复后，再进行第三轮复审。

<a id="m1-r3"></a>

## 第 3 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-12

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第二轮复审头：`f0e4c3d367bcffdd1ae69726fb13c8d7d1a9c739`
- 第三轮复审头：`b8a4fcfd4be747272a1bb8542d1ddaa70d763fc5`
- 本轮修复提交：
  - `03d82c16 fix(m1): PostgreSQL migration + DB-level CAS draft updates + public skill dedup`
  - `b8a4fcfd fix(m1): single-transaction publish, availability guards, adapter get(), tool mirror`
- 本轮重点：逐项验证第二轮的 2 个 Critical 与 5 个 Important 是否真实关闭，并复核 M1 规格、开发计划与 PostgreSQL 升级安全性

---

### 1. 复审结论

本轮修复有明显进展：draft 更新的数据库级 CAS 已落地；Release 与 `current_release_id` 已进入同一事务；干净数据库中的 public Skill revision 已使用非空 scope 去重；禁用 Skill、导入 visibility、`update_agent` description 以及 soul/skills 分步镜像均有实质修复。

但当前版本仍未达到可合并标准。第三轮复审发现 **2 个 Critical、5 个 Important 与 4 个 Minor** 问题。两个 Critical 均位于纠偏迁移：新的 Alembic revision ID 超过 PostgreSQL `alembic_version.version_num` 的 32 字符上限；旧库如果已经存在重复 public Skill revisions，迁移会在创建新唯一约束时失败。

此外，生产模型可用性仍不感知用户自定义模型，Connector 仍不是严格的 `active` 白名单，发布事务尚未覆盖 Skill revision upsert，对话式镜像在重复 setup 与部分无效 Skill 场景仍会分叉。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Draft CAS 核心语义已修复**：`update_with_revision()` 与 `update_bundle()` 均使用条件 `UPDATE ... WHERE revision = ?`，通过 `rowcount` 判定唯一胜者；bundle 子表与主表在同一事务提交。
- **Release 与线上指针已原子化**：`AgentReleaseRepository.create_and_point()` 在同一 session/commit 中创建 Release、子表并切换 `current_release_id`，修复了原先两次提交的孤儿 Release 窗口。
- **新库 public Skill revision 去重已修复**：`owner_scope` 为 public Skill 提供非 NULL 唯一键，顺序重复发布能复用 revision。
- **禁用 Skill 已被发布校验拒绝**：`StorageSkillsIndex.is_selectable_by()` 显式检查 `enabled`。
- **导入 visibility 适配器已补齐**：生产 `_OwnerAwareImportIndex` 已实现 `get()`，不再因缺方法而默认写成 public。
- **对话式镜像有实质改善**：`update_agent` 已同步 description；soul/model/tool_groups 与 skills 分步提交，坏 Skill 不再阻断 soul 等字段落库。

---

### 3. Critical 问题

#### 3.1 Critical-1：Alembic revision ID 超过 PostgreSQL 版本表上限

**相关文件：**

- [2026_07_12_widen_published_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_published_agent_ids.py)
- [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py)

**问题说明：**

新迁移的 revision 为：

```text
2026_07_12_widen_published_agent_ids
```

该字符串长度为 **36**。仓库迁移测试与 Alembic 默认版本表均使用 `alembic_version.version_num VARCHAR(32)`。SQLite 不执行 `VARCHAR(n)` 长度约束，因此本地 SQLite 测试会通过；PostgreSQL 在 migration body 执行后写入版本号时会拒绝 36 字符值。

当前 PostgreSQL 测试依赖本地数据库，不可用时直接 skip；本轮验证中该项确实被跳过，所以现有绿灯没有覆盖这一阻断。

**影响：**

- PostgreSQL 无法升级到新的 head；
- Gateway 自动迁移捕获异常后继续启动，可能让应用运行在旧 schema 上；
- M1 “SQLite / PostgreSQL 均可执行”的 Review Gate 不成立。

**建议修复：**

- 将 revision ID 缩短到不超过 32 字符，例如 `2026_07_12_widen_agent_ids`；
- 使用真实 PostgreSQL 执行完整升级链并断言最终 version stamp；
- CI 中不要把 PostgreSQL 迁移测试作为可长期跳过项。

---

#### 3.2 Critical-2：纠偏迁移无法升级已存在重复 public revisions 的旧库

**相关文件：**

- [2026_07_12_widen_published_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_published_agent_ids.py)
- [agent_release/model.py](../../../backend/packages/harness/deerflow/persistence/agent_release/model.py)

**问题说明：**

旧 schema 的唯一约束是 `(skill_name, owner_user_id, content_checksum)`；public Skill 的 `owner_user_id=NULL`，因此数据库允许重复行。纠偏迁移当前执行：

1. 回填 `owner_scope = COALESCE(owner_user_id, 'public')`；
2. 直接创建 `(skill_name, owner_scope, content_checksum)` 唯一约束。

如果旧库已经产生重复 public revisions，两行都会被回填为相同 `owner_scope='public'`，唯一约束创建会失败。迁移没有先选择 canonical revision、重写 `agent_release_skills.skill_revision_id` 引用并删除重复行。

**本地复现：**

构造一个处于 `2026_07_12_agent_releases` 的旧 SQLite schema，插入两条相同 public revision 后执行自动升级，结果为：

```text
version=2026_07_12_agent_releases owner_scope_present=False
```

即升级没有到达新 head；自动迁移入口吞掉异常后返回，旧 schema 被保留。

**影响：**

- 最需要纠偏迁移的已有数据库可能无法升级；
- Gateway 可能继续启动，但 ORM 已开始读取不存在的 `owner_scope` 列，后续请求会 500；
- 已有 Release 对重复 revision 的引用无法自动收敛。

**建议修复：**

- 创建新唯一约束前，按 `(skill_name, owner_scope, checksum)` 选择 canonical revision；
- 将 `agent_release_skills.skill_revision_id` 全部改指 canonical revision；
- 删除重复 revision 后再创建唯一约束；
- 增加“旧库含重复 public revision 且被多个 Release 引用”的升级回归测试。

---

### 4. Important 问题

#### 4.1 Important-1：widen 迁移错误地放宽全部目标列的可空性

**相关文件：**

- [2026_07_12_widen_published_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_published_agent_ids.py)
- [agent_release/model.py](../../../backend/packages/harness/deerflow/persistence/agent_release/model.py)

**问题说明：**

迁移对 `_WIDEN` 中所有列统一调用：

```python
batch_op.alter_column(..., type_=sa.String(64), nullable=True)
```

该列表同时包含主键、必填关联列与唯一允许为空的 `published_agents.current_release_id`。完整 SQLite 迁移后的诊断结果为：

```text
agent_releases.agent_id_notnull=0 null_rows_inserted=1
```

也就是说，原本 `nullable=False` 的 `agent_releases.agent_id` 已被迁移放宽，且数据库实际接受无归属 Release。新库也会先创建正确 schema，再被纠偏迁移放宽。

**影响：**

- 数据库 schema 与 ORM 定义漂移；
- 数据库不再保护 Release/Revision 的必填归属关系；
- PostgreSQL 对主键执行 `nullable=True` 还可能导致迁移 DDL 失败。

**建议修复：**

- 在 `_WIDEN` 中记录每一列真实的 `existing_nullable` / 目标 nullable；
- 仅 `published_agents.current_release_id` 保持可空，其余 ID/FK 按原 schema 保持非空；
- 增加迁移后 nullability、PK、FK、unique constraint 的 schema 断言。

---

#### 4.2 Important-2：发布模型校验仍不感知 owner 的有效配置

**相关文件：**

- [factory.py](../../../backend/packages/harness/deerflow/publishing/factory.py)
- [effective_config.py](../../../backend/packages/harness/deerflow/config/effective_config.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)

**问题说明：**

`build_publish_service()` 仍在服务构建时调用 `_resolve_available_model_names()`，把基础 `get_app_config().models` 固化为静态 `set[str]`。发布请求只把该静态集合传给校验器，没有根据 `owner_user_id` 调用 `build_effective_app_config()` 或用户模型服务。

代码注释称“用户模型由发布流程单独解析”，但实际发布流程没有对应实现。

**影响：**

- owner 已配置且可用的自定义模型仍会被误报 `MODEL_NOT_AVAILABLE`；
- 模型热更新或用户模型启停不能及时反映到发布校验；
- 第二轮 Important-3 中的模型子项仍未修复。

**建议修复：**

- 将 `model_index` 改为 owner-aware 异步 resolver；
- 发布时按 `owner_user_id` 读取 effective config，并传入当次请求的模型集合；
- 增加真实用户自定义模型发布成功、跨 owner 不可见、禁用后拒绝的测试。

---

#### 4.3 Important-3：Connector 有效性仍不是严格的 active 语义

**相关文件：**

- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [connectors/service.py](../../../backend/packages/harness/deerflow/connectors/service.py)

**问题说明：**

`ConnectorServiceRepo.get_instance()` 仅拒绝 `disabled/deleted/inactive` 三个字符串，`pending`、`error`、空状态或未来新增的非 active 状态都会通过。真实 Connector 运行路径采用的是 `status != 'active'` 即拒绝，并额外检查 Connector type 是否仍在平台 enabled types 中。

当前发布适配器也没有验证实例所属 Connector type 是否仍被平台启用。

**影响：**

- 不健康、未激活或类型已被平台关闭的 Connector 仍可能进入 draft/Release grant；
- 发布校验通过，但运行时立即因 Connector 不可用失败。

**建议修复：**

- 使用白名单：仅 `status == 'active'` 返回实例；
- 同时检查 Connector type 的平台启用状态；
- 增加 `pending/error/unknown` 与“实例 active 但 type disabled”的测试。

---

#### 4.4 Important-4：发布仍未达到完整的单数据库事务

**相关文件：**

- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [skill_revision/sql.py](../../../backend/packages/harness/deerflow/persistence/skill_revision/sql.py)
- [agent_release/sql.py](../../../backend/packages/harness/deerflow/persistence/agent_release/sql.py)

**问题说明：**

Release row、Release 子表与 `current_release_id` 已由 `create_and_point()` 原子提交，这一部分已修复。但每个 Skill revision 仍通过 `SkillRevisionRepository.get_or_create()` 的独立 session 提前 commit；随后才开启另一个事务创建 Release。

因此，M1 规格 §5.3 所述的完整 publish unit-of-work 尚未形成。Release 事务最终失败时，本次发布新建的 Skill revisions 会保留为无 Release 引用的孤儿记录。

同时，`PublishService.publish()` 捕获所有 `IntegrityError` 并一律当作 release-number race 重试；FK、子表唯一键或其他完整性错误也会被误报为 `RELEASE_RACE`。

**影响：**

- 发布失败后可能残留无引用 revision；
- 非 release_no 冲突会被错误重试并掩盖真实故障；
- 当前测试只验证正常发布，没有模拟 pointer/Release 事务失败与并发发布乱序。

**建议修复：**

- 让 Skill revision upsert 接受共享 session，把 revision、Release、Release 子表与指针切换纳入同一 DB unit-of-work；
- 仅识别并重试 `(agent_id, release_no)` 对应唯一约束冲突；
- 增加事务中途失败、无孤儿 revision/Release、并发 publish 最终指针指向最大 release_no 的测试。

---

#### 4.5 Important-5：对话式镜像仍会在部分场景与文件系统分叉

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)

**问题说明：**

- `setup_agent` 遇到 duplicate slug 后会继续同步 soul，但没有调用 `update_agent_meta()` 更新本次写入文件系统的新 description/display_name；
- skills 仍作为完整列表一次提交。只要一个 legacy skill 不可解析，整个 skills 更新被拒绝，列表中的有效 skills 也不会同步；
- 镜像异常被吞掉后，工具仍向用户报告创建/更新成功，没有 unresolved skills 结果。

**影响：**

- 重复 setup 后，文件系统 description 与控制平面 identity 不一致；
- “有效 Skill + 无效 Skill”的混合列表会导致草稿保留旧 skills；
- 第二轮 Important-5 仅部分关闭。

**建议修复：**

- duplicate slug 路径同步 identity metadata；
- 逐项解析 skills，写入可选子集并记录 unresolved 项；
- 增加断言最终数据库状态的 setup/update 镜像测试。

---

### 5. Minor 问题

#### 5.1 新增 CAS “并发测试”实际为串行 stale-revision 测试

`test_concurrent_draft_update_only_one_wins` 与 `test_concurrent_draft_bundle_only_one_wins` 先 await winner，再 await loser，没有构造两个 session 同时持有 revision=N 的竞争窗口。SQL CAS 的实现方向正确，但测试没有锁定真实并发行为。

建议使用两个 repository/session、barrier 与 `asyncio.gather()` 构造真正竞争。

#### 5.2 导入 adapter 测试没有测试生产 `_OwnerAwareImportIndex`

`test_import_factory_index_has_get()` 实际构造的是模块级 `_OwnerAwareSkillsIndex`，并未构造 `build_import_service()` 内部的 `_OwnerAwareImportIndex`。当前生产实现已经补了 `get()`，但这条测试无法防止导入适配器回归。

建议把 import index 提升为可直接测试的模块级类，或通过 `build_import_service()` 验证私有 Skill 导入后的 visibility。

#### 5.3 `update_bundle()` 留有不可达重复代码

`published_agent/sql.py` 在第一次 `return _draft_to_dict(...)` 后重复加载 skills/grants 并再次 return，后半段永远不可执行。

建议删除不可达代码。

#### 5.4 修复 diff 混入 brainstorm 运行状态文件

本轮提交删除 `.superpowers/.../server-info` 并新增 `server-stopped`，与 M1 功能修复无关，属于运行态噪声。

建议在合并前从功能提交中移除这两项变更。

---

### 6. 第二轮问题关闭情况

| 第二轮问题 | 第三轮状态 | 说明 |
|---|---|---|
| Critical-1：迁移列宽与升级安全 | **未关闭** | 列宽本身已扩展，但新 revision 超长、nullability 漂移、旧库重复数据升级失败 |
| Critical-2：数据库级 CAS | **代码已关闭，测试待加强** | 条件 UPDATE + rowcount 正确；所谓并发测试仍是串行 |
| Important-1：发布单事务 | **部分关闭** | Release + pointer 已同事务；Skill revision 仍提前独立提交 |
| Important-2：public Skill revision 去重 | **部分关闭** | 新库约束正确；含历史重复数据的旧库无法升级 |
| Important-3：生产可用性校验 | **部分关闭** | disabled Skill 已修复；owner 模型与 Connector 严格有效性未修复 |
| Important-4：导入适配器 `get()` | **已关闭** | 生产实现已补齐；测试目标需修正 |
| Important-5：对话式镜像 | **部分关闭** | description/soul 分步有改善；duplicate identity 与混合 skills 仍分叉 |

---

### 7. 验证记录

#### 7.1 M1 与回归测试

```text
157 passed, 1 skipped, 2 warnings in 21.61s
```

跳过项为本地 PostgreSQL 不可用时的迁移测试；该 skip 正好没有覆盖本轮最关键的 PostgreSQL version stamp 问题。

#### 7.2 Ruff

对本轮变更的 Python 文件运行 Ruff：

```text
All checks passed!
```

#### 7.3 Diff 检查

```text
git diff --check f0e4c3d3..b8a4fcfd
```

结果：通过，无 whitespace error。

#### 7.4 迁移专项诊断

```text
revision_length=36
agent_releases.agent_id_notnull=0 null_rows_inserted=1
version=2026_07_12_agent_releases owner_scope_present=False
```

第三行来自含重复 public revision 的旧库升级复现，证明迁移未到达新 head。

#### 7.5 独立复核

独立 reviewer 运行重点测试结果：

```text
67 passed, 1 skipped
```

独立复核同样判定 **Ready to merge：No**，并确认 revision ID、旧库重复数据、owner-aware model、Connector 状态、发布事务与镜像缺口。

---

### 8. 建议修复顺序

1. 缩短 Alembic revision ID，并修复 widen 迁移的 nullability。
2. 为旧库重复 public revision 实现 canonical 合并与 Release 引用重写。
3. 在真实 PostgreSQL 上跑完整升级链，并把该测试纳入必跑 CI。
4. 将发布模型校验改为 owner-aware effective config。
5. 将 Connector 校验收紧为 active + type enabled。
6. 收敛完整 publish unit-of-work 与精确 IntegrityError 重试。
7. 补齐 duplicate setup / 部分无效 skills 的镜像语义与真实并发测试。

---

### 9. 最终判定

**Ready to merge：No。**

本轮修复已经关闭了 CAS、导入 visibility 和 Release+pointer 原子切换等关键问题，但 PostgreSQL 迁移仍存在直接阻断，旧数据库升级也不安全。完成两个 Critical 与上述 Important 后，应进行第四轮复审；在此之前不建议进入 M2 或合并主分支。

<a id="m1-r4"></a>

## 第 4 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-12

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第三轮复审头：`b8a4fcfd4be747272a1bb8542d1ddaa70d763fc5`
- 第四轮复审头：`af2228252700c2ccc589283eda3aaf2a43bab5fd`
- 本轮修复提交：
  - `05c1ffa4 fix(m1): short revision id + safe duplicate-revision upgrade + nullability`
  - `6aa4aa8f fix(m1): owner-aware models, strict connector, precise retry, tool mirror, cleanup`
  - `af222825 docs(m1): record third-round review fixes in impl spec`
- 本轮重点：逐项验证第三轮 2 个 Critical、5 个 Important 与 4 个 Minor 是否真实关闭，并复核从上一轮已应用数据库升级到当前 head 的兼容性

---

### 1. 复审结论

本轮修复关闭了第三轮中的多项核心问题：新 Alembic revision 已缩短到 26 字符；旧 schema 中重复 public Skill revisions 的 canonical 合并、Release 引用重写与去重已经实现；nullability 不再一律放宽；owner-aware 模型解析已接入发布路径；Connector 状态改为严格 active；非 release-number `IntegrityError` 不再被误重试；duplicate setup 的 identity metadata 也已开始同步。

但当前版本仍未达到可合并标准。第四轮复审发现 **1 个 Critical、3 个 Important 与 5 个 Minor** 问题：删除并改名已经存在的 Alembic revision 会让应用过上一版迁移的 SQLite 数据库无法继续升级；完整 publish unit-of-work 与混合有效/无效 Skills 镜像仍未完成；Connector 校验仍存在平台整体关闭、未知 type 和配置异常时的 fail-open 路径。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Alembic revision 长度已修复**：`2026_07_12_widen_agent_ids` 长度为 26，满足默认 `VARCHAR(32)`。
- **旧 public revision 数据合并逻辑已落地**：迁移会选择 canonical revision，处理同一 Release 的 PK 冲突，重写引用并删除重复行；SQLite 回归测试通过。
- **新迁移不再统一设置 `nullable=True`**：PostgreSQL 路径按列记录目标可空性；SQLite 不再通过错误 batch rebuild 放宽列约束。
- **owner-aware 模型解析已接线**：发布时按 owner 调用 `build_effective_app_config()` 获取有效模型集合。
- **Connector 实例状态已收紧**：仅 `status == 'active'` 的实例继续进入发布校验。
- **release-number 冲突重试已收窄**：明显无关的 `IntegrityError` 会直接抛出。
- **duplicate setup identity 同步已补充**：已有 agent 会调用 `update_agent_meta()` 更新 display name/description。
- **不可达重复代码已删除**：`update_bundle()` 的重复 return 已清理。

---

### 3. Critical 问题

#### 3.1 Critical-1：删除/改名已应用的 Alembic revision，导致上一版 SQLite 数据库迁移图断裂

**相关文件：**

- [2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py)
- [engine.py](../../../backend/packages/harness/deerflow/persistence/engine.py)

**问题说明：**

上一轮提交中存在 revision：

```text
2026_07_12_widen_published_agent_ids
```

该 revision 虽然在 PostgreSQL 上因长度问题无法安全写入 `VARCHAR(32)`，但 SQLite 不执行 VARCHAR 长度限制，因此上一版 Gateway 可以成功应用并把它写入 `alembic_version`。

本轮直接删除旧迁移文件，并新增：

```python
revision = "2026_07_12_widen_agent_ids"
down_revision = "2026_07_12_agent_releases"
```

当前 migration graph 已不认识旧 revision。对 `alembic_version='2026_07_12_widen_published_agent_ids'` 的 SQLite 数据库执行自动升级，专项复现结果为：

```text
version_after_upgrade=2026_07_12_widen_published_agent_ids
```

数据库仍停留在旧值，没有到达当前 head。`_run_pending_alembic_revisions()` 捕获迁移异常后继续启动，使问题不会在启动阶段明确阻断，而可能在后续 ORM 访问时才暴露。

**影响：**

- 从第三轮代码版本升级的 SQLite 开发库/单机部署库无法继续迁移；
- 后续新增迁移也无法越过未知 revision；
- 应用可能在迁移失败后继续运行，形成 ORM 与 schema 漂移。

**建议修复：**

- 不要删除已经可能被应用的 revision；
- 提供受测试支持的 revision 兼容/重映射路径，使旧 SQLite version stamp 能升级到当前短 revision；
- 增加从 `2026_07_12_widen_published_agent_ids` 起步升级到 current head 的测试；
- 自动迁移失败时至少应让生产启动显式失败，避免静默运行在旧 schema。

---

### 4. Important 问题

#### 4.1 Important-1：完整 publish unit-of-work 仍未实现

**相关文件：**

- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [skill_revision/sql.py](../../../backend/packages/harness/deerflow/persistence/skill_revision/sql.py)
- [agent_release/sql.py](../../../backend/packages/harness/deerflow/persistence/agent_release/sql.py)

**问题说明：**

本轮只修复了 `IntegrityError` 的精确重试，没有收敛第三轮要求的共享事务。发布流程仍然是：

1. `SkillRevisionRepository.get_or_create()` 使用自己的 session 并立即 commit；
2. `PublishService` 随后调用 `AgentReleaseRepository.create_and_point()`，在另一个 session/事务创建 Release、子表并切换指针。

专项注入 Release 创建失败后，数据库结果为：

```text
orphan_skill_revisions_after_failed_publish=1
```

这证明 Release 事务失败时仍会留下本次发布创建、但没有任何 Release 引用的 Skill revision。

**影响：**

- 不满足开发计划与实现规格 §5.3 的完整单数据库事务；
- 发布失败会积累无引用 revision；
- 并发重试无法覆盖整个 publish unit-of-work。

**建议修复：**

- 让 Skill revision upsert、Release、Release 子表、状态与指针切换接受同一 `AsyncSession`；
- 以整个事务为单位重试 release-number 唯一冲突；
- 增加事务中途失败后无孤儿 revision/Release 的集成测试。

---

#### 4.2 Important-2：Connector 校验仍存在 fail-open 路径

**相关文件：**

- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [connectors_config.py](../../../backend/packages/harness/deerflow/config/connectors_config.py)
- [connectors/service.py](../../../backend/packages/harness/deerflow/connectors/service.py)

**问题说明：**

当前适配器已经检查 `status == 'active'` 与 `enabled_types`，但仍有三类放行路径：

- 平台 `connectors.enabled=False` 时，active 实例仍会返回；
- `enabled_types` 为空时，代码将所有 type 视为可用，没有通过 Connector registry 验证 type 是否真实存在；
- 读取 app config 发生异常时直接 `pass`，按可用处理。

本地专项验证：

```text
connector_returned_when_platform_disabled=True
```

真实 Connector 运行路径还会通过 `_ensure_type_enabled()` 调用 registry 校验 type；当前发布适配器没有复用该权威语义。

**影响：**

- 平台已整体关闭 Connector 时仍可能发布带 Connector grant 的 Agent；
- active 但 type 已移除/未知的实例可通过发布，运行时才失败；
- 配置故障被静默转换为放行。

**建议修复：**

- 检查 `connectors.enabled`；
- 复用 ConnectorService 的权威 type 校验，或暴露 `is_type_enabled()`；
- 配置/registry 检查异常时 fail closed；
- 增加 platform disabled、unknown type、type disabled 与配置异常测试。

---

#### 4.3 Important-3：混合有效/无效 Skills 的对话式镜像仍会分叉

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)

**问题说明：**

duplicate setup 的 identity metadata 已修复，但 setup/update 仍将完整 skills 列表一次提交给 `update_draft_bundle()`。只要其中一个 legacy Skill 不可选择，整个 skills 更新失败，有效 Skills 也不会写入 draft；文件系统则已经保存完整的新列表。

此外，`setup_agent` 使用 `description or None` 更新 duplicate identity。空 description 会被转换成 `None`（仓储语义为“不更新”），因此无法清除文件系统中已经删除的旧 description。

异常继续被吞掉，工具返回成功结果，也没有 unresolved skills 报告。

**影响：**

- 文件系统 Agent 与控制平面 draft/identity 继续分叉；
- 用户无法从工具结果得知哪些 Skills 没有同步；
- 第三轮 Important-5 仍只部分关闭。

**建议修复：**

- 逐项解析 Skills，写入可选子集并返回/记录 unresolved 项；
- duplicate setup 允许显式清空 description；
- 增加混合 Skills、空 description、duplicate setup 与 update 的最终 DB 状态测试。

---

### 5. Minor 问题

#### 5.1 SQLite 旧库的多数 ID 列仍保留 `VARCHAR(32)` 声明

迁移在 SQLite 上完全跳过 `_WIDEN`，仅手工重建 `skill_revisions`。SQLite 运行时不限制 VARCHAR 长度，所以功能不受阻断，但其余表的 schema introspection 仍与 ORM `String(64)` 不一致，后续 autogenerate 会持续产生漂移。

#### 5.2 CAS “并发测试”仍是串行 stale-revision 测试

`test_concurrent_draft_update_only_one_wins` 与 bundle 用例仍先 await winner、再 await loser，没有构造两个同时活跃的事务。实现的单 SQL CAS 方向正确，但测试没有锁定真实竞争窗口。

#### 5.3 导入适配器测试仍未覆盖生产 `_OwnerAwareImportIndex`

`test_import_factory_index_has_get()` 仍构造 `_OwnerAwareSkillsIndex`，没有走 `build_import_service()`，也没有验证私有 Skill 导入后写入 `source='private'`。实现已补 `get()`，但测试目标仍未对齐生产路径。

#### 5.4 owner-aware 模型与 Connector type 校验缺少生产路径回归测试

本轮没有新增 owner 自定义模型发布测试，也没有 active instance + disabled/unknown type 测试。`test_publishing_adapters.py` 只覆盖 status，不覆盖 type 与平台总开关。

#### 5.5 分支仍包含运行态与无关格式化噪声

累计分支 diff 仍包含 `.last-port`、`.last-token`、`server.pid`、`server-stopped` 等 brainstorm 运行状态；本轮还格式化了 scheduled-task 与 connector repository 的无关代码。建议合并前清理运行态文件，并避免在修复提交中混入无关变更。

---

### 6. 第三轮问题关闭情况

| 第三轮问题 | 第四轮状态 | 说明 |
|---|---|---|
| Critical-1：revision ID 超长 | **原问题已关闭，但引入新 Critical** | 短 ID 正确；删除旧 revision 导致上一版 SQLite 数据库迁移图断裂 |
| Critical-2：旧库重复 public revisions | **已关闭** | canonical 合并、引用重写与去重逻辑已实现并通过 SQLite 测试 |
| Important-1：迁移 nullability | **已关闭** | 不再一律 `nullable=True`；PostgreSQL 实际执行仍需 CI 证据 |
| Important-2：owner-aware 模型 | **代码已关闭，测试待补** | resolver 已接线；缺少生产发布路径回归测试 |
| Important-3：Connector 有效性 | **部分关闭** | strict active 已修复；平台总开关、registry 与异常 fail-open 未修复 |
| Important-4：完整 publish UOW / 精确重试 | **部分关闭** | 精确重试已修复；Skill revision 仍提前独立 commit |
| Important-5：对话式镜像 | **部分关闭** | duplicate identity 已改善；混合 Skills 与清空 description 仍分叉 |
| Minor：真实并发/导入 adapter 测试 | **未关闭** | 对应测试文件没有完成生产路径与真实并发改造 |
| Minor：不可达代码 | **已关闭** | 重复 return 已删除 |
| Minor：运行态文件 | **未关闭** | 累计分支仍包含端口、token、pid、server 状态文件 |

---

### 7. 验证记录

#### 7.1 M1、迁移与相关回归测试

```text
175 passed, 1 skipped, 2 warnings in 34.45s
```

跳过项仍是本地 PostgreSQL 不可用时的迁移测试，因此 PostgreSQL 实际 ALTER 路径尚无本轮执行证据。

#### 7.2 独立 reviewer

```text
81 passed, 1 skipped
```

独立 reviewer 同样判定 **Ready to merge：No**，确认迁移图断裂、完整 publish UOW、Connector fail-open 与镜像问题。

#### 7.3 Ruff 与 Diff

```text
All checks passed!
git diff --check：通过
alembic heads：2026_07_12_widen_agent_ids (head)
```

`alembic heads` 只能证明当前代码图有单一 head，不能证明数据库中旧 revision stamp 可被当前图识别。

#### 7.4 专项复现

```text
revision_length=26
version_after_upgrade=2026_07_12_widen_published_agent_ids
orphan_skill_revisions_after_failed_publish=1
connector_returned_when_platform_disabled=True
```

---

### 8. 建议修复顺序

1. 先恢复/实现旧 revision 的兼容升级路径，并增加上一版 SQLite head → 当前 head 测试。
2. 将 Skill revision、Release、子表与指针收敛到同一 DB unit-of-work。
3. 将 Connector 校验改为 platform enabled + active + registry type enabled，并对异常 fail closed。
4. 对 setup/update 逐项解析 Skills，写入有效子集并报告 unresolved；补 description 清空语义。
5. 在真实 PostgreSQL CI 上执行完整迁移链。
6. 补真实并发 CAS、生产 import adapter、owner model 与 connector type 测试并清理运行态文件。

---

### 9. 最终判定

**Ready to merge：No。**

本轮已经关闭旧 public revision 去重、短 revision、nullability、owner-aware model 等关键问题，但迁移 revision 兼容性形成了新的升级阻断；完整 publish UOW 与对话式镜像也仍不满足规格。修复上述 Critical / Important 后建议进行第五轮复审。

<a id="m1-r5"></a>

## 第 5 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-12

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第四轮复审头：`af2228252700c2ccc589283eda3aaf2a43bab5fd`
- 第五轮复审头：`316fcfc9097db44e27ac50c1590b187af825f5c2`
- 本轮修复提交：
  - `7ab36606 fix(m1): restore old revision as no-op stub for SQLite upgrade compat`
  - `b13804b6 fix(m1): single-transaction publish, connector fail-closed, skill subset mirror`
  - `316fcfc9 docs(m1): record fourth-round review fixes in impl spec`
- 本轮重点：逐项验证第四轮 1 个 Critical、3 个 Important 与 5 个 Minor，并检查修复是否引入迁移链、并发去重和清空语义回归

---

### 1. 复审结论

本轮修复继续取得实质进展：上一版已经写入 36 字符 revision 的 SQLite 数据库现在可以升级到短 ID head；生产发布路径已用共享 `AsyncSession` 将 Skill revision、Release、Release 子表和线上指针纳入同一事务；Release 失败时专项验证不再产生孤儿 Skill revision；Connector 对平台总开关、非 active、type 白名单和配置异常已改为 fail closed；混合 Skills 中的有效子集也能写入草稿；`.superpowers` 运行态文件已经清理。

但当前版本仍未达到可合并标准。第五轮复审发现 **1 个 Critical、3 个 Important 与 5 个 Minor** 问题：36 字符兼容 stub 被放在 PostgreSQL 主迁移链上，使 PostgreSQL 仍无法到达短 revision；共享事务版 Skill revision upsert 引入并发唯一键回归；Connector type 仍未经过 registry 权威校验；`skills=[]`、全部无效 Skills 与空 description 的镜像语义仍不正确。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **旧 SQLite revision stamp 兼容已修复**：从 `2026_07_12_widen_published_agent_ids` 可以升级到当前短 ID head，SQLite 回归测试通过。
- **正常 publish UOW 已收敛**：真实仓储路径使用同一 session/transaction 完成 Skill revision、Release、子表和指针切换。
- **普通失败回滚不再产生孤儿 revision**：专项注入 Release 创建失败后结果为 `orphan_skill_revisions_after_failed_publish=0`。
- **release-number 冲突按整个 UOW 重试**：Release 唯一键冲突会回滚整个事务后重新执行。
- **Connector 部分 fail-closed 已修复**：平台关闭、状态非 active、type 不在非空白名单、配置读取异常均会拒绝。
- **混合 Skills 的有效子集可落库**：一个无效 Skill 不再阻断列表中的有效 Skills。
- **运行态文件已清理**：累计分支不再跟踪 `.superpowers` 端口、token、pid 与 server 状态文件。

---

### 3. Critical 问题

#### 3.1 Critical-1：36 字符兼容 stub 位于 PostgreSQL 主迁移链，短 revision 仍不可达

**相关文件：**

- [2026_07_12_widen_published_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_published_agent_ids.py)
- [2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py)
- [test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py)

**问题说明：**

当前迁移链为：

```text
2026_07_12_agent_releases
  → 2026_07_12_widen_published_agent_ids   # 36 字符 no-op stub
  → 2026_07_12_widen_agent_ids             # 26 字符 current head
```

兼容 stub 的 `upgrade()` 完全 no-op。新 PostgreSQL 数据库从 `agent_releases` 升级时，Alembic 必须先执行 stub，然后把 36 字符 revision 写入默认 `alembic_version.version_num VARCHAR(32)`。该 stamp 会失败，因而短 ID 子迁移仍不可达。

`alembic history` 已确认 36 字符 revision 位于唯一主链中。本轮 PostgreSQL 集成测试仍因本地 PostgreSQL 不可用而 skip，所以新增 SQLite 兼容测试没有覆盖这一阻断。

**影响：**

- PostgreSQL 无法完成 M1 迁移链；
- Gateway 的 PostgreSQL 启动/升级仍可能停留在 `agent_releases`；
- 第三轮 Critical-1 的 PostgreSQL 根因被重新引入。

**建议修复：**

- 兼容 stub 在 PostgreSQL 上必须先把 `alembic_version.version_num` 扩到至少 64，再允许 Alembic stamp 长 revision；或提供不要求 PostgreSQL stamp 长 ID 的受测试兼容映射方案；
- 使用真实 PostgreSQL 从 `2026_07_12_agent_releases` 执行到 head，并断言最终 version 为短 ID；
- 保留上一版 SQLite stamp → current head 的兼容测试。

---

### 4. Important 问题

#### 4.1 Important-1：共享 UOW 引入 Skill revision 并发去重回归

**相关文件：**

- [skill_revision/sql.py](../../../backend/packages/harness/deerflow/persistence/skill_revision/sql.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)

**问题说明：**

`_get_or_create_in_session()` 仍采用“先 SELECT、再 INSERT、最后 flush”的模式。上一版 `get_or_create()` 捕获 `IntegrityError` 后回滚/重读 canonical row 的逻辑已经移除。

两个事务同时为相同 `(skill_name, owner_scope, checksum)` 创建 revision 时，本地双 session 复现结果为：

```text
a: ok
b: IntegrityError: UNIQUE constraint failed: skill_revisions.skill_name,
   skill_revisions.owner_scope, skill_revisions.content_checksum
```

`PublishService` 只重试包含 `release_no` 的 IntegrityError；Skill revision 唯一冲突会直接抛出，尚未进入 Release-number 竞争。

**影响：**

- 同时发布同一 public/private Skill 的请求会有一个失败；
- `SkillRevisionRepository.get_or_create()` 独立调用也失去原有并发恢复能力；
- public Skill revision 的数据库去重约束存在，但服务层并发幂等语义不成立。

**建议修复：**

- 使用数据库原子 upsert，例如 `INSERT ... ON CONFLICT DO NOTHING RETURNING` 后读取 canonical row；或识别 Skill revision 唯一冲突并重试整个 publish UOW；
- 增加真实双 session public/private Skill revision 与并发 publish 测试；
- 保持 Release + Skill revision 的单事务不变量。

---

#### 4.2 Important-2：Connector type 仍未经过 registry 权威校验

**相关文件：**

- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [connectors/service.py](../../../backend/packages/harness/deerflow/connectors/service.py)

**问题说明：**

当前发布适配器只检查 type 非空以及 `enabled_types`。当 `enabled_types=[]`（平台语义为“不限制已注册类型”）时，任何非空字符串都会通过，没有调用 Connector registry 确认 type 是否真实存在。

专项验证：

```text
unknown_type_returned_when_whitelist_empty=True
```

测试 `test_active_connector_is_grantable` 也使用空白名单和不带 registry 的 fake service，实际上固定了这一 fail-open 行为。真实 ConnectorService 的运行路径会调用 registry 获取 type definition。

**影响：**

- 已从 registry 删除或从未注册的 active Connector 可以进入 Release；
- 发布通过后，运行时才因未知 type 失败。

**建议修复：**

- 复用 ConnectorService 的权威 type 校验，例如调用 `get_connector_type()` 或公开 `is_type_enabled()`；
- 未知、禁用或 registry 异常一律 fail closed；
- 增加空白名单 + unknown registry type 测试。

---

#### 4.3 Important-3：Skills/description 清空及 unresolved 反馈仍未修复

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)

**问题说明：**

`filter_selectable_skills()` 已能返回有效子集，但两个工具都在 `selectable=[]` 时直接 return：

- 显式 `skills=[]` 本应表示禁用全部 Skills，却不会提交空列表，旧 draft Skills 被保留；
- 输入全部为无效 Skills 时同样保留旧值，而文件系统已保存新列表；
- unresolved Skills 被静默丢弃，没有返回或记录；
- duplicate setup 仍使用 `description or None`，显式空字符串被转换为“不更新”，无法清除旧 description。

专项 fake-service 验证 `skills=[]` 的镜像调用结果：

```text
skills_payloads=['<omitted>']
```

即没有发送 `skills=[]` 更新。

**影响：**

- 文件系统与控制平面继续在“清空 Skills/description”场景分叉；
- 工具契约中 `skills=[] = no skills` 没有落实；
- 用户不知道哪些 Skills 未同步。

**建议修复：**

- 仅以 `skills is None` 表示“不修改”；只要调用方传了列表，即使过滤结果为空也必须提交 `skills=[]`；
- duplicate setup 保留显式空 description 语义；
- 返回或至少结构化记录 unresolved Skills；
- 增加已有 Skills → `skills=[]`、全部无效、混合列表、空 description 的最终数据库状态测试。

---

### 5. Minor 问题

#### 5.1 SQLite 旧库多数 ID 类型声明仍为 `VARCHAR(32)`

SQLite 路径仍跳过 `_WIDEN`，只有 `skill_revisions` 被手工重建。运行时不限制 VARCHAR 长度，因此不阻断功能，但 schema introspection 与 ORM `String(64)` 持续漂移。

#### 5.2 Draft CAS 测试仍不是真实并发

两个名为 `concurrent_draft_*` 的测试仍先 await winner，再 await loser，没有两个同时活跃的事务。单 SQL CAS 实现方向正确，但回归测试没有覆盖真实竞争窗口。

#### 5.3 生产 Import adapter 测试仍未修正，且测试代码被并入错误函数

`test_import_factory_index_has_get` 的函数定义已消失，其 docstring/断言被附在 Connector type 测试末尾；断言对象仍是 `_OwnerAwareSkillsIndex`，不是生产 `_OwnerAwareImportIndex`，也没有验证私有 Skill 最终写为 private。

#### 5.4 新 UOW 测试没有断言标题所述的 Skill revision 不变量

`test_failed_publish_leaves_no_orphan_skill_revisions` 只断言 Release 列表为空，没有查询 `skill_revisions`。本轮专项验证确认普通失败回滚确实为 0，但仓库测试无法防止该不变量回归。owner-aware custom model 与并发 Skill upsert 也仍缺少生产路径测试。

#### 5.5 迁移说明与实现规格章节编号不一致

短 ID 迁移文件头仍写 `Revises: 2026_07_12_agent_releases`，实际 `down_revision` 已改为长 ID stub。实现规格顺序此前为 §17、§18、再出现重复 §17；本次文档更新已将修复章节调整为 §19，并将第五轮复审置于 §20，但迁移文件头仍应同步修正。

---

### 6. 第四轮问题关闭情况

| 第四轮问题 | 第五轮状态 | 说明 |
|---|---|---|
| Critical-1：旧 SQLite revision 断链 | **SQLite 已关闭，但 PostgreSQL 仍 Critical** | 旧 stamp 可升级；主链必须 stamp 36 字符 stub，PG 仍失败 |
| Important-1：完整 publish UOW | **主路径已关闭，并发回归待修复** | 普通失败无孤儿；Skill revision 唯一冲突不重试 |
| Important-2：Connector fail-open | **部分关闭** | 平台总开关/配置/非空白名单已修复；registry unknown type 未修复 |
| Important-3：混合 Skills 镜像 | **部分关闭** | 有效子集可写；空列表、全部无效、description 清空与 unresolved 反馈未修复 |
| Minor：SQLite schema drift | **未关闭** | 多数旧列仍声明 VARCHAR(32) |
| Minor：真实并发 CAS | **未关闭** | 测试文件未改 |
| Minor：生产 Import adapter 测试 | **未关闭** | 测试目标仍错误，且函数边界损坏 |
| Minor：生产路径测试 | **部分关闭** | Connector fail-closed 有新增测试；PG、owner model、Skill 并发仍缺失 |
| Minor：运行态文件 | **已关闭** | `.superpowers` 运行状态已从累计分支移除并加入 gitignore |

---

### 7. 验证记录

#### 7.1 M1、迁移与相关回归测试

```text
179 passed, 1 skipped, 2 warnings in 41.40s
```

跳过项仍是 PostgreSQL 集成迁移测试；当前最关键的长 ID stub 问题没有被 SQLite 测试覆盖。

#### 7.2 独立 reviewer

```text
101 passed, 1 skipped
```

独立 reviewer 同样判定 **Ready to merge：No**，确认 PostgreSQL 迁移链、Skill revision 并发、Connector registry 与清空语义问题。

#### 7.3 Ruff、Diff 与迁移图

```text
All checks passed!
git diff --check：通过
alembic heads：2026_07_12_widen_agent_ids (head)
```

迁移 history 明确显示 36 字符 stub 是短 ID head 的直接父节点。

#### 7.4 专项验证

```text
orphan_skill_revisions_after_failed_publish=0
concurrent_skill_revision_results=[ok, IntegrityError]
unknown_type_returned_when_whitelist_empty=True
skills_payloads=['<omitted>']
```

---

### 8. 建议修复顺序

1. 先修复 PostgreSQL 对长 ID 兼容 stub 的 version stamp，跑真实 PostgreSQL 全迁移链。
2. 恢复 Skill revision 并发幂等，且保持完整 publish UOW。
3. 将 Connector type 校验接到 registry 权威接口。
4. 修复 `skills=[]`、全部无效 Skills、空 description 与 unresolved 反馈语义。
5. 补真实并发 CAS、生产 Import adapter、UOW revision 断言与 owner-aware model 测试。
6. 处理 SQLite schema 声明漂移并同步迁移文档头。

---

### 9. 最终判定

**Ready to merge：No。**

本轮已经完成旧 SQLite stamp 兼容、普通发布单事务、部分 Connector fail-closed 与混合 Skills 子集同步，但 PostgreSQL 迁移链仍被长 revision 阻断，并发 Skill revision 去重出现回归。完成上述 Critical / Important 后建议进行第六轮复审。

<a id="m1-r6"></a>

## 第 6 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第五轮复审头：`316fcfc9097db44e27ac50c1590b187af825f5c2`
- 第六轮复审头：`0d62ec59668ef08e48a31ee7224c3d357efd90f8`
- 本轮修复提交：`0d62ec59 fix(m1): PG version stamp, skill revision concurrency, connector registry, clear semantics`
- 本轮重点：逐项验证第五轮的 1 个 Critical、3 个 Important 和 5 个 Minor，并检查并发、迁移链、清空语义与生产适配器测试是否形成可防回归证据

---

### 1. 复审结论

本轮修复已经关闭第五轮唯一的 Critical，并关闭 3 个 Important 中的 2 个；`skills=[]`、全部无效 Skills、混合 Skills 的有效子集和空 description 清空语义也已经落地。专项并发验证确认，Skill revision 在两个真实 session 同时进入“先查后插”的竞争窗口时，SAVEPOINT 能隔离唯一键冲突，两个调用最终返回同一 canonical revision，外层事务不会被破坏。

当前仍未达到可合并标准。本轮剩余 **0 个 Critical、1 个 Important、6 个 Minor**。阻断项是 setup/update 对不可解析或不可选择的 Skill 仍然静默丢弃：文件系统保留调用方原始列表，数据库草稿只保存有效子集，但工具仍返回通用成功消息，调用方无法知道哪些 Skill 没有生效。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **PostgreSQL 长 revision stamp 路径已修复**：兼容 stub 在 Alembic 写入 36 字符 revision 前先把 `alembic_version.version_num` 扩为 `VARCHAR(64)`；短 ID 子迁移继续完成业务表修正。
- **Skill revision 并发去重已修复**：`session.begin_nested()` 将 INSERT/flush 放入 SAVEPOINT；唯一键冲突只回滚嵌套事务，随后重读 canonical row。
- **Connector type registry 校验已接入**：active、平台总开关、非空白名单、registry unknown/异常均按 fail closed 处理。
- **Skills 清空语义已修复**：调用方显式传入列表时，即使过滤结果为空也提交 `skills=[]`；`None` 才表示不修改。
- **description 清空语义已修复**：duplicate setup 不再使用 `description or None`，显式空字符串可清除旧值。
- **旧 SQLite revision stamp 兼容、普通 publish UOW 回滚与运行态文件清理保持有效**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：unresolved Skills 仍被静默丢弃，成功消息与最终事实不一致

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)

**问题说明：**

`DraftService.filter_selectable_skills()` 只返回有效子集，没有同时返回 unresolved 项。`setup_agent` 和 `update_agent` 将过滤后的列表写入数据库草稿，但没有返回、结构化记录或提示被过滤的 Skill；异步镜像中的异常也被直接吞掉。工具最终仍返回通用成功消息。

例如调用方传入 `skills=["reporting", "missing-skill"]` 时：

- 文件系统 `config.yaml` 保存原始列表；
- 数据库草稿只保存 `reporting`；
- 返回消息没有指出 `missing-skill` 未生效。

全部 Skill 无效时，数据库会被正确清空为 `[]`，但调用方仍无法区分“主动禁用全部”与“全部解析失败”。这使两个事实来源产生可观察分歧，也不满足第五轮提出的“返回或至少结构化记录 unresolved Skills”要求。

**影响：**

- 用户可能在不知情的情况下发布缺少能力的 Agent；
- 文件系统 Agent 与发布草稿的 Skill 配置不一致；
- API/IM 上层无法向用户提供准确的配置结果和修复建议。

**建议修复：**

- 过滤时同时计算 `selectable` 与 `unresolved`；
- 在 ToolMessage 或结构化结果中明确列出 unresolved Skill；
- 镜像写入失败时返回警告或可观测状态，不要继续报告无条件成功；
- 增加混合列表、全部无效、镜像异常三类最终返回值和数据库状态测试。

---

### 5. Minor 问题

#### 5.1 SQLite schema 声明仍与 ORM 漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 在 SQLite 上跳过多数旧 ID/FK 列的宽度变更。SQLite 不强制 `VARCHAR(n)` 长度，因此当前功能可用，但 schema 反射仍显示 `VARCHAR(32)`，与 ORM/新建表的 `String(64)` 不一致。

#### 5.2 Skill revision 的“并发”回归测试实际上串行

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 中 `test_concurrent_get_or_create_in_session_dedupes` 先让第一个 session 插入并提交，再启动第二个 session。第二次调用只覆盖“读取已存在行”，没有制造唯一键竞争窗口，无法防止本轮 SAVEPOINT 修复回归。

#### 5.3 Draft CAS 测试仍不是真实并发

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 中两个 CAS 测试依次执行 winner 和 loser。它们能验证 stale revision 被拒绝，但没有实现注释所述的“两事务同时读取 revision=N”，也没有覆盖真实调度竞争。

#### 5.4 生产 Import adapter 测试函数边界与测试对象仍错误

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 的 Connector whitelist 测试末尾仍混入 Import adapter 的 docstring/断言；断言对象是 `_OwnerAwareSkillsIndex`，不是生产 `_OwnerAwareImportIndex`，也没有验证 private Skill 的 visibility/owner 传播。

#### 5.5 发布回滚测试断言过宽，PostgreSQL 迁移门禁仍可跳过

[test_publish_service.py](../../../backend/tests/test_publish_service.py) 使用 `len(revs_after) <= 1`；即失败发布残留一个孤儿 revision，测试仍会通过。该不变量应严格断言 `== 0`。此外 PostgreSQL 迁移集成测试在本地无 PostgreSQL 时仍被 skip，建议在 CI 中提供强制运行的 PostgreSQL Review Gate。

#### 5.6 实现规格章节编号重复

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 已有第 19、20 节后，第五轮修复又使用第 18 节。本次同步将其修正为第 21 节，并把本轮复审追加为第 22 节。

---

### 6. 第五轮问题关闭状态

| 第五轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Critical-1：PostgreSQL 长 ID stamp | **已关闭（实现）** | stub 先扩宽 version_num，再由 Alembic stamp 长 ID；真实 PG 证据仍需 CI 固化 |
| Important-1：Skill revision 并发去重 | **已关闭** | SAVEPOINT + canonical reread；专项真实竞争验证通过 |
| Important-2：Connector registry 校验 | **已关闭** | registry unknown/异常 fail closed |
| Important-3：清空与 unresolved 语义 | **部分关闭** | 空列表、全部无效落库、空 description 已修复；unresolved 反馈未修复 |
| Minor：SQLite schema drift | **未关闭** | SQLite 仍跳过多数宽度声明修正 |
| Minor：真实并发 CAS | **未关闭** | 两个测试仍串行 |
| Minor：生产 Import adapter 测试 | **未关闭** | 函数边界和对象仍错误 |
| Minor：严格 UOW/生产路径测试 | **部分关闭** | 已查询 revision，但断言允许 1 条；PG 仍可 skip |
| Minor：迁移文档/运行态文件 | **已关闭** | 迁移头已修正，运行态文件保持清理 |

---

### 7. 验证记录

#### 7.1 自动化测试

执行 M1、迁移、工具镜像、适配器和相关回归测试：

```text
181 passed, 1 skipped, 2 warnings in 39.80s
```

唯一 skip 为本地 PostgreSQL 不可用时跳过的集成迁移测试。

#### 7.2 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.3 迁移图

```text
2026_07_12_agent_releases
  -> 2026_07_12_widen_published_agent_ids
  -> 2026_07_12_widen_agent_ids (head)
```

#### 7.4 专项行为验证

- 使用两个真实 `AsyncSession` 和屏障强制两个 Skill revision 调用同时完成首次 SELECT 后再 INSERT：两个调用均成功，并返回同一 revision ID。
- 使用 fake service 验证 `skills=[]` 镜像调用：第一次省略 skills，第二次明确提交 `[]`，清空语义生效。
- 普通失败 publish 的专项查询结果为 0 个孤儿 Skill revision；仓库测试断言仍需收紧以固化该行为。

---

### 8. 修复优先级

1. 返回或结构化记录 unresolved Skills，并让镜像失败对调用方可见。
2. 将 Skill revision 与 Draft CAS 测试改为真实双 session 并发。
3. 修正生产 Import adapter 测试函数边界和测试对象。
4. 将失败 publish 的 Skill revision 断言收紧为 0，并在 CI 强制执行 PostgreSQL 迁移测试。
5. 决定并统一 SQLite schema 宽度声明策略。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭 Important-1，确保用户和上层系统能够知道哪些 Skill 未被接受，并避免文件系统与数据库草稿在无提示的情况下分叉。其余 Minor 建议在 M1 合并前一并清理，以确保并发、迁移和生产适配器修复都有准确的自动化防回归证据。

<a id="m1-r7"></a>

## 第 7 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第六轮复审头：`0d62ec59668ef08e48a31ee7224c3d357efd90f8`
- 第七轮复审头：`f1e94b01d924f80de1d629855721980c58dbbe1b`
- 本轮修复提交：
  - `966b7088 fix(m1): unresolved skills feedback, concurrent tests, adapter test cleanup`
  - `f1e94b01 docs(m1): record sixth-round review fixes in impl spec`
- 本轮重点：验证 unresolved Skills 反馈是否与实际镜像结果一致、失败 publish 是否保持完整 UOW、并发测试是否确定性进入竞争窗口，以及第六轮 Minor 是否形成生产路径回归证据

---

### 1. 复审结论

本轮对 unresolved Skills 的直接反馈已有实质改进：`filter_selectable_skills()` 现在返回 `(selectable, unresolved)`，普通 setup/update 场景会在 ToolMessage 中列出不可用 Skill；Import 测试原先损坏的函数边界也已拆开。Skill revision 的生产 SAVEPOINT 实现通过强制双 SELECT-miss 专项验证，两个事务最终返回同一 canonical revision。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、2 个 Important、6 个 Minor**。其中最重要的数据一致性问题是 SQLite 上失败 publish 会提交 Skill revision 的 SAVEPOINT、随后回滚 Release 外层事务，最终留下孤儿 revision；不同 Skill 内容版本的连续失败会持续累积。另一个阻断项是 setup/update 在事件循环中以 fire-and-forget 方式启动数据库镜像，ToolMessage 在镜像执行前就报告成功，镜像失败仍然不可见。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **普通 unresolved Skills 名单已可计算并反馈**：`DraftService.filter_selectable_skills()` 同时返回有效子集与 unresolved 子集。
- **setup/update 的正常路径会提示 unresolved 名称**：ToolMessage 附加不可用 Skill 警告，后台镜像也写 warning 日志。
- **Skill revision SAVEPOINT 的生产去重逻辑可处理真实唯一键竞争**：强制两个 session 同时 SELECT-miss 后，两次调用均成功并返回同一 revision ID。
- **Import/Connector 测试函数边界已修复**：Import 相关断言不再嵌套在 Connector whitelist 测试函数中。
- **StorageSkillsIndex 的 private owner 元数据读取 fake 已修正**。
- **第五轮已关闭的 PostgreSQL 长 stamp、Connector registry 和清空语义未发现新回归**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：SQLite 失败 publish 会留下并累积孤儿 Skill Revision

**相关文件：**

- [skill_revision/sql.py](../../../backend/packages/harness/deerflow/persistence/skill_revision/sql.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [test_publish_service.py](../../../backend/tests/test_publish_service.py)

**问题说明：**

`_get_or_create_in_session()` 在共享 publish session 内使用 `session.begin_nested()` 创建 SAVEPOINT。当前 SQLite/aiosqlite 路径上，Skill revision INSERT 的 SAVEPOINT 会先形成独立可见提交；后续 `create_and_point()` 失败、外层 publish 事务回滚后，该 revision 没有被撤销。

本轮故障注入结果：

```text
orphan_skill_revisions=1
releases=0
```

进一步使用两个不同 Skill 内容版本连续执行失败 publish：

```text
after_failed_publish_v1: revisions=1
after_failed_publish_v2: revisions=2
```

因此当前测试注释所称“内容去重保证失败发布不会累积”只对完全相同 checksum 成立；Skill 内容变化时孤儿记录会持续增长。`test_failed_publish_leaves_no_orphan_skill_revisions` 使用 `len(revs_after) <= 1`，恰好掩盖了该 UOW 破坏。

**影响：**

- SQLite 生产/开发环境的 publish 不是完整原子事务；
- 每次不同 Skill 内容的失败发布都可能留下不可达 revision；
- 测试名称和实现规格声称“失败回滚无孤儿”，但当前证据与之相反。

**建议修复：**

- 确保 SQLite 在 SAVEPOINT 前已经真实开始外层事务，或改用不需要嵌套事务的原子 upsert/冲突忽略方案；
- 对 SQLite 与 PostgreSQL 都断言失败 publish 后 revision 数严格为 `0`；
- 增加两个不同内容版本连续失败的回归测试，防止以 checksum 去重掩盖事务泄漏。

#### 4.2 Important-2：ToolMessage 未等待数据库镜像，失败时仍报告成功

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)

**问题说明：**

`_persist_draft_identity()` 与 `_persist_draft_update()` 在已有事件循环时调用 `loop.create_task(_run())` 后立即返回。setup/update 随即重新构建 service、独立计算 unresolved 名单，并构造成功 ToolMessage。该消息既没有等待草稿写入，也没有消费镜像任务的最终结果。

镜像内部多个异常分支仍直接 `return`，外层只在少数初始化异常时写 debug 日志。专项时序检查确认 helper 返回时后台镜像尚未开始，直到下一个 event-loop tick 才执行。

因此 `Warning: ... were excluded` 只表示预计算认为这些 Skill 不可选，不表示数据库草稿已经成功写入有效子集。任务失败或会话结束导致 task 取消时，文件系统已经更新，数据库草稿可能仍保留旧值，但调用方收到无条件成功。

**影响：**

- 文件系统与数据库事实源分叉仍不可见；
- 用户可能基于错误的成功消息继续发布旧草稿；
- 当前新增测试只覆盖纯过滤函数，没有覆盖 ToolMessage、镜像失败或任务取消。

**建议修复：**

- 让镜像 helper 可等待并返回结构化结果，例如 `MirrorResult(unresolved, succeeded, error)`；
- 构造 ToolMessage 前等待镜像完成，明确区分文件系统成功、草稿成功和草稿失败；
- 如果必须 fire-and-forget，消息应标记为 pending，并提供可查询的持久化状态；
- 增加 unresolved、镜像异常和 task cancel 的工具级测试。

---

### 5. Minor 问题

#### 5.1 新 Skill revision “并发”测试没有确定性屏障

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 虽然改用两个 session 和 `asyncio.gather()`，但没有在两个首次 SELECT-miss 后设置 barrier。调度器仍可能让第一个事务提交后，第二个事务才完成首次 SELECT；未使用的 `session_id` 也没有参与同步。测试应同时断言确实发生过一次唯一键冲突恢复。

#### 5.2 Import 测试仍未覆盖生产 `_OwnerAwareImportIndex`

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 新增测试直接构造 `StorageSkillsIndex`，没有经过 [factory.py](../../../backend/packages/harness/deerflow/publishing/factory.py) 中 `build_import_service()` 的生产 wiring，也没有执行一次 private Skill 导入并验证最终 draft 的 `source == "private"` 与跨 owner 拒绝。

#### 5.3 Draft CAS 测试仍是串行 stale-revision 测试

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 的两个 CAS 测试仍在 winner 完成后才调用 loser。它们能证明 stale revision 被拒绝，但不能证明两个独立事务真实竞争时只允许一个获胜。

#### 5.4 SQLite schema/ORM 宽度声明仍漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 仍跳过 SQLite 多数旧 ID/FK 列扩宽。SQLite 功能上不强制 `VARCHAR(n)`，但 schema reflection 与 ORM 声明持续不一致；应完成 batch rebuild 或明确记录为接受的永久差异。

#### 5.5 PostgreSQL 迁移 Review Gate 仍可跳过

[test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 在本地 PostgreSQL 不可用时继续 skip。当前实现逻辑未发现新问题，但 PostgreSQL 长 revision stamp 仍缺少本轮可重复的强制 CI 证据。

#### 5.6 实现规格编号和事实描述仍不准确

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 已有第 21、22 节后，第六轮修复又使用第 19 节；同时声称 `asyncio.gather` “迫使两个协程同时 SELECT-miss”，但测试没有 barrier。本次同步将章节修正为第 23 节，并在第 24 节记录实际状态。

---

### 6. 第六轮问题关闭状态

| 第六轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：unresolved Skills 静默丢弃 | **部分关闭** | 正常路径能列出 unresolved；镜像完成/失败仍不反馈，成功消息与实际落库未绑定 |
| Minor-1：SQLite schema drift | **未关闭** | 仍跳过多数旧列宽度声明修正 |
| Minor-2：Skill revision 真实并发测试 | **部分关闭** | 已有双 session + gather，但没有确定性 barrier |
| Minor-3：Draft CAS 真实并发 | **未关闭** | 测试文件未修改，仍串行 |
| Minor-4：生产 Import adapter 测试 | **部分关闭** | 函数边界已修复，但只测 StorageSkillsIndex |
| Minor-5：严格 UOW/PG 门禁 | **未关闭，并确认实现缺陷** | `<=1` 掩盖 SQLite 孤儿 revision；PG 仍可 skip |
| Minor-6：规格章节编号 | **未关闭** | 第 22 节后回到第 19 节，且并发证据描述过度 |

---

### 7. 验证记录

#### 7.1 自动化测试

执行 M1、迁移、工具、适配器和相关回归测试：

```text
185 passed, 1 skipped, 2 warnings in 28.96s
```

唯一 skip 为本地 PostgreSQL 不可用时跳过的集成迁移测试。

#### 7.2 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.3 专项行为验证

- 强制两个 session 同时完成首次 SELECT-miss 后再 INSERT：两个调用成功返回同一 revision，最终只有 1 行 canonical revision。
- 在 Release 创建阶段注入失败：SQLite 最终 `releases=0`，但 `skill_revisions=1`。
- 修改 Skill 内容后再次执行失败 publish：revision 数由 1 增至 2，确认会按不同 checksum 累积。
- 事件循环时序检查：镜像 helper 在 `create_task()` 后立即返回，ToolMessage 生成早于后台 `_run()` 执行。

---

### 8. 修复优先级

1. 修复 SQLite publish UOW，严格保证失败后 Release 与 Skill revision 都为 0。
2. 将 setup/update ToolMessage 与真实数据库镜像结果绑定，返回结构化成功/失败状态。
3. 给 Skill revision 与 Draft CAS 测试增加双 session barrier。
4. 通过生产 `build_import_service()` 验证 private Skill 导入。
5. 固化 PostgreSQL CI Review Gate，并决定 SQLite schema 声明策略。

---

### 9. 最终判定

**Ready to merge：No。**

合并前至少必须关闭两个 Important：失败 publish 不能留下或累积孤儿 Skill revision；setup/update 不能在数据库草稿尚未写入或已经失败时继续向调用方报告无条件成功。

<a id="m1-r8"></a>

## 第 8 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第七轮复审头：`f1e94b01d924f80de1d629855721980c58dbbe1b`
- 第八轮复审头：`be324d74e518d1e14fc2563766fcc0ed7c46a4e7`
- 本轮修复提交：
  - `d0e7d2f8 fix(m1): atomic publish UOW (ON CONFLICT), synchronous tool mirror`
  - `be324d74 docs(m1): record seventh-round review fixes in impl spec`
- 本轮重点：复现 SQLite publish UOW、验证 ON CONFLICT 并发去重、检查同步 Tool mirror 的事件循环/连接池安全性与失败反馈，以及核对新增回归测试是否真正覆盖描述场景

---

### 1. 复审结论

本轮已经实质关闭 SQLite publish UOW 问题。Skill revision 改为方言级 `ON CONFLICT DO NOTHING` 后，不再依赖 SAVEPOINT；本轮使用两个不同 Skill 内容连续注入 Release 创建失败，两个 revision 计数都严格为 0。强制两个 session 同时 SELECT-miss 的并发验证也返回同一 canonical revision，最终只有一行。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、1 个 Important、8 个 Minor**。唯一阻断项是同步镜像实现：`_run_mirror_sync()` 把 Gateway 已初始化的默认池 `AsyncEngine`/session factory 带到专用线程的新事件循环中执行，违反 SQLAlchemy 的多事件循环约束；超时或线程执行失败又返回 `None`，setup/update 会把它当成“无镜像结果”并继续报告无警告成功，因此第七轮的“失败对调用方可见”仍未闭环。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **SQLite publish UOW 已修复**：失败 publish 后 Release 与 Skill revision 都为 0。
- **不同内容失败不会再累积孤儿 revision**：专项验证 `reporting` 与 `public-tool` 两个不同内容均保持 0。
- **Skill revision 并发去重保持有效**：强制双 SELECT-miss 后两个事务返回同一 revision ID，数据库最终一行。
- **正常完成的 mirror 可以返回 `{succeeded, unresolved}`**：ToolMessage 不再单独重新计算 unresolved。
- **第五至第七轮已关闭的迁移、Connector registry、清空语义和 unresolved 过滤未发现新回归**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：同步 mirror 跨事件循环共享 AsyncEngine，失败/超时仍被误报为成功

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [engine.py](../../../backend/packages/harness/deerflow/persistence/engine.py)

**问题说明：**

`build_draft_service()` 使用 Gateway 启动时创建的全局 `async_sessionmaker`，其底层 PostgreSQL `AsyncEngine` 使用默认连接池。`_run_mirror_sync()` 每次创建 `ThreadPoolExecutor`，再在线程内通过 `asyncio.run()` 创建新的事件循环并使用该 session factory。

SQLAlchemy 官方文档明确说明：使用默认池时，同一个 `AsyncEngine` 不应在不同 asyncio event loop 间共享；若确需跨 loop，必须先 dispose，或使用 `NullPool`，否则可能出现 `Future attached to a different loop`。参见 [SQLAlchemy：Using multiple asyncio event loops](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-multiple-asyncio-event-loops)。当前生产 engine 既没有在每次 mirror 前 dispose，也不是 `NullPool`。

该实现还有两个可复现的失败反馈问题：

1. `_run_mirror_sync()` 捕获线程、数据库或 timeout 异常后返回 `None`；setup/update 仅在 `mirror_result is not None` 时追加警告，所以真实失败会继续返回无警告成功。
2. `future.result(timeout=10)` 被放在 `with ThreadPoolExecutor(...)` 中。发生 timeout 后，退出 context manager 会执行 `shutdown(wait=True)`，仍等待 worker 完成。专项调用一个 11.5 秒 coroutine 的结果为：

```text
result=None
elapsed_seconds=11.5
```

因此 10 秒并不是有效的工具延迟上限。

此外，setup duplicate-agent 路径中 `update_agent_meta()` 异常仍被 `pass`，没有把 `succeeded` 设为 `False`。专项 fake-service 结果：

```text
update_agent_meta: RuntimeError("meta write failed")
mirror_result: {"succeeded": true, "unresolved": []}
```

**影响：**

- PostgreSQL 生产环境的 setup/update mirror 可能直接发生跨 loop RuntimeError；
- mirror 超时、数据库异常或 metadata 更新失败时，用户仍可能收到无警告成功；
- 在同步工具运行于事件循环线程时，阻塞等待还会冻结该 loop；
- 新实现没有工具级测试覆盖成功、失败、timeout、跨 loop 或 duplicate metadata 分支。

**建议修复：**

- 将 setup/update 工具改为原生 async tool，在 Gateway 所属事件循环中直接 `await` mirror，不要把全局 AsyncEngine 移到新 loop；
- 或通过受支持的主 loop 调度桥接，但必须避免在同一 loop 线程内阻塞等待；
- 明确区分 `unavailable`、`failed`、`timed_out` 与 `succeeded`，任何真实失败都必须进入 ToolMessage；
- duplicate setup 的所有失败分支都更新 `succeeded=False` 并携带 error；
- 增加 SQLite 与 PostgreSQL/asyncpg 的工具级集成测试，以及 timeout/metadata failure 回归测试。

---

### 5. Minor 问题

#### 5.1 “不同内容失败”测试漏掉 `await`，第二个场景没有执行

[test_publish_service.py](../../../backend/tests/test_publish_service.py) 调用 `AgentDraftRepository.replace_skills(...)` 时没有 `await`。测试输出明确产生：

```text
RuntimeWarning: coroutine 'AgentDraftRepository.replace_skills' was never awaited
```

因此 draft 仍引用 `reporting`，随后对 `public-tool` 的零行断言只是查询一个从未发布过的 Skill。fixture 的 `_StaticSkillsIndex` 也只注册了 `reporting`，与“already knows public-tool”的注释不一致。本轮独立专项验证补齐注册与 `await` 后确认生产实现正确，但仓库回归测试仍是假覆盖。

#### 5.2 Skill revision 仓库并发测试仍缺确定性 barrier

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 仍只是双 session + `asyncio.gather()`，没有在首次 SELECT-miss 后同步两个事务，也没有断言确实进入 conflict-do-nothing 路径。

#### 5.3 生产 Import adapter 仍未被测试

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 仍直接测试 `StorageSkillsIndex`，没有通过 `build_import_service()` 验证 `_OwnerAwareImportIndex`、private source 与跨 owner 拒绝。

#### 5.4 Draft CAS 测试仍是串行 stale-revision 测试

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 的两个 CAS 测试仍在 winner 完成后才执行 loser，没有真实双事务竞争。

#### 5.5 SQLite schema/ORM 宽度声明仍漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 仍跳过 SQLite 多数旧 ID/FK 列的声明宽度修正。

#### 5.6 PostgreSQL 迁移 Review Gate 仍可跳过

[test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 在本地 PostgreSQL 不可用时继续 skip。ON CONFLICT PostgreSQL 路径与新 mirror 的 asyncpg 行为也没有强制 CI 证据。

#### 5.7 实现规格章节编号再次重复

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 已有第 24 节后，第七轮修复又使用第 20 节。本次同步将其修正为第 25 节，并追加第 26 节。

#### 5.8 README/CLAUDE 未按仓库规则同步，且现有描述已过期

[backend/CLAUDE.md](../../../backend/CLAUDE.md) 明确要求每次代码变更同步 README/CLAUDE，但本轮没有修改两者。当前 CLAUDE 仍描述：

- Skill revision 唯一键为 `(skill_name, owner_user_id, content_checksum)`，实际已改为 `owner_scope`；
- setup/update 是 `best-effort mirror`，与当前“阻塞等待结果”的实现不一致；
- M1 Alembic head 仍是 `2026_07_12_agent_releases`，实际 head 已是 `2026_07_12_widen_agent_ids`。

---

### 6. 第七轮问题关闭状态

| 第七轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：SQLite publish UOW | **已关闭（实现）** | ON CONFLICT 路径专项验证两个不同内容失败后均为 0；仓库第二场景测试需修正 |
| Important-2：mirror 完成/失败反馈 | **未关闭** | 不再 fire-and-forget，但跨 loop 共享 engine；失败/timeout 返回 None 后仍无警告成功 |
| Minor-1：Skill revision barrier | **未关闭** | 测试文件未修改 |
| Minor-2：生产 Import adapter | **未关闭** | 测试文件未修改 |
| Minor-3：Draft CAS 并发 | **未关闭** | 测试文件未修改 |
| Minor-4：SQLite schema drift | **未关闭** | 迁移文件未修改 |
| Minor-5：PostgreSQL Review Gate | **未关闭** | 本地/CI 路径仍可 skip |
| Minor-6：规格编号 | **未关闭** | 第 24 节后回到第 20 节 |

---

### 7. 验证记录

#### 7.1 自动化测试

执行 M1、迁移、工具、适配器和相关回归测试：

```text
186 passed, 1 skipped, 3 warnings in 35.13s
```

新增的第三个 warning 是未 await coroutine；唯一 skip 为本地 PostgreSQL 不可用时跳过的集成迁移测试。

#### 7.2 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.3 专项行为验证

- 修正测试数据后连续失败发布 `reporting` 与 `public-tool`：两者 revision 数均为 0。
- 强制两个 session 同时 SELECT-miss：两个调用返回同一 revision ID，最终一行。
- 11.5 秒 coroutine 通过 `_run_mirror_sync()` 执行：返回 `None`，实际耗时 11.5 秒，证明 10 秒 timeout 不截断等待。
- duplicate setup 的 metadata 写入注入异常：返回 `succeeded=True`，证明失败状态仍可误报。

---

### 8. 修复优先级

1. 移除跨线程新 event loop 对全局 AsyncEngine 的使用，让 mirror 在所属事件循环中被真实 await。
2. 让 mirror 的 unavailable/failed/timeout 都成为明确 ToolMessage 状态，并修正所有 `succeeded` 分支。
3. 修复未 await 的双内容失败测试，并给工具 mirror 增加真实集成测试。
4. 补 barrier、生产 Import、真实 Draft CAS 与 PostgreSQL CI 门禁。
5. 同步 README/CLAUDE 与规格章节。

---

### 9. 最终判定

**Ready to merge：No。**

合并前必须修复 Important-1：数据库 mirror 不能通过新的事件循环共享默认池 AsyncEngine，且任何数据库失败或 timeout 都不能继续向调用方报告无警告成功。

<a id="m1-r9"></a>

## 第 9 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第八轮复审头：`be324d74e518d1e14fc2563766fcc0ed7c46a4e7`
- 第九轮复审头：`1ebea745ec42c8ed69289f393427b11bd69f6207`
- 本轮修复提交：
  - `7dd5c696 fix(m1): same-loop mirror, honest ToolMessage, fix unawaited test, sync docs`
  - `1ebea745 docs(m1): record eighth-round review fixes in impl spec`
- 本轮重点：确认同步 LangChain tool 的真实执行线程/事件循环、验证 DB mirror 失败后的 ToolMessage 与最终事实、复查不同内容 UOW 测试，并核对第八轮遗留 Minor

---

### 1. 复审结论

本轮修复了不同内容失败发布测试的未 `await` 问题，并正确注册第二个 Skill；CLAUDE 中 owner_scope、Alembic head 等旧描述也已同步。ON CONFLICT publish UOW 修复继续保持有效，M1 自动化回归没有新增失败。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、2 个 Important、7 个 Minor**。两个阻断项都位于对话式工具镜像：首先，setup/update 仍是没有 async coroutine 的同步 LangChain tool，异步运行时会被 `BaseTool._arun()` 放入 executor，因此 helper 内没有 running loop，实际走的是 `asyncio.run()` 新 loop，而不是代码和文档所称的 Gateway 主 loop；其次，本轮主动把镜像重新定义为 best-effort/fire-and-forget，数据库失败仍返回文件系统成功，并能创建开发计划明确禁止的“仅文件系统 Agent”。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **不同内容失败 publish 测试已修正**：`replace_skills()` 已 `await`，`public-tool` 已加入测试 SkillsIndex。
- **SQLite publish UOW 保持关闭**：失败发布严格不留下 Skill revision。
- **CLAUDE 的 owner_scope、Alembic head 描述已同步**。
- **跨线程 ThreadPoolExecutor 与无效 10 秒 timeout 已移除**。
- **Ruff 与 diff 检查通过，M1 相关 186 个测试通过**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：同步 LangChain tool 实际运行于 executor，mirror 仍通过新 loop 使用全局 AsyncEngine

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [engine.py](../../../backend/packages/harness/deerflow/persistence/engine.py)

**问题说明：**

两个工具仍由同步 `def` 创建，运行态检查结果为：

```text
setup_agent.coroutine = None
update_agent.coroutine = None
```

当前安装的 LangChain `BaseTool._arun()` 对没有 coroutine 的同步工具执行：

```python
return await run_in_executor(None, self._run, *args, **kwargs)
```

因此在正常异步 Agent 调用中，工具函数运行在 executor worker 线程，而不是 Gateway 主事件循环。`_persist_draft_identity()` / `_persist_draft_update()` 中的 `asyncio.get_running_loop()` 会抛出 `RuntimeError`，代码随即执行 `asyncio.run(_run())`，在 worker 线程创建新的事件循环并使用 Gateway 全局 session factory。

这与代码注释、CLAUDE 和实现规格中的“在 SAME/main loop 上 `create_task`”描述相反，也仍违反 SQLAlchemy 默认池 `AsyncEngine` 不应跨事件循环共享的约束。参见 [SQLAlchemy：Using multiple asyncio event loops](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-multiple-asyncio-event-loops)。

**影响：**

- PostgreSQL/asyncpg 仍可能出现 `Future attached to a different loop`；
- `create_task()` 的所谓 same-loop 分支不是标准 `ainvoke()` 路径；
- 当前测试全部直接调用 `.func`，没有通过 `ainvoke()` 验证真实 LangChain 调度方式。

**建议修复：**

- 为 setup/update 提供真正的 async coroutine tool，在 Gateway loop 中直接 `await` DraftService；
- 文件系统同步写入可抽为 helper，并通过 `asyncio.to_thread()` 执行，避免阻塞主 loop；
- 增加经 `tool.ainvoke()` 的集成测试，断言 mirror 与 Gateway engine 位于同一 event loop；
- PostgreSQL CI 使用 asyncpg/default pool 执行一次真实 setup/update mirror。

#### 4.2 Important-2：best-effort 文件系统优先违反 F1.4 验收条件，DB 失败仍返回成功

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)
- [2026-07-12-multi-tenant-agent-publishing-design.md](./2026-07-12-multi-tenant-agent-publishing-design.md)

**问题说明：**

开发计划 F1.4 明确要求：

- setup/update “写入走 DraftService”，文件系统旧路径仅保留读取兼容；
- DraftService 是 Studio 与对话式编写的唯一事实来源；
- `setup_agent` 创建后数据库形态必须与结构化 API 一致，不得存在“仅文件系统 Agent”。

设计 §16.3 同样要求聊天创建流程必须通过相同草稿服务与授权规则落盘，不能创建绕过控制平面的文件系统 Agent。

当前实现先提交文件系统，再以 best-effort 方式执行/调度 DB mirror；所有 DB 异常都只写 warning，ToolMessage 始终以文件系统成功为准。专项注入 `service.create_agent()` 失败后结果为：

```text
ToolMessage: Agent 'bot' created successfully!
filesystem_created: True
database_agent: absent
```

即使 unresolved 预计算成功，消息中的“were excluded from the draft”也不代表 draft 已经写入；mirror 失败时数据库可能仍是旧值或完全不存在。

**影响：**

- 可稳定产生 F1.4 明确禁止的“仅文件系统 Agent”；
- 对话式创建与 Studio/API 不再共享唯一事实来源；
- 用户可能在成功消息后找不到 Agent 草稿，或发布旧配置；
- CLAUDE/实现规格通过重新定义为 best-effort 掩盖了与开发计划和设计的偏差。

**建议修复：**

- 以 DraftService 成功作为 setup/update 成功的必要条件；
- 将数据库与文件系统兼容写入设计为明确的一致性流程：DB 失败则工具失败并清理/回滚新文件，或先 DB 后兼容文件并提供可恢复状态；
- ToolMessage 区分创建失败、部分失败与成功，不能只记录日志；
- 增加 DB create/update 失败、任务取消、duplicate metadata 失败与回滚的工具级验收测试。

---

### 5. Minor 问题

#### 5.1 新 mirror 行为没有工具级测试

本轮没有修改 [test_setup_agent_tool.py](../../../backend/tests/test_setup_agent_tool.py) 或 [test_update_agent_tool.py](../../../backend/tests/test_update_agent_tool.py)。same-loop、`ainvoke()`、DB 失败日志、ToolMessage 与 unresolved 结果均没有自动化证据。

#### 5.2 Skill revision 仓库并发测试仍缺确定性 barrier

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 仍只是双 session + `asyncio.gather()`，没有在两个首次 SELECT-miss 后同步，也没有证明 conflict-do-nothing 分支被执行。

#### 5.3 生产 Import adapter 仍未被测试

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 仍直接测试 `StorageSkillsIndex`，没有经 `build_import_service()` 验证 private source 与跨 owner 拒绝。

#### 5.4 Draft CAS 测试仍是串行 stale-revision 测试

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 的两个 CAS 测试仍在 winner 完成后才执行 loser，没有真实双事务竞争。

#### 5.5 SQLite schema/ORM 宽度声明仍漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 仍跳过 SQLite 多数旧 ID/FK 列的声明宽度修正。

#### 5.6 PostgreSQL Review Gate 仍可跳过

[test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 在本地 PostgreSQL 不可用时继续 skip；新的 mirror 调度也没有 asyncpg 集成门禁。

#### 5.7 实现规格章节编号和“同 loop”描述不准确

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 已有第 26 节后，第八轮修复又使用第 21 节；该节和 [backend/CLAUDE.md](../../../backend/CLAUDE.md) 都声称同步工具在主 loop 上 `create_task`，与 LangChain executor 调度不符。本次同步将修复章节改为第 27 节，并追加第 28 节。

---

### 6. 第八轮问题关闭状态

| 第八轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：跨 loop mirror / 失败反馈 | **未关闭** | 移除显式线程池，但同步 tool 的 `ainvoke()` 本身运行于 executor；DB 失败仍返回文件系统成功 |
| Minor-1：不同内容失败测试 | **已关闭** | 已补 await 并注册 public-tool |
| Minor-2：Skill revision barrier | **未关闭** | 测试文件未修改 |
| Minor-3：生产 Import adapter | **未关闭** | 测试文件未修改 |
| Minor-4：Draft CAS 并发 | **未关闭** | 测试文件未修改 |
| Minor-5：SQLite schema drift | **未关闭** | 迁移文件未修改 |
| Minor-6：PostgreSQL Review Gate | **未关闭** | 仍可 skip，且无 asyncpg mirror 测试 |
| Minor-7：规格编号 | **未关闭** | 第 26 节后回到第 21 节 |
| Minor-8：CLAUDE 基础事实 | **部分关闭** | owner_scope/head 已更新；same-loop 镜像描述不准确 |

---

### 7. 验证记录

#### 7.1 自动化测试

执行 M1、迁移、工具、适配器和相关回归测试：

```text
186 passed, 1 skipped, 2 warnings in 31.39s
```

唯一 skip 为本地 PostgreSQL 不可用时跳过的集成迁移测试。

#### 7.2 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.3 专项行为验证

- `setup_agent.coroutine` 与 `update_agent.coroutine` 均为 `None`；本地 LangChain `BaseTool._arun()` 对同步工具使用 `run_in_executor()`。
- 注入 DraftService `create_agent()` 失败：ToolMessage 仍为成功，文件系统 SOUL.md 已创建。
- 修正后的双内容失败 publish 测试无未 await warning，完整 M1 回归通过。

---

### 8. 修复优先级

1. 将 setup/update 改为原生 async tool，在 Gateway loop 中直接 await DraftService。
2. 恢复 F1.4 的数据库唯一事实来源语义，DB 失败不得生成无提示的仅文件系统 Agent。
3. 增加 `ainvoke()` + SQLite/PostgreSQL 的真实工具镜像测试。
4. 补 Skill barrier、生产 Import、真实 Draft CAS 与 PostgreSQL CI 门禁。
5. 统一迁移声明与规格章节。

---

### 9. 最终判定

**Ready to merge：No。**

合并前必须关闭两个 Important：镜像必须在 AsyncEngine 所属事件循环中被真实 await；setup/update 必须以 DraftService 落盘成功作为成功条件，不能创建开发计划明确禁止的“仅文件系统 Agent”。

<a id="m1-r10"></a>

## 第 10 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第九轮复审头：`1ebea745ec42c8ed69289f393427b11bd69f6207`
- 第十轮复审头：`6890dd194e10cbebe90f07655cbd239c693c488a`
- 本轮修复提交：
  - `fb244673 fix(m1): async tools, DB-required success, no filesystem-only agents`
  - `6890dd19 docs(m1): record ninth-round review fixes in impl spec`
- 本轮重点：验证原生 async tool 的 LangChain 调度方式、复查 DraftService 与兼容文件写入的一致性、验证同步 Embedded Client 兼容性，并核对第九轮遗留 Minor

---

### 1. 复审结论

本轮已经实质关闭第九轮的跨事件循环问题：`setup_agent` / `update_agent` 已改为原生 async LangChain tool，Gateway 的 `agent.astream()` 路径会在当前事件循环直接 `await` DraftService，不再通过 executor 创建新 loop。持久化已配置时，数据库失败也不再返回无警告的成功消息。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、2 个 Important、8 个 Minor**。两个阻断项分别是：

1. “数据库写入成功”目前由多个各自提交的 DraftService 调用拼接而成，文件系统又先于数据库提交；中途失败可留下 DB-only 身份、部分更新的 DB 草稿，或已更新文件系统但未更新数据库的分叉状态，仍未满足 F1.4 的唯一事实来源与一致性要求。
2. 两个工具改为 async-only 后 `StructuredTool.func` 为 `None`，而仓库公开支持的 `DeerFlowClient.stream()` 明确使用同步 `agent.stream()`；同步图执行到这两个工具时会抛出 `NotImplementedError: StructuredTool does not support sync invocation.`。

完整 M1 回归虽然为绿，但两条 setup 数据保护用例只是创建协程而未执行，测试输出已经给出 `coroutine 'setup_agent' was never awaited`，因此不能作为对应行为的验收证据。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **Gateway 跨 loop 风险已关闭**：两个工具均有 async coroutine，标准异步工具调用可直接在 Gateway loop 上 await DraftService。
- **DB 失败反馈已改善**：持久化已配置且镜像失败时，ToolMessage 返回错误，不再把数据库失败报告为完整成功。
- **新建目录的文件系统清理已实现**：setup 对本次调用新建的 Agent 目录在 DB 失败后执行清理。
- **unresolved Skills 反馈保持有效**：成功写入时继续在 ToolMessage 中列出被排除的 Skills。
- **ON CONFLICT publish UOW 保持关闭**：本轮相关回归未出现孤儿 Skill revision。
- **Ruff 与 diff 检查通过，M1 相关 186 个测试通过**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：DraftService 与文件系统兼容写入仍不是一个一致性单元，中途失败会留下部分状态

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)
- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md)
- [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**问题说明：**

当前 setup 的提交顺序是：

1. 直接覆盖 `config.yaml` 与 `SOUL.md`；
2. `create_agent()` 创建身份和初始草稿并提交；
3. 重新查询 Agent 与草稿；
4. `update_draft_bundle()` 提交 SOUL；
5. 若指定 Skills，再次查询 revision 并用第二个 `update_draft_bundle()` 提交 Skills。

上述 DraftService 操作不是一个事务。`PublishedAgentRepository.create_agent()`、`update_meta()` 与 Draft repository 的 `update_bundle()` 均在各自调用中提交。因此，“最后返回失败”并不等于前面的 DB 写入被回滚。

专项注入“身份创建成功、后续草稿写入失败”得到：

```text
setup_message= Error: failed to create agent 'test-agent' in the database: draft write failed
setup_db_identity_created= True
setup_filesystem_exists= False
```

这会留下数据库中的 Agent 身份/空草稿，同时删除新建文件目录；slug 也可能已被占用。对于调用前已存在的 Agent 目录，`is_new_dir=False` 会阻止清理，但代码没有备份并恢复被覆盖的 `config.yaml` / `SOUL.md`，因此 DB 失败后会留下“文件系统新值 + 数据库旧值”。

update 也先执行文件替换，再调用 DraftService；数据库失败时仅返回提示“Filesystem was updated; the draft may be out of sync”，不进行补偿。专项结果为：

```text
message= Error: Failed to update agent 'test-agent' in the database: draft write failed. Filesystem was updated; the draft may be out of sync.
filesystem_soul= new soul
```

此外，两个 helper 在 `skills is not None` 且第二次 `get_draft()` 返回 `None` 时会跳过 Skills 更新，随后仍设置 `succeeded=True`，仍存在错误成功分支。

这也使 [backend/CLAUDE.md](../../../backend/CLAUDE.md) 中“DB 失败时工具清理文件系统”的描述只对 setup 的新目录成立，对 setup 的既有目录和 update 均不成立。

**影响：**

- setup 可留下 DB-only Agent/空草稿，与第九轮的 filesystem-only 问题方向相反但同样破坏唯一事实来源；
- duplicate setup 或 update 可让文件系统与结构化 API/Studio 读取到不同配置；
- 一个 helper 内的 metadata、SOUL 和 Skills 也可能分别处于新旧状态；
- 失败重试可能遇到 slug 已占用、revision 已变化或部分字段已应用，无法可靠恢复；
- F1.4“写入走 DraftService、数据库形态与结构化 API 一致”的验收条件仍未闭环。

**建议修复：**

- 在 DraftService 增加面向对话式 setup/update 的事务级用例，一次提交 identity metadata、SOUL、model、tool groups 与 Skills；任一步骤失败时整体回滚；
- 明确数据库是唯一事实来源：先完成单事务 DB 写入，再生成/刷新兼容文件；兼容文件失败应进入可重试的明确状态，不能反向让 DB 处于未知部分状态；
- 如果迁移期必须双写，为已有文件保存原内容并提供补偿恢复，同时处理补偿自身失败；
- `skills is not None` 时若 refreshed draft 不存在，应返回失败，不得跳过后报告成功；
- 增加 create 成功后 SOUL 失败、SOUL 成功后 Skills 失败、duplicate metadata 失败、既有文件回滚和 update DB 失败的真实服务测试。

#### 4.2 Important-2：async-only 工具破坏同步 `DeerFlowClient.stream()` 支持

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [client.py](../../../backend/packages/harness/deerflow/client.py)
- [test_client.py](../../../backend/tests/test_client.py)

**问题说明：**

本轮修改后的运行态为：

```text
setup_agent.coroutine: async
update_agent.coroutine: async
setup_agent.func: None
update_agent.func: None
```

当前安装的 LangChain `StructuredTool._run()` 在 `self.func` 不存在时直接执行：

```python
msg = "StructuredTool does not support sync invocation."
raise NotImplementedError(msg)
```

仓库的公开 Embedded Client 并非只支持异步 Gateway。`DeerFlowClient.stream()` 的文档明确说明它是同步 generator，并在 `client.py` 中调用：

```python
for item in self._agent.stream(...):
    ...
```

因此 bootstrap Agent 通过同步 Client 调用 `setup_agent`，或自定义 Agent 通过同步 Client 调用 `update_agent` 时，图会进入工具的同步 `_run()`，随后因没有 `func` 抛出 `NotImplementedError`。现有 `test_client.py` 只验证 stream event 行为，没有让同步图真正执行这两个工具，所以 178 条目标回归与完整 M1 回归都未发现该回归。

**影响：**

- `DeerFlowClient.stream()` / `chat()` 的 bootstrap 创建流程会在真实工具调用时崩溃；
- 自定义 Agent 的对话式自更新在同步 Embedded Client 下不可用；
- Gateway async 路径与 Embedded sync 路径能力不再对齐，违反 `client.py` 自身声明的同一 Agent factory 兼容目标。

**建议修复：**

- 为工具保留可复用的 async 核心，同时提供受支持的同步入口；同步入口必须通过明确的事件循环桥接执行，且不能重新引入共享默认池 AsyncEngine 的跨 loop 问题；或
- 将 Embedded Client 内部迁移为受控的 async 执行桥，并保持对外同步 generator API；
- 增加 `DeerFlowClient.stream()` 的端到端工具调用测试，分别覆盖 bootstrap `setup_agent` 与 custom-agent `update_agent`；
- 在 Gateway `astream()` 与 Client `stream()` 两条路径同时设置回归门禁。

---

### 5. Minor 问题

#### 5.1 两条 setup 数据保护测试创建协程后未执行

[test_setup_agent_tool.py](../../../backend/tests/test_setup_agent_tool.py) 的 `test_existing_agent_dir_preserved_on_failure` 与 `test_new_agent_dir_cleaned_up_on_failure` 把 `.func(...)` 改成了 `.coroutine(...)`，但没有 `await` 或 `asyncio.run()`。pytest 明确输出两条 `RuntimeWarning: coroutine 'setup_agent' was never awaited`。两条测试的断言只观察调用前已经成立的目录状态，因此即使生产逻辑完全没有执行也会通过。

#### 5.2 新 DB-required 镜像仍没有真实工具级成功/失败测试

[test_setup_agent_tool.py](../../../backend/tests/test_setup_agent_tool.py) 与 [test_update_agent_tool.py](../../../backend/tests/test_update_agent_tool.py) 主要依赖未配置持久化时的 CLI fallback。没有通过真实 DraftService/SQLite 验证 identity、SOUL、Skills 和 revision，也没有覆盖 DB 中途失败、补偿、`ainvoke()` 与错误 ToolMessage。此次发现的部分提交问题因此未被测试捕获。

#### 5.3 Skill revision 仓库并发测试仍缺确定性 barrier

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 仍只是双 session + `asyncio.gather()`，没有在两个首次 SELECT-miss 后同步，也没有确定性证明 conflict-do-nothing 分支被执行。

#### 5.4 生产 Import adapter 仍未被测试

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 仍直接测试 `StorageSkillsIndex`，没有经 `build_import_service()` / `_OwnerAwareImportIndex` 验证 private source 与跨 owner 拒绝。

#### 5.5 Draft CAS 测试仍是串行 stale-revision 测试

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 的 CAS 用例仍在 winner 完成后才执行 loser，没有真实双事务竞争。

#### 5.6 SQLite schema/ORM 宽度声明仍漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 仍跳过 SQLite 多数旧 ID/FK 列的声明宽度修正，迁移后反射 schema 与 ORM 声明不完全一致。

#### 5.7 PostgreSQL Review Gate 仍可跳过

[test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 在本地 PostgreSQL 不可用时继续 skip；真实 asyncpg setup/update 镜像和迁移仍没有必跑 CI 门禁。

#### 5.8 实现规格章节编号错误

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 已有第 28 节后，第九轮修复又使用第 22 节。本次复审文档同步将该节更正为第 29 节，并追加第 30 节记录本轮结论。

---

### 6. 第九轮问题关闭状态

| 第九轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：同步 tool 经 executor/new loop 使用 AsyncEngine | **已关闭** | setup/update 已是原生 async tool，Gateway 异步路径直接 await DraftService |
| Important-2：DB 失败仍报告成功并留下 filesystem-only Agent | **部分关闭** | DB 失败已返回错误，新建文件目录会清理；但多次独立 DB commit 与先文件后 DB 仍会留下 DB-only/部分 DB/文件与 DB 分叉状态 |
| Minor-1：真实工具镜像测试缺失 | **未关闭** | 只机械转换为 coroutine 调用，未增加真实 DraftService 成功/失败覆盖；另有两条协程未执行 |
| Minor-2：Skill revision barrier | **未关闭** | 测试未增加确定性 barrier |
| Minor-3：生产 Import adapter | **未关闭** | 仍未覆盖 `_OwnerAwareImportIndex` |
| Minor-4：Draft CAS 并发 | **未关闭** | 仍为串行 stale revision |
| Minor-5：SQLite schema drift | **未关闭** | 迁移文件未修改 |
| Minor-6：PostgreSQL Review Gate | **未关闭** | 本地无 PostgreSQL 时仍 skip，且无 asyncpg mirror 门禁 |
| Minor-7：规格编号 | **本次文档关闭** | 本次把第九轮修复更正为第 29 节并新增第 30 节 |

---

### 7. 验证记录

#### 7.1 完整 M1 回归

执行 M1 模型、仓库、Draft/Publish 服务、路由、导入、迁移、工具、适配器与边界测试：

```text
186 passed, 1 skipped, 4 warnings in 31.86s
```

其中：

- 1 个 skip：本地 PostgreSQL 不可用时跳过集成迁移测试；
- 2 个业务相关 warning：两条 setup 测试未 await；
- 其余 2 个 warning：LangChain 待弃用提醒与 pytest cache 目录权限提醒。

#### 7.2 目标回归

执行 setup/update、publish、client 目标测试：

```text
178 passed, 1 skipped, 4 warnings
```

两条未 await warning同样存在；Client 测试没有执行 setup/update 工具。

#### 7.3 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.4 专项行为验证

- `setup_agent.coroutine` / `update_agent.coroutine` 均为 async，`func` 均为 `None`；Gateway async 路径的第九轮跨 loop 问题已关闭。
- 本地安装的 `StructuredTool._run()` 对 async-only 工具明确抛出 `NotImplementedError`；`DeerFlowClient.stream()` 明确调用同步 `agent.stream()`。
- 注入 setup 的 create-success / draft-failure：文件目录被清理，但 DB identity 保留。
- 注入 update 的 draft failure：ToolMessage 返回错误，但 `SOUL.md` 已更新为新值。
- 完整回归捕获两条 `coroutine 'setup_agent' was never awaited`，对应测试没有执行生产逻辑。

---

### 8. 修复优先级

1. 把对话式 setup/update 的数据库变更收敛为 DraftService 单事务 UOW，并明确兼容文件的提交/补偿顺序。
2. 恢复同步 Embedded Client 对 setup/update 的支持，同时保持 Gateway 的同 loop async 安全性。
3. 增加真实 DraftService 的工具级成功、部分失败、补偿与 `ainvoke()`/`stream()` 双路径测试。
4. 修复两条未执行的 setup 数据保护测试，并让 warning 作为测试失败处理。
5. 补 Skill barrier、生产 Import、真实 Draft CAS、SQLite schema 与 PostgreSQL CI 门禁。

---

### 9. 最终判定

**Ready to merge：No。**

合并前必须关闭两个 Important：setup/update 的数据库与兼容文件写入必须形成可证明的一致性流程，任一失败不能留下 DB-only、部分 DB 或文件/DB 分叉状态；async 工具改造必须保持公开同步 `DeerFlowClient.stream()` / `chat()` 的工具调用能力。

<a id="m1-r11"></a>

## 第 11 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第十轮复审头：`6890dd194e10cbebe90f07655cbd239c693c488a`
- 第十一轮复审头：`cf84822c13b50c668877e55dfd535e56018a5fed`
- 本轮修复提交：
  - `332c7b6e fix(m1): DB-first write order, sync tool entry, no partial state`
  - `cf84822c docs(m1): record tenth-round review fixes in impl spec`
- 本轮重点：验证 DB-first 是否形成真正的事务一致性单元、验证同步 `.func` 是否在持久化启用时安全、复查文件写失败反馈，并核对第十轮遗留 Minor

---

### 1. 复审结论

本轮修复了两条 setup 测试未执行协程的问题；两个 LangChain tool 也已经同时具备 async coroutine 与 sync `.func`。setup 的 SOUL 与 Skills 已合并进同一次 `update_draft_bundle()`，比上一轮减少了一次 Draft commit。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、2 个 Important、8 个 Minor**：

1. DB-first 只改变了双写顺序，没有创建事务级 DraftService 用例。setup 的 identity 与 draft bundle、update 的 metadata 与两个 draft bundle 仍分别提交；任何后续失败都会保留前序数据库状态。数据库成功后的兼容文件写失败又被静默降级为成功，而当前 Agent 运行时仍读取这些文件，因此会稳定产生 DB-only、部分 DB、文件/DB 分叉和错误成功。
2. 新增同步桥 `_run_async()` 无条件在新事件循环执行 coroutine，并以“同步 Client 一定没有 DB engine”为安全前提；但 `build_draft_service()` 的真实判断只取决于全局 session factory 是否存在。只要进程已经初始化持久化，同步入口就会在新 loop/专用线程复用全局 `AsyncEngine`，重新引入第八至第十轮要求消除的跨 loop 风险。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **两条 setup 数据保护测试已真实执行**：`.coroutine(...)` 已由 `asyncio.run()` 包裹，完整回归不再出现未 await warning。
- **async Gateway 路径保持同 loop**：`setup_agent.coroutine` / `update_agent.coroutine` 继续直接 await DraftService。
- **同步 LangChain 入口已经存在**：`setup_agent.func` 与 `update_agent.func` 不再为 `None`，不会再直接触发 `StructuredTool does not support sync invocation`。
- **setup 的 SOUL 与 Skills 更新已合并**：同一 `update_draft_bundle()` 内由 Draft CAS 事务提交。
- **DB 失败发生在兼容文件提交前**：正式 `config.yaml` / `SOUL.md` 不会先于 DB 被替换。
- **Ruff 与 diff 检查通过，M1 相关 186 个测试通过**。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：DB-first 不是原子 UOW，数据库和兼容文件仍会产生部分状态及错误成功

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)
- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [agents_config.py](../../../backend/packages/harness/deerflow/config/agents_config.py)
- [backend/CLAUDE.md](../../../backend/CLAUDE.md)

**问题说明：**

##### setup 仍有两个独立数据库提交

`_mirror_draft_identity()` 当前顺序为：

1. `create_agent()` 提交 identity + 空草稿；duplicate slug 时，`update_agent_meta()` 独立提交 metadata；
2. `update_draft_bundle()` 再提交 SOUL + Skills。

第二步失败不会回滚第一步。专项注入结果：

```text
setup_partial= {'succeeded': False, 'unresolved': [], 'error': 'draft write failed'}
identity_created= True
```

即工具返回创建失败，但数据库已经留下 Agent identity/空草稿，slug 也已经占用。所谓 DB-first 并没有消除第十轮发现的 DB-only 状态。

##### update 仍有最多三个独立数据库提交

`_persist_draft_update()` 依次执行：

1. `update_agent_meta()` 提交 description；
2. 第一个 `update_draft_bundle()` 提交 SOUL/model/tool groups；
3. 第二个 `update_draft_bundle()` 提交 Skills。

后续步骤失败时，前序变更保持提交。专项注入 Skills 写入失败：

```text
update_partial= {'succeeded': False, 'unresolved': [], 'error': 'skills write failed'}
metadata_updated= True
draft_fields_updated= True
```

因此 ToolMessage 报告失败时，metadata 与部分草稿已经改变，重试还会面对新的 revision。

##### DB 成功后的文件失败被报告为完整成功

setup 在数据库成功后直接写 `config.yaml`，再写 `SOUL.md`；任一文件失败只记录日志，最终仍返回 `created successfully`。专项注入 `yaml.dump()` 失败：

```text
setup_fs_failure_message= Agent 'bot' created successfully!
setup_fs_failure_dir_exists= True
```

update 在 DB 成功后逐个 `Path.replace()`；文件替换失败也只记录日志并继续返回完整成功。专项注入：

```text
update_fs_failure_message= Agent 'bot' updated successfully. Changed: soul. The new configuration takes effect on the next user turn.
update_fs_failure_soul= old soul
```

该消息明确承诺“next user turn”生效，但当前自定义 Agent 构建仍通过 `load_agent_config()` 与 `SOUL.md` 读取文件系统，新值实际上不会生效。若 config 已替换而 SOUL 替换失败，还会留下混合版本。

此外，在无 DB 的 CLI fallback 中，setup 对既有目录先覆盖 `config.yaml`、再写 `SOUL.md`；第二步失败时不会恢复已覆盖的 config。现有测试只断言原 SOUL 文件仍“存在”，没有断言其内容及 config 均未改变。

这与 [backend/CLAUDE.md](../../../backend/CLAUDE.md) 中“no DB-only, filesystem-only, or divergent state”的描述不符，也与开发计划 F1.4 中“写入走 DraftService，文件系统旧路径仅保留读取兼容”和设计 §16.3 的唯一事实来源要求不符。

**影响：**

- 创建失败仍可占用 slug 并留下空草稿；
- 更新失败可实际提交 description、SOUL/model/tool groups 中的一部分；
- 成功消息后对话运行仍可能读取旧配置、缺失文件或混合版本；
- 失败重试无法判断哪些字段已经提交，CAS revision 也可能已经递增；
- 文档声明、ToolMessage、数据库事实与运行时读取结果可能四者不一致。

**建议修复：**

- 在 repository/DraftService 增加真正的 setup UOW：一个 session/transaction 内完成 identity、空草稿、SOUL、Skills，duplicate metadata 更新也纳入同一事务；
- 增加 update UOW：metadata、草稿主行与 Skills 使用一个 session 和一次 commit，统一 CAS；
- 按开发计划让对话运行直接读取 DraftService；文件系统在迁移期只读，不再作为每次写入的第二提交目标；
- 如果短期必须双写，文件失败不得返回完整成功，且需要 staging、备份、补偿状态与可恢复重试，不应只写日志；
- 增加 create-success/draft-failure、metadata-success/skills-failure、DB-success/filesystem-failure、CLI 既有文件回滚测试。

#### 4.2 Important-2：同步 `_run_async` 在持久化启用时重新跨 loop 使用全局 AsyncEngine

**相关文件：**

- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [factory.py](../../../backend/packages/harness/deerflow/publishing/factory.py)
- [engine.py](../../../backend/packages/harness/deerflow/persistence/engine.py)
- [client.py](../../../backend/packages/harness/deerflow/client.py)

**问题说明：**

`_run_async()` 的安全说明建立在以下假设上：

```text
sync DeerFlowClient.stream() -> CLI -> build_draft_service() returns None
```

但生产实现没有根据调用方是不是 CLI 判断。`build_draft_service()` 仅执行：

```python
sf = get_session_factory()
if sf is None:
    return None
```

只要当前进程已经通过 Gateway lifespan、测试夹具或嵌入式调用初始化了持久化，全局 session factory 就非空，同步工具会取得真实 DraftService。

此时：

- 同步调用线程没有 running loop：`asyncio.run(coro)` 创建新 loop，并复用现有全局 `AsyncEngine`；
- 调用线程已有 running loop：代码显式创建专用线程，再在其中 `asyncio.run(coro)`，仍是新 loop + 同一个全局 engine；
- `result(timeout=15)` 不能把数据库 UOW安全取消；`ThreadPoolExecutor` 的 context manager 在退出时默认等待任务，timeout 也不是可靠的终止边界。

这重新引入 SQLAlchemy 默认池 AsyncEngine 跨事件循环共享风险，PostgreSQL/asyncpg 可出现 `Future attached to a different loop` 等运行时错误。参见 [SQLAlchemy：Using multiple asyncio event loops](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-multiple-asyncio-event-loops)。

当前目标测试只调用 `.coroutine`，没有任何测试调用 `setup_agent.func`、`update_agent.func` 或让 `DeerFlowClient.stream()` 真正执行工具，也没有在 live SQLite/PostgreSQL engine 下验证同步桥。

**影响：**

- `.func` 虽然存在，但持久化启用时仍可能在真实工具调用中失败；
- 同步 Client 在不同进程初始化顺序下行为不同，难以复现；
- 专用线程/15 秒 timeout 可能造成调用方收到异常时后台数据库操作仍继续或等待；
- 第十轮关闭的 async-only 回归被替换成新的跨 loop 回归。

**建议修复：**

- 不要让同步入口自行创建 event loop 并直接复用全局 async session factory；
- 由持久化生命周期拥有者提供线程安全的 portal/loop bridge，把 coroutine 提交回 AsyncEngine 所属 loop；或让 Embedded Client 内部统一使用受控 async 图执行，再向外桥接同步 generator；
- 如果 Embedded Client 明确只支持无 DB 模式，应在 API 层显式拒绝 live persistence，而不是依赖 `get_session_factory() is None` 的隐含条件；
- 增加 `.func` 真实调用、`DeerFlowClient.stream()` 工具调用，以及 live PostgreSQL 默认池门禁。

---

### 5. Minor 问题

#### 5.1 update 的 DB 失败路径泄漏 staged 临时文件

[update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py) 在调用 DraftService 前已通过 `_stage_temp()` 写入新配置/SOUL；`mirror["succeeded"] == False` 时直接返回，没有调用 `_cleanup_temps(staged_temps)`。专项验证：

```text
message= Error: Failed to update agent 'bot' in the database: db failed.
leftover_tmp_count= 1
old_soul= old
```

临时文件可能保留完整的新 SOUL/config 内容。至少应在所有 DB 失败、取消和异常返回前清理。

#### 5.2 对话式工具仍缺真实 DB、文件失败与同步入口测试

[test_setup_agent_tool.py](../../../backend/tests/test_setup_agent_tool.py) 与 [test_update_agent_tool.py](../../../backend/tests/test_update_agent_tool.py) 仍主要运行 `build_draft_service() is None` 的 fallback；没有真实 DraftService/SQLite、部分 DB commit、DB 后文件失败或 `.func`/Client stream 覆盖。setup 的“既有目录不丢失”用例只断言文件存在，没有断言原 SOUL 内容和 config 内容保持不变。

#### 5.3 Skill revision 仓库并发测试仍缺确定性 barrier

[test_skill_revision_repo.py](../../../backend/tests/test_skill_revision_repo.py) 仍只是双 session + `asyncio.gather()`，没有在两个首次 SELECT-miss 后同步，也没有确定性证明 conflict-do-nothing 分支被执行。

#### 5.4 生产 Import adapter 仍未被测试

[test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py) 仍直接测试 `StorageSkillsIndex`，没有经 `build_import_service()` / `_OwnerAwareImportIndex` 验证 private source 与跨 owner 拒绝。

#### 5.5 Draft CAS 测试仍是串行 stale-revision 测试

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 的 CAS 用例仍在 winner 完成后才执行 loser，没有真实双事务竞争。

#### 5.6 SQLite schema/ORM 宽度声明仍漂移

[2026_07_12_widen_agent_ids.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_12_widen_agent_ids.py) 仍跳过 SQLite 多数旧 ID/FK 列的声明宽度修正，迁移后反射 schema 与 ORM 声明不完全一致。

#### 5.7 PostgreSQL Review Gate 仍可跳过

[test_user_model_capabilities_migration.py](../../../backend/tests/test_user_model_capabilities_migration.py) 在本地 PostgreSQL 不可用时继续 skip；事务级 setup/update 与同步 bridge 都没有必跑 asyncpg 门禁。

#### 5.8 实现规格状态与章节编号再次错误

[2026-07-12-m1-agent-control-plane-impl-spec.md](./2026-07-12-m1-agent-control-plane-impl-spec.md) 顶部仍写“第九轮修复已提交；第十轮复审待修复”，第 30 节后又把第十轮修复编号为第 23 节。本次复审同步将其更正为第 31 节，并追加第 32 节。

---

### 6. 第十轮问题关闭状态

| 第十轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：DraftService 与兼容文件不是一致性单元 | **未关闭** | 只改为 DB-first；setup/update 仍有多个独立 DB commit，DB 后文件失败仍返回成功 |
| Important-2：async-only 工具破坏同步 Client | **部分关闭** | `.func` 已存在，但通过新 loop/线程复用 live AsyncEngine，重新引入跨 loop 风险 |
| Minor-1：两条 setup 测试未 await | **已关闭** | 已由 `asyncio.run()` 执行，相关 warning 消失 |
| Minor-2：真实 DB 镜像测试 | **未关闭** | 未增加真实服务、部分提交、文件失败或 sync Client 测试 |
| Minor-3：Skill revision barrier | **未关闭** | 测试未增加确定性 barrier |
| Minor-4：生产 Import adapter | **未关闭** | 仍未覆盖 `_OwnerAwareImportIndex` |
| Minor-5：Draft CAS 并发 | **未关闭** | 仍为串行 stale revision |
| Minor-6：SQLite schema drift | **未关闭** | 迁移文件未修改 |
| Minor-7：PostgreSQL Review Gate | **未关闭** | 本地无 PostgreSQL 时仍 skip |
| Minor-8：规格编号 | **未关闭** | 第 30 节后再次回退为第 23 节，顶部状态也未更新 |

---

### 7. 验证记录

#### 7.1 完整 M1 回归

执行 M1 模型、仓库、Draft/Publish 服务、路由、导入、迁移、工具、适配器与边界测试：

```text
186 passed, 1 skipped, 2 warnings in 36.98s
```

其中 1 个 skip 为本地 PostgreSQL 不可用时跳过集成迁移测试；两个 warning 为 LangChain 待弃用提醒与 pytest cache 目录权限提醒。上轮两条未 await warning 已消失。

#### 7.2 目标回归

执行 setup/update、Client 与 publish 测试：

```text
178 passed, 1 skipped, 2 warnings in 11.93s
```

目标测试未调用两个工具的 `.func`，也未模拟 live persistence 下的 `DeerFlowClient.stream()` 工具执行。

#### 7.3 静态检查

```text
Ruff: All checks passed!
git diff --check: passed
```

#### 7.4 专项行为验证

- setup identity 成功、draft bundle 失败：helper 返回失败，但 identity 已创建。
- update metadata/首个 draft bundle 成功、Skills bundle 失败：helper 返回失败，但 metadata 与草稿字段均已改变。
- DB 成功、setup 文件写失败：仍返回 created successfully，目录已产生。
- DB 成功、update 文件替换失败：仍返回 updated successfully，SOUL 仍为旧值。
- update DB 失败：正式文件未替换，但留下包含新内容的 `.tmp` 文件。
- `build_draft_service()` 只检查全局 session factory，不能保证同步 Client 场景一定返回 `None`。

---

### 8. 修复优先级

1. 为 setup/update 提供真正的单 session/单 commit DraftService UOW，关闭 DB 内部部分提交。
2. 移除写时文件系统双写，或实现明确的可恢复兼容事务；文件失败不得返回完整成功。
3. 让同步 Client 把工作提交回 AsyncEngine 所属 loop，禁止 `_run_async()` 新 loop 直接复用全局 engine。
4. 增加真实 DB、文件失败、`.func` 和 `DeerFlowClient.stream()` 工具调用回归；修复临时文件清理与弱断言。
5. 补 Skill barrier、生产 Import、真实 Draft CAS、SQLite schema 与 PostgreSQL CI 门禁。

---

### 9. 最终判定

**Ready to merge：No。**

合并前必须关闭两个 Important：DB-first 必须升级为真正的事务级唯一事实来源，不能留下 identity/metadata/draft/Skills 的部分提交或 DB 后文件失败的错误成功；同步入口必须在持久化启用时保持 AsyncEngine 单事件循环约束，而不是通过 `asyncio.run()` 或专用线程创建新 loop。

<a id="m1-r12"></a>

## 第 12 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第十一轮复审头：`cf84822c13b50c668877e55dfd535e56018a5fed`
- 第十二轮复审头：`cf84822c13b50c668877e55dfd535e56018a5fed` + 当前未提交工作区
- 本轮工作区重点：
  - 新增 setup/update 单 session/单 commit authoring UOW；
  - 新增 `AgentFileTransaction` 兼容文件补偿；
  - live persistence 下同步 `.func` 显式拒绝；
  - 补 Skill revision barrier、bundle CAS、生产 Import adapter、SQLite schema 与 PostgreSQL CI 门禁；
  - 同步 README、CLAUDE 与实现规格。

---

### 1. 复审结论

本轮已经关闭第十一轮发现的大部分正常异常路径问题：setup/update 的数据库字段现在由同一 SQLAlchemy session 一次 commit；文件替换或 commit 抛出普通异常时会尝试恢复备份并 rollback；live persistence 下同步入口不再创建新 loop；Skill revision barrier、生产 Import adapter、bundle CAS、SQLite 反射宽度和 PostgreSQL CI service 均已有实际改动。

但当前仍未达到可合并标准。本轮发现 **0 个 Critical、2 个 Important、4 个 Minor**：

1. `AgentFileTransaction` 只是进程内补偿对象，不是可恢复事务。正式文件在数据库 commit 前已经替换，进程在两者之间退出时不会执行 rollback，也没有 journal/启动恢复；下一进程只会看到新文件与随机 `.bak`，数据库仍可能是旧值。开发计划要求迁移期文件路径只读，当前双写仍不能成为真正的一致性单元。
2. duplicate setup 的 UOW 只锁 `published_agents` identity 行，读取 `agent_drafts` 时没有 `FOR UPDATE` 或 CAS。它可与结构化 PATCH 的 revision CAS 同时基于 revision=N 成功，随后 setup 的普通 ORM UPDATE 按主键覆盖 PATCH 内容并同样写成 revision=N+1，形成已确认设计上可能发生的 lost update。

此外，正式 `make lint` 的 Ruff format 门禁会因 8 个文件未格式化而失败。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **数据库内部部分提交已关闭（正常异常路径）**：setup identity/draft/Skills 与 update metadata/draft/Skills 各使用一个 session、一次 commit。
- **文件失败与 DB 异常补偿已实现**：staging、backup、apply、rollback、finish 已集中到 `AgentFileTransaction`。
- **同步跨 loop 风险已关闭**：live session factory 存在时 `.func` 明确返回错误，不再启动线程或新 event loop；README 已说明该限制。
- **update 的 DB 失败临时文件泄漏已关闭**：普通 DB 失败会触发 `files.rollback()` 清理 `.tmp` / `.bak`。
- **Skill revision 并发 barrier 已补**：两个事务在首次 SELECT-miss 后确定性同步。
- **生产 Import adapter 已覆盖**：测试经 `build_import_service()` 验证 `_OwnerAwareImportIndex` 的 public/private 与跨 owner 规则。
- **Draft bundle CAS 已补真实 barrier**：两个 bundle 更新同时到达 CAS，只允许一个成功。
- **SQLite schema drift 已修正**：迁移在 SQLite 实际 batch rebuild，并断言反射宽度。
- **PostgreSQL CI migration gate 已建立**：GitHub Actions 启动 PostgreSQL 16，设置 `REQUIRE_POSTGRES_TESTS=1`，安装 postgres extra。
- **规格章节已恢复连续编号**：第十轮修复为 31、第十一轮复审为 32、第十一轮修复为 33。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：兼容文件“事务”没有持久化恢复能力，commit 前崩溃仍会造成文件/DB 分叉

**相关文件：**

- [agent_file_transaction.py](../../../backend/packages/harness/deerflow/tools/builtins/agent_file_transaction.py)
- [setup_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/setup_agent_tool.py)
- [update_agent_tool.py](../../../backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py)
- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [agents_config.py](../../../backend/packages/harness/deerflow/config/agents_config.py)
- [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**问题说明：**

新 UOW 的实际顺序是：

1. SQL 变更 `flush()`，但尚未 commit；
2. repository 调用同步 `before_commit()`；
3. `AgentFileTransaction.apply()` 把旧正式文件移动为随机 `.bak`，把 staged 文件替换成正式文件；
4. `await session.commit()`；
5. commit 成功后 `finish()` 删除备份；异常时 `rollback()` 尝试恢复。

对于被 Python 捕获的普通文件异常或 DB commit 异常，这个补偿流程有效。但 `AgentFileTransaction` 的所有状态都只保存在内存中的 `_staged` / `_backups`；没有事务 ID、持久化 journal、固定备份映射或启动扫描恢复。

专项模拟在 `apply()` 后丢弃对象并“重启”得到：

```text
official_config_after_restart= new config
official_soul_after_restart= new soul
orphan_backups= 2
restart_knows_backups= 0
```

如果进程在第 3、4 步之间退出，数据库事务会由连接关闭回滚，但正式文件已经是新值；旧文件只存在随机 `.bak` 中，新进程没有任何方式识别应恢复哪一组。commit 的 await 期间，其他协程也可能通过当前文件系统 loader 暂时读到未提交的新配置。

这与 `backend/CLAUDE.md` / README 所称的“单个可回滚一致性单元”不符。类自身 docstring 实际也只承诺 “best-effort unit”。更重要的是，开发计划 F1.4 明确要求写入走 DraftService，文件系统旧路径仅在迁移窗口保留读取兼容；风险表也要求结束 setup 双写，而不是在 SQL transaction 中嵌入文件替换。

**影响：**

- Gateway 崩溃、进程被终止、主机掉电时仍会留下数据库旧值 + 文件新值；
- 新进程无法自动恢复随机备份，长期遗留 `.bak`；
- commit 完成前，当前运行时可能读取未提交配置；
- “正常异常测试通过”不能证明跨资源原子性，运维恢复也没有确定步骤；
- Studio/API 只更新数据库、对话式工具双写文件，唯一事实来源仍不统一。

**建议修复：**

- 按开发计划让自定义 Agent authoring/runtime 直接读取 DraftService，迁移窗口的旧文件路径只读，移除每次写入的兼容文件双写；这是唯一能真正消除跨资源提交窗口的方案；
- 如果短期必须保留双写，至少引入持久化 transaction journal：固定 transaction id、目标/backup 映射、DB 状态、启动恢复和幂等清理，并在 ToolMessage/运维状态中暴露 unresolved recovery；
- 不要在 async DB transaction 内执行阻塞文件 I/O；将兼容投影建模为 commit 后可重试的派生投影，并让运行时不依赖其即时一致性；
- 增加进程中断/重启恢复测试，而不仅是 callback 抛异常测试。

#### 4.2 Important-2：duplicate setup 未锁 draft/CAS，可覆盖成功的结构化 PATCH

**相关文件：**

- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)
- [test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py)

**问题说明：**

`setup_authoring_bundle()` 查找 identity 时使用：

```python
select(PublishedAgentRow)...with_for_update()
```

但 slug 已存在的分支读取 draft 时只是：

```python
draft = await session.get(AgentDraftRow, agent.id)
```

随后直接修改 ORM 对象并执行：

```python
draft.revision += 1
await session.flush()
```

SQLAlchemy 对这个 ORM 更新只按主键生成 UPDATE，没有 `WHERE revision = :expected`。锁住 identity 行并不会阻止结构化 PATCH 的 `AgentDraftRepository.update_bundle()` 直接更新 draft 行。

一个 PostgreSQL 时序可以让两边都报告成功：

1. duplicate setup 锁 identity，读取 draft revision=N；
2. Studio PATCH 执行 `UPDATE agent_drafts ... WHERE revision=N`，成功提交 revision=N+1；
3. setup flush 普通主键 UPDATE，覆盖 PATCH 内容，并把自己内存中的 N+1 写回；
4. setup commit 成功。

最终 revision 仍是 N+1，但 PATCH 已返回成功的内容被静默丢失。`update_authoring_bundle()` 已对 draft 使用 `with_for_update=True`，而 duplicate setup 分支没有；新增并发测试也只覆盖 `AgentDraftRepository.update_bundle()` 自身，没有覆盖 authoring UOW 与结构化 PATCH 的交叉竞争。

**影响：**

- 聊天 bootstrap 重试/duplicate setup 可覆盖网页 Studio 已成功保存的草稿；
- 两个调用都返回成功，revision 只增加一次，客户端无法发现 lost update；
- PostgreSQL CI 已存在但没有覆盖这一真实 row-lock/CAS 组合。

**建议修复：**

- duplicate setup 至少对 draft 使用 `session.get(..., with_for_update=True)`；更稳妥的是复用同一 DB-level CAS 更新语句并检查 rowcount；
- 明确 setup 对已存在 slug 的语义：若它是“创建”，应返回冲突而不是静默转为更新；若允许覆盖，必须要求/获取 revision 并遵守同一乐观并发契约；
- 增加 PostgreSQL 集成测试：authoring setup/update 与结构化 `update_bundle()` 在同一 revision 上竞争，保证最多一个基于旧 revision 的写入成功。

---

### 5. Minor 问题

#### 5.1 `make lint` 的 Ruff format 门禁失败

`ruff check` 通过，但仓库 Makefile 的 lint 同时执行 `ruff format --check .`。当前检查结果：

```text
Would reformat: published_agent/sql.py
Would reformat: draft_service.py
Would reformat: setup_agent_tool.py
Would reformat: update_agent_tool.py
Would reformat: test_published_agent_repo.py
Would reformat: test_setup_agent_tool.py
Would reformat: test_update_agent_tool.py
Would reformat: test_user_model_capabilities_migration.py
8 files would be reformatted
```

因此 M1 Review Gate 的 `make lint` 尚未满足。

#### 5.2 setup 的“既有目录不丢失”测试已经失效

[test_setup_agent_tool.py](../../../backend/tests/test_setup_agent_tool.py) 的 `test_existing_agent_dir_preserved_on_failure` 仍 patch `Path.write_text`；新实现通过 `NamedTemporaryFile` + `Path.replace` 写文件，该 patch 不再触发失败。测试随后只断言原 `SOUL.md` “存在”，不检查原内容与 config 内容，因此 setup 实际成功覆盖文件时测试仍会通过。

应改为在 `AgentFileTransaction.apply()` 的第二个 replace 或 DB commit 处注入失败，并断言 config/SOUL 原始内容、数据库 revision 和 `.tmp`/`.bak` 均保持原状。

#### 5.3 `update_with_revision` 的所谓并发测试仍是串行 stale-revision

[test_published_agent_repo.py](../../../backend/tests/test_published_agent_repo.py) 已为 `update_bundle()` 增加 `_before_cas` barrier，但 `test_concurrent_draft_update_only_one_wins` 仍先 await winner、再 await loser。普通 partial-update CAS 路径的真实双事务竞争仍未覆盖，测试名称与 docstring 继续声称 concurrent。

#### 5.4 authoring UOW 返回的 draft 会错误清空 Connector grants

`setup_authoring_bundle()` / `update_authoring_bundle()` 构造返回值时只传入 Skills：

```python
_draft_to_dict(draft, skills=await _load_skill_dicts(...))
```

`connector_grants` 使用默认 `None`，序列化为 `[]`。若既有草稿拥有 grants，只更新 description 后，数据库仍保留 grants，但方法返回值声称为空。专项验证：

```text
returned_grants= []
stored_grants= [{'connector_instance_id': 'c1', 'capability': 'read'}]
```

当前工具只用 `saved is None`，所以尚未影响 ToolMessage；但 DraftService 新方法的返回契约不完整，未来复用会向调用方提供错误状态。应在同一 session 加载 grants，或只返回明确声明的最小结果类型。

---

### 6. 第十一轮问题关闭状态

| 第十一轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：DB/file 部分状态与错误成功 | **部分关闭** | 单 SQL commit 与普通异常补偿已实现；commit 前进程退出仍不可恢复，文件双写仍违背只读兼容方向 |
| Important-2：同步 bridge 跨 loop | **已关闭** | live persistence 下同步写入口显式拒绝并已文档化；无新线程/新 loop 复用 engine |
| Minor-1：DB 失败残留 staged 文件 | **已关闭** | 普通 DB 失败统一 rollback/cleanup |
| Minor-2：真实工具/失败测试 | **部分关闭** | 新增 SQLite UOW 测试；缺 commit-failure、进程重启与交叉并发，且 setup 旧测试已失效 |
| Minor-3：Skill revision barrier | **已关闭** | 首次 SELECT-miss 后已有确定性 barrier |
| Minor-4：生产 Import adapter | **已关闭** | 已经由 factory 构建并验证 owner-aware index |
| Minor-5：Draft CAS 并发 | **部分关闭** | bundle 路径已有真实 barrier；partial update 路径仍串行 |
| Minor-6：SQLite schema drift | **已关闭** | SQLite 实际重建并有反射宽度断言 |
| Minor-7：PostgreSQL Review Gate | **已关闭（迁移范围）** | CI service + REQUIRED gate 已配置；authoring row-lock 仍缺 PG 集成测试 |
| Minor-8：规格编号 | **已关闭** | 31/32/33 连续，顶部状态已同步 |

---

### 7. 验证记录

#### 7.1 M1 专项回归

执行 M1 模型、仓库、Draft/Publish 服务、路由、导入、迁移、工具、适配器与边界测试：

```text
192 passed, 1 skipped, 2 warnings in 33.31s
```

1 个 skip 为本地 PostgreSQL 不可用；CI 中 `REQUIRE_POSTGRES_TESTS=1` 后该测试不可跳过。

#### 7.2 全量 backend 测试

执行：

```text
uv run pytest tests -q
```

当前工作区全量测试未通过，主要失败/错误源于本地 `config.yaml` 引用了未设置的 `KIMI_API_KEY`，并连带影响 live Client/Gateway 等环境依赖测试。该结果不能归因于本轮 M1 修改，也不能作为有效全量回归证据；应在与 CI 一致的干净配置/环境中重新执行 `make test`。

#### 7.3 静态检查

```text
Ruff check: All checks passed!
Ruff format --check: failed (8 files would be reformatted)
git diff --check: passed
```

#### 7.4 专项行为验证

- 丢弃已 `apply()` 的文件事务对象模拟进程退出：正式文件为新值，留下 2 个 `.bak`，新实例不知道备份映射。
- authoring update 只改 description：返回 draft 的 Connector grants 为 `[]`，重新读取数据库仍有原 grant。
- live persistence 下 setup/update sync `.func` 返回明确错误，不创建新 loop。
- Skill barrier、bundle CAS、生产 Import、SQLite reflected width 与 M1 相关回归均通过。

---

### 8. 修复优先级

1. 移除 authoring 写时文件双写，让 DraftService 成为运行时唯一事实来源；或实现有持久化 journal 与启动恢复的真正可恢复投影。
2. 为 duplicate setup 的 draft 获取 row lock/CAS，并增加与结构化 PATCH 的 PostgreSQL 交叉并发测试。
3. 运行 Ruff format，恢复 `make lint` 门禁。
4. 修复失效的 setup 故障测试与串行 partial CAS 测试；补 commit/restart 恢复覆盖。
5. 修正 authoring UOW 返回值中的 Connector grants。

---

### 9. 最终判定

**Ready to merge：No。**

合并前必须关闭两个 Important：兼容文件投影必须在进程中断后仍可恢复，或从 authoring 写路径中移除；duplicate setup 必须与结构化 PATCH 共享 draft row lock/CAS，不能让两个成功请求发生 lost update。同时必须恢复仓库要求的 Ruff format 门禁。

<a id="m1-r13"></a>

## 第 13 轮复审

**状态：** 已复审，待修复

**日期：** 2026-07-13

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 第十二轮复审头：`cf84822c13b50c668877e55dfd535e56018a5fed` + 当时未提交工作区
- 第十三轮复审头：`cf84822c13b50c668877e55dfd535e56018a5fed` + 当前未提交工作区
- 本轮重点：
  - 持久化模式停止写入旧 `SOUL.md` / `config.yaml`；
  - 新增数据库草稿运行时 hydration；
  - 新增 `skill_selection_mode` 及迁移；
  - duplicate setup 的 draft row lock 与 PostgreSQL 交叉并发测试；
  - 第十二轮 4 个 Minor 的测试与返回值修复。

---

### 1. 复审结论

第十二轮提出的两个 Important 已按正确方向关闭：持久化模式不再执行文件/数据库双写，duplicate setup 也会锁定 draft 行并与结构化 PATCH 串行化。上一轮的 Ruff 格式、失效的文件回滚测试、串行 partial-CAS 测试和 authoring UOW Connector grants 返回值问题也均已修复。

但新加入的数据库草稿运行时链路仍不满足 M1 的兼容性和权威配置要求。本轮发现 **0 个 Critical、4 个 Important、3 个 Minor**：

1. 开启数据库后，尚未导入的旧文件系统 Agent 会直接报 `Database draft not found`，违反 F1.7“迁移窗口内旧 Agent 对话运行不受影响”的验收标准。
2. 请求体 `config.context` 可以注入 `__agent_*` 内部字段，并在 `_get_runtime_config()` 合并时覆盖服务端刚完成的数据库 hydration，从而改写 SOUL、Skill、工具组和 revision。
3. `skill_selection_mode='inherit'` 只在草稿运行时生效，发布服务仍只遍历技能子表；默认 `skills=None` 的对话式 Agent 在草稿中使用全部 Skills，发布后却得到零个 Skill revision。
4. 数据库运行时只注入 `soul_markdown`，完全忽略 `agent_markdown`；只填写 AGENT.md 的 Agent 在当前草稿运行时不会获得自己的指令。

此外，仓库级 `make lint` 仍被 9 个当前分支上的 Ruff 错误阻断；这些错误不属于本轮 M1 工作区改动，但 M1 Review Gate 仍未满足。

**结论：Ready to merge：No。**

---

### 2. 已确认修复

- **持久化模式文件/数据库双写已关闭**：setup/update 在数据库模式下只提交 authoring UOW，不再产生跨介质 commit 窗口或孤立 `.bak`。
- **duplicate setup lost update 已关闭**：既有 slug 分支使用 `SELECT ... FOR UPDATE` 锁定 draft；PostgreSQL 双连接测试覆盖 setup 持锁时结构化 PATCH 到达 CAS 的交叉时序。
- **变更文件 Ruff 门禁已恢复**：22 个已跟踪 Python 改动和 5 个未跟踪 Python 新文件的 `ruff check` / `ruff format --check` 均通过。
- **setup 文件故障测试已恢复有效**：测试在第二个正式文件替换时注入故障，并断言原内容与 `.tmp` / `.bak` 清理结果。
- **partial update CAS 测试已改为真实竞争**：barrier + `asyncio.gather()` 保证两个事务同时基于 revision=N 到达 CAS。
- **authoring UOW 返回值已补齐 Connector grants**：setup/update 返回的 draft 与数据库实际 grants 一致。
- **真实 HTTP bootstrap 已验证数据库单写**：E2E 通过 owner-scoped control-plane API 读取草稿，并断言持久化模式不创建兼容文件。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：数据库启用后，未导入的旧文件 Agent 无法继续运行

**相关文件：**

- [runtime_loader.py](../../../backend/packages/harness/deerflow/publishing/runtime_loader.py)
- [agents_config.py](../../../backend/packages/harness/deerflow/config/agents_config.py)
- [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**问题说明：**

`hydrate_runtime_agent_config()` 当前只在“完全没有 session factory”时选择文件系统：

```python
if get_session_factory() is None:
    configurable["__agent_config_source"] = "filesystem"
    return
```

只要数据库已经启用，owner + slug 查不到草稿就直接抛出：

```python
if state is None:
    raise FileNotFoundError(f"Database draft not found for agent '{agent_name}'")
```

专项验证结果：

```text
legacy_with_db= FileNotFoundError Database draft not found for agent 'legacy-only'
```

这会让部署在开启数据库持久化后，所有尚未执行 `migrate_published_agents.py` 的旧 `users/{user_id}/agents/{name}/` Agent 立即失效。开发计划 F1.7 和实现规格 §8.2 均要求迁移窗口内旧文件系统 Agent 的对话运行不受影响；“文件只读”并不等于“文件不可作为未导入 Agent 的兼容读取来源”。

**影响：**

- 数据库开关成为破坏性迁移开关，无法渐进导入存量 Agent；
- 升级后旧 Agent 的历史文件仍存在，但聊天入口直接失败；
- import candidate API 仍能列出 Agent，却无法在导入前继续提供原有服务。

**建议修复：**

- 数据库明确返回 owner + slug 不存在时，检查 owner-scoped 旧文件 Agent；存在则标记 `filesystem` 并只读运行，不执行任何文件写回；
- 仅对“确定不存在”的结果兼容回退，数据库连接错误、查询错误或数据损坏必须继续失败，不能被文件回退掩盖；
- 新增“数据库已启用 + DB 无草稿 + owner 旧文件存在”的 worker/HTTP 回归测试，并验证跨 owner 文件不可回退读取。

#### 4.2 Important-2：请求 `config.context` 可覆盖服务端数据库 hydration

**相关文件：**

- [services.py](../../../backend/app/gateway/services.py)
- [thread_runs.py](../../../backend/app/gateway/routers/thread_runs.py)
- [runtime_loader.py](../../../backend/packages/harness/deerflow/publishing/runtime_loader.py)
- [agent.py](../../../backend/packages/harness/deerflow/agents/lead_agent/agent.py)

**问题说明：**

`RunCreateRequest.config` 是任意字典。`build_run_config()` 在其中出现 `context` 时会原样复制整个 mapping，而不是只接收 `_CONTEXT_CONFIGURABLE_KEYS`：

```python
context = dict(request_config["context"])
config["context"] = context
```

hydrator 随后把服务端解析出的 `__agent_config`、`__agent_soul` 和 revision 写入 `configurable`，但没有清除 `context` 中同名内部字段。最后 `_get_runtime_config()` 的顺序是：

```python
cfg = dict(config.get("configurable", {}) or {})
cfg.update(config.get("context", {}) or {})
```

因此请求 context 后写覆盖服务端 configurable。专项验证中，数据库返回 `DB soul` / `db-tools`，最终合并结果却是：

```text
hydrated_soul= DB soul
merged_soul= CALLER SOUL
merged_tools= ['caller-tools']
```

真实 `build_run_config()` 也会保留调用方提交的 `__agent_config_source`、`__agent_config` 和 `__agent_soul`。这使所谓“owner-scoped authoritative DB draft”仍可被单次运行请求绕过。

**影响：**

- 调用方无需更新草稿即可替换系统 SOUL；
- 可绕过草稿选定的 Skill 与工具组策略，构造与控制平面记录不一致的运行；
- 可伪造 draft revision，污染 graph cache key 与追踪元数据；
- 同一套内部字段若在后续 M2 被复用，会直接违反“外部字段不能覆盖运行时策略”的安全边界。

**建议修复：**

- 将 `__agent_*` 定义为服务端保留字段，在所有入站 `configurable` / `context` 容器中先清除或拒绝；
- hydration 结果应通过不可由请求构造的可信运行时对象传递，或在合并后由服务端值最终覆盖；
- 对 `RunCreateRequest.config` 中的嵌套 `context` 使用与 `body.context` 相同的 allowlist，而不是原样复制；
- 增加真实 HTTP 测试：请求伪造 SOUL、Skills、tool_groups、revision 后，实际 graph/prompt 仍只能使用数据库值。

#### 4.3 Important-3：`inherit` Skill 语义未进入发布快照

**相关文件：**

- [model.py](../../../backend/packages/harness/deerflow/persistence/published_agent/model.py)
- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)
- [runtime_loader.py](../../../backend/packages/harness/deerflow/publishing/runtime_loader.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [2026_07_13_draft_skill_mode.py](../../../backend/packages/harness/deerflow/persistence/migrations/versions/2026_07_13_draft_skill_mode.py)

**问题说明：**

新增字段把 `inherit` 定义为“继承全部可用 Skills”。对话式 setup 未传 `skills` 时会写入 `skill_selection_mode='inherit'` 和空技能子表；`runtime_loader` 也会把它解析成 `AgentConfig.skills=None`，所以 owner 草稿运行时确实使用全部启用 Skills。

但发布服务完全不读取 `skill_selection_mode`：

```python
prepared_skills = []
for entry in draft.get("skills") or []:
    ...
```

因此最常见的 `setup_agent(..., skills=None)` 路径会表现为：

```text
草稿运行时：全部可用 Skills
发布快照：0 个 agent_release_skills / 0 个 Skill revisions
```

此外，结构化 `POST /published-agents` 创建的空草稿也默认是 `inherit`，而 API 响应中的 `skills` 是空列表；这使“尚未选择 Skill”的 Studio 草稿运行时自动拥有全部 Skills。迁移又把“有子表行”回填为 explicit、“无子表行”保留 inherit，无法区分历史上的显式空集合与省略配置，可能把原本禁用全部 Skills 的草稿扩大为继承全部。

**影响：**

- 草稿测试行为与发布后的不可变 Release 行为不一致；
- owner 以为 Agent 当前能用的 Skills 会随发布全部消失；
- 新建 Studio 草稿在用户尚未选择前可能获得超出界面展示的 Skills；
- 迁移可能产生权限/能力扩大语义。

**建议修复：**

- 明确两个入口的初始语义：结构化 Studio 创建建议默认 `explicit + []`；仅 legacy/对话式省略 Skills 时使用 `inherit`；
- 发布 `inherit` 草稿时必须在 owner 权限下解析当前全部可选择 Skills，并逐个锁定不可变 revision，不能继续按空子表发布；或者在保存时就把继承集合物化为显式选择；
- 为历史无 skill rows 的数据制定保守迁移策略，不能无条件解释为 inherit；
- 新增 `skills=None`、`skills=[]`、显式列表三条从 setup/API → draft runtime → publish release 的端到端测试。

#### 4.4 Important-4：数据库草稿运行时忽略 `AGENT.md`

**相关文件：**

- [runtime_loader.py](../../../backend/packages/harness/deerflow/publishing/runtime_loader.py)
- [prompt.py](../../../backend/packages/harness/deerflow/agents/lead_agent/prompt.py)
- [instructions.py](../../../backend/packages/harness/deerflow/publishing/instructions.py)
- [worker.py](../../../backend/packages/harness/deerflow/runtime/runs/worker.py)

**问题说明：**

数据库草稿包含 `agent_markdown` 与 `soul_markdown`，设计要求运行时按 AGENT.md → SOUL.md 顺序拼接。仓库已经实现 `compose_agent_instructions()`，但当前没有任何生产调用方。

新 hydrator 只写入：

```python
configurable["__agent_soul"] = draft.get("soul_markdown") or ""
```

没有保存 `agent_markdown` 或组合后的 instruction block。`agent.py` / flash direct 路径也只把 `agent_soul` 交给 prompt。因此只填写 AGENT.md 的数据库 Agent 会被成功保存、校验并发布，但 owner 侧当前数据库草稿运行时看不到任何自定义指令；两者都填写时也只使用 SOUL.md。

专项检查结果：

```text
agent_markdown_hydrated= False
compose_agent_instructions production usages= 0
```

**影响：**

- “填写 AGENT.md 或 SOUL.md”只在数据模型/发布校验成立，当前草稿运行行为不成立；
- owner 的草稿测试可能认为 Agent 行为错误，却无法从控制平面状态判断原因；
- full graph 与 flash direct 都复用同一缺失字段，两个运行模式一致地丢失 AGENT.md。

**建议修复：**

- hydration 时调用 `compose_agent_instructions(agent_markdown, soul_markdown)`，注入单个服务端可信 instruction block；
- prompt 不应再次用旧 `<soul>` 标签包装已经组合的内容，保持设计规定的 `<agent_instructions>` / `<agent_soul>` 顺序与标签；
- 增加 only-AGENT、only-SOUL、both 三条 worker → graph factory / flash direct 运行测试，断言实际 system prompt，而不只测试纯函数。

---

### 5. Minor 问题

#### 5.1 `get_authoring_state()` 不是单快照读取

`DraftService.get_authoring_state()` 先调用 `list_agents(owner)`，再在另一个 session 调用 `get_draft(agent_id)`。如果 authoring UOW 恰好在两次查询之间提交，运行时会组合“旧 identity description + 新 draft”；同时按 slug 查一个 Agent 需要先加载该 owner 的全部 Agent。

建议在 repository 增加 owner + slug 的单 session 查询，并在同一数据库快照内加载 identity、draft、skills 与 grants。

#### 5.2 仓库级 `make lint` 仍未通过

本轮 27 个 Python 改动文件的 Ruff check/format 均通过，但对完整 `backend/` 执行仓库门禁仍有 9 个错误：

- `app/gateway/external/service.py`：2 个未定义 `logger`；
- `app/gateway/routers/shares.py`：2 个未使用 import；
- `deerflow/connectors/resources.py`、`deerflow/models/factory.py`、`tests/test_connectors_router.py`：import 排序；
- `deerflow/connectors/service.py`：2 个超长行。

这些文件不在当前 M1 未提交差异中，不能归因于本轮修复；但开发计划的 M1 Review Gate 明确要求 `make lint` 无错误，因此合并前仍需在目标基线或本分支上关闭。

#### 5.3 新运行时测试仍停留在 helper/happy path

`test_publishing_runtime_loader.py` 只覆盖“DB explicit 草稿成功 hydration”和“完全无 DB 时标记 filesystem”。真实 HTTP bootstrap E2E 在确认数据库草稿写入后结束，没有发起下一轮 custom-agent run 并检查实际 graph/prompt/tool policy。

缺失的集成场景正好对应本轮四个 Important：DB 已启用时 legacy fallback、入站内部字段伪造、inherit 发布快照、only-AGENT 指令。建议补一条从 HTTP run request → worker hydration → graph/prompt 的最小真实链路，而不是继续只测试 helper 返回字典。

---

### 6. 第十二轮问题关闭状态

| 第十二轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：文件事务无法在进程崩溃后恢复 | **已关闭** | 数据库模式已取消兼容文件双写；文件事务仅用于无数据库的单一文件事实来源 |
| Important-2：duplicate setup 可覆盖结构化 PATCH | **已关闭** | draft row lock + PostgreSQL 交叉并发测试已落地 |
| Minor-1：Ruff format 失败 | **已关闭（M1 改动范围）** | 27 个改动 Python 文件 check/format 通过；全仓仍有独立门禁问题，见 Minor-2 |
| Minor-2：setup 文件故障测试失效 | **已关闭** | 第二个 replace 真实故障注入，原内容与临时文件均有断言 |
| Minor-3：partial CAS 测试串行 | **已关闭** | barrier + gather 的双事务竞争已覆盖 |
| Minor-4：authoring UOW 返回值遗漏 grants | **已关闭** | 同 session 加载并返回 Connector grants |

---

### 7. 验证记录

#### 7.1 M1 专项回归

按文件名稳定顺序执行模型、仓储、Draft/Publish、路由、迁移、工具、运行时 loader、prompt/client 与边界测试：

```text
342 passed, 3 skipped, 2 warnings in 36.56s
```

本地没有可用 PostgreSQL，相关并发/迁移测试被跳过；CI 已设置 `REQUIRE_POSTGRES_TESTS=1`，对应测试在 PostgreSQL job 中不得跳过。

#### 7.2 真实 HTTP bootstrap

```text
1 passed, 2 warnings in 12.39s
```

该测试证明持久化 setup 只写数据库，但尚未覆盖创建后的下一轮 DB-backed custom-agent 运行。

#### 7.3 静态检查

```text
M1 已跟踪 Python 改动（22 个）：ruff check / format --check 通过
M1 未跟踪 Python 新文件（5 个）：ruff check / format --check 通过
完整 backend：ruff check 失败（9 个错误）
git diff --check：通过
```

#### 7.4 专项行为验证

```text
legacy_with_db= FileNotFoundError Database draft not found for agent 'legacy-only'
hydrated_soul= DB soul
merged_soul= CALLER SOUL
merged_tools= ['caller-tools']
agent_markdown_hydrated= False
```

---

### 8. 修复优先级

1. 封闭 `__agent_*` 服务端内部字段，确保任何请求容器都不能覆盖数据库 hydration。
2. 恢复数据库迁移窗口中的 owner-scoped 旧文件只读运行兼容。
3. 统一 `inherit` 在草稿运行与不可变发布快照中的语义，并修正结构化创建/历史迁移默认值。
4. 将 AGENT.md + SOUL.md 的组合指令真正接入数据库草稿运行时。
5. 将 authoring state 改为单快照查询，补真实 worker/HTTP 集成测试，并恢复完整仓库 lint 门禁。

---

### 9. 最终判定

**Ready to merge：No。**

第十二轮的原问题已经关闭，但数据库草稿运行时目前会中断存量 Agent、允许请求覆盖服务端权威配置、丢失 `inherit` 发布语义，并忽略 AGENT.md。以上四个 Important 关闭前不应进入 M2；完整仓库 lint 门禁也必须恢复。

<a id="m1-r14"></a>

## 第 14 轮复审

**状态：** 已复审，待修复  
**日期：** 2026-07-14

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 复审头：`cf84822c13b50c668877e55dfd535e56018a5fed` + 当前未提交工作区
- 本轮重点：第十三轮 4 个 Important 与 3 个 Minor 的关闭情况，以及发布快照并发一致性、Skill revision 固化、真实 Gateway 启动链路和全仓门禁

---

### 1. 复审结论

第十三轮提出的问题已经按正确方向关闭：数据库 miss 只回退当前 owner 的旧文件；请求无法再伪造 `__agent_*`；`inherit` 会在发布时物化为不可变 Skill revisions；数据库草稿运行时会按顺序注入完整 `AGENT.md + SOUL.md`。authoring state 已改为单 SQL，真实 HTTP 下一轮 Agent 运行已覆盖 prompt/tool policy 与 legacy fallback，全仓 Ruff 门禁也已恢复。

本轮仍发现 **0 个 Critical、2 个 Important、2 个 Minor**：

1. 发布服务在事务外、通过多条 SQL 读取草稿及子表，并在另一个事务中创建 Release；并发 PATCH 可以让发布读取到从未同时存在过的“主草稿 + Skills + Connector grants”混合状态。
2. Skill 的可选性校验、文件读取和 visibility/owner 元数据读取由多个独立 `StorageSkillsIndex` 快照完成；校验后 Skill 被禁用、删除或 owner 元数据变化时，仍可能发布空内容、失效内容，甚至按默认 `public` 固化 revision。
3. Alembic 的 `fileConfig()` 会禁用已存在的应用 logger；Gateway lifespan 跑过迁移后，运行期 `app.*` / `deerflow.*` 日志可能静默，且已经形成稳定的测试顺序依赖。
4. 结构化创建接受任意 1–64 字符 slug，但当前草稿运行时只接受 `[A-Za-z0-9-]+`，`assistant_id` 还会统一小写并把下划线改为连字符；部分已成功创建/发布的 Agent 无法按其保存 slug 进入当前草稿运行链路。

**结论：Ready to merge：No。** 两个 Important 关闭前，不建议进入 M2。

---

### 2. 已确认修复

- **旧 Agent 迁移窗口兼容已恢复**：数据库明确 miss 时仅检查当前 owner 的旧 `config.yaml`；共享目录、其他 owner 及数据库异常均不回退。
- **运行时内部字段防伪已关闭**：Gateway 对 `config.context` 使用 allowlist，对 `configurable` 清除 `__agent_*`；hydration 在任何早退前再次清除两个容器。
- **`inherit` 发布语义已关闭**：结构化创建和历史迁移默认 `explicit + []`；只有对话式 setup/旧导入省略 Skills 时使用 `inherit`，发布时会枚举并固定当前可选 Skills。
- **完整指令注入已关闭**：数据库草稿调用 `compose_agent_instructions()`，full graph 与 flash direct 均消费同一个可信指令块。
- **authoring state 单快照已关闭**：owner + slug、identity、draft、skills、grants 由一条 SQL 返回。
- **完整 Ruff 门禁已关闭**：`ruff check .` 与 `ruff format --check .` 均通过。
- **真实运行时集成覆盖已补齐**：HTTP E2E 已从 bootstrap 继续执行数据库草稿 Agent，并验证 prompt、tool groups、伪造字段隔离和 owner 旧文件回退。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：发布读取与 Release 写入不在同一一致性边界，可生成混合草稿快照

**相关文件：**

- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [2026-07-12-multi-tenant-agent-publishing-dev-plan.md](../plans/2026-07-12-multi-tenant-agent-publishing-dev-plan.md)

**问题说明：**

开发计划 F1.5 明确要求发布在一个数据库事务内完成“读草稿 → 校验 → Skill revision → Release → 指针切换”。当前 `PublishService.publish()` 在进入发布事务前调用 `AgentDraftRepository.get()`，完成校验、Connector 解析和 Skill 内容准备后，才在 `_publish_unit_of_work()` 中打开新 session/transaction。

更关键的是，`AgentDraftRepository.get()` 本身依次执行三条 SELECT：先读 `agent_drafts` 主行，再读 Skills，最后读 Connector grants。在 PostgreSQL 默认 `READ COMMITTED` 下，每条语句都可以看到不同的已提交快照。并发结构化 PATCH 若在三条查询之间提交，发布可能组合出：

```text
旧 revision / 旧 AGENT.md + 新 Skills + 新 Connector grants
```

这个组合从未作为一个草稿 revision 同时存在，却会被校验并固化成不可变 Release。即使三条读取恰好一致，读取完成后到 Release 事务提交前也没有锁或 revision 重检，发布无法证明自己固化的是一个稳定草稿版本。

**影响：**

- 不可变 Release 可能不对应任何真实草稿 revision，历史对比与审计语义失真。
- 新 Skill 的 Connector 要求可能错误地与旧 grants 组合，或相反，得到不可线性化的校验结果。
- 成功的并发 PATCH 与成功的发布都向调用方返回 2xx，但最终 Release 无法由任一请求单独解释。
- 当前测试只覆盖 publish 与 PATCH 各自的正常/失败路径，没有覆盖两者的真实交叉时序。

**建议修复：**

- 为发布增加 agent_id + owner 的单 SQL 草稿快照读取，一次返回主行、Skills 与 grants，并保留 `revision`。
- 在最终发布事务内锁定/重读 draft revision；若与已校验快照不一致，则返回明确冲突或重新获取并完整重试，不能继续创建 Release。
- 所有能修改 Skills/grants 的仓储方法都必须递增同一 draft revision，否则最终重检无法覆盖子表更新。
- 增加 PostgreSQL 双连接测试：发布在读取或准备阶段暂停，并发 PATCH 成功后恢复发布；最终必须冲突/重试，不能产生混合 Release。

#### 4.2 Important-2：Skill 校验与内容/权限固化使用多个独立快照，存在 TOCTOU 和默认 public 回退

**相关文件：**

- [factory.py](../../../backend/packages/harness/deerflow/publishing/factory.py)
- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [validation.py](../../../backend/packages/harness/deerflow/publishing/validation.py)

**问题说明：**

生产 `_OwnerAwareSkillsIndex` 的 `is_selectable_by()`、`list_selectable_by()`、`files_for()` 和 `get()` 每次都会构造一个新的 `StorageSkillsIndex`。发布流程先在 `validate_draft_for_publish()` 中检查 Skill 可选性，随后才分别调用 `files_for()` 读取文件、调用 `get()` 读取 visibility/caps。

因此“校验通过的 Skill”与“最终写入 revision 的 Skill”不是同一个不可变解析结果。若 Skill 在校验后被禁用、删除、编辑或修改 owner 元数据：

- `files_for()` 可以返回空映射，但发布仍会对“仅包含 skill name”的内容计算 checksum 并写入空快照；
- `get()` 可以返回 None，而代码会把 visibility 默认成 `public`，将原私有 Skill 错误固化为 public revision；
- disabled 状态只在先前校验中读取，准备阶段不会再次拒绝，因而可发布校验后已禁用的内容；
- 文件内容、caps 与 visibility 可能分别来自不同时间点。

这违反了“所有选中 Skill 必须存在、启用、属于 owner 且可以产出不可变 revision”的发布规则。

**影响：**

- 发布成功的 Release 可能包含空 Skill revision 或校验时不存在的内容版本。
- 私有 Skill 在竞态下可能被错误记录为 public，污染后续 revision 去重与权限元数据。
- Release 中记录的 connector capabilities 可能与实际固化文件不匹配。
- `inherit` 会扩大竞态面，因为枚举、校验和逐个固化同样使用不同索引快照。

**建议修复：**

- 给生产 Skill adapter 增加一次性 `resolve_publish_snapshot(name, owner)`：同时返回 enabled、visibility、owner、caps 与文件 bytes，后续校验和 revision 创建只消费该不可变对象。
- 未找到元数据、文件为空/缺 `SKILL.md`、owner/visibility 不完整时必须 fail closed，发布路径不得默认 `public`。
- 对 `inherit` 先构建完整的 owner-scoped Skill snapshot 列表，再基于同一列表校验与固化。
- 增加可变 fake index 与真实存储竞态测试：校验后删除/禁用/改 owner/改内容时，发布必须拒绝或固定校验时已捕获的同一快照，不能混用新状态。

---

### 5. Minor 问题

#### 5.1 Alembic 自动迁移会禁用已加载应用 logger，并造成测试顺序依赖

[migrations/env.py](../../../backend/packages/harness/deerflow/persistence/migrations/env.py) 调用 `fileConfig(config.config_file_name)` 时使用默认 `disable_existing_loggers=True`。Gateway 在导入全部路由/logger 后才由 lifespan 调用自动迁移，因此迁移会把已存在的 `app.gateway.services` 等 logger 标记为 disabled；后续 `apply_logging_level()` 只调整 level，不会重新启用它们。

可稳定复现：先运行 `test_published_agents_app_wiring.py`（启动 Gateway 并跑迁移），再运行 `test_build_run_config_context_plus_configurable_warns`，后者收不到应有 warning；反向或单独执行则通过。

建议在 Alembic env 使用 `fileConfig(..., disable_existing_loggers=False)`，或在应用内迁移时跳过 Alembic logging 重配置，并增加迁移后关键 logger 仍启用的测试。

#### 5.2 结构化 slug 契约与当前草稿运行标识不一致

[published_agents.py](../../../backend/app/gateway/routers/published_agents.py) 只限制 slug 长度；[services.py](../../../backend/app/gateway/services.py) 会把 `assistant_id` 小写并将 `_` 改为 `-`；[runtime_loader.py](../../../backend/packages/harness/deerflow/publishing/runtime_loader.py) 最终又按 `^[A-Za-z0-9-]+$` 校验并用该值查询数据库。

专项验证中，`bad/name`、`has space`、`under_score` 均可通过 `CreateAgentRequest`，但会被运行时拒绝；`MiXeD` 可通过运行时字符校验，却会在 assistant 映射后变成 `mixed`，无法命中原 slug。

建议定义并复用唯一的 slug 规范化/校验函数，在创建、导入、assistant 路由和数据库查询边界保持一致；若运行时应使用稳定 `agent_id`，则不要再通过有损 slug 归一化选择草稿。

---

### 6. 第十三轮问题关闭状态

| 第十三轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：DB 启用后旧文件 Agent 无法运行 | **已关闭** | owner-only DB miss fallback + HTTP legacy run 已覆盖 |
| Important-2：请求可覆盖 `__agent_*` hydration | **已关闭** | Gateway allowlist/scrub + hydration 二次 scrub + HTTP 伪造测试 |
| Important-3：`inherit` 未进入发布快照 | **已关闭** | 默认/迁移语义明确，publish 会 materialize 当前可选 Skills |
| Important-4：数据库草稿忽略 AGENT.md | **已关闭** | 完整组合指令已进入 full graph 与 flash direct |
| Minor-1：authoring state 非单快照 | **已关闭** | owner + slug 单 SQL 加载 identity/draft/skills/grants |
| Minor-2：全仓 Ruff 失败 | **已关闭** | `ruff check .` 与 `ruff format --check .` 均通过 |
| Minor-3：运行时测试停留在 helper | **已关闭** | 真实 HTTP 下一轮 DB Agent/legacy Agent 执行已覆盖 |

---

### 7. 验证记录

#### 7.1 静态检查

```text
uv run ruff check .
All checks passed!

uv run ruff format --check .
652 files already formatted

git diff --check
通过（仅有工作区 CRLF 提示，无 whitespace error）
```

#### 7.2 第十三轮修复专项

```text
83 passed, 1 skipped, 2 warnings in 40.84s
```

覆盖 runtime loader、Gateway 配置隔离、Publish/inherit、authoring snapshot、真实 HTTP 下一轮运行及迁移默认值。跳过项为本地无 PostgreSQL。

#### 7.3 扩展 M1 回归

```text
1 failed, 414 passed, 3 skipped, 3 warnings in 59.96s
```

唯一失败：

```text
test_gateway_services.py::test_build_run_config_context_plus_configurable_warns
```

两文件最小复现：

```text
uv run pytest -q \
  tests/test_published_agents_app_wiring.py \
  tests/test_gateway_services.py::test_build_run_config_context_plus_configurable_warns -vv

1 failed, 3 passed
```

该失败由 Alembic 禁用既有 logger 引起，见 Minor-1。标准全量 `uv run pytest -q` 在本地 300 秒执行窗口内未完成，因此未取得完整全仓结果；这不是额外的断言失败，但 M1 的 `make test` 全量门禁仍需在 CI 给出完成证据。

#### 7.4 PostgreSQL

本地没有可用 PostgreSQL，相关迁移与双连接测试跳过；CI 已设置 `REQUIRE_POSTGRES_TESTS=1`。本轮 Important-1 必须补 PostgreSQL 发布/PATCH 交叉时序测试，不能仅依赖 SQLite。

---

### 8. 修复优先级

1. 将发布草稿读取、revision 稳定性检查与 Release 写入收敛到可证明的一致性边界，阻止混合快照。
2. 将 Skill 校验、文件、caps、visibility/owner 固化为同一个 fail-closed 不可变解析结果。
3. 修复 Alembic 对应用 logger 的全局副作用，恢复测试顺序无关性与生产日志。
4. 统一结构化 slug 与草稿运行标识契约。

---

### 9. 最终结论

第十三轮的所有问题均已实质关闭，修复质量较上一轮明显提升，尤其是 DB 草稿运行时权威性、迁移兼容和真实 HTTP 覆盖已经形成闭环。

但发布服务目前只保证“Release/Skill revision/指针写入”位于单事务，尚未保证“被发布的草稿与 Skill 解析结果”来自一个稳定快照。由于 Release 一经创建不可变，这两个并发一致性问题必须在 M1 关闭；否则 M2 会把无法追溯到真实草稿状态的 Release 直接暴露给外部 API 与 IM 运行时。

**Ready to merge：No。**

<a id="m1-r15"></a>

## 第 15 轮复审

**状态：** 已复审，待修复  
**日期：** 2026-07-14

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 复审头：`cf84822c13b50c668877e55dfd535e56018a5fed` + 当前未提交工作区
- 本轮重点：第十四轮 2 个 Important 与 2 个 Minor 的关闭情况，以及发布/对话式 authoring 锁序、Connector 能力授权有效性、控制平面请求边界和导入失败恢复

---

### 1. 复审结论

第十四轮的草稿单 SQL 发布快照、最终 revision 重检、Alembic logger 副作用和 slug 契约均已按正确方向修复。普通结构化 PATCH 在发布快照后提交时，发布会在写 Release 前返回 `DRAFT_REVISION_CONFLICT`；logger 顺序回归与大小写 slug 路由也已经通过。

Skill 发布修复完成了“解析后不再重读”和缺失内容 fail closed，但仍没有保证 `declared_connector_caps` 与最终固化的 `SKILL.md` bytes 来自同一内容版本。本轮另发现发布与对话式 authoring 的行锁顺序未统一，以及 Connector grant 只校验实例归属、不校验该实例类型是否支持被授予 capability。

本轮仍有 **0 个 Critical、3 个 Important、2 个 Minor**：

1. Skill 的 caps/enabled/owner 元数据先由 `load_skills()` 解析，文件 bytes 随后才从目录读取；并发改写可把旧 caps 与新 `SKILL.md` 固化到同一个 revision。
2. duplicate setup/update authoring 按“identity → draft”加锁，publish 的 joined `FOR UPDATE` 从 draft 查询进入且未限定 `OF`，会同时锁 draft/identity；两条路径存在反向锁序和 PostgreSQL deadlock/事务中止风险。
3. Connector grant 的 capability 不与 Connector type 的权威能力集合求交；任意 active owned Connector 上填写同名 capability 就能满足 Skill 要求并进入 Release。
4. `PatchDraftRequest` 使用无结构的 `dict[str, str]`，空对象、空 capability 和重复项可越过 422 边界，最终形成 `KeyError`/`IntegrityError` 500。
5. 旧 Agent 导入仍由三个独立提交组成；中途失败会留下部分 Agent，重试又被重复 slug 阻断。

**结论：Ready to merge：No。** 三个 Important 关闭前，不建议进入 M2。

---

### 2. 已确认修复

- **发布草稿混合快照已关闭**：`get_publish_snapshot()` 用单条 joined SQL 返回 draft、Skills 与 Connector grants；Skills/grants 直接替换方法会锁定并递增 draft revision。
- **普通 PATCH/发布竞态已关闭**：发布写事务会锁定 owner-scoped draft 并复核捕获的 revision；不一致时不写 Skill revision、Release 或 current pointer，并由 Gateway 映射为 409。
- **Skill 缺失与后续重读已关闭**：发布校验、checksum、content store 和 revision 写入都消费冻结的 `SkillPublishSnapshot`；缺目录、缺非空 `SKILL.md`、禁用或 private owner 不匹配均 fail closed。
- **Alembic logger 副作用已关闭**：`fileConfig(..., disable_existing_loggers=False)` 保持应用 logger 启用，原顺序依赖最小复现已通过。
- **slug 契约已关闭**：结构化创建、DraftService、旧导入、Gateway assistant 映射和 runtime loader 复用大小写保留的 `[A-Za-z0-9-]{1,64}` 校验。

---

### 3. Critical 问题

无。

---

### 4. Important 问题

#### 4.1 Important-1：Skill 元数据与文件 bytes 仍可来自不同内容版本

**相关文件：**

- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [skill_revision/sql.py](../../../backend/packages/harness/deerflow/persistence/skill_revision/sql.py)
- [test_publishing_adapters.py](../../../backend/tests/test_publishing_adapters.py)

**问题说明：**

`StorageSkillsIndex._ensure_index()` 先调用 `storage.load_skills()`，把 `enabled`、visibility、owner 与 `skill.connector_requirements` 缓存到字典；`_resolve_publish_snapshot()` 随后才遍历 `skill_dir` 并读取文件 bytes。虽然二者使用同一个 `StorageSkillsIndex` 实例，但仍是两个不同时间点的读取。

确定性复现中，fake storage 在返回已解析的旧 Skill 对象前把磁盘 `SKILL.md` 从 `old.read` 改成 `new.write`。当前 snapshot 得到：

```text
declared_connector_caps = ('old.read',)
SKILL.md bytes           = requires: new.write
```

现有“先 resolve、再修改文件、snapshot 仍保存旧 bytes”测试只证明 snapshot 创建完成后不会重读，无法覆盖 `load_skills()` 与文件复制之间的窗口。

该问题还会被内容去重放大：`content_checksum` 只由 skill name + files 计算。同一份新 bytes 一旦首次以旧 caps 写入 revision，后续正确解析出的新 caps 会命中同一 checksum 并复用错误的 canonical row。

**影响：**

- Release 的 Skill 源码与声明能力不一致，审计和运行时最小权限输入失真。
- 新增 capability 可能未被要求授权；已删除 capability 可能继续阻断发布。
- 错误 caps 可能因内容寻址去重长期固化，不能靠下一次发布自动纠正。

**建议修复：**

- 先捕获完整文件 bytes，再从捕获到的 `SKILL.md` bytes 解析 connector requirements；revision 的 caps 必须由同一份 bytes 派生。
- enabled/visibility/owner 与文件树若没有原子版本接口，应使用 Skill storage 的 version/snapshot 能力或“读取前后版本指纹一致，否则重试/拒绝”的 fail-closed 协议。
- `SkillRevisionRepository` 在命中相同 checksum 时可增加不变量校验：visibility/owner/caps/content_ref 与派生值不一致应报错，不能静默复用。
- 新增确定性测试：在 `load_skills()` 返回与文件 capture 之间修改 `SKILL.md`，最终只能拒绝或得到同一 bytes 派生的 caps。

#### 4.2 Important-2：publish 与对话式 authoring 的行锁顺序不统一

**相关文件：**

- [published_agent/sql.py](../../../backend/packages/harness/deerflow/persistence/published_agent/sql.py)
- [publish_service.py](../../../backend/packages/harness/deerflow/publishing/publish_service.py)
- [agent_release/sql.py](../../../backend/packages/harness/deerflow/persistence/agent_release/sql.py)
- [test_authoring_postgres_concurrency.py](../../../backend/tests/test_authoring_postgres_concurrency.py)

**问题说明：**

`PublishedAgentRepository.setup_authoring_bundle()` 与 `update_authoring_bundle()` 明确先对 `published_agents` identity 执行 `SELECT ... FOR UPDATE`，再锁 `agent_drafts`。而 publish 的 `lock_revision_for_publish()` 以 `AgentDraftRow` 为查询起点，join `PublishedAgentRow` 后调用未指定 `of=` 的 `.with_for_update()`。

在 PostgreSQL 中，这个 joined `FOR UPDATE` 会尝试锁定查询涉及的两张表。于是并发路径可能形成：

```text
authoring: 已持有 identity，等待 draft
publish:   已持有 draft，等待 identity
```

随后 `create_and_point()` 还必须更新 identity 的 current pointer。PostgreSQL 会通过 deadlock detector 中止其中一个事务；当前 publish 只处理 release number 的 `IntegrityError`，不会把 deadlock/serialization failure 转换为可重试冲突，API 将出现 500。

现有 PostgreSQL 测试覆盖“duplicate setup 与 PATCH”和“publish snapshot 与 PATCH”，但没有覆盖 publish 与 duplicate setup/update 的锁交叉。

**影响：**

- owner 在对话式编辑与发布并发时可能收到偶发 500，即使两条业务操作各自合法。
- 数据库会安全回滚被中止事务，但发布可用性与调用方重试语义不稳定。
- 查询计划或数据库版本变化可能改变复现概率，使问题难以靠普通单测发现。

**建议修复：**

- 为 identity + draft 定义唯一锁顺序，建议统一为 `published_agents → agent_drafts`。
- publish 在最终事务内先锁 owner-scoped identity，再锁/复核 draft revision；`create_and_point()` 复用已锁 identity，不再隐式改变锁序。
- 如仍使用 joined lock，显式指定 `with_for_update(of=...)`，不要依赖查询计划决定多表锁顺序。
- 增加 PostgreSQL 双连接 barrier 测试：authoring 持有第一把锁时启动 publish，验证二者完成/返回 revision 冲突，而不是 deadlock 或 500；CI 继续用 `REQUIRE_POSTGRES_TESTS=1` 强制执行。

#### 4.3 Important-3：Connector capability 未与 Connector type 能力集合校验

**相关文件：**

- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py)
- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py)
- [validation.py](../../../backend/packages/harness/deerflow/publishing/validation.py)
- [schemas.py](../../../backend/packages/harness/deerflow/connectors/schemas.py)

**问题说明：**

`ConnectorServiceRepo.get_instance()` 会确认实例 active、type 已注册且平台启用，但丢弃 `ConnectorTypeDefinition.capabilities`。`DraftService` 对每条 grant 只检查实例是否可获取；`validate_draft_for_publish()` 又只检查 Skill 所需 capability 字符串是否出现在任意 grant 中，不检查该 grant 指向的 Connector type 是否支持该 capability。

专项复现中，Skill 要求 `database.query`，草稿却把 `database.query` 授给只支持 `mail.send` 的 Gmail Connector。即使同步 connector adapter 明确返回该实例的支持能力，当前 validator 仍返回空 violations：

```text
[]
```

这意味着任意 active、owner-owned Connector 都可以被用来“占位”满足不相关的 Skill 要求。

**影响：**

- 发布成功不再代表 Connector 要求可执行，M2 外部运行时会拿到不可用的 Release。
- 若后续 resolver 只信任 Release grant 字符串，可能扩大 capability 白名单，破坏设计要求的四方最小权限交集。
- UI 无法可靠展示“已满足/未满足”的 Connector 要求。

**建议修复：**

- `ConnectorServiceRepo` 从权威 `ConnectorTypeDefinition` 返回不可变的 `supported_capabilities`。
- Draft 保存和 publish 校验都要求 `grant.capability in instance.supported_capabilities`。
- Skill 要求只能由“属于 owner、active、type 已启用且确实支持该 capability”的具体 Connector grant 覆盖。
- 增加错误 capability、错误 Connector type、正确 type/capability 和 type 在校验后禁用的回归测试。

---

### 5. Minor 问题

#### 5.1 PATCH draft 的嵌套请求体缺少结构化校验

[published_agents.py](../../../backend/app/gateway/routers/published_agents.py) 将 `skills` 与 `connector_grants` 定义为 `list[dict[str, str]]`。Pydantic 会接受 `skills=[{}]`、`connector_grants=[{}]` 以及空 capability；生产 `DraftService` 随后直接访问 `entry["skill_name"]` / `entry["connector_instance_id"]`，缺字段会抛出未映射的 `KeyError`。重复 skill/grant 还会在数据库复合主键处形成 `IntegrityError`。这些客户端输入错误会返回 500，而不是规格中的 422。

建议为 Skill selection 与 Connector grant 定义 `extra="forbid"` 的嵌套 Pydantic 模型，限制非空字段和长度，并在服务写入前做去重/重复项 422；同时补真实路由测试，确保所有畸形输入不进入仓储。

#### 5.2 旧 Agent 导入不是原子操作，失败后不可安全重试

[import_service.py](../../../backend/packages/harness/deerflow/publishing/import_service.py) 依次调用 `create_agent()`、`update_with_revision()` 与 `replace_skills()`，三者分别提交。第二或第三步失败时，identity 和部分 draft 已永久存在；再次导入又会因 owner + slug 唯一约束返回 `ImportAlreadyExistsError`。`update_with_revision()` 的返回值也没有检查。

建议增加专用 import authoring UOW，在一个事务中创建 identity、映射 draft 和写 Skills；或实现可证明幂等的 resume/cleanup 语义。新增重复 skill、draft flush 失败与 skills 写失败测试，断言失败后无部分 Agent，或重试可以完成同一导入。

---

### 6. 第十四轮问题关闭状态

| 第十四轮问题 | 本轮状态 | 说明 |
|---|---|---|
| Important-1：发布草稿读取/写入不在同一一致性边界 | **主体已关闭** | 单 SQL snapshot + revision 行锁复核已覆盖普通 PATCH；新增 identity/draft 锁序问题见 Important-2 |
| Important-2：Skill 校验与固化使用多个独立快照 | **部分关闭** | 后续不再重读、缺失 fail closed 已完成；caps 与文件 bytes 仍可混版，见 Important-1 |
| Minor-1：Alembic 禁用应用 logger | **已关闭** | `disable_existing_loggers=False` + 顺序回归通过 |
| Minor-2：slug 创建与运行时契约不一致 | **已关闭** | 统一大小写保留的严格校验，创建/assistant/runtime/import 测试通过 |

---

### 7. 验证记录

#### 7.1 静态检查

```text
uv run ruff check .
All checks passed!

uv run ruff format --check .
652 files already formatted

git diff --check
通过（仅有两个既有 CRLF 提示，无 whitespace error）
```

#### 7.2 第十四轮修复专项

```text
134 passed, 3 skipped, 2 warnings in 32.29s
```

覆盖 publish service/repository、Skill adapter、PostgreSQL 并发门禁、Gateway logger/slug、runtime loader、真实 HTTP 下一轮运行、Import 与迁移。跳过项包含本地无 PostgreSQL 的双连接用例。

Alembic logger 顺序最小复现：

```text
4 passed in 7.43s
```

#### 7.3 当前 M1 改动测试回归

除 `test_uploads_router.py` 外的 21 个改动/新增测试文件：

```text
409 passed, 4 skipped in 43.28s
```

uploads 文件排除两个本机缺少 Windows symlink 特权、在测试准备阶段失败的用例后：

```text
30 passed, 2 deselected in 2.28s
```

因此与实现规格第 39 节口径一致，当前等价覆盖为：

```text
439 passed, 4 skipped, 2 deselected
```

未排除运行中的两个 `WinError 1314` 不进入业务代码，不作为本轮 M1 回归。

#### 7.4 专项反例

Skill 元数据/bytes 混版复现：

```text
caps = ('old.read',)
captured SKILL.md = requires: new.write
```

错误 Connector type/capability 复现：

```text
Gmail supported capabilities = ['mail.send']
grant capability             = 'database.query'
publish violations           = []
```

请求模型边界复现：`skills=[{}]`、`connector_grants=[{}]` 与空 capability 均被 `PatchDraftRequest` 接受。

#### 7.5 全量与 PostgreSQL

本地 `uv run pytest -q` 在 244 秒执行窗口内未完成，未取得全仓最终结果；这不是额外的断言失败，但 `make test` 完整门禁仍需以 CI 完成结果为准。

本地没有可用 PostgreSQL，两个双连接用例跳过；CI 已设置 `TEST_POSTGRES_URL` 与 `REQUIRE_POSTGRES_TESTS=1`。Important-2 需要新增 publish/authoring 交叉锁序测试后由 PostgreSQL job 给出证据。

---

### 8. 修复优先级

1. 让 Skill caps 从最终捕获的 `SKILL.md` bytes 派生，并对同 checksum revision 的元数据不变量 fail closed。
2. 统一 identity/draft 的行锁顺序，补 publish 与 duplicate setup/update 的 PostgreSQL 交叉测试。
3. 将 Connector grant capability 与权威 Connector type 能力集合求交。
4. 给 PATCH draft 的 Skills/grants 增加结构化请求模型、非空约束与去重。
5. 把旧 Agent 导入收敛到单事务或可安全重试的幂等流程。

---

### 9. 最终结论

第十四轮四项问题中，logger 与 slug 已完全关闭，发布 draft revision 一致性也已覆盖普通 PATCH；Skill 快照则完成了对象冻结，但尚未完成“元数据必须由同一份固化 bytes 派生”的最后一步。

当前 Release 仍可能携带与 Skill 源码不一致的 connector caps，也可能通过不支持该 capability 的 Connector grant 完成发布。再叠加 publish/authoring 的反向锁序风险，这三项会直接进入 M2 的 PublishedAgentResolver、外部 API 与 IM 执行边界，应在 M1 合并前关闭。

**Ready to merge：No。**

<a id="m1-r16"></a>

## 第 16 轮复审

**状态：** 已复审，功能问题已关闭，剩余 Minor 待整理
**日期：** 2026-07-14

**复审范围：**

- 分支：`feat/m1-agent-control-plane`
- 固定点：`64c3cad69347c8d758d9397adc430b717f1be502`
- 复审对象：固定点之后的当前未提交工作区（`git diff HEAD --`；无新增 commit）
- 重点：第十五轮 3 个 Important 与 2 个 Minor 的关闭情况，以及修复 diff 的仓库规范符合性

---

### 1. 复审结论

第十五轮的 5 项问题均已实质关闭：Skill connector caps 已从最终冻结的 `SKILL.md` bytes 派生并校验同 checksum 元数据不变量；publish 与对话式 authoring 已统一为 `published_agents → agent_drafts` 锁序；Connector grant 在保存和发布时均与权威 type capabilities 求交；PATCH 嵌套请求已结构化并拒绝畸形/重复项；旧 Agent 导入已收敛为单事务 UOW。

本轮 **Spec 轴无发现**，未发现缺失需求、scope creep 或明确行为回归。Standards 轴发现 **0 个 Critical、0 个 Important、3 组 Minor**，均不影响本轮功能正确性：

1. 新增公开请求模型缺少 docstring，模型校验器缺少返回类型标注。
2. Connector capability 支持判定在保存与发布路径重复实现，存在后续规则漂移风险。
3. 修复后遗留一个无调用的单项 Skill 快照转发方法，以及 `AgentImportService` 已不再使用的 draft repository 依赖。

**结论：Ready to merge：Yes（需以 PostgreSQL CI 门禁通过为准）。** 三组 Minor 可在合并前顺手清理，也可登记为后续维护项。

---

### 2. Spec 轴

#### 2.1 第十五轮问题关闭状态

| 第十五轮问题 | 本轮状态 | 复核结果 |
|---|---|---|
| Important-1：Skill 元数据与文件 bytes 可混版 | **已关闭** | 双文件树捕获与三次权威 metadata 读取 fail closed；caps 从冻结 bytes 解析；同 checksum 元数据不一致时报错 |
| Important-2：publish/authoring 行锁顺序不统一 | **已关闭** | 最终发布事务先锁 identity、再锁 draft，且 `FOR UPDATE OF` 显式限定表；新增 PostgreSQL 交叉用例 |
| Important-3：Connector capability 未与 type 能力集合校验 | **已关闭** | Connector adapter 返回不可变权威能力集合，Draft 保存与 publish 聚合校验均求交 |
| Minor-1：PATCH 嵌套请求缺少结构化校验 | **已关闭** | 嵌套模型 `extra="forbid"`，非空/长度/重复项返回 422，服务层也拒绝重复写入 |
| Minor-2：旧 Agent 导入非原子 | **已关闭** | identity、draft、Skills 在同一 session/commit 中写入，flush/commit 失败整体回滚 |

未发现实现超出 M1 §40.1 的实质 scope creep；文档、实现和新增测试对上述五项的描述一致。

---

### 3. Standards 轴

#### 3.1 Minor-1：新增公开请求模型与校验器未完整遵循文档/类型规范

**相关文件：**

- [published_agents.py](../../../backend/app/gateway/routers/published_agents.py#L95)
- [backend/CONTRIBUTING.md](../../../backend/CONTRIBUTING.md)

`SkillSelectionRequest` 与 `ConnectorGrantRequest` 是本轮新增的公开请求模型，但没有类 docstring；`PatchDraftRequest.reject_duplicate_nested_entries()` 没有返回类型。仓库规范要求公开函数/类使用 docstring，并要求函数签名提供类型标注。

建议为两个模型补充简短契约说明，并将校验器标注为 `-> Self`。这是文档/静态可读性问题，不改变运行时行为。

#### 3.2 Minor-2：Connector capability 支持判定存在重复逻辑

**相关文件：**

- [draft_service.py](../../../backend/packages/harness/deerflow/publishing/draft_service.py#L392)
- [validation.py](../../../backend/packages/harness/deerflow/publishing/validation.py#L129)

`supported_capabilities` 的类型检查与 membership 判断在 Draft 保存路径和 publish 校验路径重复，并在 `validation.py` 内再次展开。保存与发布的双重校验是规格要求，不能删除；但底层纯判定可复用一个无副作用 helper，使两条业务边界继续独立调用同一规则，避免将来一侧接受新容器类型或规范化方式而另一侧遗漏。

该项属于 **Duplicated Code** 判断项，不是硬性违规。

#### 3.3 Minor-3：原子导入/批量快照重构后遗留无效抽象

**相关文件：**

- [skills_index.py](../../../backend/packages/harness/deerflow/publishing/skills_index.py#L256)
- [import_service.py](../../../backend/packages/harness/deerflow/publishing/import_service.py#L67)

`StorageSkillsIndex._resolve_publish_snapshot()` 只把单个名称包装成列表后转发到 `resolve_publish_snapshots()`，仓库内已无调用，属于 **Middle Man**。`AgentImportService` 改用 `PublishedAgentRepository.import_authoring_bundle()` 后，构造器中的 `draft_repo` 与 `self._drafts` 也不再参与生产逻辑，只被测试用于窥探内部状态，属于 **Speculative Generality**。

建议删除无调用转发方法，并从 `AgentImportService`、factory、CLI 与测试替身中移除未使用的 draft repository 依赖；测试通过 repository/返回结果验证草稿状态。

---

### 4. 验证记录

#### 4.1 专项测试

本轮直接受影响的 8 个测试文件：

```text
146 passed, 1 warning in 21.88s
```

PostgreSQL 并发门禁文件：

```text
3 skipped, 1 warning in 1.22s
```

3 条跳过均因本机未配置 `TEST_POSTGRES_URL`；CI 必须继续以 `REQUIRE_POSTGRES_TESTS=1` 强制执行，合并判断以该门禁结果为准。

#### 4.2 静态检查

```text
ruff check --no-cache <17 个本轮相关 Python 文件>
All checks passed!

ruff format --no-cache --check <17 个本轮相关 Python 文件>
17 files already formatted

git diff --check HEAD
通过
```

本轮未重新执行全 backend 测试，因此实现规格 §40.2 记录的 `499 passed, 5 skipped, 2 deselected` 未在本次复审中独立复现。

---

### 5. 最终结论

第十五轮三个 Important 与两个 Minor 均已关闭，当前未发现阻塞 M1 合并的 Spec 问题。剩余三组问题均为文档、类型和重构残留层面的 Minor，不影响 Release 正确性、租户隔离、原子性或 Connector 最小权限边界。

**Ready to merge：Yes（需以 PostgreSQL CI 门禁通过为准）。**

