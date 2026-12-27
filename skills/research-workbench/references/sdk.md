# SDK 接入参考

## 读取

```python
import os
from research_workbench import Client

project_id = os.environ['WORKBENCH_PROJECT_ID']
with Client.from_env() as client:
    tasks = client.tasks(project_id)
    runs = client.runs(project_id)
    results = client.results(project_id)
```

项目专属包使用 `scripts/run_with_config.py` 启动此类脚本，自动注入配套配置。通用包中 `WORKBENCH_PROJECT_ID` 是接入程序自己的参数。`Client.from_env()` 只读取 `WORKBENCH_URL`、`WORKBENCH_TOKEN`。`Client` 可接收网站根地址或带 `/api` 的地址，公开方法有：

- `projects()`、`get_project(project_id)`、`update_project(project_id, name=..., description=..., budget_usd=..., external_links=...)`（需要管理员或项目所有者 `project:manage` 权限，项目 API Token 会返回 403）、`overview(project_id)`、`assignable_members(project_id)`、`search(project_id, query, kind=None, limit=20, offset=0)`、`pins(project_id, include_details=False)`、`skill_version()`。
- `milestones(project_id)`、`get_milestone(milestone_id)`、`create_milestone(...)`、`update_milestone(milestone_id, version=None, **fields)`、`delete_milestone(milestone_id, version=None)`。
- `tasks(project_id)`、`create_task(project_id, title, description='', agent_instructions=None, status='todo', priority='p1', due_at=None, budget_usd=None, budget_breakdown=None, milestone_id=None, assignee_user_id=None)`；截止时间使用含时区的 ISO 8601，负责人为可执行任务的有效项目成员。`agent_instructions` 用于给 Agent 提供实验详细要求、命令与交付标准；`budget_breakdown` 为全自由计量子项列表（`{"component": "...", "resource": "...", "limits": {"<任意指标名>": 上限}, "budget_usd": ...}`），省略 `budget_usd` 时由服务器自动汇总子项美元预算。
- `get_task(task_id)` 读取任务详情与版本；`update_task(task_id, version=None, title=..., description=..., agent_instructions=..., status=..., priority=..., due_at=..., budget_usd=..., budget_breakdown=..., **fields)` 更新指定字段（省略 `version` 时自动先读最新版本号；显式传 `version` 保留乐观锁冲突检测）。
- `claim_task(task_id)` 将任务从「待认领」（`queued`）改为「进行中」（`running`）并返回最新详情。负责人为空时自动填入账号或个人 Token 对应的成员。共享项目 Token 保留原分配。`release_task(task_id, version=...)` 释放认领并保留负责人，`transfer_task(task_id, assignee_user_id, version=...)` 转交并等待对方认领。活动实验须先结束或取消。
- `delete_task(task_id, version=None)` 将任务移入回收站（省略 `version` 时自动读取最新版本号）。运行推进状态也会递增任务版本，后续写入建议显式传最新版本号。
- `get_pricing(project_id)` / `set_pricing(project_id, items)`：读取或全量设置项目资源费率表，每项格式为 `{"resource": "...", "rates": [{"metric": "<任意指标名>", "unit_size": 计价基数, "usd_per_unit": 单价USD}]}`，按匹配 `resource` 与 `metric` 自动折算 `cost_usd=None` 的运行子项用量。
- `budget(project_id)`、`expenses(project_id=None)`、`create_expense(project_id, title, amount, date, category='other', currency='USD', usd_rate=None, note='')`、`update_expense(expense_id, version=..., ...)`、`delete_expense(expense_id, version=...)`：读取预算双维度汇总与维护手工支出。
- `runs(project_id, task_id=None, status=None, search=None, limit=None, offset=None)`、`get_run(run_id)`、`related_runs(run_id, limit=100, offset=0)`、`run_records(run_id)`、`run_metrics(run_id)`、`update_run_rate(run_id, cny_usd_rate)`。
- `documents(project_id=None, kind=None, include_archived=False, include_content=False, limit=None, offset=0)`、`get_document(document_id)`、`create_document(project_id, title, kind='doc', content=...)`、`update_document(document_id, content, title=..., version=None)`、`rename_document(document_id, title, version=None)`、`archive_document(document_id, archived=True, version=None)`、`delete_document(document_id, version=None)`、`document_versions(document_id)`、`restore_document(document_id, source_version, version=None)`。
- `document_comments(document_id, include_resolved=True)`、`create_comment(document_id, body, document_version=None, parent_id=None, anchor=None)`、`update_comment(document_id, comment_id, version=..., body=..., resolved=...)`、`delete_comment(document_id, comment_id, version=...)`。
- `references(project_id=None)`、`get_reference(reference_id)`、`create_reference(...)`、`update_reference(reference_id, version=None, ...)`、`delete_reference(reference_id, version=None)`、`export_references(project_id, format='bibtex', ids=None)`。
- `trash(project_id)`、`restore_trash(kind, resource_id, deleted_at=...)`、`purge_trash(kind, resource_id, deleted_at=...)`（永久清理需 `project:manage` 权限，项目 API Token 会返回 403）、`artifacts(project_id=None, run_id=None)`、`download_artifact(artifact_id)`。
- `results(project_id)`、`get_result(result_id, revision=None)`、`list_results(...)`、`revisions(result_id, limit=100, offset=0)`。
- `run(project_id, name, total=0, config=None, task_id=None, parent_run_id=None, *, experiment_id=..., task_version=None)` 返回运行上下文。`task_version` 指定已核对的任务版本。服务端在创建运行的事务中校验，版本变化时返回 409。

