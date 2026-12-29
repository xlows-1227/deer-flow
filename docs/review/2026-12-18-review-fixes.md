# 本轮 review 修复清单（2026-12-18）

- 仓库：`deer-flow`
- base commit：`6ff5ab21`（HEAD 未移动，本批改动全部为工作区未提交变更）
- 生成时间：2026-12-18T18:45:00+08:00
- 依据：只读 `git status` / `git diff`（81 个已跟踪文件改动、1 个新增测试目录）与工作区代码；未改产品代码、未 commit、未 push
- 机器可读版本：[2026-12-18-review-fixes.json](./2026-12-18-review-fixes.json)

## 口径（供审查程序对齐）

| 字段 | 取值 | 计数方式 |
| --- | --- | --- |
| `status=fixed` | 45 | 本批做了代码/配置/测试改动并已在工作区生效 |
| `status=not_fixed` | 1 | B5，复核后判定问题不成立，未改动 |
| `status=deferred` | 1 | D4，只加注释，行为刻意不改 |
| `verdict=confirmed` | 34 | 原判断成立（含 2 条「附加批次」非 review 项） |
| `verdict=partial` | 10 | 原判断部分成立，结论已在条目里改写 |
| `verdict=refuted` | 3 | A4 / B5 / D5，原判断不成立 |
| `regressions` | 0 | 本批未引入新的全量测试失败（见「整体回归」） |

`summary.fixed/not_fixed/deferred` 是 **status** 计数（合计 47）；`summary.partial/refuted` 是 **verdict** 计数，两者按设计重叠，不能相加。

## 总表

| ID | 组 | verdict | status | 标题 |
| --- | --- | --- | --- | --- |
| A1 | connectors-sql-guard | confirmed | fixed | 空白归一化会改写字符串字面量 |
| A2 | connectors-sql-guard | partial | fixed | 函数白名单靠渲染名正则，引号/库名限定可绕过 |
| A3 | connectors-sql-guard | partial | fixed | `require_limit` 可被覆盖、巨大 LIMIT 不收敛 |
| A4 | connectors-sql-guard | refuted | fixed | `database.query` 的 execute 分支实际不可达 |
| A5 | connectors-sql-guard | partial | fixed | `text()` 把 `:foo` 当绑定参数 |
| A6 | connectors-sql-guard | confirmed | fixed | StarRocks 默认没有只读保证 |
| A7 | connectors-sql-guard | confirmed | fixed | 两套 GRANTS 解析漂移 |
| A8 | connectors-sql-guard | confirmed | fixed | PROCESS / LOCK TABLES / REPLICATION SLAVE 被当安全权限 |
| A9 | connectors-sql-guard | confirmed | fixed | 先解析后授权 |
| B1 | public-api | partial | fixed | 加图片 part 即跳档到附件预算 |
| B2 | public-api | confirmed | fixed | `file_path` 图片配额按引用长度低估 |
| B3 | public-api | confirmed | fixed | run 路由 body 上限取 120MB |
| B3b | public-api | confirmed | fixed | chunked 请求绕过 Content-Length |
| B4 | public-api | partial | fixed | anthropic 路径 `vision_not_supported` 是死代码 |
| B5 | public-api | refuted | not_fixed | owner 作用域配置与全局不一致（不成立） |
| B5b | public-api | confirmed | fixed | 模型不存在时返回 422 而非 404 |
| B6 | public-api | confirmed | fixed | 审计 resource_id 提前写、无长度上限、无限流 |
| B7 | public-api | confirmed | fixed | `formatter._fmt` 私有属性 |
| B8 | public-api | confirmed | fixed | `capability_warnings` 死字段 |
| C1 | skill-authorization | confirmed | fixed | 预检只看 `body.context` |
| C2 | skill-authorization | confirmed | fixed | 技能存在性 oracle |
| C3 | skill-authorization | confirmed | fixed | `GET /skills/custom/{name}/files` IDOR |
| C4 | skill-authorization | confirmed | fixed | 外部 psid API 不校验磁盘 owner |
| C5 | skill-authorization | confirmed | fixed | `requires.connectors[].purpose` 未转义进 prompt |
| C6 | skill-authorization | confirmed | fixed | 两处 fail-open |
| C7 | skill-authorization | confirmed | fixed | `usable_skill_names` 与 `ensure_run_skill_available` 主体不一致 |
| C8 | skill-authorization | partial | fixed | `_active_owner_ids` 先 lower 再查库 |
| C9 | skill-authorization | confirmed | fixed | `_friendly_error_message` 匹配过宽 |
| C10 | skill-authorization | confirmed | fixed | `allow_nested_copy` 语义过宽 |
| C11 | skill-authorization | confirmed | fixed | graph 缓存指纹每次读盘 |
| D1 | sandbox-loop-detection | partial | fixed | 子代理 run_id 缺失 |
| D2 | sandbox-loop-detection | confirmed | fixed | str_replace 句柄不刷新 |
| D3 | sandbox-loop-detection | confirmed | fixed | 连接错误原样重放 bash/append |
| D4 | sandbox-loop-detection | partial | deferred | before_agent 清窗口（仅注释） |
| D5 | sandbox-loop-detection | refuted | fixed | context `setdefault` 与注释矛盾（注释澄清） |
| D6 | sandbox-loop-detection | partial | fixed | 磁盘采样租约分支覆盖 |
| D7 | sandbox-loop-detection | confirmed | fixed | BrowserMetrics `rm -rf` EBUSY |
| D8 | sandbox-loop-detection | confirmed | fixed | `sandbox/tools.py` 既有循环导入 |
| E1 | frontend | confirmed | fixed | 存储型 XSS（无 raw 插件集 + CSP） |
| E1b | frontend | confirmed | fixed | 聊天消息路径 srcdoc 仍可执行 |
| E2 | frontend | partial | fixed | 缓存 mtime 回灌覆盖本地编辑 |
| E3 | frontend | confirmed | fixed | 导入无大小上限 |
| E4 | frontend | confirmed | fixed | skills 页硬编码中文 |
| E5 | frontend | confirmed | fixed | `core/skills/api.ts` 不校验 `response.ok` |
| E6 | frontend | confirmed | fixed | `capability_warnings` 前端死分支 |
| X1 | additional-batch | confirmed | fixed | 沙箱预装 OCR（非 review 项） |
| X2 | additional-batch | confirmed | fixed | 配置与文档同步（非 review 项） |

