# Bug 修复代码 Review（合并版）

**合并日期：** 2026-12-28
**说明：** 本文合并了 2026-06-13 起的三轮 Bug 修复代码 Review，每轮结论与 finding 独立成节，顺序保留。

**关联文档：**

- Bug 审计：[2026-06-13-frontend-backend-bug-audit.md](./2026-06-13-frontend-backend-bug-audit.md)
- 实施记录：[../execution/2026-06-13-bug-fix-implementation-summary.md](../execution/2026-06-13-bug-fix-implementation-summary.md)

## 目录

- <a href="#bug-v1"></a>第 1 轮 Review（2026-06-13）
- <a href="#bug-v2"></a>第 2 轮 Review（2026-06-13）
- <a href="#bug-v3"></a>第 3 轮 Review（2026-06-14）

<a id="bug-v1"></a>

## 第 1 轮 Review（2026-06-13）

**日期**：2026-06-13
**审查依据**：
- `docs/design/2026-06-13-frontend-backend-bug-audit.md`
- `docs/execution/2026-06-13-bug-fix-implementation-summary.md`

**审查范围**：对照 Bug 审计列表与修复总结，检查相关代码改动、调用链、部署配置和测试结果。

---

### Review 结论

本次修复中的多项局部改动正确，例如 Model Factory 参数合并、JWT `ValidationError` 处理、Bootstrap `reasoning_effort`、External Conversation 清理异常处理、CodeBlock 更新和多个 timeout cleanup。

但仍发现以下问题：

- 5 项高优先级问题尚未真正闭环或引入了明显回归。
- 4 项中优先级问题仍存在实现缺陷或资源风险。
- 修复总结中的验证范围不足，未覆盖多数安全、部署和前端生命周期改动。
- TypeScript 类型检查和目标单测通过，但 ESLint 失败，后端 CSRF 测试出现行为回归。

---

### 发现的问题

#### P1-1. 多 Worker 内部认证问题在默认部署中仍未修复

**相关文件**：

- `backend/app/gateway/internal_auth.py:33`
- `backend/app/gateway/auth/config.py:61`
- `docker/docker-compose.yaml:74`

`internal_auth.py` 仅直接读取环境变量 `AUTH_JWT_SECRET`。未设置时，仍会为每个进程生成不同的随机 token。

默认 `.env.example` 未配置 `AUTH_JWT_SECRET`，而生产 Docker Compose 默认启动 4 个 Gateway worker。因此 Channels 内部 HTTP 请求仍可能被路由到持有不同 token 的 worker，导致认证失败。

项目已有持久化 JWT secret 逻辑，但内部认证没有复用：

```python
get_auth_config().jwt_secret
```

**建议**：

- 从 `get_auth_config().jwt_secret` 派生内部 token，确保自动生成并持久化的 secret 也能生效。
- 或增加独立且必须共享的 `DEER_FLOW_INTERNAL_TOKEN`。
- 增加模拟多 worker、未显式设置 `AUTH_JWT_SECRET` 的回归测试。

---

#### P1-2. `ToolCall` 新增条件 Hook，可能触发 React 运行时错误

**相关文件**：`frontend/src/components/workspace/messages/message-group.tsx:593`

`useEffect` 位于 `write_file/str_replace` 条件分支内，且此前存在多个提前 `return`。这违反 React Hooks 调用顺序规则。

当同一组件实例的工具类型或渲染路径变化时，可能触发：

```text
Rendered more/fewer hooks than expected
```

ESLint 已明确报告：

```text
React Hook "useEffect" is called conditionally
```

**建议**：

- 将自动选择逻辑提取为独立组件，例如 `WriteFileToolCall`。
- 或将 `useEffect` 移到 `ToolCall` 顶层，通过条件判断决定是否执行 effect 内容。

---

#### P1-3. `useThreadHistory` 的取消逻辑可能永久中断历史消息加载

**相关文件**：`frontend/src/core/threads/hooks.ts:800-915`

当前 effect 依赖 `threadId`、`runs.data` 和 `loadMessages`，每次 `runs.data` 更新时，旧 effect cleanup 都会 abort 当前请求。

新 effect 随后调用 `loadMessages()` 时，旧请求可能尚未进入 `finally`，此时 `loadingRef.current` 仍为 `true`，导致新加载直接返回。旧请求完成后没有机制重新触发加载，历史消息可能一直缺失。

**建议**：

