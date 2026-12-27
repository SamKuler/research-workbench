# Research Workbench Python SDK

项目管理员和研究协作者可在“成员与访问”签发 Token 或下载已配置的 Skill。协作者的个人实验凭证绑定其账号和项目；降权后权限随之收紧，移出项目或停用账号会永久撤销。收到 401/403 时应核对当前凭证与角色，恢复账号后使用新签发的凭证。Token 仍只可更新由自身创建的运行。

支持 Python 3.10 及以上。在仓库根目录安装。

```bash
pip install ./python-sdk
export WORKBENCH_URL=http://127.0.0.1:8765
read -rs WORKBENCH_TOKEN
export WORKBENCH_TOKEN
```

输入对应项目的 API token。运行与上报需要 `runs:write`，读取项目、任务与结果需要 `read`，创建和认领任务需要 `tasks:write`，上传图片或文件需要 `artifacts:write`。项目 token 的运行写权限仅覆盖该 token 创建的运行。

```python
from research_workbench import Client

with Client.from_env() as client:
    project = client.projects()[0]
    with client.run(project["id"], "检测实验", total=1) as run:
        run.heartbeat(stage="评估")
        run.log_records([{"sample_id": "case-1", "y_true": True, "y_pred": True, "score": 0.9}])
        run.log_metrics({"coverage": 1.0}, step=1)
```

运行上下文正常退出时标记完成，异常退出时记录失败并继续抛出原异常。通过 `run.heartbeat()` 显式更新心跳，长计算阶段可定期调用。费用、输入 token 和输出 token 均传入累计值。记录以 `sample_id` 覆盖，指标以名称和 step 覆盖。记录、指标和心跳遇暂时性传输错误或 HTTP 502、503、504 时最多重试两次。创建运行、上传附件、导入、聚合和提交最终状态各发送一次。稳定 key 的结果发布遇相同暂时性故障时至多重试两次，409 版本冲突直接返回。若最终状态请求未得到确认，可从页面或读取运行列表查看服务端状态。

`client.results(project_id)` 读取当前结果列表。保存结果的 `id` 和 `revision`，再调用 `client.get_result(result_id, revision=revision)` 可重读固定版本。省略 `revision` 会读取最新版本。

## 路线图与里程碑

`client.milestones(project_id)` 读取项目里程碑及任务进度。`client.get_milestone(milestone_id)` 返回该阶段的任务，每个任务包含 `runs`，每次运行包含最新修订的 `results`。读取需要 `read` 权限；仅查看计划和进度时使用这两个方法。

创建、更新里程碑和创建关联任务需要 `tasks:write`。以下示例用于已授权的计划录入：

```python
milestone = client.create_milestone(
    project_id, "完成验证", deliverable="验证结果表",
    start_date="2027-01-04", due_date="2027-01-15",
)
task = client.create_task(
    project_id, "执行验证实验", milestone_id=milestone["id"], status="queued",
)
```

执行该任务时使用 `client.run(project_id, name, task_id=task["id"])`，上报结果沿运行关联回任务和里程碑。

里程碑日期使用 `YYYY-MM-DD`，任务的 `due_at` 沿用带时区的 ISO 时间。`milestone_id` 可选，已有未归属任务保持原用法。阶段进度由有效任务状态自动汇总；无任务时 `progress.percent` 为 `None`。

`client.update_milestone(milestone_id, version=milestone["version"], due_date=None)` 清除截止日期。可更新 `title`、`description`、`deliverable`、`start_date` 和 `due_date`；省略的字段保持原值。409 表示版本已变化，先调用 `get_milestone()` 核对最新计划，再决定如何更新。创建与更新均发送一次，网络结果不确定时先读取服务端状态。

## 任务协作、子项预算与 Agent 指令

`create_task(..., assignee_user_id=member_id, budget_breakdown=..., agent_instructions=...)` 支持指定负责人、按自由字符串 `(component, resource)` 拆分预算子项以及填写面向 Agent 的详细实验/交付说明（`agent_instructions`）。若提供 `budget_breakdown` 且未显式指定 `budget_usd`，服务端自动汇总子项美元预算。

