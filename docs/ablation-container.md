# 维护端消融实验的隔离环境

每次执行、每次盲评各运行一次独立的 Linux 容器。主控只使用 Windows 本机 Docker Desktop 的 `dockerDesktopLinuxEngine` 命名管道。需要受信的 Docker 客户端、守护进程、镜像和网络管理者。离线输入检查无需安装 Docker 或配置密钥。

## 准备一次性环境

1. 在独立构建目录准备已审核的 Linux 基础镜像。需要 `/usr/bin/python3`、Git、基础只读检索工具、CA 证书和与目标架构匹配的原生 Codex CLI。锁定各版本并核验来源及二进制摘要。基础镜像不应声明卷、包含个人配置、项目规则、系统级 Codex 配置、登录信息、代理、插件、MCP 服务或历史。工作区 `/case` 和 `/tmp` 必须为空。
2. 预建非特权用户和组，UID、GID 均为 10001，系统用户数据库中的主目录为 `/tmp/home`。以下片段适用于已含 `useradd`、`groupadd` 和上述依赖的 Debian 系基础镜像。构建上下文只放 Dockerfile 和审核过的可执行文件。

   ```dockerfile
   ARG BASE
   FROM ${BASE}
   RUN groupadd --gid 10001 evaluator \
       && useradd --no-create-home --home-dir /tmp/home --uid 10001 --gid 10001 evaluator \
       && install -d -o 10001 -g 10001 /case
   COPY --chmod=0555 codex /usr/local/bin/codex
   USER 10001:10001
   WORKDIR /case
   ```

3. 在受控构建环境中用已核准的基础镜像摘要作为 `BASE`。审核最终镜像后将其预装到本机 Linux 引擎。用下列命令获取本地镜像 ID，核对审核记录中的完整 `sha256:` 加 64 位小写十六进制值。运行器按此 ID 检查本地镜像、Linux 平台和隐式卷，使用 `--pull=never`，拒绝标签。

   ```powershell
   docker.exe --host=npipe:////./pipe/dockerDesktopLinuxEngine image inspect --format '{{.Id}}' $ReviewedImage
   ```

4. 由网络管理者预置 `sw-ablation-api` 网络及独立出口策略。仅允许已批准的推理 API 和必要的名称解析，阻断宿主、其他容器、内网与无关服务。核验出口策略和工具沙箱。运行器只选择指定网络，网络名称本身无法证明出口受限。禁止共享 Docker 套接字、全局代理和用户配置树。

## 最小注入

通过受信的秘密管理器只向本次主控进程提供短期 `CODEX_API_KEY`。不要把值粘贴到命令行、题面、量表、镜像或日志中。Docker 客户端使用独立空配置目录，宿主环境只继承 `SystemRoot` 和 `PATH`。主控经标准输入传送请求，容器中的引导程序仅向 Codex 进程提供密钥，工具环境按白名单重建。禁用 Docker 日志驱动。禁止记录标准输入或运行带有秘密的调试跟踪。

先省略 `--run` 检查输入。以下 PowerShell 变量代表已经准备好的路径、模型和审核过的镜像 ID。

```powershell
.venv/Scripts/python.exe -m selfworkflow.ablation --bundle-a $Kept --bundle-b $Removed `
    --target $RelativeDocument --cases $Cases --rubric $Rubric --output-root $FreshOutput `
    --image $ImageId --model $Model
```

在另一个空输出路径上显式追加 `--run` 才会调用执行者和评审者。调用使用 `codex --ask-for-approval never exec --ephemeral --json --sandbox read-only`，从标准输入取题面。每次重建临时 Git 仓库和独立的用户目录、配置目录、临时目录。工作端仅将单次中性副本只读挂到 `/case/rules`，逐文件核对摘要。评审端从 `/case` 启动，无宿主挂载，评分 schema 写入容器内 `/tmp/schema.json`。

## 正式采样前的核验

- 每次启动均检查 UID、GID、系统主目录、只读文件系统、目录清单、规则自动发现路径和模拟用户与兄弟运行的对照标记。预检失败即停止该次调用。超时按随机容器名强制删除，清理未获确认时应核对引擎中是否有残留。不会回退到宿主 CLI。
- 用无敏感内容的隔离对照实际验证两个角色的挂载、网络、用户身份、环境、工具返回和配置加载清单。核对锁定版本是否支持全部配置开关，确认未加载内置技能、历史、外部工具、插件或连接器，盲评无工具活动。镜像 ID 只能标识审核对象，模拟标记和单元测试也无法证明真实镜像及宿主的隔离。缺少这些核验时只可做工具调试。
- 证据只收 CLI 标准输出字节。若直接检出密钥，整段输出作废。此检查无法识别任意编码、分片泄漏或恶意镜像。限制原始证据访问，另行核验工具读取与匿名化边界。隔离检查、事件读取、样本有效性和成本分别评估，失败样本保留在主控记录中。
