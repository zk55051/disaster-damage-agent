# 08 D2–D7 运行手册

版本：T18 / 2026-11-22。定位为历史灾害影像建筑损毁核查辅助系统，结论须人工复核。日期沿用 00 的 D2=11/22、D7=11/27；这是计划顺序，不表示真实里程碑已经完成。T00–T18 的离线交付/外部待验收分列见 T18 报告。

最终离线验收已完成，见 [验收汇总](codex_reports/T00_T18_acceptance.md)。从当前状态继续时先按 [09 后续计划](09_next_steps.md) 做N01盘点；本手册保留准确操作命令，不要求从D2重新执行已完成工作。

## 1. 执行边界与共同准备

2026-11-23 接续：用户已明确授权Windows单服务公网映射，Codex已按[20](20_n02_status_and_continuation.md)/[22](22_windows_public_entry.md)实测临时HTTPS合成入口并关闭。下段为T18当时的执行范围，不覆盖用户后续授权；正式真实数据/GPU/Linux/冻结/实验仍按各自门槛安排。

本手册的真实数据、GPU、LLM、HTTPS、Linux/systemd/Caddy、AgentArts、冻结和正式实验命令全部由人执行。本轮 Codex 仅在 W 使用已提交合成 fixtures、FakeBridge、ScriptedLLM 和回环服务；没有读真实 `data_full/tasks`、`gold_root`、`public_tasks/test` 或真实历史结果，没有安装依赖/改环境/建 venv/应用 DORA 补丁。不要将下面的人工命令交给自动任务直接批跑。

W 在仓库 `D:/OneDrive/桌面/比赛/ict/disaster-damage-agent` 执行；L 使用已由管理员按 06 §4 配好的 `/opt/dda/repo` 与 `/opt/dda/repo/.venv/bin/python`（Python 3.11）。若该路径不同，由部署人替换为已存在的绝对解释器路径，不临时用 PATH Python。两个环境依赖应一致，DORA HEAD 固定 `0463254facde24302fa4fef360975f6d1f195eee` 且 clean。

```powershell
# W，每个新终端
Set-Location 'D:/OneDrive/桌面/比赛/ict/disaster-damage-agent'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& 'D:/anaconda3/envs/ict/python.exe' --version
git status --short --branch
git -C third_party/DORA rev-parse HEAD
git -C third_party/DORA status --porcelain
```

```bash
# L，每个新终端；不在 W 执行
cd /opt/dda/repo
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
/opt/dda/repo/.venv/bin/python --version
git status --short --branch
git -C third_party/DORA rev-parse HEAD
git -C third_party/DORA status --porcelain
```

预期 Python 3.11、预定版本且无 DORA 修改；不一致即停下保留输出。真实 paths/gateway/llm/agentarts 配置不提交，凭据只从环境变量或权限 600 的 `/etc/ddagent/env` 进入进程。运行前由人设置 token/key，不在终端回显、报告、截图或聊天中粘贴。`data_public` 只有 images/checkpoints，Agent 和网关不能访问评分任务或 gold。Q005 三处条件例外与 Q007 精确解包保持；没有授权扩大范围。

下文用 `<dev题号>`、`<真实域名>` 等表示部署人填写的真实值；不是可以直接复制的字面参数。失败均保留原 audit，不删 run、不剔除失败题。

## 2. D2：环境、感知与公网通路

W 离线验证与 CPU 对照（使用新的 basetemp；默认约 13 分钟，不并发重复全套）：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest
$env:PYTHONPATH=(Resolve-Path third_party/DORA).Path
$env:DORA_DATA=(Resolve-Path tests/fixtures/mini_dora).Path
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest -m 'dora and not gpu and not realdata and not network'
& 'D:/anaconda3/envs/codex/python.exe' -B -m ruff check src tests
git diff --check
```

预期 pytest 无失败、Ruff/diff 通过。TEMP 沙箱访问失败时使用 workspace 下新建目录及绝对 `--basetemp`/`-o cache_dir=...`，不以 skip 或放宽断言替代。项目命令一律 ict；codex 环境仅 Ruff。真实 doctor 由人执行并保存在私有 artifacts：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent doctor --json > artifacts/doctor_W.json
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent smoke perception --task-id '<dev题号>' --runs 5 --out artifacts/day1_W.json
```

