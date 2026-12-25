# Research Workbench

Research Workbench 用于协作跟踪实验任务和运行，查看进度、分类预测、指标及费用，生成报告和演示文稿。实验在本机或远端计算机器执行，工作台接收运行、结果和附件。

## 账号与项目

站点管理员负责网站账号、停用与恢复、密码重置。项目访问统一依据成员关系和项目角色；同一账号可以同时承担站点管理与项目协作职责，两层授权分别生效。站点管理使用独立后台，项目内的“成员与访问”管理该项目的授权。

使用个人账号登录。项目管理员可以生成限时、单次使用的邀请链接并指定角色，受邀人通过链接登录已有账号或注册新账号。项目管理员可撤销未使用的邀请，并管理项目成员与凭证。

| 角色 | 项目权限 |
| --- | --- |
| 项目管理员（`owner`） | 完整研究协作权限，以及项目设置、成员、邀请和全项目凭证管理 |
| 研究协作者（`editor`） | 编辑材料、文献、任务、全部实验和结果，登记费用，为自己的 Agent 签发实验凭证 |
| 实验执行者（`runner`） | 查看项目，认领任务，提交运行和附件 |
| 查看者（`viewer`） | 查看项目与实验结果 |

实验凭证供脚本使用。研究协作者可在“我的实验凭证”签发和撤销自己的 Token；项目管理员可管理全部凭证。个人实验凭证绑定账号和项目，角色降权立即收紧可用权限，移出项目或停用账号时永久撤销。项目管理员签发的项目凭证独立管理，已有凭证保持原有行为。创建时可选择权限和到期时间，明文仅在创建时显示。可用权限包括 `read`、`runs:write`、`tasks:write`、`documents:write` 和 `artifacts:write`。运行写权限覆盖该 token 创建的运行。

初始站点管理员用户名为 `admin`。默认部署在首次启动时生成 `admin-password`、`access-token` 和会话密钥，存放在数据目录。Docker 中的初始密码和引导 API token 分别位于 `/data/admin-password` 和 `/data/access-token`。引导 token 以初始管理员账号身份操作：站点账号管理使用其站点权限，项目操作使用该账号在对应项目的成员权限。实验脚本应使用项目 token。

## 个人账号与恢复

侧栏账号菜单提供“账号设置”和“密码与登录设备”。用户可修改显示名称、更新密码、查看登录设备并退出指定设备或全部其他设备。修改密码保留当前会话，并撤销其他会话与待用密码重置链接。

站点管理员通过“站点管理 → 账号管理”查看、停用和恢复账号，或生成一次性密码重置链接。链接有效期为 24 小时；再次生成会使旧链接失效。用户通过链接设置新密码后，所有网页登录会话失效，需重新登录。停用账号保留项目内容和成员关系，并撤销绑定该账号的个人实验凭证。独立的项目凭证在“成员与访问”中管理。

接受邀请前可查看项目名称、角色与有效期；已有账号、创建新账号和使用当前登录身份分别提供对应入口。当前采用邀请制加入和管理员协助恢复，无需邮件服务。

## 项目资料与日常操作

- **项目置顶**：材料、文献、结果、任务和里程碑支持共享置顶。项目概览集中展示置顶内容，可直接打开详情、按类型筛选和取消置顶；默认显示六项，可展开全部。点击图钉切换，最近置顶的条目排在前面，筛选继续生效；任务看板在各状态列内排序，路线图单列“已置顶”分组。项目管理员和研究协作者可调整，其他成员可查看。结果更新保留置顶，材料置顶独立于内容历史；回收站恢复保留置顶，彻底删除或任务跨项目移动时清除。
- **项目设置**：项目管理员修改项目名称和研究说明，并添加 GitHub、Overleaf 或自定义外部链接；导航与概览同步更新。其他成员可查看和打开链接。
- **任务看板**：支持负责人、认领归属、我的任务、状态筛选和看板切换；可释放或转交待执行任务，批量修改状态、负责人或移入回收站。编辑使用版本条件，冲突时保留草稿供核对。
- **研究材料**：在同一列表管理文档与演示稿，支持搜索、类型筛选、排序和归档。编辑页可切换材料，演示稿可进入专注编辑模式，窄窗口使用移动编辑界面。旧文件链接会跳转到对应材料。
- **整理为演示稿**：按文档章节选择内容，生成可编辑的标题、正文、图片与文献链接，并保留来源文档及版本。实验结果沿用实时或固定版本引用；导出 PPTX 时保存结果快照。站内附件图片嵌入演示稿，外部图片保留链接，表格转换为逐行文字。
- **文献库**：登记文献信息与笔记，支持 BibTeX/RIS 导入预览、DOI 去重选择、导出及批量阅读状态管理。引用保留文献 ID 和版本快照，可手动更新；文献详情可查看被哪些材料引用，文档可生成参考文献表。