- 仅在线程切换或组件卸载时 abort。
- 或在 abort 后等待旧请求释放 loading guard，再显式重新调度加载。
- 增加“加载过程中 `runs.data` 更新”的 Hook 测试。

---

#### P1-4. CSRF 可信代理改动破坏默认 Docker 反向代理场景

**相关文件**：

- `backend/app/gateway/csrf_middleware.py:23-46`
- `backend/app/gateway/csrf_middleware.py:173-200`
- `docker/docker-compose.yaml`
- `docker/docker-compose-dev.yaml`

可信代理默认仅包含：

```text
127.0.0.1,::1
```

但 Docker nginx 请求 Gateway 时，直接对端通常是 Docker 网络地址，并非 loopback。Compose 中没有配置 `GATEWAY_TRUSTED_PROXIES`。

结果包括：

- HTTPS 反向代理场景忽略 `X-Forwarded-Proto`。
- 登录同源校验可能返回 403。
- CSRF Cookie 可能未设置 `Secure`。

现有 CSRF 测试已有 3 条因该改动失败。

**建议**：

- 明确默认部署中的可信代理网络，并同步配置到 Compose。
- 为可信和不可信代理分别增加测试。
- 对非法 `GATEWAY_TRUSTED_PROXIES` 配置输出 warning，避免静默忽略。

---

#### P1-5. 普通用户和管理员权限实际上仍完全相同

**相关文件**：`backend/app/gateway/authz.py:112-144`

当前 `_ALL_PERMISSIONS` 和 `_USER_PERMISSIONS` 内容完全一致：

```python
threads:read
threads:write
threads:delete
runs:create
runs:read
runs:cancel
```

因此 AuthMiddleware 不再直接使用 `_ALL_PERMISSIONS`，但普通用户实际权限没有减少。审计中描述的“普通用户可执行管理员操作”问题尚未真正解决，只是增加了角色映射结构。

**建议**：

- 先明确哪些权限属于管理员专属操作。
- 增加管理员权限常量或权限表。
- 增加普通用户被拒绝、管理员被允许的权限测试。

---

#### P2-1. 上传的大文件内存问题未修复

**相关文件**：`backend/app/gateway/routers/uploads.py:317-329`

当前实现将所有 chunk 保存到列表，再通过 `b"".join(content_chunks)` 创建完整文件副本：

```python
content_chunks = []
...
content_chunks.append(chunk)
sandbox.update_file(virtual_path, b"".join(content_chunks))
```

调用 `sandbox.update_file` 前仍需将完整文件载入内存，峰值内存可能接近两份文件大小。

Sandbox `release()` 已修复，但修复总结中声称的“大文件分块读取”并未解决原始内存问题。

**建议**：

- 为 Sandbox API 增加流式上传或文件路径上传接口。
- 在接口暂不支持流式写入时，至少不要声明该内存问题已经修复。

---

#### P2-2. MessageList fallback 时间戳仍可能无法显示

**相关文件**：`frontend/src/components/workspace/messages/message-list.tsx:271-294,331-403`

`renderTokenUsage` 使用 `timestampMap`，但其 `useCallback` 依赖数组没有包含 `timestampMap`。

effect 填充 Map 后，回调仍可能持有初始空 Map，因此 fallback 时间戳无法显示。ESLint 也报告了该缺失依赖。

**建议**：

- 将 `timestampMap` 加入回调依赖。
- 或使用 ref 存储 fallback 时间戳，避免额外渲染。

---

#### P2-3. 切换 Thread 时自动选择 guard 存在 effect 顺序问题

**相关文件**：`frontend/src/components/workspace/chats/conversation-workspace-panel.tsx:312-329`

自动选择 effect 位于重置 `hasAutoSelectedRef` 的 effect 之前。

切换到已有文件的新 thread 时，自动选择 effect 可能先看到旧值 `true` 并跳过；随后 guard 被重置为 `false`，但 ref 更新不会触发重新渲染，因此新 thread 不会自动选择文件。

**建议**：

- 使用 `lastAutoSelectedThreadIdRef`，直接按 thread ID 判断是否执行。
- 或在同一个 effect 中同时处理 thread 切换和自动选择。

---

#### P2-4. ChannelManager 的 per-key lock 字典无界增长

**相关文件**：`backend/app/channels/manager.py:594,765-787`

