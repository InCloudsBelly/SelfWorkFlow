# SelfOpenWiki 可选适配

仅在用户选择该知识库为来源或发布目标时读取；生成与审查普通本地 Wiki 不依赖此服务。宿主没有该连接时继续本地候选，服务相关动作标未核实。

建立 PageJob 前按[选稿规则](../../references/backends.md)核对拟发布页与所选原稿的用途、章节和细节完整性，再进入后端协议。

## 已连接的 SelfOpenWiki

MCP 状态校验、安全读取、六阶段个人发布（`begin/submit_plan/next_page/inspect_page_claims/submit_page/finish`）、恢复与 Viewer 协议的单一真源在 `kg-selfopenwiki` 方法，本页不再重复细则。本适配仅强调写作与交付侧边界：

- 读取不要求发布能力，也不创建更新事务；后端不可用仍可做已授权的独立研究或本地候选，不能静默换协议、provider 或 Wiki，也不要直接复制稿件进正式根。
- 正式发布须走 `kg-selfopenwiki` 规定的候选、独立审查回执与 CAS 链路；仅 `status: complete` 且 `published: true` 时报正式完成。
- 通用本地 Wiki（`wiki-workflow`）不要求 `kg-c7-project-wiki`；但当前 SelfOpenWiki v2 MCP 运行时（`personal-skill-adapter.ts`）仍按兼容清单固定绑定 `["kg-c7-project-wiki", "self-openwiki"]` 基础 Skill 组合，变更该绑定须同步更新运行时与兼容清单，不得单改 Skill 文本。

## Viewer 图式排版

制作或核验实际阅读页时沿用目标主题及版式约定（个人偏好版式如中文仿宋、西文/数字 Times New Roman 仅按需选用，不作通用硬约束）。图与独立公式各自在页内从 1 编号，图题置下，式号居右，公式背景透明、字色随主题。改序后核对正文跳转。

Viewer 支持 HTML 容器时，可用 `figure.wiki-figure` 配 `figcaption`、`div.wiki-equation` 配 `span.wiki-equation-number`，分别用 `wiki-fig-N`、`wiki-eq-N` 作定位。Markdown 图源或公式与外层标签间留空行。版式、媒体或引用变化时，在实际阅读页核受影响的显示、复制及跳转。