- **项目搜索**：页头搜索或 Ctrl/⌘ K 跨材料、文献、结果、任务、里程碑和实验运行查找；文档包含正文检索，演示稿按标题检索，实验结果检索标题与标识。
- **站内通知**：页头收件箱显示评论回复、提及、任务分配及实验失败和失联事件，支持未读筛选与已读标记，并直接打开对应内容。
- **列表操作**：材料与文献支持批量操作，部分失败会保留失败项供检查；筛选与滚动位置按项目保存在当前浏览器标签页。

文献写入使用 `documents:write` 权限；网页项目管理员和研究协作者可编辑，实验执行者和查看者可查看。条目保存使用版本检查，冲突时保留当前草稿。实验结果引用可跟随最新结果或固定版本；文献引用使用显式更新的元数据快照。

## 路线图与里程碑

“路线图”按时间展示里程碑，支持阶段目标、交付物说明、计划开始日与截止日。任务可归属一个里程碑，详情沿着“里程碑 → 任务 → 实验运行 → 最新结果”查看执行情况。任务列表支持按里程碑筛选，从里程碑进入任务列表后新建任务会预选该阶段。

进度按有效任务中的完成数量计算。无任务时显示待关联任务；存在排队、运行、失败或部分完成任务时为进行中，全部任务完成后为已完成。失败数量和延期状态分别提示。项目管理员和研究协作者可维护计划，其他成员可查看。

## 回收站

任务、里程碑、文献、手工支出、文档和幻灯片的删除会移入项目回收站，保留至手动彻底删除。项目管理员和研究协作者可恢复内容，彻底删除由项目管理员执行。恢复和彻底删除核验条目的删除时间，旧页面发生冲突时需刷新。

软删除保留任务与里程碑、任务与实验的关联，恢复后继续使用原ID。彻底删除任务或里程碑时解除相应关联，实验运行、结果和费用保持独立。活动实验所属任务须先结束运行再移入回收站。文档和幻灯片恢复时保留历史版本与评论，彻底删除时清理这些记录；项目附件独立管理。

回收站中的手工支出暂停计入预算汇总，恢复后重新计入。材料归档继续用于收纳保留内容，与回收站分别管理。

## 实验层级

“实验”管理根实验与子实验，每个子实验包含多次运行。可设置研究说明、条件配置、成功运行目标、USD/CNY 预算、截止时间，并关联任务与里程碑。详情集中显示子实验进度、运行和结果；结果页沿用对比、分组统计及材料引用。

旧运行可从运行详情选择子实验归属；“未归属”筛选用于整理历史运行。调整归属保留任务和结果引用。重跑默认沿用来源子实验，新的运行和结果独立保存。

进度按子实验的成功运行目标计算，费用累计所有尝试。回收站中的子实验退出目标进度，已有运行费用继续计入父实验。USD/CNY 按原币分别展示；折算与估算遵循原有费用规则。实验预算、任务预算和项目预算分别用于各自范围的核对。