`_create_thread_locks` 为每个会话保存一个 `asyncio.Lock`，创建后不会移除。长期运行且会话数量持续增长时，该字典会持续占用内存。

**建议**：

- lock 使用完毕且没有等待者时从字典移除。
- 或使用弱引用、带上限缓存或成熟的 keyed-lock 实现。

---

### 测试与验证结果

#### 前端

执行：

```bash
cd frontend
pnpm exec tsc --noEmit
pnpm exec vitest run tests/unit/core/tasks tests/unit/core/messages tests/unit/core/threads
pnpm exec eslint <本次修改的前端文件>
```

结果：

- TypeScript 类型检查：通过。
- 目标单元测试：`9 test files, 88 tests passed`。
- ESLint：失败。
  - `message-group.tsx` 存在条件 Hook error。
  - `skill-editor-workspace.tsx` 存在 import order error。
  - 另有多个 Hook 依赖和未使用变量 warning。

当前前端单测没有覆盖以下场景：

- `ToolCall` 工具类型变化时的 Hook 顺序。
- `useThreadHistory` 请求取消和 `runs.data` 更新竞态。
- Thread 切换后的 artifact 自动选择。
- MessageList fallback 时间戳更新。

#### 后端

执行主要目标测试后：

- Runs、CSRF、Auth、Uploads、Channels 测试：`130 passed, 5 failed`。
- 其中 3 条失败为 CSRF 可信转发同源测试，属于本次行为回归。
- 另外 2 条失败为 Windows 环境无符号链接权限，与本次改动无关。
- Model Factory、External API 等测试：`82 passed`。

当前后端缺少以下针对性回归测试：

- Stateless Run 使用其他用户 thread ID 时被拒绝。
- 普通用户和管理员权限差异。
- 内部认证 token 在多 worker 和自动持久化 secret 下保持一致。
- Upload 成功、异常、Sandbox 不存在等路径均调用 `release()`。
- ChannelManager keyed lock 的生命周期。

---

### 建议修复顺序

1. 修复 `ToolCall` 条件 Hook，恢复前端 lint 通过。
2. 修复默认 Docker 部署下的内部认证多 worker 问题。
3. 修复 CSRF 可信代理配置，并恢复现有 CSRF 测试。
4. 修复 `useThreadHistory` abort 竞态。
5. 明确并实现普通用户与管理员权限差异。
6. 修复 MessageList 时间戳和 Thread artifact 自动选择问题。
7. 处理上传流式同步能力和 ChannelManager lock 生命周期。
8. 为上述高风险路径补充针对性回归测试，并更新修复总结中的验证结果。

<a id="bug-v2"></a>

## 第 2 轮 Review（2026-06-13）

**日期**：2026-06-13
**审查依据**：
- `docs/design/2026-06-13-frontend-backend-bug-audit.md`
- `docs/design/2026-06-13-bug-fix-code-review.md`
- `docs/execution/2026-06-13-bug-fix-implementation-summary.md`

**审查范围**：对照第一轮 Review 的 9 项发现，检查第二轮修复代码、部署安全边界和测试结果。

---

### Review 结论

第二轮修复已正确解决多项第一轮 Review 问题：

- `ToolCall` 条件 Hook 已修复。
- MessageList fallback 时间戳依赖已补齐。
- Thread artifact 自动选择 effect 顺序已修复。
- ChannelManager keyed lock 已增加引用计数和空闲清理。
- LocalSandbox 文件同步已避免整文件载入内存。
- 前端重点文件 ESLint、TypeScript 类型检查和目标单测均通过。

但仍存在 3 项高优先级问题和 3 项中优先级问题。主要残余风险集中在 CSRF 可信代理边界、多 Worker 首次启动认证、前端历史加载竞态，以及远程 Sandbox 大文件同步。

---

### 仍存在的问题

#### P1-1. CSRF 默认信任全部私网，重新引入转发头伪造风险

**相关文件**：`backend/app/gateway/csrf_middleware.py:35`

默认可信代理列表包含：

```text
127.0.0.1
::1
10.0.0.0/8
172.16.0.0/12
192.168.0.0/16
fc00::/7
```

如果 Gateway 可被同一局域网、VPC、Kubernetes 集群或 Docker 网络中的其他服务直接访问，这些客户端会被视为可信代理，并可以伪造：

```text
Forwarded
X-Forwarded-Proto
X-Forwarded-Host
X-Forwarded-Port
```

