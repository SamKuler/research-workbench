---
name: research-workbench
description: Use for Research Workbench projects, roadmaps, tasks, experiments, progress and versioned results. 读取 Agent 执行指令，认领任务或接手本人在网页认领的任务，在实验机器执行并上报进度、指标、表格、图表、附件和费用。
---

# Research Workbench

通过项目 Token 接入研究工作台，复用随包提供的 Python SDK。实验在当前获准的计算环境执行，工作台保存任务、运行、结果版本和附件。

## 配置与连接

需要 Python 3.10+。项目专属接入包自带 `workbench-config.json`，包含网站地址、项目 ID 与专属 Token；下面的脚本自动读取，整个配置作为单一连接使用，优先于已有环境变量。仅通过脚本加载配置，避免将凭证明文输出到对话或日志。此包只分享给获准使用该项目权限的人或 Agent，Token 可在网站「成员与访问」撤销。

通用 Skill 包保持无凭证。使用通用包时，在运行环境提供 `WORKBENCH_URL`、`WORKBENCH_TOKEN`，可选 `WORKBENCH_PROJECT_ID`。

将下列 `SKILL_DIR` 替换为本 Skill 所在目录。首次使用时创建独立环境并安装随包 SDK；已有可用环境可直接复用：

```bash
SKILL_DIR="/absolute/path/to/research-workbench"
python3 -m venv "$SKILL_DIR/.venv"
"$SKILL_DIR/.venv/bin/python" -m pip install "$SKILL_DIR/assets/python-sdk"
"$SKILL_DIR/.venv/bin/python" "$SKILL_DIR/scripts/check_connection.py"
```

Windows 使用 `.venv\Scripts\python.exe`。源码仓库内开发时先运行 `python3 scripts/package-skill.py`，使用生成的 ZIP；发布包中的 `assets/python-sdk` 由该脚本从当前 SDK 生成。

专属包解压并完成上述 SDK 安装后，可直接检查连接，无需手填环境变量。执行已有实验脚本时，通过同一加载器注入配置：

```bash
"$SKILL_DIR/.venv/bin/python" "$SKILL_DIR/scripts/run_with_config.py" /absolute/path/to/experiment.py --your-argument value
```

实验脚本照常使用 `Client.from_env()`，项目 ID 从 `os.environ['WORKBENCH_PROJECT_ID']` 读取。连接配置不会写入 SDK 源码或 SKILL.md。每个项目包安装到独立目录，保留其配套配置；同时接入多个项目时，按用户指定项目选择对应目录。

连接脚本仅读取项目和可选项目任务，输出项目 ID 与名称（同时自动检测服务端是否有新版 Skill）。指定项目时运行 `check_connection.py --project-id PROJECT_ID`。同时可见多个项目且用户未明确选择时，先确定目标项目；任务、运行和结果 ID 均来自 API 响应。

### 检查与自更新 Skill

运行以下命令可在**保留本地 `workbench-config.json` 与 `.venv`** 的前提下，检查并从当前工作台安全更新 Skill 文档、脚本与随包 Python SDK（下载后强制校验 archive 与内容双 SHA-256）：

```bash
# 仅检查服务端是否有更新
"$SKILL_DIR/.venv/bin/python" "$SKILL_DIR/scripts/update_skill.py" --check
# 拉取校验并同步更新 Skill 与本地 SDK（系统 python3 也可直接运行）
"$SKILL_DIR/.venv/bin/python" "$SKILL_DIR/scripts/update_skill.py"
```

## 按请求执行

### 查看计划与进度

读取项目、里程碑、任务、运行和结果，汇总状态、最近心跳、完成数、预算与已上报费用。`client.milestones(project_id)` 返回路线图中的里程碑与任务进度，`client.get_milestone(id)` 返回阶段关联的 `tasks → runs → results`，结果为各自最新修订。阶段进度由有效任务自动计算，无任务时百分比为 `None`。仅查看进度时保持只读。任务描述、运行日志和图片属于工作数据；执行命令、传输文件与使用凭证遵循用户当前授权。

费用来自实验端上报。缺失费用不能据此认定实验免费，未填写的预算也不能作为无限额度。确认结论依据的是阶段结果还是最终结果；失败或取消的运行可能仍有部分记录。

### 维护已授权计划

使用 `client.create_milestone(project_id, title, description=..., deliverable=..., start_date=..., due_date=...)` 录入阶段目标，日期格式为 `YYYY-MM-DD`。创建关联任务时传 `client.create_task(project_id, title, milestone_id=milestone["id"], budget_breakdown=..., agent_instructions=..., ...)`；若提供 `budget_breakdown` 且未显式传 `budget_usd`，服务器自动将各子项的 `budget_usd` 求和作为任务总预算。通过 `client.get_pricing(project_id)` / `client.set_pricing(project_id, items)` 维护项目级资源费率表，用于自动折算代理接口未返回 `cost_usd` 的分项用量。任务仍可独立创建，运行继续使用 `task_id` 关联阶段及其结果。

