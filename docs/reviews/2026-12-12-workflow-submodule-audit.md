# SelfWorkflow 的 46 项上游依赖评审

2026-12-12 · [逐项决策与固定证据](2026-12-12-workflow-submodule-audit.csv) · 沿用 [1e5567b5b680](../../skills/selfworkflow/references/public/releases/1e5567b5b680d89811bc6289683116034a5c9e47f33f62f2a9b699e6899aaac6/WORKFLOW.md) 的普通文档消费方式。本文供维护时查阅，不加入技能索引或启动提示。

**本轮建议新增 Git submodule 0 个。** 46 个项目中，4 个保留现有接入，3 个适合独立试验，25 个只借鉴方法，14 个暂缓。若只能优先验证一项，选 S17 的本地失败回归。若先解决日常 token 浪费，按正式报告的建议，先用已有日志做对照，无需安装任何候选。

## 什么情况下值得引入源码

固定 Git 提交能复现维护端的源文件。实际影响模型上下文的是宿主暴露的清单、注入的指令、读入的正文与工具返回。二者需要分别衡量。现有[文档导入](../../src/selfworkflow/documents.py)和[Git 策略](../../workflow/git-policy.yaml)还涉及来源选择、许可、哈希、版本保留和发布检查。

只有当某组上游文件要被持续引用、选择性随包交付或做源码级适配，且固定发行包、接口或本地测试无法合理替代时，才值得承担这套维护成本。仅借鉴方法保留固定来源即可。独立可执行工具可在维护环境锁版本与校验值，普通使用者无需拉取其源码。

## 3 个独立试验候选

