---
name: skill-creator
display_name: 技能创建器（skill-creator）
description: Create, refine and validate DeerFlow skills (SKILL.md plus its supporting files). Use when the user wants a new skill, wants an existing skill rewritten or restructured, asks why a skill does not trigger or loads the wrong content, or asks how a skill should be packaged and published. Covers the DeerFlow skill contract (frontmatter rules, allowed support directories, publish path) and the skill_manage tool.
---

# Skill Creator (DeerFlow)

A skill in DeerFlow is a directory under `skills/custom/<skill-name>/` holding a
`SKILL.md` body and optional supporting files. The model only sees the
`name` + `description` in the system prompt; it reads the body on demand, so the
description decides *whether* a skill triggers and the body decides *what
happens* once it does.

This skill teaches you to produce skills that load cleanly on the first try.
Most broken skills come from three mistakes: a frontmatter that the platform
rejects, files placed in directories the platform does not allow, and a skill
written for a different runtime (Claude Code conventions) instead of DeerFlow's.

## 1. The contract (these are hard rules)

**Frontmatter** — `SKILL.md` starts with a YAML block delimited by `---` on its
own lines:

```markdown
---
name: my-skill
description: What the skill does and when to use it. This text is the only trigger signal the model gets.
display_name: 我的技能
description_zh: 中文说明
license: MIT
allowed-tools:
  - read_file
  - bash
requires:
  connectors:
    - capability: feishu
      purpose: 发布审批结果
---
```

| Key | Required | Rules |
|---|---|---|
| `name` | yes | hyphen-case (`a-z`, `0-9`, `-`), ≤ 64 chars; keep it identical to the directory name (the loader registers the skill under this name, while every storage and editing path addresses it by directory name — a mismatch leaves the skill readable but not rewritable) |
| `description` | yes | ≤ 1024 chars, no `<` or `>`, describes *what it does and when to use it* |
| `display_name` | no | short human-facing label shown in the UI |
| `description_zh` | no | Chinese description shown in the UI |
| `license` | no | e.g. `MIT` |
| `allowed-tools` | no | list of tool names. Once **any** loaded skill declares it, the toolset is narrowed to the union of all declared lists plus the system base tools — so a wrong entry silently removes tools from other skills. Omit unless you know the exact names |
| `requires` | no | a mapping with a `connectors:` list; `requires.connectors[].capability` is required, `purpose` optional |

Any other key (for example `tools:` or `allowed_tools:`) makes the platform
reject the file. Keep the frontmatter `name` equal to the directory name: the
loader registers a skill under its frontmatter `name`, while the storage layer,
`skill_manage` and the management page address it by directory name. A
mismatch is only logged, but the skill can then be read and not rewritten —
`skill_manage` refuses the edit and names the two values that have to be
brought into agreement.

**Files inside the skill directory** — only these locations are accepted:

```
skills/custom/<skill-name>/
├── SKILL.md            # the body (plus optional README.md / AGENTS.md at the root)
├── scripts/            # executable helpers
├── references/         # docs loaded on demand
├── templates/          # templates for generated output
├── assets/             # files used in the output
└── skills/<sub>/       # sub-skills that declare their own name
```

`skills/<sub>/` is only writable for a sub-skill that **already exists** on disk
with its own `SKILL.md` or `README.md` declaring a different `name`; creating a
new sub-skill through the publish page or `write_file` is rejected, so ship it as
a separate skill instead.

**Hard rule — the root holds no scripts.** At the root of
`skills/custom/<skill-name>/` only `SKILL.md`, `README.md` and `AGENTS.md` are
allowed. Every other file lives in one of the five directories above, and every
script — the skill's helpers *and* any probe, `verify_*.py`, `check_*.py` or
scratch runner you wrote while building it — goes in `scripts/` or, better for
throwaway ones, outside the skill. Temporary probes and validation scripts are
not skill content: delete them before you finish. A root-level
`probe_programs.py` or `verify_fix.py` is refused by the store, so the skill
then cannot be saved from the editor at all.

Everything else is rejected with an error: `docs/`, `evals/`, `tests/`,
`iteration-1/`, `logs/`, `output/`, `workspace/`, a nested copy of the skill
itself, or a `.zip` sitting next to `SKILL.md`. Files under `scripts/` are
scanned as executable code, so keep them plain and readable: no obfuscation, no
credential dumping, no scraping that hides itself from the target system.

**Text hygiene** — UTF-8, LF line endings, and the `---` delimiters on their
own lines. Rewrite files you import as UTF-8: a body saved in a legacy encoding
(e.g. GBK) breaks tools that read it as UTF-8, while CRLF endings are normalised
on read and are only worth fixing for clean diffs.

## 2. Two publish paths — use the one that matches this conversation

| | AI 创建 page (this conversation) | A regular conversation |
|---|---|---|
| Who writes the files | you, into the sandbox | you, through the `skill_manage` tool |
| Where they land | `/mnt/user-data/outputs/<skill-name>/` | `skills/custom/<skill-name>/` on the server |
| Who publishes | the page imports the files and the user presses 发布 | the tool writes it directly, it is live immediately |
| History / versions | none until the page publishes | recorded by the tool |