这会重新扩大登录 Origin 校验和 Cookie `Secure` 判断的攻击面。

**建议**：

- 默认仅信任 loopback。
- 在 Docker Compose 或实际部署配置中显式设置 nginx 所在的精确代理地址或子网。
- 增加“私网直连客户端伪造转发头必须被拒绝”的测试。
- 对非法 `GATEWAY_TRUSTED_PROXIES` 配置输出 warning。

---

#### P1-2. 多 Worker 内部认证仍存在首次启动竞态

**相关文件**：

- `backend/app/gateway/internal_auth.py:43`
- `backend/app/gateway/auth/config.py:42-55`

内部认证改为通过 `get_auth_config().jwt_secret` 派生 token，方向正确，可以复用持久化 secret。

但自动 secret 的首次创建不是跨进程原子的：

1. 多个 Gateway worker 同时判断 secret 文件不存在。
2. 每个 worker 分别生成不同 secret。
3. 每个 worker 使用 `O_TRUNC` 写入同一文件。
4. 最后写入的 secret 保留在文件中，但其他 worker 已缓存自己的 secret。

这仍可能导致首次启动时不同 worker 使用不同内部认证 token。

**建议**：

- 生产多 worker 部署强制要求显式配置 `AUTH_JWT_SECRET`。
- 或使用文件锁、`O_EXCL` 原子独占创建，再由创建失败的 worker 重新读取文件。
- 增加多进程首次初始化 secret 的回归测试。

---

#### P1-3. `useThreadHistory` 在线程切换时仍存在旧请求覆盖新请求状态的竞态

**相关文件**：`frontend/src/core/threads/hooks.ts:874-902`

线程切换时会：

```ts
abortControllerRef.current?.abort();
loadingRef.current = false;
setLoading(false);
```

这允许新线程请求立即开始。但旧请求收到 abort 后仍会执行 `finally`：

```ts
loadingRef.current = false;
loadingRunIdRef.current = null;
setLoading(false);
```

此时新请求可能仍在进行，旧请求会覆盖新请求的 loading 状态。后续 `runs.data` 更新可能再次启动并发加载，造成重复请求或状态不一致。

**建议**：

- 为每次加载维护 generation ID 或 request token。
- 仅允许当前 generation 的请求清理共享 loading 状态。
- 增加“旧线程请求 abort 后，新线程请求仍在加载”的 Hook 测试。

---

#### P2-1. 远程 Sandbox 上传仍会整文件载入内存

**相关文件**：

- `backend/packages/harness/deerflow/sandbox/sandbox.py:114-126`
- `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py`

`LocalSandbox.update_file_from_path()` 已使用 `shutil.copyfile`，能够避免整文件载入内存。

但 `Sandbox` 默认实现仍为：

```python
with open(source_path, "rb") as f:
    self.update_file(path, f.read())
```

`AioSandbox` 没有覆盖该方法，因此使用 `RemoteSandboxBackend`、不具备 thread data mount 的场景下，仍会把完整文件读入内存。

修复总结中“其他后端使用分块读取”的描述与实际实现不符。

**建议**：

- 为远程 Sandbox API 增加流式或分块上传能力。
- 在 `AioSandbox` 中覆盖 `update_file_from_path()`。
- 在流式能力实现前，修正修复总结中的描述。

---

#### P2-2. 新增的管理员权限没有保护任何路由

**相关文件**：`backend/app/gateway/authz.py:63,123`

第二轮修复新增：

```python
Permissions.SYSTEM_ADMIN = "system:admin"
```

该权限只存在于管理员权限列表中，但当前没有任何路由使用：

```python
@require_permission("system", "admin")
```

管理员路由仍通过独立的 `@require_admin` 判断 `user.system_role`。因此该改动仅让管理员和普通用户的权限列表形式上不同，没有改变实际授权行为。

**建议**：

- 明确统一采用角色检查还是权限检查。
- 如果采用权限模型，将管理员路由迁移到 `system:admin`。
- 如果继续采用 `require_admin`，不要将新增权限描述为实际权限隔离修复。
- 增加普通用户被拒绝、管理员被允许访问具体管理员路由的测试。

---

#### P2-3. CSRF 测试使用全局 monkeypatch，可能污染其他测试

**相关文件**：`backend/tests/test_csrf_middleware.py:10-14`

测试模块导入时永久替换：

```python
csrf_mod._is_trusted_proxy = lambda host: ...
```