```python
task = client.get_task(task_id)
task = client.update_task(
    task_id,
    version=task["version"],  # 省略 version 时 SDK 自动读取最新版本
    budget_breakdown=[{"component": "execution", "resource": "deepseek-flash", "budget_usd": 55.0}],
    agent_instructions="## 运行命令\npython run_eval.py",
)
claimed = client.claim_task(task_id)  # queued → running
released = client.release_task(task_id, version=claimed["version"])
```

## 分项用量与项目费率表

`run.heartbeat(..., usage_breakdown=...)` 支持按自由标签 `(component, resource)` 与自由计量字典 `metrics`（如 `{"gpu_hour": 2.5}`、`{"calls": 500}`、`{"uncached_input_tokens": 8000000, "output_tokens": 1100000}`）单调累计上报。代理接口未返回金额时保持 `cost_usd=None`，服务端结合 `client.get_pricing(project_id)` / `client.set_pricing(project_id, items)` 维护的项目费率表（`{"resource": "...", "rates": [{"metric": "...", "unit_size": ..., "usd_per_unit": ...}]}`）动态折算估算费用并保留原始 `null`。

## 完整数据 CRUD 封装

`Client` 同时封装了项目与概览（`get_project` / `update_project`（需 `project:manage`） / `overview` / `assignable_members` / `search` / `pins`）、里程碑（含 `delete_milestone`）、预算与手工支出（`budget` / `expenses` / `create_expense` / `update_expense` / `delete_expense`）、运行查询与汇率补录（`get_run` / `related_runs` / `run_records` / `run_metrics` / `update_run_rate`）、研究文档与评论（`documents` / `create_document` / `update_document` / `rename_document` / `archive_document` / `restore_document` / `delete_document` / `document_comments` / `create_comment` / `update_comment` / `delete_comment`）、文献库（`references` / `create_reference` / `update_reference` / `delete_reference` / `export_references`）、回收站（`trash` / `restore_trash` / `purge_trash`（需 `project:manage`））、附件读取（`artifacts` / `download_artifact`）以及 Skill 版本检查（`skill_version`）。

## 任务协作补充说明

认领在同一事务中记录实际账号（`claimed_by_user_id`）或凭证（`claimed_by_token_id`）、领取时间（`claimed_at`）和任务版本。任务尚未分配时，负责人（`assignee_user_id`）自动填入领取账号或个人凭证绑定的成员（`claimed_by_member_user_id`）。共享项目凭证保留原分配。

执行前用 `client.get_task(task_id)` 核对 `agent_instructions`、预算和状态。调用 `task = client.claim_task(task_id)` 后，任务从「待认领」（`queued`）变成「进行中」（`running`），以返回的最新指令为准。网页已认领的任务由领取者的个人 Token 直接启动，具备 `read` 和 `runs:write` 即可。Token 认领的任务由原 Token 启动。先通过 `client.runs(project_id, task_id=task_id, status="running")` 核实是否已有「运行中」的实验。

将核对过的版本传入 `client.run(project_id, name, task_id=task_id, task_version=task["version"])`。任务在启动前被修改或已有其他启动请求推进版本时，进入上下文会抛出 HTTP 409。重新核对任务和运行后再决定是否启动。省略 `task_version` 时沿用原有的运行创建流程。

`update_task(..., version=...)`、`release_task(..., version=...)`、`transfer_task(task_id, assignee_user_id, version=...)` 和 `delete_task(..., version=...)` 使用最近读取的版本。任务编辑、领取和实验状态推进都会递增版本；重复保存相同字段保持版本。409 时保留待更新字段，重新读取并核对冲突后再提交。SDK 直接返回冲突，版本合并由调用方决定。

项目管理员和协作者可释放或转交已领取任务。实验执行者及 Token 只可管理自身的领取记录，Token 以具体凭证区分归属。释放保留负责人，转交将负责人改为接收成员，两者都会清除领取记录并回到「待认领」（`queued`）。存在运行中的实验时，先结束或取消实验再释放、转交、修改状态或负责人、移入回收站。个人 Token 遵循负责人约束，共享项目 Token 可跨成员认领任务。

