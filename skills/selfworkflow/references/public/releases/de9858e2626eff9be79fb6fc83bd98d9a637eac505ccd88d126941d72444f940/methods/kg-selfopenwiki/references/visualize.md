# 可视化

开发预览经 WheelMaker/Relay、反向代理或 iframe 后持续加载、空白，或静态脚本 403 时，
按 [预览故障提示](preview-troubleshooting.md) 查询已记录的来源白名单问题；HTML 200 不代表正文可用。
仅提示可能原因并核对资源，不因此放宽来源、认证或网络边界。

只在打开或可视化时加载。先调用 `openwiki_status`；唯一 Wiki root 为 `paths.wikiRoot`，launcher 使用返回的绝对路径。

确认 `visualizer.id=selfopenwiki.zxh_wiki_viewer`、`loopbackOnly=true`、`autoOpen=false`、`wikiRootInput.flag=--wiki-root` 和 `http://127.0.0.1:{port}/wiki/local` URL 模板。adapter 经模块 `Visualize.bat --wiki-root <root>` 启动并返回 loopback URL；打开仅限该 URL。Viewer 不改 Markdown taxonomy，不执行 Git commit/push。

缺失或不匹配的 live contract 报告 `unverified` 并停止，不猜旧仓库路径、不调用 `.work/openwiki/dist/cli.js` fallback。只浏览无需加载读取正文、更新、安装或 legacy 规则。

启动 Viewer 不要求发布 capability 对、完整个人生命周期或 `externalAgent.ready=true`；只检查当前 status 身份、绑定根、launcher 和 Viewer contract。Viewer 不可用只暂停浏览，不停止其他已授权工作。

0.1.2 个人发布保持正式目录稳定，Viewer/目录监听可以常开。Viewer 和文件面板直接读文件，不参与 MCP 读取锁，提交窗口可能看到文件陆续变化；需要一致版本时，改用新版 MCP 读取或已核对的静态审查副本。只读浏览不会自动发布；不要由浏览任务持有写事务。

## 双轨阅读验收目标

- 伴生页用完整路径寻址，同名短键仍服务人类页。Viewer URL 使用 `#<slug>::<anchor>`。slug 的 `__` 对应路径分隔符，沿用旧标题兼容别名。验收时检查日常目录、普通搜索、推荐、前后篇与页首只服务人类阅读。避免公开版本切换按钮或列出伴生页。仅在需要查实现的段落提供具体入口，核实落在对应源码证据章节且可以返回。Agent 直接按完整路径和共享锚点定位。旧 Viewer 若仍显示切换入口或伴生页，记录实际差异。
- 失效的 `agent__...` 直链按完整 slug 找对应人类页并显示提示。按实际渲染正文判断标题或显式旧别名是否可定位，锚点缺失时回到页首。两页都缺失时显示说明并提供阅读入口。随后导航到有效路径时清除提示。核验时覆盖刷新、历史前进和后退、直接改 hash，以及同 basename 的异路径页面。
- 目录按领域、专题和要回答的问题组织，单页分组可折叠进上级。标题优先展示语义，隐藏层级码和内部页型。搜索用 Viewer 搜索入口或 `Ctrl+K`（macOS 用 `⌘K`），阅读区目录用于本页跳转。独立交互 HTML 仅面向显式本地预览。正式阅读页按当前 Wiki 的 Markdown 与随正文的静态图核验。
- 旧页尾部连续源码引用的折叠作为独立 Viewer 试点核验。实测可展开并点到原引用，保留行号、正文链接以及未启用该形态页面的阅读路径。