## 分组要点（文件与行号以 `git diff` 为准）

### A 组：SQL 守卫

- A1 `sql_safety.py` L534-L585：`_normalize_sql` 换成逐字符状态机，引号内（`'` `"` 反引号）字节级复制，含反斜杠转义与双写引号；只在引号外折叠空白。
- A2 `sql_safety.py` L664-L698 / L700-L740 / L742-L754：新增 token 流检查（`IDENTIFIER` 紧跟 `L_PAREN` → 拒；`VAR` 前一 token 为 `DOT` → 拒）与 `Anonymous` 节点的 AST 取值 + `meta.start` 前导 `.` 判断，渲染名正则 `_RENDERED_CALL_RE` 只用于库自身生成的节点类。原判断中「`db.pwn(1)` 可绕过」被证伪（sqlglot 保留 offset，已在 L729-L735 拦下），「反引号 `\`SLEEP\`(5)` 可绕过」成立。
- A3 `policy.py` L54-L62 把 `require_limit` 并入粘性 OR；`sql_safety.py` L756-L784 采集 LIMIT 字面量区间并拒绝非数字顶层 LIMIT；L909-L937 按区间右到左把超大 LIMIT 收缩到 `max_rows`。
- A4 `adapters/database.py` L273-L289：`database.query` 到 `execute()` 直接抛 `ConnectorValidationError`；`service.py` L58-L62 的 `_DATABASE_ROUTES` 证明正常调用一定走 `query_database()`，该分支本就不可达（故 verdict=refuted），本轮改成 fail-closed。
- A5 `adapters/database.py` L303-L315：`text(sql)` → `exec_driver_sql(sql)`，`SELECT ':foo'` 不再被当绑定参数。
- A6 `registry.py` L280-L293 + L318-L324：`account_privileges` 引擎（StarRocks）默认策略 `require_read_only_account=True`；`adapters/database.py` L120-L129 让适配器默认值跟随 `read_only_enforcement`。MySQL 默认仍为 `False`（`registry.py` L270-L279）。
- A7 `adapters/database.py` L186-L232：连接测试的权限提示改用 `privileges.assess_grant_lines`，与查询期门禁同一解析器（`GRANT SELECT, FILE ON *.*` 判为可写，表名恰好叫 `update_log` 判为只读）。
- A8 `privileges.py` L54-L84 拆出 `_ELEVATED_PRIVILEGES`，L170-L186 单独归类；`adapters/database.py` L390-L406 对 elevated 权限拒绝执行并给出可操作理由。
- A9 `service.py` L561-L605：先 `_authorize(capability)`，授权失败再退到 `DATABASE_QUERY_SYSTEM_CATALOG`，通过后才 `analyze_read_only_sql`；解析结果再按 capability 复核，决策按 capability 缓存。