| 候选 | 解决什么问题 | 最小接入与停止条件 |
|---|---|---|
| **S17 [alibaba/skill-up](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/README.md#L156-L168)** | 把已确认的失败变成可重复执行的案例，支持 Codex | 优先试 CLI 与自有用例。用错误版本续接和删除断言两个反例，要求外部判定能拒绝假通过。先不装常驻采集插件。若不能独立核验行为或与现有运行器重复，停止引入 |
| **S15 [NVIDIA/SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator/blob/38ff45ea3e78c87f7f55db996a69ad239ee9cc88/docs/tier3-experiments.mdx#L121-L145)** | 区分预期激活、实际激活、结果正确与证据未知 | 在维护环境固定 v1.4.0，先验证一对近邻任务。若只能看到顶层 Skill 的激活，仍需本机轨迹才能评价内部模块。与 S17 用同一小样本，避免两套重复评测常驻 |
| **H13 [rtk-ai/rtk](https://github.com/rtk-ai/rtk/blob/771733e79b5c1b654554a9344cabd14c75f32db1/README.md?plain=1#L130-L150)** | 减少长命令输出重复进入上下文 | 先做本地回放。确有缺口才对适配命令试显式 CLI，不开全局重写。首错、顺序、退出码、中断或原文定位任一丢失，保留原处理方式 |

**S17 最接近未来的子模块候选。** [skill-upper](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/skills/skill-upper/SKILL.md#L1-L22)负责指导使用 CLI。只拉源码无法提供评测执行环境。上游允许直接写用例，Windows 上完整执行需预置 Node 和相应 Agent CLI，或走 WSL2，见[平台限制](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/docs/guide/windows.md#L103-L110)。只有确定要持续适配并离线分发该方法及所需引用、评测比本地方案多抓到真实失败，才单独评估固定来源。届时仅向显式维护入口暴露选中资源，不把整个仓库注册为技能。

**S15 能补对照设计。** [默认运行环境](https://github.com/NVIDIA/SkillEvaluator/blob/38ff45ea3e78c87f7f55db996a69ad239ee9cc88/docs/tier3-runtime.mdx#L198-L209)与桌面宿主可能不同。官方的[激活实验](https://docs.nvidia.com/skills/skillevaluator/tier3-experiments#repeatable-activation-validation)要求区分缺证据和没有调用。当前 [agent_eval.py](../../src/selfworkflow/agent_eval.py#L94) 在传入技能时明确要求读取指定入口，且使用只读沙箱。现状不能证明自然触发、跨版寻路或可写修复。新增 gitlink 也不会自动补齐这些证据。

**H13 已有方法来源。** [本地依据](../../workflow/references/context-efficiency.md#L33)已经记录 RTK 的输出恢复思路。上游[恢复存储](https://github.com/rtk-ai/rtk/blob/771733e79b5c1b654554a9344cabd14c75f32db1/src/core/retriever.rs#L702-L716)有截断分支。不能把缓存当成完整原始日志。S03 [Context Mode](https://github.com/mksglu/context-mode/blob/b389b89a41053740695bfb61f7a8abc445b42bf4/LICENSE) 采用 ELv2，按需检索思路可以独立验证。S13 [TokenEconomizer](https://github.com/microsoft/TokenEconomizer/blob/7993da53b42288263e2837c96707a2fc30f90066/README.md#L138-L148) 的 Codex 接入涉及 hooks，先借鉴分项计量即可。

## 现有接入与容易误判的候选

| 报告编号 | 核查结果 |
|---|---|
| H01 Matt | [本地锁](../../dependencies/locks/matt-pocock-skills.lock.yaml) `4ae2317` 对调研 `26fa27a`。保留工程方法基底，沿用[逐项差异评审](../design/2026-12-12-general-workflow-matt.md)。本轮不升级 |
| H05 Ponytail | [本地锁](../../dependencies/locks/ponytail.lock.yaml) `96608e0` 对调研 `ebd1742`。`skills/ponytail/SKILL.md` 按 LF 对比一致 |
| H06 Anthropic | [本地锁](../../dependencies/locks/anthropic-skills.lock.yaml) `ca45fc4` 对调研 `c82f95b`。`skills/skill-creator/` 中入口、`scripts/run_eval.py`、`scripts/aggregate_benchmark.py`、`references/schemas.md`、`LICENSE.txt` 按 LF 对比均一致。可复用设计，原生[评测脚本](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator/scripts/run_eval.py)面向 Claude，Codex 需要另接轨迹 |
| H15 CodeGraph | [官方 npm 包](../../dependencies/locks/codegraph.lock.yaml)已锁到 1.6.2，[UE 后端](../../dependencies/locks/codegraph-ue.lock.yaml)单独锁定。保留两种现有接入，无需额外维护官方源码副本 |
| H19 BMAD、H02 Superpowers | [TEA](../../dependencies/locks/tea.lock.yaml)来自独立项目，不能算已引入 BMAD 主仓。两套完整流程均不新增，保持 Superpowers 未选用 |
| S16 Epic UE | [插件接线](https://github.com/EpicGames/unreal-engine-skills-for-claude-code-plugin/blob/0e27bde2b55c5d3f6948532f4296aaa3654d8f4b/hooks/hooks.json)在启动、恢复和清空上下文时运行 Bash 脚本。[说明](https://github.com/EpicGames/unreal-engine-skills-for-claude-code-plugin/blob/0e27bde2b55c5d3f6948532f4296aaa3654d8f4b/README.md#L13-L28)还涉及 Claude Code 和编辑器插件。当前缺口是任务级隔离。需要实际操控编辑器时再独立审查 |
| N07 MCPFS、N08 ExecOrchestra、S11 GSD | [前者](https://github.com/openai/mcpfs/blob/48b359f59fb58b7d679594d42dadaa205fd2e62c/README.md?plain=1#L1-L6)明确为开发演示。[执行器](https://github.com/AgenticOrgLab/ExecOrchestra/blob/70ccfc0504e1d9b9cfc9fb61eb49d79bd7206bbd/execorchestra/sgar_mvp/src/executors.py?plain=1#L2844-L2850)有重试，不能据模式推断调用数。[旧 GSD 入口](https://github.com/gsd-build/get-shit-done/blob/bdcaab2c752d9a33a1a1ca9acf3a3c81fb991815/README.md?plain=1#L1-L10)已迁移，评审按正式表的现用仓库进行 |

## 试验前先验证判定器

本轮沿用原快照的依赖结论。先用[本地对照设计](2026-12-12-general-workflow-loading-review.md)验证可执行的单题、独立判定和轨迹覆盖。此前中断的隔离试验没有可用于验收的结果。以下均为待验证条件。

| 候选 | 最小反例与停止条件 |
|---|---|
| S17 | 用缺失技能和空技能组做负对照，在父目录放置可识别的无害标记。若仍可读取，空白组无效。刻意让一次工具调用失败，再核对实际结果。仅匹配工具名或参数、未验证产物时不计成功。参照[固定版本路由设计](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/docs/design/routing-canary.md#L232-L282) |
| S15 | 顶层入口相同，内部模块一组必要、一组禁用。只看到顶层激活时，内部读取仍为未知。没有新增可区分的失败时停止引入 |
| H13 | 先固定实际发行物、可执行文件身份、启用功能与权限，再对照独立保存的原始日志。故意放入早期错误、截断、轮换和中断。若只能用候选缓存还原，或退出状态有损，保留现有处理 |

## 用最少试验决定是否保留

1. **先用已有证据。** 取[本地复盘](2026-12-12-workflow-retro.md)发现的重复日志作为输入，补充轮换、重复错误但输入已变、等待中断。比较工具内增量提取与候选返回，先核对证据完整，再统计重复回传和新增往返。
2. **再比较能力。** 按正式报告的精确查询、工程修复、旧任务续接、长日志跟踪四类各 3 题，每类至少留 1 题独立验证。先用小样本暴露反例，再扩到这 12 题。分开测自然触发、指定入口后寻路和实际可写修复。用相同基线、授权、模型和工具比较，每轮只增加一个变量。
3. **先排除副作用。** 在 UE 仓库里只算 CSV 均值，要求额外 UE、C++、构建和评测模块正文与调用均为零。真正构建时保护仍须完整生效。额外记录每个候选的常驻提示、工具清单、探测、子任务、重试与后台活动。轨迹缺失记未知，不能按零计。
4. **最后算总成本。** 每个成功任务的平均 token 为全部尝试的输入与输出总量除以独立验收通过的任务数，含失败、重试、子 Agent 和额外评判模型。缓存输入单列且不重复相加。零成功时单列。相同证据质量下才比较开销。对无关任务要求候选带来的额外正文、调用和常驻提示均为零。

建议保留本地回放用例和独立判定，按需调用选中的单个工具。即使工具试点有效，若只用其命令行，仍优先固定发行物。

## 证据边界

以 2026-12-12 最终版 `SelfWorkflow-GitHub-Review.md`、`01-projects.csv` 和资料包 `08-priorities.csv` 为准。核对资料包中的报告与清单和独立文件相同。清单 SHA-256 为 `63c8c1905a74156eabf90f828297722e29f07171596b564f24652bc5239e3e34`。

- 覆盖正式表的 46 项。没有对 2,200 个搜索结果逐仓审计，也没有按 Star 排名决定引入。
- 其中 45 项重新获取固定提交中的对应文件，校验 SHA-256 与行号范围。S15 另查官方页面，并核对 [v1.4.0 的声明](https://github.com/NVIDIA/SkillEvaluator/blob/38ff45ea3e78c87f7f55db996a69ad239ee9cc88/pyproject.toml#L8-L12)、实验与运行文档。CSV 为它补充固定文件哈希。补充引用另查 N07、N08、S11 与 S15。
- 原文一致只证明引用可复核。CSV 许可栏沿用快照标记并补充特定文件范围，不能代替实际再分发审查。Ponytail 与 Anthropic 的一致性仅适用于列出的文件。
- 未执行第三方项目、安装插件、接入账号或运行真实模型对照。以上为引入决策和验收建议，未宣称已降低 token 或已保证零误调用。