**In the AI 创建 page:** write the skill as files under
`/mnt/user-data/outputs/<skill-name>/` — `SKILL.md` plus the support
directories — and let the page import and publish them. Do **not** call
`skill_manage` there: it would create the skill on the server, and the page's
publish step then fails with "技能已存在".

**In a regular conversation:** drive everything through the `skill_manage`
tool, which writes to `skills/custom/<skill-name>/` and keeps the edit history
and version snapshots:

1. `action='create'` with the full `SKILL.md` body.
2. `action='write_file'` for each supporting file, e.g. `path='scripts/run.py'`.
3. `action='patch'` for small edits, `action='edit'` for a rewritten body.
4. `action='read'` to check what landed, `action='list'` to see what exists.
5. `action='validate'` to check a body against the platform rules (frontmatter
   name, directory layout, security scan) *before* writing it.

Every call reports the path it wrote. If a call fails with a path error, the
message names the directories that are allowed — fix the path and retry rather
than inventing a new layout.

**Keep scratch work out of the skill.** Evaluation prompts, benchmark output,
logs and intermediate drafts belong outside the skill directory (for example
under `/mnt/user-data/workspace/<skill-name>-scratch/`). A skill that carries
its own test harness is harder to read, gets scanned as part of the skill, and
is what turns a clean directory into a pile.

**Clean up before you call it done.** When the skill works, delete the files
you created only to get there: probe scripts, one-off validators, logs,
benchmark output, exported artifacts. Keep the scope strict — only files you
created in this round that are not part of the skill layout (the whitelist
above), never content the user already had, and no deletion outside
`skills/custom/<this-skill>/`. `scripts/quick_validate.py <skill-dir>` reports
every leftover by name, so run it and clear the list. Delete the probe; keep the
conclusion in the body. If you cannot tell whether a file is yours, ask instead
of deleting it.

## 3. Writing a skill that works

**The description is the trigger.** It is the only text the model sees before
deciding to open the skill. Say what the skill does *and* the situations that
should pull it in: "Use when the user asks to …, mentions …, wants to …".
Under-triggering is the common failure, so name the concrete nouns, file types
and phrasings a user would actually type. Keep it honest — a description that
over-claims gets the skill opened for the wrong task.

**Keep the body lean.** Under ~500 lines. Detail that only one branch needs
belongs in `references/`, with a line in the body telling the model when to
read it.

**Explain the why.** The model is smart; a short reason ("read the source file
before editing, otherwise the patch lands on stale content") beats a rigid
imperative. Reserve hard "always / never" for the few rules that really are
non-negotiable, and give the reason in the same breath.

**Pin the output format** when the result is meant to be consumed further:

```markdown
## Result format
Return a markdown table with columns: 指标 | 本期 | 上期 | 变化率.
```

**Structure by task type**: a workflow skill gets ordered steps, a tool skill
gets a "how to choose" section, a reference skill gets pointers into
`references/`.

## 4. The improvement loop

1. **Draft** the body from what the user described, and say out loud which
   parts you assumed.
2. **Write 2–3 realistic test prompts** — the kind of thing a user would
   actually type, with the details they would really include (file names,
   business context, the awkward phrasing).
3. **Run them.** If the `task` tool and subagents are available, run each
   prompt in its own subagent so the runs stay independent; otherwise walk
   through the prompts yourself and record where the body left you guessing.
4. **Read the outputs, not just the summaries.** Note every place where the
   model had to guess, and every step that turned out to be unnecessary.
5. **Revise the body**, then tighten the description against the prompts that
   should have triggered it and a couple that should not have.
6. **Stop** when the prompts pass and the description pulls the skill in for
   the right reasons.

The bundled `agents/grader.md`, `agents/analyzer.md`, `eval-viewer/` and the
`scripts/run_eval.py`, `scripts/run_loop.py`, `scripts/aggregate_benchmark.py`
tooling implement a fuller benchmark of that loop. They assume the Claude Code
CLI (`claude -p`) and a browser; use them when those exist, and skip them
otherwise — the loop above is enough for most skills. Those files ship with
this built-in skill in directories a custom skill may not use, so keep them
here and do not copy them into a skill you create.

## 5. Pre-publish checklist

- [ ] `name` is hyphen-case and equals the directory name.
- [ ] `description` states what the skill does and when to use it.
- [ ] No frontmatter key outside the table above.
- [ ] The skill root holds only `SKILL.md`, `README.md`, `AGENTS.md`; every
      other file sits in `scripts/`, `references/`, `templates/`, `assets/`,
      `skills/`, and any script — including probes and validators — is under
      `scripts/` or deleted.
- [ ] No `.zip`, no snapshot folders, no evaluation output, no leftover probe
      or verification script inside the skill.
- [ ] Supporting files referenced from the body exist, and the body says when
      to read them.
- [ ] The body is under ~500 lines and readable on its own.

`scripts/quick_validate.py <skill-dir>` checks the frontmatter *and* the
directory layout (it names every file that has to be moved under `scripts/` or
deleted), and
`scripts/init_skill.py <skill-name> --path <dir>` scaffolds a skeleton.
`scripts/package_skill.py <skill-dir>` produces a `.skill` archive that the
skill management page accepts as an upload.