### B 组：公开 API

- B1 `agent_public_api.py` L772-L800：删除「有图片就把上限抬到 `total_bytes`」的合并开关，文本按 `usage.text` 对 `max_input_bytes` 判、附件由 `prepare_message_content` 按 `public_api.*` 判。
- B2 `attachments.py` L61-L80（`MessageUsage`）、L180-L232、L259-L311：`file_path` 图片按 `_base64_length(image_bytes)` 计入 `image/total`，视频按引用计，其它附件按虚拟路径计；`agent_public_api.py` L1037-L1055 用同一对象做输入预算。
- B3 `audit.py` L88-L120：`request_body_limit` 对 run 路由改为 `min(public_api.total_bytes, _MAX_MESSAGE_BYTES) + 64KB` 信封。
- B3b `audit.py` L149-L233：新增 `_RequestBodyLimitMiddleware`，包在 `ExternalAuditMiddleware`（L236-L240）内层，在 ASGI `receive` 累计字节，超限直接写 413 并把后续 `receive` 变成 `http.disconnect`。
- B4 `llm_error_handling_middleware.py` L478-L525 + L856-L884：当前轮图片块被协议丢弃且 `context["supports_vision"] is False` 时，改为追加与 `VisionCapabilityMiddleware` 相同的提示；未知视觉能力仍报错。
- B5 未改动：`_prepare_attachments` 与 `_enforce_input_budget` 读取的都是同一个 `AppConfig.public_api`，未找到 owner 级配置源，原判断不成立。
- B5b `agent_public_api.py` L956-L970 + L984-L995：`get_model_config()` 返回 `None` 时改抛 404 `model_unavailable`。
- B6 `agent_auth.py` L21-L56 + L89-L133：未认证尝试 30 次/60s → 429，`external_audit_resource_id` 移到凭据验证通过之后写入；`audit.py` L40-L64 + L135-L152 按数据库列宽截断。
- B7 `config/logging_config.py` L100-L110：`getattr(formatter, "_fmt", None)` 并判类型。
- B8 `user_models/schemas.py` L30-L42 删除字段；`frontend/src/core/models/config-api.ts` L19-L25 与 `model-settings-page.tsx` L186-L225 同步删除前端分支。

### C 组：技能授权

