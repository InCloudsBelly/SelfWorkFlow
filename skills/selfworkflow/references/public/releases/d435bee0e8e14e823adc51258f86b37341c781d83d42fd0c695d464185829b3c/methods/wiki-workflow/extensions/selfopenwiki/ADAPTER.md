# SelfOpenWiki 可选适配

仅在用户选择该知识库为来源或发布目标时读取；生成与审查普通本地 Wiki 不依赖此服务。宿主没有该连接时继续本地候选，服务相关动作标未核实。

建立 PageJob 前按[选稿规则](../../references/backends.md)核对拟发布页与所选原稿的用途、章节和细节完整性，再进入后端协议。

## 已连接的 SelfOpenWiki

MCP 状态校验、安全读取、六阶段个人发布（`begin/submit_plan/next_page/inspect_page_claims/submit_page/finish`）、恢复与 Viewer 协议的单一真源在 `kg-selfopenwiki` 方法，本页不再重复细则。本适配仅强调写作与交付侧边界：

- 读取不要求发布能力，也不创建更新事务；后端不可用仍可做已授权的独立研究或本地候选，不能静默换协议、provider 或 Wiki，也不要直接复制稿件进正式根。
- 正式发布须走 `kg-selfopenwiki` 规定的候选、独立审查回执与 CAS 链路；仅 `status: complete` 且 `published: true` 时报正式完成。
- 通用本地 Wiki（`wiki-workflow`）不要求 `kg-c7-project-wiki`；但当前 SelfOpenWiki v2 MCP 运行时（`personal-skill-adapter.ts`）仍按兼容清单固定绑定 `["kg-c7-project-wiki", "self-openwiki"]` 基础 Skill 组合，变更该绑定须同步更新运行时与兼容清单，不得单改 Skill 文本。

## 双轨页面交付

个人 Wiki 每篇技术文章都须配对。人类版使用原路径，伴生版使用 `agent/<原路径>`。在两侧 frontmatter 绑定完整配对路径和共享锚点。仅在需要查实现的正文段落提供具体的 Markdown 源码入口，直达对应契约章节。Agent 按完整路径检索，Viewer 日常导航与搜索只展示人类页。两侧以同一 Wiki revision 和源码版本核对事实。MCP 在写候选前逐页读取 Claims，按实际决定保留、撤回或补充，发布后确认每个 `pageVersion` 匹配对应正文哈希。纯文案按协议保留既有 Claim 与证据，更新页面绑定。

双轨写作要求双方声明同一组非空核心标题 ID。旧别名可用于定位，不能代替实际可定位的共享标题。含 Markdown 标题或链接的 HTML 容器内留出解析所需的空行。变更导航或证据入口时核实实际渲染与落点，涉及分享时另验复制直链后打开。结构校验与 Viewer 结果不一致时记录各自结果，保留有效旧入口并报告受阻处，不能将结构通过充当阅读验收。

## Viewer 图式排版

个人 Wiki 的阅读界面以微软雅黑或黑体显示中文，日间使用浅米色背景。实测时区分设计目标与当前 Viewer 已有能力。图与独立公式各自在页内从 1 编号，图题置下，式号居右，公式背景透明、字色随主题。改序后核对正文跳转。

Viewer 支持 HTML 容器时，可用 `figure.wiki-figure` 配 `figcaption`、`div.wiki-equation` 配 `span.wiki-equation-number`，分别用 `wiki-fig-N`、`wiki-eq-N` 作定位。Markdown 图源或公式与外层标签间留空行。版式、媒体或引用变化时，在实际阅读页核受影响的显示、复制及跳转。

正文内联 SVG 使用静态内容，随 Markdown 读回一起核验。独立交互 HTML 仅在目标 Viewer 显式开启的本地预览中验收。扩展到其他启用范围前须有 Wiki 身份与资源版本的实际绑定。