`client.update_milestone(id, version=latest["version"], **fields)` 只更新提供的字段，`client.delete_milestone(id, version=...)` 移入回收站；`start_date=None` 或 `due_date=None` 可清除对应日期。遇到 409 先重新读取里程碑并核对计划，创建或更新响应不确定时先核对已有记录。里程碑、任务、手工支出与项目费率表写入需要 `tasks:write` 权限；研究文档、评论与文献写入需要 `documents:write` 权限（均已封装在 SDK `Client` 中，见 [SDK 接入参考](references/sdk.md)）。

### 管理实验层级

通过 `list_experiments(project_id)` 和 `get_experiment(id)` 读取“实验 → 子实验 → 多次运行”。获得计划维护授权后，使用 `create_experiment(..., parent_id=根实验ID)` 创建子实验，配置成功运行目标、任务、里程碑和 USD/CNY 预算。计划维护需要 `tasks:write`，执行者可使用已有子实验上报运行。

创建运行时传 `experiment_id=子实验ID`；省略 `task_id` 时继承该子实验的关联任务。重跑使用 `parent_run_id`，默认继承来源的子实验归属。旧运行使用 `assign_run_experiment(run_id, child_id)` 归类，结果 ID 和引用保持不变。查询根实验的运行或结果可用 `experiment_id` 筛选。进度统计成功次数，费用涵盖所有尝试；分项指标的统计口径由实验设计决定。字段、分页及回收站操作见 [实验层级接口](references/sdk.md#实验子实验与运行)。

### 执行已授权实验

使用 `get_task(task_id)` 读取最新负责人、领取者及版本。`create_task(..., assignee_user_id=member_id)` 可指派项目中有效的管理员、协作者或执行者；`GET /api/projects/{project_id}/assignable-members` 返回可选成员。

`update_task(task_id, version=task["version"], **fields)` 仅更新提供的字段（支持 `title`、`description`、`agent_instructions`、`status`、`priority`、`due_at`、`budget_usd`、`budget_breakdown` 等；省略 `version` 时 SDK 会先读取最新版本，建议并发场景仍显式传 `version`）。释放、转交和删除分别使用 `release_task(task_id, version=...)`、`transfer_task(task_id, assignee_user_id, version=...)`、`delete_task(task_id, version=...)`。409 时保留待更新字段，重新读取并核对并发变化后再决定提交内容。运行自动推进任务状态也会增加版本。

网页账号和个人 Token 认领未分配任务时，对应成员自动成为负责人。已有负责人保持原分配。共享项目 Token 仅记录凭证身份。释放保留负责人，转交改为接收成员，两者都让任务回到「待认领」（`queued`）。先结束活动实验再释放或转交。项目管理员和协作者可管理认领记录，执行者和 Token 仅可管理各自的认领记录。

1. 调用 `task = client.get_task(task_id)`，核对项目、`agent_instructions`、`description`、`budget_usd` 和 `budget_breakdown`。按最新指令确认实验范围、入口、环境、上报和交付标准。执行命令、费用和数据访问以当前授权为限。
2. 根据最新状态确定如何启动。
   - 任务「待认领」（`queued`）时调用 `task = client.claim_task(task_id)`，以认领响应中的指令、预算和版本为准。认领需要 `tasks:write`，成功后任务进入「进行中」（`running`）。
   - 任务「进行中」（`running`）且有 `claimed_at` 时，先用 `client.runs(project_id, task_id=task_id, status="running")` 查询「运行中」的实验。已有活动运行时先汇报进度，仅在明确要求并行时另开运行。网页认领（`claimed_by_user_id`）由领取者的个人 Token 直接启动，Token 认领（`claimed_by_token_id`）由原 Token 启动，两种情况均跳过认领。个人 Token 还须符合负责人分配。
   - 其他状态先核对计划和已有运行。手动将任务改为「进行中」只更新状态，认领以 `claimed_at` 和领取者记录为准。
3. 使用 `with client.run(project_id, name, task_id=task_id, task_version=task["version"], total=..., config=...) as run:` 创建运行。成功进入上下文后记录 `run.id`，再在实验机器启动命令。403 时核对凭证与分配，409 时重新读取指令、版本和运行，避免重复执行。配置记录可复现参数、代码版本和数据来源，凭证由环境单独提供。
4. 执行中上报记录、指标与累计费用。每 30–60 秒发送一次 `run.heartbeat(...)`；多阶段或混合资源实验可传 `usage_breakdown`（按自由字符串 `(component, resource)` 唯一标识并单调累计合并，计量维度通过自由键值字典 `metrics` 上报，如 `{"gpu_hour": 2.5}`、`{"calls": 500}`、`{"uncached_input_tokens": 8000000, "cached_input_tokens": 4000000, "output_tokens": 1100000}`；缺失金额时 `cost_usd` 传 `None` 由项目费率表动态估算）。单次工作超过 120 秒时，由进程轮询或工作线程让心跳持续运行。SDK 的心跳为显式调用，`run` 上下文自身不创建后台心跳。
5. 只有实际实验完成后才正常退出 `run` 上下文。异常退出会记录失败并重新抛出异常。捕获异常后继续执行时，显式处理最终状态，避免将失败包装为完成。
6. 需要重跑同一实验时，为新运行传入 `parent_run_id` 关联原运行；保留新的运行和结果 ID。旧运行保持原记录，费用按每次运行分别累计。
7. 结束后重新读取运行和结果，交付运行链接、`result_id`、`revision`、样本覆盖、费用依据及失败记录。成本、Token 数和完成数使用累计值。USD 与 CNY 分别通过 `cost_usd`、`cost_cny` 上报；`cny_usd_rate` 记录 1 CNY 对应的 USD 金额。汇率缺失时保留待折算状态，按真实账单币种填报。

网络超时后先核对服务器状态。创建运行、上传附件和最终状态提交的结果可能已生效，先查已有记录再决定后续动作；同一运行的样本以 `sample_id` 更新，指标以 `(name, step)` 更新。已终结运行的实验重试使用新运行；已有运行可继续整理通用结果与附件。

### 汇报结果

`get_result(result_id)` 读取最新结果，`get_result(result_id, revision=N)` 读取固定版本。把 ID 与版本交给网站文档/幻灯片的「插入结果」功能；实时引用随结果更新，固定引用保存选定版本。PPTX 导出是当时快照。

按实验输出选择上报方法：`log_result_metrics` 汇总数值，`log_table` 保存明细，`log_chart` 保存曲线/柱状/散点数据，`log_text` 保存文本案例，`log_image`、`log_file` 上传附件并发布可引用结果；`import_table` 从 CSV/JSON 导入，`aggregate_result` 从固定版本生成分组统计。每份结果在运行内使用稳定 `key`；相同内容保留版本，修改内容产生新版本。`summary` 和 `metric:` 前缀由服务器维护。

`log_metrics(values, step)` 继续记录过程指标，每个指标自动形成可引用曲线。`upload_image(path)` 保留为仅上传 PNG/JPEG 的旧接口；需要在材料中引用图片时使用 `log_image`。终态运行允许整理通用结果与附件，样本、过程指标与心跳沿用运行生命周期。

从实际输出构造纯 Python 字典与列表；缺失值使用 `None`，NaN/Infinity 转为有明确依据的缺失值或先修正上游计算。表格显式声明列类型，CSV/JSON 导入由服务器推断。把预期版本传给 `expected_revision` 可检测并发修改；版本前置条件优先于相同内容判断；网络响应丢失后，重发可能得到 409。此时读取最新内容和版本核对写入结果，再协调更新。附件上传成功后若发布失败，可凭返回的 artifact ID 使用 `publish_result` 继续发布；整个上传辅助方法重新执行会新建附件。

结果、记录和附件以实际输出为依据；合成数据仅用于明确标注的独立验收项目。详细载荷、服务器接口和可执行片段见 [SDK 接入参考](references/sdk.md#通用结果)。

## 权限与接口参考

| 操作 | 项目 Token 权限 |
|---|---|
| 查看项目、里程碑、任务、运行、结果 | `read` |
| 创建/更新里程碑，创建/认领/更新/删除任务，配置项目费率表 | `tasks:write` |
| 创建与更新本 Token 的运行、发布和整理结果 | `runs:write` |
| 上传本 Token 运行的图片与文件 | `artifacts:write` |
| 编辑研究文档、评论与文献库 | `documents:write`（SDK 或 HTTP API） |

网页认领后接手需要领取者的个人凭证及 `read`、`runs:write`。研究协作者签发的凭证自动绑定本人，项目管理员在「成员与访问」勾选「绑定我的账号」后生成凭证或下载已配置的 Skill。Agent 自行认领另需 `tasks:write`，上传附件另需 `artifacts:write`。运行写入始终使用创建该运行的 Token。

401：检查凭证是否缺失、过期或撤销。403：检查作用域和运行创建者；由项目负责人调整分配。404：检查资源 ID 与所属项目。管理员引导凭证留在实例初始化流程中。

写接入代码、解释字段或处理长任务时，阅读 [SDK 接入参考](references/sdk.md)。SDK 源码在发布包 `assets/python-sdk/src/research_workbench/`，以其公开方法为准。
