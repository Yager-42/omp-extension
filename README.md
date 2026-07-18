# Develop From Spec

`develop-from-spec` 是一个 Oh My Pi (OMP) Extension，用于把一次工程需求转化为可追踪、可确认、可验证的 Change。

它维护以下追踪链：

```text
REQ -> FLOW/NODE -> BOUNDARY -> TASK -> TEST -> CODE -> WIKI
```

## 它解决什么问题

普通的实现流程容易出现：

- 需求没有映射到代码和测试；
- 只描述局部调用，没有确认完整 Flow；
- 重要的兼容性、安全、并发、重试或失败语义没有被明确决策；
- 实现 agent 自己审查自己的代码；
- CR 范围不清楚，无法判断“通过”意味着什么；
- 代码完成后缺少可复现的测试、证据和 Wiki 更新。

这个 Extension 把这些内容组织成有阶段门禁的工作流，并将 Change 状态、scope、Plan、traceability、evidence 和 CR 结果保存到 `docs/changes/`。

## 完整流程

```text
discover
  -> scope
  -> plan
  -> implementation task
  -> independent CR agent
  -> repair / re-review
  -> verify
  -> document
  -> close
```

### 1. Discover

使用 Wiki 和 CodeGraph 了解：

- 现有行为；
- 相关代码、测试和公共契约；
- 模块边界和资源所有权；
- 现有实现缺口和兼容性约束。

CodeGraph 不可用时停止发现，不用未经确认的文件搜索替代它。

### 2. Scope

Scope 是对话过程，不是让用户编辑 JSON：

1. Agent 用自然语言提出需求的完整 Flow；
2. Flow 不强制使用 `input -> process -> output` 分类；
3. 每轮只问一个问题，并给出上下文、选项、推荐和影响；
4. 用户回答后才继续下一个问题；
5. Flow 确认前使用 `scope view` 输出 Mermaid 图和表格；
6. Flow 确认后，逐个分析 Material Boundary；
7. 所有 Boundary 决策完成后，再输出最终图表并确认。

查看当前 scope：

```bash
specctl scope view <change-id>
```

确认两个门禁：

```bash
specctl scope confirm-chain <change-id>
specctl scope confirm-boundaries <change-id>
```

### 3. Plan

把需求拆成有依赖关系的任务 DAG。每个任务关联：

- requirements；
- Flow、Node 和 Boundary；
- 要修改的文件；
- 测试方法；
- acceptance；
- 预期证据。

### 4. Implementation

Implementation agent 只负责：

- 编写或修改代码；
- 编写或更新测试；
- 执行实现相关测试；
- 汇报修改内容和实际结果。

它不能把自己的实现总结当作 CR，也不能给自己出具 CR approval。

### 5. Independent CR

实现完成后，主会话会启动独立的 CR agent。默认 CR agent 是 OMP 内置的只读 `reviewer`，也可以选择 `scout`、`librarian` 或通过参数指定自定义 agent。

CR 检查范围包括：

- 需求与 traceability；
- 确认后的 Flow、Boundary 和 exclusions；
- 功能行为和公共契约；
- 正确性、不变量、状态转换和失败原子性；
- 测试质量和 evidence；
- 回归与兼容性；
- 安全、输入校验和数据暴露；
- 并发、幂等、retry、cancellation、shutdown 和 recovery；
- observability 和文档一致性。

CR 输出必须是：

```text
APPROVE | CHANGES_REQUESTED
```

并包含按领域的 coverage、严重级别 findings 以及 residual risk。详细矩阵见 [`references/code-review.md`](references/code-review.md)。

CR 发现问题后：

```text
CR -> implementation repair -> new CR pass
```

没有独立 CR `APPROVE`，不能进入 `verify`、`document` 或 `close`。

最新 CR 结果保存到：

```text
docs/changes/active/<change-id>/review.md
```

### 6. Verify

运行受影响的测试、集成测试、构建、部署、浏览器或兼容性检查，并确认：

- implementation 结果真实；
- CR 已通过；
- evidence 与实际命令输出一致；
- 没有未处理的 findings。

### 7. Document and Close

根据实际实现更新 Wiki、manifest、索引和 Wiki diff。最终关闭前检查 requirements、scope、Plan、traceability、tests、evidence、`review.md` 和 Wiki artifacts。

## Agent 选择

### Extension 激活时

Extension 激活时依次选择：

1. implementation model；
2. CR agent。

CR picker 默认提供：

```text
reviewer   Read-only code review agent
scout      Read-only repository investigation agent
librarian  Read-only library/API research agent
```

重新选择 CR agent：

```text
/develop-from-spec-cr-agent
```

implementation model 重新选择：

```text
/develop-from-spec-model
```

### 命令行覆盖

```text
/develop-from-spec new <change-id> \
  --title "<title>" \
  --agent task \
  --cr-agent reviewer
```

启动参数：

```bash
omp --dfs-agent task --dfs-cr-agent reviewer
```

`--agent self` 只表示 implementation 留在当前会话；CR 仍由独立 agent 执行。

Agent 选择会写入新 Change 的 `change.json`：

```json
{
  "agent": "task",
  "cr_agent": "reviewer",
  "model": "provider/model"
}
```

## 安装

### 用户级安装

用户级安装对所有项目生效。将本仓库目录复制到 OMP 用户 Extension 目录：

```powershell
$src = "<clone-dir>\omp-extension"
$dst = Join-Path $HOME ".omp\agent\extensions\develop-from-spec"

New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item -Path "$src\*" -Destination $dst -Recurse -Force
```

在 Windows 默认情况下，最终路径是：

```text
%USERPROFILE%\.omp\agent\extensions\develop-from-spec
```

### 项目级安装

只对当前项目启用时，将 Extension 放到：

```text
<project-root>/.omp/extensions/develop-from-spec
```

目录必须保留 `package.json`：

```json
{
  "name": "develop-from-spec-omp-extension",
  "private": true,
  "type": "module",
  "omp": {
    "extensions": ["./index.ts"]
  }
}
```

OMP 启动时会自动发现该目录。不需要 npm install；Extension 由 OMP/Bun 加载 TypeScript，`specctl` 脚本使用 Python 3.12。

安装或更新后完全重启 OMP。

## 常用命令

```text
/develop-from-spec new <change-id> --title "<title>"
/develop-from-spec resume <change-id>
/develop-from-spec-model
/develop-from-spec-cr-agent
/specctl scope view <change-id>
/specctl scope check <change-id>
/specctl plan check <change-id>
/specctl evidence check <change-id>
```

Python CLI 也可以直接运行：

```bash
python scripts/specctl.py doctor
python scripts/specctl.py scope view <change-id>
```

## 开发与测试

在 Extension 根目录运行：

```bash
python -m pytest tests
```

当前测试覆盖：

- scope confirmation 和 Mermaid/table rendering；
- CLI Change metadata；
- implementation / CR 角色契约；
- activation-time CR picker 文档契约；
- specctl controller 回归。

## 目录结构

```text
package.json       OMP Extension manifest
index.ts           Extension entrypoint and commands/tools
SKILL.md           Main gated workflow
agents/            Agent-facing default prompt
references/        Scope, artifacts, commands, and CR contracts
scripts/           Bundled Python specctl controller
tests/             Extension regression tests
assets/            Claude/Cursor adapter templates
```