```bash
nvidia-smi
/opt/dda/repo/.venv/bin/python -B -m ddagent doctor --json > artifacts/doctor_L.json
/opt/dda/repo/.venv/bin/python -B -c 'import torch; print(torch.cuda.is_available(), torch.cuda.get_arch_list())'
/opt/dda/repo/.venv/bin/python -B -m ddagent smoke perception --task-id '<dev题号>' --runs 5 --out artifacts/day1_L.json
```

预期 T4/sm_75、五次无 OOM/stub/空信封/缺产物，掩膜尺寸/值域与网格正确、SHA 稳定；峰值显存 <14 GB，推理目标 ≤90s、硬上限 240s。W 原版两小时不满足则按 R-3 由人决定 batch=1 补丁及差异验证，或转 L。不能把缓存命中、CPU 假实现计为 GPU 通过。doctor 不 ok 时对比项目版本/配置/盘空间；不自动重装。

由部署人审阅 service/env/Caddy 模板、回环 host/port、目录权限与磁盘隔离，再安装到 06 指定位置。启动日志 `logging.dir/gateway.log` 为 JSONL，UTC 零点轮转，14 份历史；重复配置不叠 handler。stdout/stderr 同样脱敏，journald 的系统保留策略由管理员另设，不能把应用的 14 天当成 journald 保证。Caddy 模板删除日志中的 request URI/headers/response headers，含证据签名 query 与 Referer；不改实际请求。语法依据 [官方 log 文档](https://caddyserver.com/docs/caddyfile/directives/log)，本机未运行 caddy/systemd 校验。模板使用 `roll_at 00:00`（默认 UTC）、`roll_keep 14`、`roll_keep_for 336h`；部署版本不支持时先升级/选择文档支持方案再启用，不默默移除过滤。Caddy 日志文件参数改变可能需重启而非 reload，按官方说明处理。

```bash
sudo systemd-analyze verify /etc/systemd/system/ddagent-gateway.service
sudo -u caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl daemon-reload
sudo systemctl enable --now ddagent-gateway
sudo systemctl reload caddy
curl --fail http://127.0.0.1:8080/healthz
/opt/dda/repo/.venv/bin/python -B -m ddagent gateway check-public --url 'https://<真实域名>' --config configs/gateway.yaml
```

上述校验命令形状另核对 [Caddy command line](https://caddyserver.com/docs/command-line) 和 [systemd-analyze 官方手册](https://www.freedesktop.org/software/systemd/man/latest/systemd-analyze.html)。它们仍需在 L 上由人实际执行，模板的文档核验不是部署验收。

示例按软件包的 `caddy` 服务用户校验；实际用户不同时一致替换。先确认 `/var/log/caddy` 与日志文件归该用户可写，Caddyfile/证书资源可读，并将域名/上游占位填成实际值或为校验与服务配置相同环境。不要以 root 校验创建 0600 日志后留给普通服务用户打不开。

Caddy 的站点 access logger 与默认 runtime/error logger 分开；模板第一全局块也对 runtime 的请求 URI/头采用同样过滤，并写 UTC/14 份的 `ddagent-runtime.log`，依据 [global log 官方说明](https://caddyserver.com/docs/caddyfile/options#log)。合并到已有 Caddyfile 时只保留一个首部全局块，并核其他已配 logger 不会旁路过滤。人须分别制造正常证据访问及反代失败，检查 access/runtime/journald 的实际输出，不凭模板静态审阅宣称零泄漏。

同一外部网络上的 W 人工复核（环境中只需公共 agent token，不提供 admin token）：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent gateway check-public --url 'https://<真实域名>' --config configs/gateway.yaml --out artifacts/check_public_W.json
```

必须确保配置的 `server.public_base_url` 与目标 URL 为同一 HTTPS host/port。预期退出 0，结果 `checks.tls/health/mcp/admin.ok` 全 true，admin 恰为 403；401/404/200/重定向均失败。命令只给 `/mcp` 发送 agent token，禁自动重定向、ambient proxy/cookie，不用 admin 凭据。TLS 使用系统 CA 与 hostname 校验；失败结果有错误码/同一次握手能取得的链信息，无法取得时明确 unavailable，禁止 `verify=False` 或另建无校验连接。排查 DNS、证书链、受信 CA、到期时间、域名/端口和 Caddy 版本。MCP 多/少/重复工具均失败，重新导出契约与核白名单，不删探测断言。D2 真实 AgentArts 三题、节点超时、Trace 与阶段 1 门槛仍需人工按 §8 完成后签字。

`/healthz` 的 HTTP 200 只表示诊断响应，必须检查 JSON `ok`：每个配置 bridge 服务真实 alive、有效 cache 条目、open 会话数、runs/cache 各盘可读且剩余 ≥20,000,000,000 bytes（十进制 20 GB）。未知/不可读/死亡为 unhealthy；`per_call` 尚未启动服务显示 `not_started/alive=false`，不假定健康。app 启动安全初始化空 cache_root，缺失目录不会虚构统计。默认部署用 persistent。`bridge.warmup: true` 可选启动合成光学预热，状态/耗时写 health/log；不创建正式 Session/缓存，global lock 内运行，恢复原 `.session` 字节/mtime，成功/失败/取消只清本次目录。它不能代替 R-gold 全题感知缓存预热，也不预热 SAR 模型。失败保持 unhealthy，查权重/内存/合成 fixtures，修好后重启；不得将 failed 改写为 succeeded。

## 3. D3：盘点、切分、阶段 1

仅由有权限的评测成员在 W 或 L 的评分进程运行；W 的准确命令如下（L 同一参数、解释器替换为 `/opt/dda/repo/.venv/bin/python`）：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent data build-public-root
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent data inventory
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent data split
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent data public --split dev
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent contracts export --whitelist configs/tool_whitelist.json
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent eval np001
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent eval selftest --task-ids '<dev题1>' '<dev题2>' '<dev题3>'
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent prereg freeze --stage 1
git add configs/preregistration.json configs/event_split.json configs/tool_whitelist.json configs/tool_contracts.json
git commit -m 'Freeze stage 1 selection and seeds'
```

预期 45 事件、白名单完整题覆盖 ≥95%、事件互斥、固定种子、真实三题 sanity 逐指标 1.0；否则停下写 OPEN_QUESTIONS，不能猜事件/占位编号或改留出题。test manifest 只由阶段 1 生成，不执行 `data public --split test`。真实阶段 1 已存在则跳过生成/切分，不覆盖。真实 gold/test 内容不交给 Agent 或 Codex查看。阶段 1 后清单/种子不可变。

## 4. D4：隔离与恢复机制回归

W 重跑必要专项，L 在已建环境上执行同路径/参数：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest tests/integration/test_isolation.py tests/integration/test_exceptions_matrix.py tests/integration/test_security.py tests/integration/test_idempotency_cache.py tests/integration/test_submit_flow.py
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest tests/unit/test_check_public.py tests/unit/test_deploy_health_warmup.py tests/unit/test_deploy_logging.py tests/unit/test_runs_pack.py tests/integration/test_deploy_lifespan.py
```

```bash
/opt/dda/repo/.venv/bin/python -B -m pytest tests/integration/test_isolation.py tests/integration/test_exceptions_matrix.py tests/integration/test_security.py tests/integration/test_idempotency_cache.py tests/integration/test_submit_flow.py
/opt/dda/repo/.venv/bin/python -B -m pytest tests/unit/test_check_public.py tests/unit/test_deploy_health_warmup.py tests/unit/test_deploy_logging.py tests/unit/test_runs_pack.py tests/integration/test_deploy_lifespan.py
```

预期零失败、无串题/未记账成功/旧产物提交；异常原记录保留。W 通过不等于 L 通过；L 必须另留结果。真实 dev 回放 P/Q shadow 必须为零（A 在 replay 中 off）；若非零，保留诊断并修复，不以过滤事件“达标”。

## 5. D5：开发集预热、两题演练、协议版本

先诊断开发题占位符计数，Q004 只能由真实 dev 证据裁定。以下为 L 人工命令：

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent run rgold --split dev --run-id dev-RGOLD-diagnose --diagnose-placeholders
/opt/dda/repo/.venv/bin/python -B -m ddagent run rgold --split dev --run-id dev-RGOLD --warm-cache
```

预期诊断 selected 唯一或 equivalent，回放 completed、warm_cache_complete=true，开发集 shadow gate 通过。unresolved/structural ambiguity/缺缓存时停下，不能自动选编号或把 R-gold 当完美答案。先完成 R-gold 再运行对照组，区分冷启动/热运行/缓存条件。默认 concurrency=1；>1 仅允许当前代码隔离通过、对应完整题集的 R-gold 缓存摘要核验通过且计划显式 ≤4，GPU/global lock 始终串行。可由人用既有 `certify_isolation` 生成绑定当前源码的证据：

```bash
/opt/dda/repo/.venv/bin/python -B -c 'from pathlib import Path; from ddagent.experiments.orchestrator import certify_isolation; certify_isolation(Path.cwd(), Path("artifacts/isolation.json"))'
```

两题 dev 计划另存 `configs/exp_plan_dev2.yaml`，相配的独立 paths 配置 `configs/paths.dev2.yaml` 从既有 paths 复制，只将 event_split 指向新 `configs/event_split.dev2.json`。新 split 从原 split 复制，仅 dev_task_ids 留两道开发题；原文件不改。沿用公开 dev manifest，不能修改已冻结 event_split。完整计划形状如下（gateway_url 按实际回环端口确认）：

```yaml
exp_id: dev2
split: dev
task_list: configs/event_split.dev2.json#dev_task_ids
reps: 1
groups: [G0, G1, G2, G3]
order: {shuffle_tasks_per_rep: true, interleave_groups: true, seed_from_prereg: order_seed}
concurrency: {sessions: 1}
require_cache_warm: true
gateway_url: http://127.0.0.1:8080
references:
  rgold: {enabled: true}
  rref: {enabled: false, reps: 1}
  agentarts_g3: {enabled: false, reps: 1}
infra_retry: {max_reruns: 1}
```

先按这个两题 paths 预热，摘要题集必须精确一致。未完成的 RREF/AA 接口保持 disabled 并列待办；dev 允许 reps=1，test 必须 reps=3，一次演练没有 stable/pass³/F。

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent run rgold --split dev --run-id dev2-RGOLD --warm-cache --paths-config configs/paths.dev2.yaml
/opt/dda/repo/.venv/bin/python -B -m ddagent exp run --plan configs/exp_plan_dev2.yaml --paths-config configs/paths.dev2.yaml --dry-run --only-groups G0,G1,G2,G3
/opt/dda/repo/.venv/bin/python -B -m ddagent exp run --plan configs/exp_plan_dev2.yaml --paths-config configs/paths.dev2.yaml --only-groups G0,G1,G2,G3
```

原 T18 第 7 项要求人在 L 旁确认这次真实链路并打开最终十二节报告，实际命令见 §7；当前仅完成 W 合成机制演练。W 可复现已提交离线演练（新目录防覆盖）：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest tests/integration/test_deploy_rehearsal.py --basetemp 'D:/OneDrive/桌面/比赛/ict/prep/T18_rehearsal_fresh' -o cache_dir='D:/OneDrive/桌面/比赛/ict/prep/T18_rehearsal_cache'
```

它通过编排器注入 ScriptedLLM，经真实回环 MCP/admin 到 FakeBridge；生成新合成评分任务，只在评测端使用，跑 raw/resolved official、strict、report，保留八次会话与 resume 跳过记录。这不是 L 实地演练或真实模型成绩。

正式运行前把代码/计划提交为 clean（真实配置不提交；实验计划需要显式 `git add -f configs/exp_plan_1126.yaml`），再由人首次 `prereg freeze --stage 2`，立即提交。已有阶段 2 的修复严格采用 Q006：旧文件/旧 run 原字节保留，使用新版本；阶段 1 完全沿用，先提交指向新登记的计划及修复代码，然后：

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent prereg freeze --stage 2 --new-version repair1 --parent-preregistration configs/preregistration.json --reason '<具体修复原因>' --supersedes-runs '<旧run-id>'
git add configs/preregistration.repair1.json
git commit -m 'Register repair1 and superseded result relationship'
/opt/dda/repo/.venv/bin/python -B -m ddagent prereg verify --preregistration configs/preregistration.repair1.json
```

预期新文件绑定父 SHA、同一 stage1、旧结果失效/需重跑关系；verify ok。计划 `task_list` 也须 `configs/preregistration.repair1.json#test_task_ids`，并在新阶段 2 前提交。不得覆盖父登记、删除旧成绩或重新抽题。原 Q006 用户决定不因“继续”改变。

## 6. D6：正式实验（仅 L 人工）

以下示例选择 `repair1`；首次登记则将选择统一换成 `configs/preregistration.json`，所有运行/评分保持同一身份。先真实 R-gold 再编排：

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent prereg verify --preregistration configs/preregistration.repair1.json
/opt/dda/repo/.venv/bin/python -B -m ddagent run rgold --split test --run-id exp1126-RGOLD --warm-cache --preregistration configs/preregistration.repair1.json
/opt/dda/repo/.venv/bin/python -B -m ddagent exp run --plan configs/exp_plan_1126.yaml --preregistration configs/preregistration.repair1.json --dry-run --only-groups G0,G1,G2,G3
/opt/dda/repo/.venv/bin/python -B -m ddagent exp run --plan configs/exp_plan_1126.yaml --preregistration configs/preregistration.repair1.json --only-groups G0,G1,G2,G3
```

预期 test 三重复、各题各组交错、保存 expanded plan、注册 SHA/题集一致、缓存摘要 gate 通过。D6 开跑前人工签字。引用组须分别执行并保留 provenance：当前 R-ref 正式 test 因 Q008 拒绝启动；用户尚未选择“如何对齐重试/是否接受差异”，普通“继续”不能替代该裁定，不解除 gate、不改 DORA。解除规则并实现复核之后，才可由人运行 `run rref --split test --exp exp1126 --preregistration ...`。AA-G3 同样等 §8 补完 batch 后再执行，不能把占位 CLI 当成功。主 G 组运行与未完成引用组在报告中明确区分。

恢复沿用原计划/ID/登记，先确认网关已完成启动恢复与 health，再执行：

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent exp run --plan configs/exp_plan_1126.yaml --preregistration configs/preregistration.repair1.json --only-groups G0,G1,G2,G3 --resume
```

只跳过已 closed；open 残留记 infra_aborted，允许一次 a2，旧 a1 保留；a2 再失败计失败。工具/模型内容失败、拒答/OOM 不作为基础设施随意重跑。进程存活但 disk 不足/bridge dead 时先停接新任务、留审计、按诊断恢复，禁止删失败结果换好看的分母。

故障集使用开发事件且每类五道不同题，单列合成，不加主基准分。W 离线确认命令：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent faults run --scenario F04 --groups G1,G2,G3 --n 5 --mode scripted --bridge fake
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent faults run --scenario F04 --groups G1,G2,G3 --n 5 --mode prefilled --bridge fake --continuation scripted
```

逐次把 scenario 换成 F01–F10；真实 continuation llm 与 real bridge 仅人按 T17 报告选五道公开可构造 dev 题后执行，F02/F03 仅操作本次拥有的显式合成副本。未评分的 self_repaired 必须 null，重试成功不等于自修复。

## 7. D7：评测、报告、归档与签字

对本次实际存在的每个 run 做转换与双 variant 官方分；严格报告一次计算 raw/resolved 两套，CLI 的 `--variant` 不改变 strict 的双套输出。以下 Bash 循环均为人工，脚本文件无需新增：

```bash
# 先评测参考，再给主组附加 taxonomy；任何一步失败先处理，不继续循环
/opt/dda/repo/.venv/bin/python -B -m ddagent eval convert --run-id exp1126-RGOLD --split test --preregistration configs/preregistration.repair1.json
/opt/dda/repo/.venv/bin/python -B -m ddagent eval official --run-id exp1126-RGOLD --variant raw --preregistration configs/preregistration.repair1.json
/opt/dda/repo/.venv/bin/python -B -m ddagent eval official --run-id exp1126-RGOLD --variant resolved --preregistration configs/preregistration.repair1.json
/opt/dda/repo/.venv/bin/python -B -m ddagent eval strict --run-id exp1126-RGOLD --preregistration configs/preregistration.repair1.json
for group in G0 G1 G2 G3; do
  for rep in 1 2 3; do
    run="exp1126-${group}-rep${rep}"
    /opt/dda/repo/.venv/bin/python -B -m ddagent eval convert --run-id "$run" --split test --preregistration configs/preregistration.repair1.json || break 2
    /opt/dda/repo/.venv/bin/python -B -m ddagent eval official --run-id "$run" --variant raw --preregistration configs/preregistration.repair1.json || break 2
    /opt/dda/repo/.venv/bin/python -B -m ddagent eval official --run-id "$run" --variant resolved --preregistration configs/preregistration.repair1.json || break 2
    /opt/dda/repo/.venv/bin/python -B -m ddagent eval strict --run-id "$run" --rgold-run-id exp1126-RGOLD --preregistration configs/preregistration.repair1.json || break 2
  done
done
/opt/dda/repo/.venv/bin/python -B -m ddagent exp report --exp exp1126
```

上述先对 RGOLD 评分（source auto），再执行主组循环；否则 taxonomy 所需参考分缺失会失败。dev2 演练同样将 split/test 与 run 前缀改为 `dev`/`dev2`、仅 rep1，传 `--paths-config configs/paths.dev2.yaml`，不传 test 登记；先评测实际 `dev2-RGOLD` 再附加 taxonomy。Windows 评分用完整 ict 路径与完全相同参数；报表命令为：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent exp report --exp dev2 --paths-config configs/paths.dev2.yaml
```

预期 `eval_root/<run>/official_{raw,resolved}.json`、对应 `.provenance.json` 与 `strict.json`、`artifacts/benchmark_<exp>.json/.md`，JSON 先生成、Markdown 从 JSON 渲染。打开十二节逐项核版本/分母/缺题/最终 attempt、raw/resolved、shadow、成本与冷/热/缓存、AA/RREF 缺证据、故障集和附录 provenance。源字节变化或评分身份不一致必须重新转换/评分，不能拷贝旧 score 凑报告。只对量化完备条件自动 PASS/FAIL，定性门槛和缺数据保留 PENDING_MANUAL，D7 全员签字；不从合成分数得真实收益结论。

归档终态 run（closed/aborted/expired/infra_aborted 均保留），输出必须在整个 runs_root 树之外、不能覆盖已有文件：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent runs pack --run-id exp1126-G2-rep1 --out 'D:/dda/backups/exp1126-G2-rep1.tar.gz'
```

```bash
/opt/dda/repo/.venv/bin/python -B -m ddagent runs pack --run-id exp1126-G2-rep1 --out /data/dda/backups/exp1126-G2-rep1.tar.gz
```

默认仅本 run 的记录/runner/证据/叠加图，排原始栅格及 artifacts 的 PNG/JPEG 掩膜；需要时显式 `--include-rasters`。VRT 外部引用、路径逃逸/非法文件名、符号链接/junction/硬链接、秘密配置/密钥、活动会话、源并发变化/已存在输出均拒绝，先停止写入/检查来源；不删除源 run，不随手复制真实 key“修复”。`MANIFEST.json` 覆盖每个打包文件的归档字节 SHA/size、源 SHA、脱敏状态和排除项；校验 tar 普通文件成员集合与清单逐一对应，重新 hash，不要盲目 extractall。文本导出将 session 能力变为 SHA、移除 URL query，已知秘密/Authorization/私钥材料直接拒绝；因此归档是私有审计副本，不作为原样 replay 输入。源文件完全保留。上传 OBS/权限/保留期限由人决定，本轮没有上传。

## 8. AgentArts 人工采样与演示清单

Q001 主模型/端点、Q002 API 样例、Q003 区域/域名、Q004 真实 dev 占位诊断仍待外部证据。先注册公网 MCP，工具白名单一致、非流式调用、记录实测超时。模型与本地配置相同，控制台不能设温度等差异写入报告。当前 probe/batch/trace 均未实现，先用已实现 admin/prompt 手工采样：

```powershell
# W 人工；先确认本机回环 admin、dev题、真实环境变量
$scope = & 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent admin new-session --run-id api-sample-dev --task-id '<dev题号>' --group G3 --split dev | ConvertFrom-Json
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent prompt render --session $scope.session > artifacts/agentarts_user_private.txt
# 人在控制台/API 调试页粘贴私有消息并调用，保存脱敏样例后
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent admin close --session $scope.session --reason done
```

L 人工用相同 admin new-session 与 prompt render 参数，解释器 `/opt/dda/repo/.venv/bin/python`；从私有返回 JSON 取 session，再 close。公网不发送 admin token。消息包含能力 token，文件私有、不提交；样例中的这些能力、真实租户 ID、token/key/签名 query 全部移除，普通响应结构/字段形状保留。`docs/agentarts_api_sample/README.md` 列出 request.json、完整 response.json 或 SSE、notes.md、可选 trace_export.json。

拿到样例后的补完顺序：核 endpoint/method/auth/body 与返回文本/conversation/trace ID → 配真实配置映射 → 实现 probe-message 与 batch（建会话、同一 user、非重发语义、fallback、关闭、resume 与私有响应审计）→ 用真实形状的脱敏样例补 JSON/SSE 回归与三种 MCP 联调（主动提交、文本 fallback、超时/故障）→ 实现 Trace 调用对齐适配 → parity 报告来源核验 → 租户实际验收。当前可配置 JSON/SSE 客户端与离线 parity 已有实现，不意味着这些后续项通过。

演示人逐项签字：

- 打开已发布 demo 网页应用，确认提示词为 demo 版本、gateway.demo.enabled=true，task_ids 仅开发题；不用正式留出题。
- 输入允许的 dev 题号；task_open 创建独立会话，错误题号被拒；同一题各次 session/证据隔离。
- 获得结论及证据页链接；核提交来源、guard 判定、null/reason，不能把拒判补成数值。
- 从外部网络打开证据页，展示掩膜叠加图、损毁连通区域数/按像元估算面积口径、Built with DINOv3 与适用的 OSM 署名及人工复核声明。
- 过期/错误签名/越权文件链接不能访问；页面、浏览器 console、应用/Caddy/journald 日志不含 token/签名 query/API key。
- 记录真实冷/热耗时、节点/单题超时行为、Trace 可导出性；失败留原记录，按 00 阶段门槛与回退方案处理。

只有完成真实 HTTPS/GPU/AgentArts 与 L 人在旁端到端、正式实验/评分/人工签字后，才可另写生产验收结论。本手册及离线全绿不能代替该结论。