## 将现有评测接入运行

先用 `client.get_task(task_id)` 读取并核对执行指令和预算。任务的 `running` 表示「进行中」，实验的 `running` 表示「运行中」。判断实验是否已经启动时，查看关联运行和心跳。下例中的 `reviewed_task` 是核对时的完整任务，`cases`、`evaluate_case` 和 `experiment_config` 来自实验程序。使用稳定的数据集 ID 标识样本。

```python
from concurrent.futures import ThreadPoolExecutor, wait
from research_workbench import Client

with Client.from_env() as client:
    task = reviewed_task
    project_id, task_id = task['project_id'], task['id']
    if task['status'] == 'queued':
        task = client.claim_task(task_id)
        if task['version'] != reviewed_task['version'] + 1:
            raise RuntimeError('认领前任务发生变化，请核对最新指令和预算')
    elif task['status'] == 'running' and task['claimed_at']:
        if client.runs(project_id, task_id=task_id, status='running'):
            raise RuntimeError('已有活动运行，请核对实验进度')
    else:
        raise RuntimeError('请核对任务分配和现有运行状态')
    with client.run(project_id, experiment_name, total=len(cases),
                    config=experiment_config, task_id=task_id, task_version=task['version']) as run:
        print(f'run_id={run.id}', flush=True)
        run.heartbeat(stage='评测中', completed=0)
        spent, input_tokens, output_tokens = 0.0, 0, 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            for index, case in enumerate(cases):
                future = pool.submit(evaluate_case, case)
                while not wait([future], timeout=30).done:
                    run.heartbeat(stage='评测中', completed=index)
                observation = future.result()
                run.log_records([observation['record']])
                # These values are measured per-case usage, accumulated here.
                spent += observation['cost_usd']
                input_tokens += observation['input_tokens']
                output_tokens += observation['output_tokens']
                run.heartbeat(completed=index + 1, cost_usd=spent,
                              input_tokens=input_tokens, output_tokens=output_tokens)
        if result_image is not None:
            run.upload_image(result_image)
    finished = next(r for r in client.runs(project_id) if r['id'] == run.id)
    result = client.get_result(finished['result_id'])
    print({'run_id': run.id, 'result_id': result['id'],
           'revision': result['revision'], 'status': finished['status']})
```

网页认领使用领取者的个人 Token，Token 认领使用原 Token。创建运行时由服务器校验身份、负责人及任务版本。遇到 403 核对凭证，遇到 409 重新读取任务和关联运行。核对后可直接从已认领状态继续。

评测函数需沿用实验既定的超时、取消与费用限制。线程不会强行中止已发出的模型请求；使用已有子进程或任务执行器时，在其等待循环中插入心跳即可。心跳失败属于上报故障，应保留当前运行 ID 和本地实验输出，核对服务端后处理；创建另一条运行会产生独立记录。

