# 06 环境搭建与部署（W：本地 Windows；L：华为云 Linux；A：AgentArts）

2026-11-24 产品部署要求已更新。用户要求云端独立运行并排除 AutoDL，实际选型先核已有 AgentArts 资源、ARM64 依赖、原生 CPU 推理与持久化。最新实施见 [25](25_cloud_product_delivery.md)。本文件下方 W/L 配置同时承担研究环境复现用途，产品 CPU 部署通过后，原 GPU/Linux 研究门槛仍须分别验收。

> 两台机器必须安装**相同的依赖版本**（与 `third_party/DORA/requirements.txt` 一致）。装好后各跑一次 `python -m ddagent doctor --json`，把结果存为 `artifacts/doctor_<host>.json` 并比对。

---

## 1. 目录约定
- 仓库：W 上建议放在 `D:\dda\repo`（路径短，避开 Windows 260 字符限制）；L 上放在 `/opt/dda/repo`。
- 数据与运行根（`configs/paths.yaml`）：W 上用 `D:/dda/...`，L 上用 `/data/dda/...`（建议挂数据盘，空间 ≥200 GB）。
- `configs/*.yaml` 的真实副本不提交（见 `.gitignore`），只提交 `*.example.yaml`。

## 2. W：本地 Windows（PowerShell）
前置：既有 conda 项目环境 `D:\anaconda3\envs\ict`（Python 3.11）、工具环境 `D:\anaconda3\envs\codex`、Git for Windows、NVIDIA 驱动（`nvidia-smi` 显示的 CUDA Version ≥ 12.8）。不创建 `.venv`，不重建或删除既有环境；依赖安装保留 Python 版本。
建议开启长路径（需管理员）：`git config --system core.longpaths true`，并在组策略/注册表中启用 Win32 长路径。

```powershell
cd D:\dda
git clone <你的仓库地址> repo
cd repo
git submodule update --init --recursive
& 'D:\anaconda3\envs\ict\python.exe' --version
```
下列项目命令使用 ict 的完整解释器路径；ruff 只装在 codex 工具环境。L 上仍按 §4 执行。

**轻量安装（只跑单测）**
```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m pip install -e ".[dev]"
& 'D:\anaconda3\envs\codex\python.exe' -m pip install ruff
& 'D:\anaconda3\envs\ict\python.exe' -m pytest
& 'D:\anaconda3\envs\codex\python.exe' -m ruff check src tests
```

**全量安装（含 DORA 与 GPU）**，顺序与 DORA README 一致：
```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128
& 'D:\anaconda3\envs\ict\python.exe' -m pip install -r third_party/DORA/requirements.txt
& 'D:\anaconda3\envs\ict\python.exe' -m pip install -e third_party/DORA --no-deps
& 'D:\anaconda3\envs\ict\python.exe' -m pip install -e ".[dev,gpu]"
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent doctor
& 'D:\anaconda3\envs\ict\python.exe' -m pytest -m dora
```

会话内环境变量（也可写进用户环境变量）：
```powershell
$env:PYTHONUTF8 = "1"
$env:DDA_AGENT_TOKEN = "<本地联调用随机串>"
$env:DDA_ADMIN_TOKEN = "<本地联调用随机串>"
$env:DDA_SIGNING_SECRET = "<本地联调用随机串>"
$env:DDA_LLM_API_KEY = "<主 LLM 的 key>"
```
生成随机串（W）：`& 'D:\anaconda3\envs\ict\python.exe' -c "import secrets; print(secrets.token_urlsafe(48))"`。

注意：
- Windows PowerShell 5.1 不支持 `&&`，命令请逐行执行。
- 杀毒软件可能短暂锁住新写的文件；网关移动文件时有重试，仍失败时把 `D:\dda` 加入排除列表。

## 3. 数据下载（W 与 L 相同）
本节为跨平台命令示意；W 上把 `python` 换为 `& 'D:\anaconda3\envs\ict\python.exe'`，L 上使用 §4 激活后的项目解释器。
```text
hf auth login                                   # 用 Read token；先在数据集页面申请访问（自动通过）
python third_party/DORA/scripts/prepare_data.py --data-dir <data_full>      # 全量 ~18 GB，含 ~12.7 GB 权重
python third_party/DORA/scripts/prepare_data.py --data-dir <data_full> --verify-only   # 传输后校验
python -m ddagent data build-public-root        # 生成 data_public（images/ + checkpoints/ 硬链接，无 tasks/）
python -m ddagent data inventory                # 盘点（任务 T03）
```
- 只想先评测、不跑感知：加 `--no-checkpoints`。`prepare_data.py` 没有"单独下载某个权重"的选项；只要建筑损毁权重时，用 `hf download` 按数据集中的实际文件路径下载（先在数据集页面查看文件列表）。
- L 访问 HF 慢时：在能访问的机器上下载，经 OBS 或 scp 传到 L，再用 `--verify-only` 校验。