该修改在整个 pytest 进程中持续生效，可能：

- 影响后续其他模块的 CSRF 行为。
- 掩盖不可信客户端伪造转发头的问题。
- 引入测试顺序依赖。

**建议**：

- 使用 pytest `monkeypatch` fixture，在单个测试中临时替换。
- 测试结束后自动恢复原函数。
- 增加可信代理和不可信代理的独立测试用例。

---

### 已确认修复正确

#### 前端

- `ToolCall` 的 `useEffect` 已移到组件顶层，不再违反 Hooks 调用顺序。
- MessageList 的 `renderTokenUsage` 已补充 `timestampMap` 依赖。
- `ConversationWorkspacePanel` 已先重置 thread 自动选择 guard，再执行自动选择。
- 第二轮重点前端文件 ESLint 无错误或警告。

#### 后端

- `internal_auth` 已开始复用持久化 JWT secret，解决了非首次启动时的多 Worker token 一致性问题。
- ChannelManager keyed lock 已增加引用计数，无等待者时能够移除 lock。
- LocalSandbox 使用文件路径复制，避免上传同步时整文件载入内存。
- CSRF 转发头仅在可信代理场景使用的核心判断逻辑仍然存在。

---

### 验证结果

#### 前端

执行：

```bash
cd frontend
pnpm exec tsc --noEmit
pnpm exec vitest run tests/unit/core/tasks tests/unit/core/messages tests/unit/core/threads
pnpm exec eslint \
  src/components/workspace/messages/message-group.tsx \
  src/components/workspace/messages/message-list.tsx \
  src/components/workspace/chats/conversation-workspace-panel.tsx \
  src/components/workspace/skills/editor/skill-editor-workspace.tsx \
  src/core/threads/hooks.ts
```

结果：

- TypeScript 类型检查：通过。
- 目标单元测试：`9 test files, 88 tests passed`。
- 第二轮重点文件 ESLint：无错误、无警告。
- 对全部本次修改的前端文件执行 ESLint：无错误，仍有 9 条 warning。

#### 后端

执行主要目标测试后：

- Model Factory、External API、Runs、Auth Middleware：`137 passed`。
- Stateless Run、权限和 Auth Context 筛选测试：`11 passed`。
- CSRF、Uploads、Channels：`146 passed, 2 failed`。
- 失败的 2 条仍为 Windows 非管理员环境无法创建符号链接，与本次修复无关。

---

### 测试覆盖遗漏

当前仍缺少以下针对性测试：

- 私网直连客户端伪造转发头时必须被拒绝。
- 多 Worker 首次同时创建 JWT secret 时 token 一致。
- `useThreadHistory` 在线程切换和 abort 交错时的请求 generation 隔离。
- RemoteSandbox/AioSandbox 大文件路径上传的内存行为。
- 普通用户与管理员访问具体管理员路由的授权差异。
- ChannelManager keyed lock 在多个并发等待者取消时的清理行为。

---

### 建议修复顺序

1. 收紧 CSRF 默认可信代理范围，并通过部署配置显式指定代理。
2. 修复多 Worker 首次初始化 JWT secret 的跨进程竞态。
3. 为 `useThreadHistory` 增加请求 generation 隔离。
4. 为远程 Sandbox 实现真正的流式文件上传。
5. 统一管理员角色与权限模型，并补充具体路由授权测试。
6. 移除 CSRF 测试的模块级全局 monkeypatch。

<a id="bug-v3"></a>

## 第 3 轮 Review（2026-06-14）

**日期**：2026-06-14
**审查依据**：
- `docs/design/2026-06-13-frontend-backend-bug-audit.md`
- `docs/design/2026-06-13-bug-fix-code-review.md`
- `docs/design/2026-06-13-bug-fix-code-review-v2.md`
- `docs/execution/2026-06-13-bug-fix-implementation-summary.md`

**审查范围**：对照 V2 Review 的 6 项残余问题，检查第三轮修复代码、部署行为、异步竞态和测试结果。

---

### Review 结论

第三轮修复已正确解决 V2 Review 中的大部分问题：

- CSRF 默认可信代理已恢复为 loopback。
- CSRF 测试已移除模块级全局 monkeypatch。
- 非法可信代理配置会记录 warning。
- AioSandbox 已使用流式上传 API。
- `system:admin` 已用于具体管理员路由，并有普通用户与管理员测试。
- JWT secret 首次创建已增加跨进程文件锁和原子创建机制。
- `useThreadHistory` generation 已阻止旧请求的 `finally` 覆盖新请求 loading 状态。