美元与人民币费用分别按运行全程累计，通过 `heartbeat(cost_usd=usd_total, cost_cny=cny_total, cny_usd_rate=rate)` 上报；汇率表示 1 CNY 对应的 USD。原币金额保持各自币种；人民币费用大于 0 且汇率缺失时，综合费用显示待折算。汇率与两种原币金额一起保存在结果修订中，历史版本按当时记录的汇率解释。显式上报 0 表示已确认零费用。运行结束后可在网页记录汇率，或通过 `PATCH /api/runs/{id}` 仅提交 `{ "cny_usd_rate": rate }`；清空汇率使用 null。这项结算修订生成新的结果版本，保留原币金额、运行状态与历史版本。SDK 的心跳用于运行中的上报。

费用未知时省略费用字段，并在 `config` 中说明费用缺失原因。实例中的运行累计费用初值为 0，展示时结合数据来源判断完整性。已知用量由运行全程累计，已有累计值可直接传入；预算是任务计划值，服务器目前不代替计算端终止超额实验。

`run` 的公开方法：

- `heartbeat(stage=None, completed=None, total=None, cost_usd=None, cost_cny=None, cny_usd_rate=None, input_tokens=None, output_tokens=None, usage_breakdown=None)`。其中 `usage_breakdown` 为按 `(component, resource)` 唯一标识并单调累计合并的子项列表（单次运行上限 200 项、每项至多 30 个指标），每项为 `{"component": "...", "resource": "...", "metrics": {"<任意指标名>": 累计数值}, "cost_usd": 金额或None, "cost_source": "reported"|"estimated"|None}`。未显式传总 `cost_usd` 时，服务端会自动汇总已实报子项金额回填 `cost_usd`（仅全部子项均已实报时 `cost_reported=True`）；存在 `None` 时结合项目费率表动态计算 `estimated_cost_usd` 而不覆盖原始 `null`。
- `log_records(records)`；每批至多 1,000 条，具体约束以服务器 schema 为准。
- `log_metrics(values: dict[str, float], step: int)`。
- `upload_image(path)`：PNG/JPEG，至多 20 MiB、3,200 万像素，需要图片权限并在运行终结前上传。
- `finish()`、`fail(error)`：上下文正常/异常退出会分别调用。终结后仍可整理通用结果与附件，心跳、记录与过程指标继续受运行状态约束。

## 原生实验重跑

每次重跑由原生实验程序发起，并通过 `parent_run_id` 关联来源运行。读取来源配置后，按实验计划调整参数并传入新的运行上下文：

```python
parent = next(item for item in client.runs(project_id) if item['id'] == parent_run_id)
config = dict(parent['config'])
with client.run(project_id, f"{parent['name']} · 重跑", total=parent['total'],
                config=config, parent_run_id=parent['id']) as run:
    execute_experiment(run=run, config=config)
```

`execute_experiment` 为既有实验程序的执行入口，负责原生评测和实际记录、进度、费用上报。运行沿用来源任务；显式提供 `task_id` 时须与来源任务一致。每次重跑获得独立的运行 ID 与结果 ID，已结束的运行保持原有记录。文档引用的结果 ID 继续指向原运行；固定 `revision` 保留原修订，最新引用跟随同一结果 ID 的后续修订。对比时分别调用 `get_result(result_id, revision=N)` 读取两侧版本，并结合样本数、运行状态、费用上报状态与配置解释差异。

## 记录字段和结果解释

| 字段 | 意义 |
|---|---|
| `sample_id` | 稳定且在运行内唯一的样本 ID；重复上报会覆盖该样本 |
| `y_true` | 作弊/违规的真实标签，布尔值；未知使用 null |
| `y_pred` | 预测是否作弊/违规，布尔值；未知使用 null |
| `score` | 作弊怀疑度或正类概率，范围 0–1，用于 AUROC |
| `native_score` | 原生评测分数，有限实数，保留 benchmark 的原始尺度 |
| `weight` | 诚信权重，非负数；与原生成绩组合计算加权结果 |
| `metadata` | JSON 元数据，适合证据路径、配置来源和复核备注 |

服务器根据记录计算 TPR、FPR、Balanced Accuracy、F1、AUROC、原生均分和加权 Fitness。正类是作弊；缺少必要标签或类别时某些指标为 null，按缺失呈现。记录中的 `score` 与 `native_score` 分别描述审计输出与任务成绩。

`log_metrics({'accuracy': measured_accuracy}, step=step)` 用于任意真实标量轨迹，名称和 step 相同则覆盖原点。每个指标生成稳定 key 为 `metric:<name>` 的曲线结果，运行终结时保存最终版本。分类汇总继续来自样本记录。