## 运行示例

```bash
python examples/demo_experiment.py --project-id PROJECT_ID --count 20 --delay 1
python examples/general_results.py --project-id PROJECT_ID
```

合成样例每秒上报一条固定模式的记录，并模拟费用与 token 用量。可传入 `--task-id` 关联任务。

## 重跑与双币费用

`client.run(project_id, name, parent_run_id=previous_run_id)` 创建独立运行并关联来源；省略 task_id 时继承来源任务。旧运行和旧结果保持可读。

`run.heartbeat(cost_usd=美元累计金额, cost_cny=人民币累计金额, cny_usd_rate=记录的汇率)` 分别上报原币费用；汇率表示 1 CNY 等于多少 USD。可只传使用的币种。缺失汇率的人民币费用保留原币并标记待折算，汇总范围会明确提示。

## 通用结果

同一运行可发布多份可版本化结果。以下接口接受实验脚本提供的普通 Python 字典和列表；数值必须有限，缺失值为 `None`。

```python
with client.run(project_id, "评估", config=experiment_config) as run:
    metrics = run.log_result_metrics("evaluation", "评估汇总", measured_metrics)
    table = run.log_table("samples", "样本结果", measured_rows, columns=[
        {"key": "variant", "type": "string"},
        {"key": "score", "type": "number"},
    ])
    chart = run.log_chart("curve", "迭代曲线", measured_series,
                         x_label="迭代", y_label="得分")
    note = run.log_text("analysis", "分析", analysis_markdown, format="markdown")
    image = run.log_image("plot", "结果图", image_path)
    file = run.log_file("raw", "原始输出", output_path)
    imported = run.import_table("imported", "导入数据", csv_or_json_path)

fixed = client.get_result(table["id"], revision=table["revision"])
versions = client.revisions(table["id"])
page = client.list_results(project_id, run_id=run.id, kind="table", limit=50, offset=0)
```

`run.publish_result(key, title, kind, payload, metadata=None, expected_revision=None)` 是统一入口，最后两项使用关键字参数。key 在运行内稳定；相同内容保留修订，更新同 key 保持 ID 并产生新 revision，kind 保持固定。`expected_revision=0` 要求新建；传入当前 revision 可检测并发更新。自动 key `summary` 和 `metric:` 前缀由服务器管理。`log_metrics(values, step)` 保留既有过程指标行为，并自动生成每个指标的曲线结果。

便利方法接受关键字 `metadata`、`expected_revision`；图片与文件另支持 `caption`。`log_result_metrics` 支持 `units` 和 `directions`；`log_chart` 支持 `chart_type='line'|'bar'|'scatter'`，series 形如 `[{"name": "方案A", "points": [{"x": 0, "y": 0.5}]}]`。缺失 y 使用 `None` 保留曲线间断。表格 columns 必填，type 为 `number/string/boolean`，每行字典使用列 key。CSV/JSON 导入调用服务端推断类型；普通文件上传上限 50 MiB，PNG/JPEG 为 20 MiB、3,200 万像素。

`run.aggregate_result(source_id, revision=N, key="grouped", title="分组统计", group_by=["variant"], aggregations=[{"column": "score", "op": "mean", "as": "mean"}])` 从固定表格修订生成源运行中的新表格。支持 count、mean、std、min、max、sum、median、rate、ci95_low、ci95_high。count 统计非缺失项，std 为样本标准差，CI95 使用 Student-t；std/CI 样本少于 2 时为 null。添加 count 列可同时展示有效样本数。

运行完成后，已有 Run 对象仍可发布、导入、聚合结果并上传附件。心跳、样本和过程指标保持原有生命周期。`upload_image` 保留旧接口；`upload_file` 只上传附件，返回 ID 可交给 `publish_result`。`log_image/log_file` 先上传再发布；重新调用整个方法会创建新附件，网络故障时先核对服务器。SDK 返回结果为普通字典。列表默认省略 payload，`include_payload=True` 可包含内容。