本轮仍发现 2 项高优先级问题、3 项中优先级问题和 2 项低优先级问题。

---

### 发现的问题

#### P1-1. 空 JWT secret 文件会导致 Gateway 无法启动

**相关文件**：`backend/app/gateway/auth/config.py:77-84`

新的 JWT secret 创建逻辑使用 `O_EXCL` 保证原子创建。当 `.jwt_secret` 已存在但为空时：

1. `_read_secret_file()` 返回 `None`。
2. `os.open(..., O_EXCL)` 抛出 `FileExistsError`。
3. 再次读取仍为空。
4. 代码抛出 `RuntimeError`，Gateway 启动失败。

这破坏了原有的空文件自愈行为。

现有测试明确失败：

```text
test_auth_config_empty_secret_file_generates_new
```

**建议**：

- 在持有 `FileLock` 时安全删除空文件，再使用 `O_EXCL` 创建新文件。
- 或在同一锁内通过临时文件和原子替换恢复空文件。
- 保留并恢复现有空文件自愈测试。

---

#### P1-2. `useThreadHistory` generation 未保护异步结果写入

**相关文件**：`frontend/src/core/threads/hooks.ts:856-869`

当前 generation 仅用于保护 `finally` 中的共享 loading 状态清理。

fetch 返回后，代码只检查：

```ts
if (threadIdRef.current !== requestThreadId) {
  return;
}
```

当用户快速执行以下切换时：

```text
线程 A -> 线程 B -> 线程 A
```

旧线程 A 请求的 `requestThreadId` 与当前 thread ID 再次相同，但它已经属于过期 generation。旧请求仍可能：

- 调用 `setMessages()` 写入旧数据。
- 修改新线程 A 的 `loadedRunIdsRef`。
- 修改 `indexRef`。

**建议**：

在 fetch 返回后、所有状态和 ref 写入之前增加：

```ts
if (generationRef.current !== requestGeneration) {
  return;
}
```

并增加 A -> B -> A 快速切换的 Hook 回归测试。

---

#### P2-1. 组件卸载时旧历史请求仍可能执行 setState

**相关文件**：`frontend/src/core/threads/hooks.ts:876-910`

thread effect cleanup 当前只执行：

```ts
abortControllerRef.current?.abort();
```

但没有递增 generation。组件卸载后，旧请求进入 `finally` 时 generation 仍可能匹配，因此继续执行：

```ts
setLoading(false);
```

**建议**：

- cleanup 时同时递增 generation。
- 或增加 mounted/request-active guard，禁止卸载后的请求写入状态。

---

#### P2-2. 默认 Docker Compose 不信任其自带 nginx 代理

**相关文件**：`docker/docker-compose.yaml:104-106`

Compose 默认配置：

```yaml
GATEWAY_TRUSTED_PROXIES=127.0.0.1,::1
```

但 nginx 容器连接 Gateway 时，请求来源是 Docker 网络地址，并非 loopback。因此默认 Compose 部署不会信任 nginx 设置的 `X-Forwarded-Proto` 等转发头。

默认 HTTP 同源场景通常仍可工作，但在 HTTPS 或额外反向代理场景下可能导致：

- 登录 Origin 校验错误。
- CSRF Cookie 未正确设置 `Secure`。
- 原始协议解析错误。

**建议**：

- 为 Compose 配置固定 Docker 子网，并仅信任该精确子网。
- 或将 `GATEWAY_TRUSTED_PROXIES` 明确设为生产部署必填项，并在缺失时输出部署 warning。
- 同步更新开发 Compose 配置。

---

#### P2-3. Bridge cleanup 日志没有记录真实异常

**相关文件**：`backend/packages/harness/deerflow/runtime/runs/worker.py:849-854`

done callback 已通过：

```python
exc = task.exception()
```

取得真实异常，但随后在非 `except` 上下文调用：

```python
logger.exception("Bridge cleanup failed for run %s", run_id)
```

`logger.exception()` 默认使用当前异常上下文，此处通常只会记录：

```text
NoneType: None
```

而不会记录 cleanup 任务的真实 traceback。

**建议**：

```python
logger.error(
    "Bridge cleanup failed for run %s",
    run_id,
    exc_info=exc,
)
```