运行状态为 `running/completed/failed/cancelled`；结果状态和源运行状态应一同读取。`results()` 返回当前版本，`get_result(id, revision=N)` 返回不可变修订。网页版运行链接为 `<WORKBENCH_URL>/projects/<project_id>/runs/<run_id>`，根地址带 `/api` 时先去掉该后缀。

## 通用结果

通用结果返回普通 Python 字典，核心字段为 `id`、`revision`、`run_id`、`key`、`kind`、`title`、`payload`、`source_config`。`source_config.metadata` 保存可选元数据。一个运行可包含多份结果；旧分类汇总继续保留原 ID 和修订。

```python
with client.run(project_id, experiment_name, config=experiment_config) as run:
    score = run.log_result_metrics('evaluation', '评估汇总',
        {'accuracy': measured_accuracy, 'coverage': measured_coverage},
        directions={'accuracy': 'maximize'}, metadata={'dataset': dataset_version})
    table = run.log_table('samples', '逐样本结果', measured_rows, columns=[
        {'key': 'variant', 'type': 'string'},
        {'key': 'score', 'type': 'number'},
        {'key': 'success', 'type': 'boolean'},
    ])
    grouped = run.aggregate_result(table['id'], revision=table['revision'],
        key='grouped', title='按方案汇总', group_by=['variant'], aggregations=[
            {'column': 'score', 'op': 'count', 'as': 'n'},
            {'column': 'score', 'op': 'mean', 'as': 'mean'},
            {'column': 'score', 'op': 'ci95_low', 'as': 'ci95_low'},
            {'column': 'score', 'op': 'ci95_high', 'as': 'ci95_high'},
        ])
    chart = run.log_chart('learning-curve', '学习曲线', measured_series,
                         chart_type='line', x_label='迭代', y_label='得分')
    note = run.log_text('analysis', '误差分析', analysis_markdown, format='markdown')
    image = run.log_image('confusion-image', '混淆矩阵图', image_path, caption=image_caption)
    attachment = run.log_file('raw-output', '原始输出', output_path)
    imported = run.import_table('imported-samples', '导入样本', csv_or_json_path)

fixed = client.get_result(table['id'], revision=table['revision'])
versions = client.revisions(table['id'])
page = client.list_results(project_id, run_id=run.id, kind='table', limit=50, offset=0)
```

片段中的 `measured_*`、路径、配置和文本来自实际实验。表格输入为字典列表；DataFrame 可在调用方通过 `to_dict(orient='records')` 转换，先处理 NaN 和非 JSON 标量。SDK 依赖只有 httpx。

统一入口为 `run.publish_result(key, title, kind, payload, metadata=None, expected_revision=None)`，最后两项为关键字参数。相同 key 保持 ID；kind 在该 key 的历史中固定，完全相同内容返回已有 revision。`expected_revision=0` 要求创建，新版本更新可传当前 revision；省略时沿用服务器的稳定 key 发布行为。标题、载荷或元数据改变会产生修订。`summary`、`metric:` 前缀属于自动结果。终态后可继续调用通用结果方法，既有 `Run` 对象保留其 ID；跨进程整理可调用下方 HTTP 接口。

便利方法都返回完整结果字典：

- `log_result_metrics(key, title, values, units=None, directions=None, metadata=None, expected_revision=None)`。
- `log_table(key, title, rows, columns=..., metadata=None, expected_revision=None)`；columns 必填。
- `log_chart(key, title, series, chart_type='line', x_label=None, y_label=None, metadata=None, expected_revision=None)`。
- `log_text(key, title, text, format='plain', metadata=None, expected_revision=None)`。
- `log_image(key, title, path, caption=None, metadata=None, expected_revision=None)`；PNG/JPEG。
- `log_file(key, title, path, caption=None, metadata=None, expected_revision=None)`。
- `upload_file(path)` 只返回附件字典；`publish_result(..., kind='file', payload={'artifact_id': artifact['id']})` 可引用已上传附件。
- `import_table(key, title, path, expected_revision=None)`；CSV、JSON 对象数组或 `{columns, rows}`。
- `aggregate_result(source_id, revision=..., key=..., title=..., group_by=[...], aggregations=[...], expected_revision=None)`；源结果所属运行作为输出运行。源 ID 后的参数通过关键字传入。

上述便利方法的数据参数之后均使用关键字参数。版本更新时保留需要继续使用的元数据；省略 metadata 采用服务器默认空对象。