## 4. L：华为云 Linux GPU（bash）
### 4.1 实例
- 规格：Pi2（T4 16 GB），见 00 §4.2。开机后：
  ```bash
  nvidia-smi                       # 记录驱动类型与版本；CUDA Version ≥ 12.8
  ```
- 区域、域名与备案：见 00 §4.2（大陆区域用域名对外提供 80/443 访问通常需要 ICP 备案，优先非大陆区域或已备案域名）。
- 安全组入方向：443（TCP）对公网；80 只在 Caddy 申请证书期间开放；22 只对团队 IP 开放。

### 4.2 Python 与依赖
Ubuntu 22.04 默认是 Python 3.10，需另装 3.11（任选其一：`uv python install 3.11`、deadsnakes PPA、Miniconda）。
```bash
cd /opt/dda && git clone <你的仓库地址> repo && cd repo
git submodule update --init --recursive
python3.11 -m venv .venv && source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r third_party/DORA/requirements.txt
python -m pip install -e third_party/DORA --no-deps
python -m pip install -e ".[dev,gpu]"
python -m ddagent doctor
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_arch_list())"   # 必须含 sm_75
```
PyPI 下载慢时可配置国内镜像；torch 的 cu128 轮子只从 PyTorch 官方索引或可信镜像获取。

### 4.3 网关服务（systemd）
1. `sudo mkdir -p /etc/ddagent`，把 `deploy/env.example` 复制为 `/etc/ddagent/env`，填入 token，并 `sudo chmod 600 /etc/ddagent/env`。
2. 把 `deploy/ddagent-gateway.service` 复制到 `/etc/systemd/system/`，按实际路径修改 `WorkingDirectory` 与 `ExecStart`。
3. 启动：
   ```bash
   sudo systemctl daemon-reload && sudo systemctl enable --now ddagent-gateway
   curl -s http://127.0.0.1:8080/healthz
   ```