- C1 `services.py` L157-L235：新增 `_forced_skill_candidates` / `_resolve_effective_forced_skill` / `_apply_effective_forced_skill`，覆盖 `body.context`、`config.configurable`、`config.context` 三处，冲突返回 400 `conflicting_skill_name`；`skill_name` 与 `skill_grants` / `skill_projection_manifest` 一起从客户端 `configurable` 剥离。L610-L620、L676-L684 把预检通过的值钉到两个运行时容器。
- C2 `app/gateway/skill_access.py` L213-L258：非本人且未共享一律 `skill_not_found`，只有「可证实属于本人目录」才报 `skill_not_enabled`。
- C3 `routers/skills.py` L1123-L1165：路由层先按 owner/admin/共享判定，`shared_read=True` 只由已证实的共享或管理员路径传入；`skills/storage/skill_storage.py` L556-L586 在存储层落同一道闸门，统一 404。
- C4 `routers/skills_external.py` L198-L252：改为复用 `load_shared_skill_grants`（含磁盘 owner 一致性校验），并新增 `_same_user_id` 做大小写无关比较。
- C5 `skills/parser.py` L12-L40 新增字符/长度校验，`skills/validation.py` L100-L115 接入；`agents/lead_agent/prompt.py` L603-L665 在渲染点统一 `_prompt_text` 转义 + 截断。
- C6 `skills/grants.py` L141-L166：扩展配置缺失=无覆盖、损坏=视为停用；`app/gateway/skill_access.py` L66-L120 只在「完全没有 auth 子系统」时返回 `None`，其它异常 fail-closed。
- C7 `skill_access.py` L187-L211：`usable_skill_names(..., user_id=...)` 在 `runtime_user_scope` 内求值，L260-L280 传入同一 subject。
- C8 `skill_access.py` L66-L120：用原始 id 查库，结果 `casefold()` 入集合，L147-L170 比较时同样 `casefold()`。
- C9 `runtime/runs/worker.py` L4474-L4490：四类前缀（不在白名单 / 他人未共享 / 已停用 / 不存在）各自给不同中文提示，兜底句保留。
- C10 `skills/storage/skill_storage.py` L257-L283：新增 `ensure_deletable_support_path` 专用删除解析器（仅容器约束），写入路径仍是 allow-list；`tools/skill_manage_tool.py` L280-L288 与删除流程改用它。
- C11 `agents/lead_agent/prompt.py` L29-L45：指纹从「读盘 + JSON 解析 + 全量 enabled map」改为 `stat().st_mtime_ns` + `st_size`；不可读返回 `(-1,-1)` 与「文件不存在」`(0,0)` 区分。

### D 组：沙箱 / 循环检测

- D1 `subagents/executor.py` L496-L506：补 `context["run_id"] = result.task_id`。
- D2 `sandbox/tools.py` L1461-L1520 新增 `_execute_on_sandbox`（返回实际服务的 sandbox），L2219-L2255 的 str_replace 在文件锁内重取句柄，最多重做 2 次（`_STR_REPLACE_MAX_ATTEMPTS`，L62）。
- D3 `sandbox/exceptions.py` L32-L45 + L93-L146 新增 `is_sandbox_outcome_unknown` / `is_sandbox_retry_safe`，`SandboxUnavailableError` 增加 `operation` / `outcome_unknown`（L237）；`sandbox/tools.py` L1520-L1545、L1728-L1736、L2133-L2145 让 bash 与 append 不重放并抛结构化错误。
- D4 `loop_detection_middleware.py` L763-L780：只补注释说明「恢复运行会重置窗口」，行为不变，status=deferred。
- D5 `runtime/runs/worker.py` L3756-L3772：确认 `setdefault` 语义正确（父 Runtime 先装的值优先），补 docstring，行为不变。
- D6 `backend/tests/test_sandbox_disk_governance.py` L98-L133：新增「in-process 租约短路，durable 探针不得执行」的用例。
- D7 `community/aio_sandbox/aio_sandbox_provider.py` L91-L105：`rm -rf` → `mkdir -p` + `find -mindepth 1 -delete`。
- D8 `sandbox/tools.py` L1-L32（`TYPE_CHECKING` 注解）+ L1680-L1690（模块中部延迟导入 `deerflow.tools.types.Runtime`）。

### E 组：前端

- E1 `frontend/src/core/streamdown/plugins.ts` L11-L38：`rehype-raw` 移出共享插件集并更名 `untrustedMarkdownPlugins`；渲染调用点实际改动 9 处、分布在 7 个文件（`files/page.tsx`、`skills/create/page.tsx`、`artifact-file-detail.tsx`×2、`markdown-content.tsx`、`memory-settings-page.tsx`×2、`skill-file-viewer.tsx`、`skill-detail-dialog.tsx`），review 记的 8 处应为此口径差异。`next.config.js` L43-L66 + L116-L128 增加 CSP（`object-src 'none'`、`base-uri 'self'`）。
- E1b `frontend/src/core/rehype/index.ts` L139-L170：新增 `DENIED_HTML_TAGS`（12 个），在 SVG 内同样生效；新增 `tests/unit/core/rehype/escape-unknown-tags.test.ts` 4 条用例。
- E2 `skill-local-draft.ts` L9-L20 / L148-L175：新增 `editedPaths` 与 `markLocalFileEdited` / `getLocallyEditedPaths`，删除/重命名/重组时同步维护；`skill-thread-import.ts` L155-L175 缓存键加 `size`；`skill-editor-workspace.tsx` L938-L960 把重组后的路径映射回导入空间。
- E3 `skill-thread-import.ts` L136-L230 / L459-L518 / L524-L650：5MB 上限、超限保留 256KB、按字节 8MB LRU 淘汰、`truncatedPaths` 透出并 toast。
- E4 `app/workspace/skills/page.tsx` L45-L80 起改为 `t.skillsPage.*`；`core/i18n/locales/{zh-CN,en-US,types}.ts` 同步新增 `skillsPage` 段。
- E5 `core/skills/api.ts` L55-L68：`loadSkills` 校验 `response.ok`，非 2xx 抛错。
- E6 `core/models/config-api.ts` L19-L25、`model-settings-page.tsx` L186-L225：删除 `capability_warnings` 类型与保存后警告分支。