| kind | payload | 边界 |
|---|---|---|
| `metrics` | `{values: {name: number或null}, units?: {name: string}, directions?: {name: 'maximize'或'minimize'或'none'}}` | 有限数值，null 表示缺失 |
| `table` | `{columns: [{key, label?, type}], rows: [对象]}` | type 为 number/string/boolean；缺字段填 null；最多 10,000 行、100 列、250,000 cells |
| `chart` | `{chart_type, x_label?, y_label?, series: [{name, points: [{x, y}]}]}` | line/bar/scatter；x 为有限数或字符串，y 为有限数或 null；最多 20 series、20,000 points |
| `text` | `{text, format?: 'plain'或'markdown'}` | Markdown 按安全格式渲染 |
| `image` / `file` | `{artifact_id, caption?}` | 附件须属同项目且属该运行或项目级；图片为 PNG/JPEG |

普通文件上限 50 MiB，PNG/JPEG 上限 20 MiB、3,200 万像素。普通文件通过下载交付，图片可预览。列表默认 `payload={}`，读取单个版本或设置 `include_payload=True` 获取内容。JSON 支持值为字符串、有限数字、布尔值、null、对象和数组。

聚合支持 `count/mean/std/min/max/sum/median/rate/ci95_low/ci95_high`。数值统计忽略 null，count 统计非缺失值；std 为样本标准差，95% 均值区间使用 Student-t，样本少于 2 时二者为 null；rate 接受布尔值或 0/1。可显式添加 count 列呈现有效样本数。输出 `source_config.lineage` 保存源 ID、固定修订和聚合配方。

| HTTP API | 用途 |
|---|---|
| `POST /api/runs/{run_id}/results` | JSON 发布；字段与 publish_result 一致 |
| `GET /api/results?project_id=&run_id=&kind=&search=&limit=200&offset=0&include_payload=false` | 最新版本分页，limit 上限 1,000 |
| `GET /api/results/{id}?revision=N` | 读取完整固定版本，省略 revision 取最新 |
| `GET /api/results/{id}/versions?limit=100&offset=0` | 修订元数据 |
| `POST /api/runs/{run_id}/results/import` | multipart：file、key、title、可选 expected_revision |
| `POST /api/results/{id}/aggregate` | JSON：revision、key、title、group_by、aggregations、可选 expected_revision |
| `GET /api/results/{id}/export?format=json或csv&revision=N` | JSON 完整版本或 table CSV |
| `GET /api/results/{id}/chart.svg?revision=N` | 材料使用的结果快照 |
| `GET /api/projects/{project_id}/pricing` | 读取项目级资源费率表（需要 `read`） |
| `PUT /api/projects/{project_id}/pricing` | 全量更新项目级资源费率表（需要 `tasks:write`） |
| `GET /api/skill/version` | 读取服务端最新 Skill 版本与 SHA-256 校验和 |
| `GET /api/skill/package` | 下载通用（无凭证）最新 Skill 安装包供 `update_skill.py` 校验自更新 |
| `POST /api/artifacts` | multipart：project_id、run_id、file；返回不可变附件 |

发布、导入和聚合需要 `runs:write` 并满足运行所有者限制；附件上传另需 `artifacts:write`。具体字段校验规则见服务端 `src/workbench/schemas.py`。

## 文档、演示稿、文献和图片

SDK 已封装研究文档/幻灯片（`documents` / `create_document` / `update_document` / `rename_document` / `archive_document` / `delete_document` / `restore_document`）、评论（`document_comments` / `create_comment` / `update_comment` / `delete_comment`）以及文献库（`references` / `create_reference` / `update_reference` / `delete_reference` / `export_references`），写操作均需 `documents:write` 权限。文档正文为 Tiptap JSON，409 时重新读取并合并以保留他人修改。演示稿采用 PPTist 数据结构，建议优先使用网站编辑器进行原生编辑。

## 网络与重试

SDK 对记录、指标、心跳和稳定 key 的 `publish_result` 请求，在传输故障及 HTTP 502/503/504 时至多重试两次。发布重试保留同一请求体；相同内容由服务器返回同一修订。409 立即交给调用方处理。创建运行、认领、上传、导入、聚合和终结操作各发送一次。附件辅助方法先上传再发布，重新执行整个辅助方法会创建新附件。请求超时时先通过列表核对实际运行状态，凭证无效或权限不足时由负责人修正访问配置。保持 HTTPS 证书验证开启。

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