详细 payload 与 HTTP API 见 [产品 Skill 接入参考](../skills/research-workbench/references/sdk.md#通用结果)。

```bash
python examples/general_results.py --project-id PROJECT_ID --output /tmp/general-results.json
```

此示例向配置的工作台发布明确标注的合成结果，覆盖分类记录、数学分数、五轮曲线、分组统计、文本、PNG、CSV、JSON 和 PDF。它验证终态补充、固定版本与最新版本差异、相同内容幂等、版本列表与结果分页，输出可供网页验收使用的结果 ID。示例本身没有模型调用或付费实验。

显式 `expected_revision` 的版本前置条件优先于相同内容判断。若服务器已经写入、响应在网络中丢失，SDK 重发同一 CAS 请求可能得到 409；此时读取最新内容和版本核对写入结果，再决定后续更新。省略版本前置条件的相同内容发布可直接幂等重试。

运行终结会保存最终状态的结果修订。终态补写已有结果前，重新读取当前 revision 作为 CAS 前置条件；已保存的固定版本继续可读。

## 实验、子实验与运行

项目的“实验”按两层组织研究条件：根实验汇总目标，子实验保存具体条件，每次执行创建独立运行。子实验可设置成功运行目标、USD/CNY 预算、截止时间、关联任务和里程碑。配置作为实验计划保存，执行时由脚本明确传入运行配置。

```python
with Client.from_env() as client:
    experiment = client.create_experiment(project_id, "方法对比")
    condition = client.create_experiment(
        project_id, "条件 A", parent_id=experiment["id"],
        target_runs=3, config={"method": "A"}, budget_usd=10,
    )
    for seed in range(3):
        with client.run(
            project_id, f"条件 A / seed={seed}",
            experiment_id=condition["id"],
            config={**condition["config"], "seed": seed},
        ) as run:
            # 在此执行实际实验，使用 run 上报其进度与产物。
            execute_experiment(run)
    summary = client.get_experiment(experiment["id"])["summary"]
```

`list_experiments(project_id)` 返回根实验和子实验的扁平列表，每项带 `summary`；`get_experiment(id)` 还返回直接子实验 `children`。运行分页用 `runs(project_id, experiment_id=id, limit=50, offset=0)`，结果分页用 `list_results(project_id, experiment_id=id)`。根实验筛选覆盖其子实验的运行和结果。

`update_experiment(id, version=current["version"], **fields)` 更新提供的字段；日期、预算和关联可用 `None` 清空。父级与所属项目在创建时确定。管理实验需要 `tasks:write`；运行上报沿用 `runs:write` 和创建者限制。

`run(..., experiment_id=子实验ID)` 创建归属于子实验的运行。省略 `task_id` 时采用子实验的关联任务；任务分配、认领及执行权限仍按现有规则校验。重跑传 `parent_run_id` 并省略 `experiment_id` 时继承来源归属。显式传 `experiment_id=None` 创建未归属运行。历史运行可用 `assign_run_experiment(run_id, child_id)` 调整归属，传 `None` 清空；任务、结果 ID 和固定修订引用保持原值。

进度按各子实验达到的成功运行数和目标计算，单个子实验超出目标的重复运行仅增加运行统计。所有尝试均计入费用，包括失败、重跑和回收站子实验的运行。USD/CNY 分别保留，缺少人民币汇率时 `total_cost_usd` 为 `None`；`unreported_runs` 提示缺失账单，`estimated_cost_usd` 标明估算部分。实验预算用于该实验范围的核对，与项目及任务预算分别展示。

`delete_experiment(id, version=...)` 移入回收站；删除根实验前需先移入其活跃子实验。通过 `restore_trash("experiment", id, deleted_at=...)` 恢复，先恢复父实验再恢复子实验。永久删除子实验会解除运行归属，运行与结果继续保留。永久删除根实验前需处理其全部子实验。