## 附加批次（非 review 项，同批交付）

### X1 沙箱预装 OCR

- 关键发现：此前环境里 `deer-flow-sandbox:enhanced` 只是 base 镜像重打 tag，`requirements-enhanced.txt` 实际没进镜像，所以 OCR 一直「装了却不可用」；本轮确认 Dockerfile 确实安装 enhanced 层（`docker/sandbox/Dockerfile` L21-L33，新增 `ARG PIP_INDEX_URL` 便于换源）。
- 改动：`docker/sandbox/requirements-enhanced.txt` L30-L33 固定 `rapidocr-onnxruntime==1.4.4`；`skills/public/image-reading/scripts/ocr.py` L37-L56（`RAPIDOCR_PIN`、`DEERFLOW_OCR_ALLOW_INSTALL`、`_rapidocr_hint`）、L81-L100（真实 import 探针）、L134-L148（`rapidocr_source=` / `install_allowed=` 输出）、L259-L275（`--allow-install`）；`skills/public/image-reading/SKILL.md` L72-L92 与结尾环境说明同步；`config.example.yaml` L686-L693 增加本地镜像示例。
- 行为：默认**不联网安装**（`install_allowed=no`），命中预装走 `rapidocr_source=preinstalled`；缺失时秒级失败并提示换镜像，只有显式开关才 `pip install`（超时 900s）。
- 成本（父批次记录，本会话未复测）：运行期 pip 安装约 10 分钟量级；镜像体积 **+1.43GB**。

### X2 配置与文档同步

- `config.example.yaml` L913-L925（`skills.base_allowed_tools`）、L1191-L1206（connector 策略注释）。
- `config.yaml` L876（`base_allowed_tools`）、L1015-L1024（`public_api` 预算：text 512000 / image 112000000 / total 120000000）、L655-L710（沙箱配额与磁盘阈值）、L36（`token_usage.heuristic_scale`，来自更早 commit，非本批新增）。
- `backend/docs/CONNECTORS.md` L232-L256 / L269-L300 同步守卫与只读账号门禁语义。

## 整体回归

父批次全量回归（本会话未重跑全量，仅做下列抽样复核）：

| 指标 | 工作区 | HEAD | 结论 |
| --- | --- | --- | --- |
| 全量 pytest | 88 failed / 5309 passed | 89 failed / 5255 passed | 少 1 条失败，无新增回归 |
| ruff | 16 条既有告警 | 同上 | 新增 0 |
| 真实 HTTP 冒烟 | 37/37 通过 | — | 含 413/404/429 分支 |
| MySQL 默认策略 | `require_read_only_account=False` 未变 | 同 | 仅 StarRocks 默认 ON |

本会话实际跑过的验证：