并增加 cleanup task 异常日志测试。

---

#### P3-1. AioSandbox 流式上传缺少直接回归测试

**相关文件**：`backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py:287-303`

已确认当前 agent-sandbox API 支持：

```python
upload_file(file=fh, path=path)
```

文件句柄会通过流式上传 API 发送，参数契约正确。

但当前测试没有直接验证：

- `update_file_from_path()` 使用文件句柄调用 `upload_file`。
- 目标虚拟路径正确传递。
- 上传异常能够传播。
- 文件句柄在调用完成后关闭。

**建议**：

在 `backend/tests/test_aio_sandbox.py` 中增加直接单元测试。

---

#### P3-2. Diff 格式检查失败

**相关文件**：`backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py:304`

文件末尾存在多余空行：

```text
new blank line at EOF
```

导致：

```bash
git diff --check
```

失败。

---

### 已确认修复正确

#### CSRF

- 默认可信代理恢复为 `127.0.0.1,::1`，不再默认信任全部私网。
- 非法 `GATEWAY_TRUSTED_PROXIES` 配置会记录 warning。
- 测试改为使用 fixture 临时信任 TestClient，不再污染整个测试进程。
- 已新增不可信代理伪造转发头被拒绝的测试。

#### 权限

- `/api/skills/public/{skill_name}` 已使用：

```python
@require_permission("system", "admin")
```

- 已有管理员允许、普通用户拒绝的路由测试。

#### Sandbox

- `AioSandbox.update_file_from_path()` 使用 agent-sandbox 的流式 `upload_file` API。
- 已确认 `upload_file(file=fh, path=path)` 参数契约正确。

#### 异步历史加载

- generation 已阻止旧请求的 `finally` 覆盖新请求的 loading 状态。
- runs 列表刷新不再主动 abort 当前历史请求。

#### JWT Secret

- `FileLock` 与 `O_EXCL` 的组合能够避免正常首次启动时多个 Worker 各自缓存不同 secret。
- 完全不存在 secret 文件和父目录的首次启动场景可以正常创建。

---

### 验证结果

#### 后端主要目标测试

执行：

```bash
cd backend
uv run pytest \
  tests/test_auth_config.py \
  tests/test_csrf_middleware.py \
  tests/test_skills_creation_router.py \
  tests/test_aio_sandbox.py \
  tests/test_uploads_router.py \
  tests/test_channels.py \
  tests/test_runs_api_endpoints.py \
  tests/test_auth_middleware.py \
  -k "not (symlink or dangling)" -q
```

结果：

```text
231 passed, 1 failed, 4 deselected
```

失败用例：

```text
test_auth_config_empty_secret_file_generates_new
```

#### 后端额外目标测试

执行 Worker cleanup、StreamBridge、Gateway cleanup、AuthConfig、CSRF、Skills 和 AioSandbox 相关测试：

```text
70 passed, 1 failed
```

失败仍为同一个 JWT secret 空文件回归。

#### 前端

执行：

```bash
cd frontend
pnpm exec eslint <重点修改文件>
pnpm exec tsc --noEmit
pnpm exec vitest run tests/unit/core/tasks tests/unit/core/messages tests/unit/core/threads
```

结果：

- 重点文件 ESLint：通过。
- TypeScript 类型检查：通过。
- 目标单元测试：`9 test files, 88 tests passed`。

#### 格式检查

```bash
git diff --check
```

结果：失败，AioSandbox 文件末尾存在多余空行。

---

### 测试覆盖遗漏

当前仍缺少以下针对性测试：

- JWT secret 多进程首次初始化的一致性测试。
- `useThreadHistory` 的 A -> B -> A 快速切换测试。
- `useThreadHistory` 组件卸载后的异步状态写入测试。
- AioSandbox `update_file_from_path()` 的直接测试。
- Bridge cleanup 异常日志包含真实 traceback 的测试。
- 默认 Docker Compose nginx 到 Gateway 的可信代理集成测试。

---

### 建议修复顺序

1. 恢复空 JWT secret 文件的自愈能力。
2. 使用 generation 保护 `useThreadHistory` 的异步结果写入和卸载 cleanup。
3. 修复默认 Compose 中 nginx 可信代理配置闭环。
4. 修复 Bridge cleanup 的异常日志记录。
5. 为 AioSandbox 流式上传增加直接测试。
6. 清理文件末尾多余空行，恢复 `git diff --check` 通过。