### 4.4 HTTPS（Caddy）
1. 按 Caddy 官方文档安装 Caddy（apt 源）。
2. 域名 A 记录指向 EIP；把 `deploy/Caddyfile.example` 复制为 `/etc/caddy/Caddyfile`，设置 `DDA_DOMAIN`。
3. `sudo systemctl reload caddy`；在外网执行 `curl -s https://<域名>/healthz`（证书必须由受信 CA 签发，AgentArts 会拒绝自签证书）。
4. 最后验证：`python -m ddagent gateway check-public --url https://<域名> --config configs/gateway.yaml`。URL 必须与该配置的 `server.public_base_url` 是同一 HTTPS origin（含端口）；检查系统 CA TLS、`/healthz`、带 agent token 的 MCP initialize/list_tools 精确白名单和无凭据 admin 403。默认结果 `artifacts/check_public.json`，退出 0 才合格，禁止 `verify=False` 或重定向绕过。TLS 失败保留同一次校验握手的错误码/可取得的链指纹；平台取不到链时明确写 unavailable，不重新建无校验连接。真实公网验收由人执行。
5. 日志与每日流程见 [08 运行手册](08_runbook.md)。Caddy 模板的 `format filter` 只移除日志中的 URI/头（含 Referer 签名链接），不改写真实签名请求。过滤及 UTC 零点轮转/14 份、336h 保留语法来自 [Caddy 官方 log 文档](https://caddyserver.com/docs/caddyfile/directives/log)（2026-11-22 核对）；部署人须对已安装版本运行 `caddy validate`，本机未执行该校验。

### 4.5 MCP 传输（N04）
- `mcp.transport.get_stream` 默认 false：GET /mcp 在鉴权后返回 405 和 `Allow` 头，不提供独立 SSE 流。AgentArts 正式运行时曾被开着的 GET 流卡住，见 [26 的 N04 一节](26_publish_bisect.md)。
- `mcp.transport.stateless` 默认 false，stateful 的 `session_idle_timeout_s` 默认 1800 秒；改为 true 时须同时写 `session_idle_timeout_s: null`。业务会话只认工具参数 `session`，不依赖 Mcp-Session-Id。
- 每个 /mcp 交换写一行 `mcp_http` 日志（logger `ddagent.gateway.mcp_trace`），含 JSON-RPC method、状态、耗时、User-Agent、cf-ray 与会话头哈希；不含 Authorization、Cookie、参数或响应体。
- 上线前：`check-public` 的 `mcp_get_stream` 必须为 405 且带非空 `Allow` 头；再执行 `python -m ddagent mcp probe-runtime --url https://<域名>/mcp --config configs/gateway.yaml --pool 1 --get-wait-s 10 --out <路径>`，退出 0 才发正式请求。探针总耗时必须小于 10 秒，每步分别记录耗时。

## 5. 本地联调（W 或 L）

2026-11-23 用户后续已授权 Windows 本机单服务公网映射；实际回环/临时HTTPS合成验证和关停见 [22](22_windows_public_entry.md)。这是对本页早期“真实公网由人执行”范围的明确接续，不改变正式Linux/真实影像/实验门槛；继续搭建不重复询问是否开始。
```text
python -m ddagent gateway serve --config configs/gateway.yaml
python -m ddagent run local --group G2 --split dev --limit 2 --run-id dev-G2-try1
```
MCP Streamable HTTP 客户端必须发送 `Accept: application/json, text/event-stream`。手写 HTTP 调试时若收到 406/415，先检查这个请求头。

## 6. A：AgentArts 配置（成员 C；控制台字段名以实际界面为准）
1. **注册 MCP 服务**：类型 Streamable HTTP；URL `https://<域名>/mcp`；请求头 `Authorization: Bearer <DDA_AGENT_TOKEN>`。保存后确认工具列表与白名单一致（≤15 个）。
2. **batch 应用**（G3 平台对照）：单智能体；系统提示词 = `prompts/runtime/agentarts_batch_agent_system.md`；模型与 `configs/llm.yaml` 相同（控制台可设温度时设为 0.1，不能设则记录）；绑定第 1 步的 MCP；工具调用相关节点关闭流式输出（如有此选项）；发布为 API。
3. **先人工采集 API 样例**：目前样例目录只有 README；`agentarts probe-message`、`run agentarts`/batch 与 Trace 适配仍未实现，不能执行这些占位命令。人先用已实现的 `admin new-session --group G3 --split dev --run-id <独立采样run> --task-id <开发题>` 建会话，再用 `prompt render --session <返回session>` 得到与本地 Runner 相同的 user 消息，在控制台/API 调试页人工发一次真实请求；采样后 `admin close --session <session> --reason done`。完整 W/L 命令见 08 §8。把脱敏请求（URL、方法、请求头名称、body）、完整 JSON/SSE 响应与 notes 放到 `docs/agentarts_api_sample/`，真实 token/会话能力/签名 query/租户信息移除。拿到样例后才补字段映射、probe/batch/resume/fallback、Trace 对齐与三类 MCP 集成回归，再做真实平台验收。现有可配置客户端的合成测试不能代替该闭环。
4. **demo 应用**：系统提示词 = `prompts/runtime/agentarts_demo_agent_system.md`；在 `configs/gateway.yaml` 中设 `demo.enabled: true` 与 `demo.task_ids`（只放开发集题），重启网关；发布网页渠道。
5. **实测并写入交接表**（00 §12）：MCP 节点超时上限；Agent 节点调用 MCP 的超时行为；单题能否在平台时限内完成；Trace 能否导出、字段是否完整；代码节点 / FunctionGraph 现状（只记录，不依赖）。

## 7. 常见问题
| 现象 | 处理 |
| :--- | :--- |
| Windows 上移动文件报 PermissionError | 网关已重试 3 次；仍失败时检查是否有程序占用（看图软件、杀毒软件） |
| 路径过长 | 把根目录换短（`D:\dda`），启用长路径 |
| `torch.cuda.is_available()` 为 False | 检查驱动与 CUDA 12.8 兼容性；确认装的是 cu128 轮子，不是 CPU 版 |
| AgentArts 报证书错误 | 确认是受信 CA 证书，链完整；Caddy 日志查签发情况 |
| AgentArts 报私网地址 | MCP URL 必须是公网域名或 EIP |
| 感知 OOM 被包成 stub | 按 R-3：先试原版，再试 `patches/dora_batch1.patch`（由人决定是否应用），仍不行则用 L |