- `pytest tests/test_connectors_{sql_guard,sql_safety,adapter_guard,privilege_parsing,policy,capability_enforcement}.py` → **147 passed**（11.18s）。
- `pytest tests/test_{sandbox_tools_security,sandbox_disk_governance,subagent_executor,shared_skill_runtime_access,llm_error_handling_middleware,user_models_service,memoryless_runtime_policy}.py` → **280 passed / 1 failed**；唯一失败 `test_memoryless_runtime_policy.py::test_published_middlewares_exclude_memory_and_memory_flush` 为 `SimpleNamespace` 缺 `heuristic_scale`，报错点 `agents/lead_agent/agent.py:514` 未在本批 diff 内（`heuristic_scale` 来自 commit `22cb62fc`）→ HEAD 自带失败。
- `pytest tests/test_{external_api_audit,agent_public_api,public_api_attachments,skills_custom_router,skills_creation_router,external_skill_policy,external_skill_runtime,skills_parser,skills_validation,skill_manage_tool,external_api_auth}.py` → **145 passed / 5 failed**，5 条均为 HEAD 自带：4 条 `skills_creation_router` 503（`GET /api/skills` 与 `POST /api/skills/custom` 在 HEAD 上已依赖 `get_skill_share_repo`，测试未提供 DB），1 条 `test_skill_manage_rejects_public_skill_patch`（`ensure_custom_skill_is_editable` 为公开技能引导空 custom 目录的逻辑未在本批改动）。
- `npx vitest run tests/unit/core/rehype/escape-unknown-tags.test.ts tests/unit/core/streamdown/plugins.test.ts tests/unit/core/skills/skill-local-draft.test.ts tests/unit/components/workspace/skills/skill-thread-import.test.ts` → **4 files / 31 tests passed**。
- `ruff check app packages tests` → 16 条，逐条核对：13 条位于本批未改动文件；`prompt.py` 3 条超长行在 HEAD 同位置已存在（349/468/543 行 → 现 356/475/550）→ 新增 0。
- `python -c "import deerflow.sandbox.tools"` → `ok`（D8 循环导入已解除）。

## 已知未修 / 需运维

1. **HEAD 自带失败清单**（88 failed 的构成，非本批引入）：套件顺序耦合 14 条、Windows 环境相关 29 条、偶发 2 条、SSE 分片 2 条、`memoryless` 的 `heuristic_scale` 1 条。
2. **StarRocks 默认 ON**：`require_read_only_account` 对 `account_privileges` 引擎默认开启，现网若用可写账号会全部被拒（`connector.sql.read_only_account_not_read_only`），需换成 SELECT-only 账号；不得通过 grant 关掉（粘性 OR）。
3. **`public_api` 配置只落在 `config.yaml`**（不进 git）：部署环境需手工同步 `text_bytes/image_bytes/total_bytes`，否则代码内默认值（`PublicApiConfig()`）生效。
4. **镜像需重建**：`deer-flow-sandbox:enhanced` 必须用本批 Dockerfile 重新 `make build-sandbox`，否则 OCR 仍是 `rapidocr_source=missing`；构建机访问 PyPI 慢时加 `--build-arg PIP_INDEX_URL=`。
5. **前端未跑 `next build` / `tsc --noEmit`**：CSP 与 i18n key 只做过 vitest 单测，未做产物级验证；9 个 Streamdown 渲染点（review 记 6 处）未逐点 E2E。
6. **D2/D3 用 mock 复现**：未在真实 aio 沙箱里制造「读超时后重放」场景，`outcome_unknown` 的端到端行为仍属推断。
7. **B3b/B6 的限流与截断无专门单测**：429 限流是进程内字典（多副本不共享），`resource_id` 截断只由代码审阅保证。

## 无法从 diff 证实的条目

以下条目在 diff 里没有可直接证明其效果的改动，只能靠「无改动 + 判定」或外部观测，审查程序应单独看待：

- **B5**（refuted）、**D5**（refuted）：无行为改动，结论来自代码阅读（`setdefault` 语义 / 同一 `AppConfig.public_api`）。
- **D4**（deferred）：只有注释，行为刻意未改。
- **B3b、D7、C9**：有代码改动但本会话没有对应单测/真实容器观测（B3b 只有 Content-Length 的 413 用例，没有 chunked 直连用例）。
- **E1 的「srcdoc 可执行、`<script>` 本就不执行」**：结论来自父批次浏览器实测，本会话未复测。
- **X1 的耗时 ~10 分钟、镜像 +1.43GB**：来自父批次构建记录，本会话未重新构建镜像。
- **A6 的运维影响**（现网 StarRocks 连接会被拒）：需要在有真实 StarRocks 的环境验证。