网页项目管理员与研究协作者可管理实验计划；实验执行者可向已有子实验上报自己的运行。Python SDK 支持同样的创建、更新、查询、归属调整和回收站流程，见 [SDK 接入文档](python-sdk/README.md#实验子实验与运行)。

## 历史版本、重跑与预算

归档材料保留内容和历史，恢复后可继续编辑。文档和演示稿的“历史版本”保留每次成功保存的内容、时间和修改人。可选择旧版本只读预览、比较两个版本的文字增删，幻灯片显示逐页文字摘要；恢复时新增版本；保存冲突仍会保留当前草稿。升级前的文件从当前内容建立历史基线，旧的已覆盖内容无法补回。

实验详情提供重跑来源、关联运行和结果对比。使用 `client.run(..., parent_run_id=原运行ID)` 创建独立重跑，原运行与结果保持不变；“准备重跑”只生成接入代码，实际评测由计算端执行。对比支持选定结果修订，并展示样本、指标、费用和配置差异。

“预算与费用”按项目总预算、任务分配与实际支出核算。总预算和任务预算以 USD 设置；USD / CNY 费用分别保留原币，填写汇率后折算成 USD 汇总。运行通过累计 `cost_usd`、`cost_cny` 上报，`cny_usd_rate` 表示 1 CNY 对应的 USD 金额。手工支出支持币种与记录时汇率，只登记未包含在运行费用中的账目。未上报费用、待折算费用、超额分配与实际超支分别提示。

运行列表提供搜索、状态和任务筛选及分页，历史详情按需刷新。有效指标、结果与运行附件上报更新通信心跳；超过 120 秒未收到心跳时标记失联并通知相关成员，恢复通信后解除该事件。自动指标曲线按版本保存新增和修正的数据点，读取时还原对应版本，固定引用与历史导出保持稳定。

每次结果修订保留当时记录的费用与汇率。预算页面提供核算和提醒；计算端仍需执行实验的停止条件和费用上限。

## 编辑与导航

文档工具栏支持标题、文字格式、段落对齐、表格行列与合并、图片缩放、目录、查找替换和 LaTeX 公式。点击“实验结果”或“文献引用”在光标处插入内容。编辑空闲 1.2 秒后自动保存，也可使用 Ctrl/⌘ S；断网或冲突时暂停自动保存，草稿保存在当前浏览器中，重新打开后可恢复或另存副本。

文档支持 Markdown / DOCX 导入，以及 Markdown、HTML、DOCX 导出和浏览器打印为 PDF。导入创建新材料；导出使用当前草稿，将实验引用解析为具体版本快照。DOCX 与演示稿转换中的公式以 LaTeX 文本保留，复杂版式转换后需核对。

文档和演示稿支持版本评论、回复、解决与重新打开。文档评论可引用选中文字，演示稿评论可引用当前页；历史引用标注原版本。评论需要 `documents:write` 权限，自己的正文可编辑，项目管理员可管理。成员通过刷新获取评论更新。

演示稿可将兼容的折线图、柱状图和散点图插入为原生可编辑图表；不兼容的数据结构使用图片快照。引用可跟随最新结果或固定版本；手动修改图表数据会解除更新绑定并保留来源。

桌面页头可收起或展开导航，手机导航与任务详情支持键盘焦点管理。任务列表/看板偏好按项目保留；搜索或状态筛选后可一键清除。加载未完成、读取失败和空数据分别显示，暂时的结果刷新失败会保留已有图表。

## 本地开发

准备 Python 3.13、uv 和 Node.js 24。在仓库根目录执行：

```bash
uv sync --locked
uv run python scripts/package-skill.py
uv run python scripts/package-source.py
npm --prefix web ci
npm --prefix slide-editor ci
```

从仓库根目录在三个终端分别启动：

```bash
uv run workbench serve --host 127.0.0.1 --port 8765
npm --prefix web run dev
npm --prefix slide-editor run dev
```

打开 [工作台](http://127.0.0.1:5174)。工作台开发服务将 API 转发到端口 8765，将幻灯片编辑器转发到端口 5175。默认数据目录为 `./data`，初次登录使用 `data/admin-password` 中的密码。

## Docker 部署

从源码构建并启动：

```bash
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8765/api/health
```

默认只在宿主机回环地址开放端口 8765。生产环境可在 HTTPS 反向代理后访问，在启动环境中设置 `WORKBENCH_SECURE_COOKIE=true`。通过 `WORKBENCH_FORWARDED_ALLOW_IPS` 指定容器实际收到的反向代理来源地址，让 API 使用代理转发的客户端地址。可用 `WORKBENCH_BIND_HOST` 和 `WORKBENCH_PORT` 配置宿主机监听地址与端口。容器内各页面、API 和编辑器通过同一个端口提供服务。Docker 镜像以 UID 和 GID 10001 运行。

服务器资源较少时，可在开发机器上预先编译前端：

```bash
uv run python scripts/package-skill.py
uv run python scripts/package-source.py
npm --prefix web ci
npm --prefix web run build
npm --prefix slide-editor ci
npm --prefix slide-editor run type-check
npm --prefix slide-editor run build-only
```

传输部署源码及 `web/dist/`、`slide-editor/dist/` 至服务器，保留目录结构。可将源码下载包解压后加入这两个构建目录作为部署上下文。然后在服务器执行：

```bash
WORKBENCH_BUILD_TARGET=prebuilt docker compose up -d --build
```

预编译部署将安装 Linux Python 依赖。保持源码包与两个前端产物来自同一份源码。

## 数据与备份

Compose 的 `workbench-data` 命名卷挂载到 `/data`，保存 SQLite 数据库 `workbench.sqlite3`、运行附件和实例凭证。容器重建时沿用该卷。迁移时备份完整数据卷，保留文件权限和属主。暂停工作台后执行：

```bash
docker compose stop workbench
umask 077
docker compose run --rm --no-deps -T --entrypoint tar workbench -C /data -czf - . > workbench-data.tar.gz
docker compose start workbench
```

备份含实例凭证，请置于受限存储。迁移到新实例时，在空卷中恢复，再启动服务：

```bash
docker compose run --rm --no-deps -T --entrypoint tar workbench -C /data -xzf - < workbench-data.tar.gz
docker compose up -d
```

若只需在线备份数据库，使用 SQLite 的备份 API 或 `.backup` 命令生成一致快照。

## 实验结果与研究材料引用

实验运行可以发布多份结果。每份结果使用运行内稳定的 `key`，更新时沿用结果 ID 并新增修订。完成后的运行也可整理和补充结果；每次重跑有独立运行及结果。网页“结果与图表”按实验和子实验分组，支持按类型、运行和标题查找，查看历史版本、并排比较、编辑和下载。

- **分组与置顶**：最近置顶的结果和所属分组排在最前面，同一实验的结果连续排列。移入回收站的子实验仍在原实验下显示历史结果。
- **未归属运行**：单独列出。带有 `config.kind = "meeting_archive"` 的历史预实验默认折叠。搜索、指定运行或当前页包含置顶的历史结果时，历史预实验自动展开。
- **自动摘要**：默认隐藏没有逐题记录的摘要，勾选“显示空摘要”可查看。已记录的零分样本正常显示。
- **执行指令**：实验详情展示关联任务的最新 Agent 执行指令，点击“复制指令”可复制原始文本。

| 类型 | 内容与操作 |
| --- | --- |
| 指标 | 自定义名称、数值、单位和优化方向；按名称与单位比较 |
| 数据表 | 数值、文字、布尔值与缺失值；分页、搜索、排序、单元格编辑、CSV/JSON 导入导出 |
| 图表 | 多系列折线、柱状和散点图，缩放查看；从数据表的指定版本生成 |
| 文本 | 纯文本或 Markdown，适合实验结论、案例、评审与运行说明 |
| 图片 | PNG/JPEG 实验图片，保留附件来源 |
| 文件 | CSV、JSON、PDF、日志、压缩包等原始产物，以附件下载 |

“分组统计”从数据表的固定修订计算，支持有效样本数、均值、中位数、样本标准差、最小值、最大值、总和、成功比例与 Student-t 均值 95% 置信区间。缺失值跳过；标准差和区间至少需要两个有效样本；比例使用布尔值或 0/1。统计结果记录来源修订与配方，重新计算时生成新版本。

既有二分类评估继续自动计算 TPR、FPR、F1、Balanced Accuracy 与 AUROC，原生分数支持均值和加权 fitness。过程指标 `log_metrics(values, step)` 自动生成可引用的曲线结果；缺失曲线点保留间断。

在实验机器安装 [Python SDK](python-sdk/README.md)，设置 `WORKBENCH_URL` 和项目 `WORKBENCH_TOKEN`。SDK 支持登记运行、心跳、费用、逐题记录、过程指标和各类结果；[通用结果示例](examples/general_results.py) 展示合成数据接入。

所有结果类型都可以插入研究文档和演示稿。实时引用跟随最新修订，固定引用保留所选版本；PPTX 导出使用导出时的 SVG/PNG 快照。长表格和长文本的演示快照会标明节选范围，完整内容可在网页查看或下载 JSON。图表绘制按需执行，运行端上报结果时无需等待生成预览。

结构化表格最多 10,000 行、100 列、250,000 个单元格；CSV/JSON 导入上限 16 MiB。单份自定义图表最多 20 个系列、共 20,000 个点。更大的原始产物可作为文件保存，并发布精简表格或图表供网页查看。普通附件上限 50 MiB，PNG/JPEG 上限 20 MiB、3,200 万像素。HTML、SVG、脚本和音视频文件以附件下载，网页图表使用受控的数据配置。

CSV 使用 UTF-8，首行为唯一列名。自动推断保留前导零和超大整数标识；JSON 导入可显式声明列类型。CSV 导出会为可能被电子表格当作公式的文本添加保护前缀，JSON 导出保留原始数据。空值、单位、统计方法和来源版本随结果保存。

## Agent Skill

从网站侧边栏的 **Agent Skill** 下载 `research-workbench-skill.zip`。包内包含 Skill、当前 Python SDK 源码、连接检查脚本和许可证，解压后的 `research-workbench` 文件夹可以分发给协作者。

研究协作者和项目管理员可以在“成员与访问”的实验凭证区填写名称、权限和有效期，点击“下载已配置的 Skill”。该接入包自动包含当前网站地址、项目 ID 和新 Token；解压后运行 `scripts/check_connection.py` 即可读取配套配置。通过 `scripts/run_with_config.py /path/to/experiment.py` 启动脚本时，也会自动注入连接变量。每次下载生成一个可独立撤销的 Token，包内 `workbench-config.json` 仅交给指定协作者或 Agent；配置优先于已有环境变量。

Codex 用户可将该文件夹放入 `~/.codex/skills/`，在新会话使用 `$research-workbench`。其他支持 `SKILL.md` 的 Agent 使用其技能安装目录。各成员在自己的运行环境配置 `WORKBENCH_URL` 和项目 `WORKBENCH_TOKEN`，Token 从「成员与访问」生成。安装 SDK 和只读连接检查的命令见包内 `SKILL.md`。

调用示例：

> 使用 $research-workbench 查看我的项目任务和近期实验进度。

> 使用 $research-workbench 执行已分配的任务 TASK_ID，沿用既定配置与预算，并同步心跳、实际费用和结果。

源码中的 Skill 位于 `skills/research-workbench/`。运行 `python3 scripts/package-skill.py` 生成包含当前 SDK 的分发包。通用下载包不含账号密码、项目 Token 或实验数据；项目专属接入包包含该次生成的项目 Token。

## 合成演示项目

使用管理员引导 token 创建一个包含三项任务和一篇说明文档的合成演示项目：

```bash
uv run --project python-sdk python examples/seed_demo.py
```

脚本读取 `WORKBENCH_URL` 和 `WORKBENCH_TOKEN`，可通过 `--name` 指定项目名称。重复执行会复用已有同名项目，并保留已有任务和文档。输出的项目 ID 可用于运行 `examples/demo_experiment.py` 和 `examples/general_results.py`；两个示例使用固定合成数据。

文档与幻灯片支持多人共享访问、角色权限和版本冲突检测。文档正文按编辑会话保存；团队协作时各自编辑并通过保存版本协调。实验脚本在计算机器执行，工作台接收任务认领、心跳和结果；认领任务后需要在计算机器启动对应脚本。

## 源码与许可

公开源码位于 [SamKuler/research-workbench](https://github.com/SamKuler/research-workbench)。工作台按 [GNU AGPL v3](https://github.com/SamKuler/research-workbench/blob/main/LICENSE) 提供。幻灯片编辑器沿用 PPTist 的 [AGPL v3 许可](slide-editor/LICENSE)，上游版本及修改见 [第三方许可](THIRD_PARTY_NOTICES.md)。运行中的网站提供 [对应源码下载](/source/workbench-source.tar.gz)。

## 验证

```bash
uv run pytest -q
(cd python-sdk && uv run pytest -q)
npm --prefix web exec -- playwright install chromium
npm --prefix web run build
node --test --test-concurrency=1 web/src/*.test.mjs web/src/components/*.test.mjs web/src/lib/*.test.mjs
node web/tests/materials-browser.mjs
node web/tests/references-browser.mjs
node web/tests/list-state-browser.mjs
npm --prefix slide-editor run type-check
npm --prefix slide-editor run build-only
node --test slide-editor/tests/*.test.mjs
node slide-editor/tests/text-layout.browser.mjs
node slide-editor/tests/citation-export.browser.mjs
```

已安装 Chrome 的环境可用 `PLAYWRIGHT_CHANNEL=chrome node --test --test-concurrency=1 web/src/*.test.mjs web/src/components/*.test.mjs web/src/lib/*.test.mjs` 运行前端行为测试。
