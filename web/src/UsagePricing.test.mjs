import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));

let server, browser, page, base, errors, role, tasks, pricing, savedPricingPayloads, createdTaskPayloads;
const created = '2026-12-07T08:00:00+00:00';
const projectId = 'proj-usage-1';

const sampleComponentBreakdown = [
  {
    key: 'execution',
    component: 'execution',
    budget_usd: 55,
    limits: { input_tokens: 900_000_000 },
    metrics: { calls: 200, input_tokens: 10_000_000, output_tokens: 1_000_000 },
    reported_cost_usd: 12,
    estimated_cost_usd: 0,
    total_cost_usd: 12,
    unpriced_items: 0,
    resources: ['deepseek-flash'],
  },
  {
    key: 'train',
    component: 'train',
    budget_usd: 20,
    limits: { gpu_hour: 8 },
    metrics: { gpu_hour: 2.5 },
    reported_cost_usd: 0,
    estimated_cost_usd: 6.0,
    total_cost_usd: 6.0,
    unpriced_items: 0,
    resources: ['a100-gpu'],
  },
  {
    key: 'retriever',
    component: 'retriever',
    budget_usd: 15,
    limits: { calls: 30_000 },
    metrics: { calls: 500 },
    reported_cost_usd: 0,
    estimated_cost_usd: 0,
    total_cost_usd: 0,
    unpriced_items: 1,
    resources: ['mystery-search-api'],
  },
];

const sampleResourceBreakdown = [
  {
    key: 'deepseek-flash',
    resource: 'deepseek-flash',
    budget_usd: 55,
    limits: { input_tokens: 900_000_000 },
    metrics: { calls: 200, input_tokens: 10_000_000, output_tokens: 1_000_000 },
    reported_cost_usd: 12,
    estimated_cost_usd: 0,
    total_cost_usd: 12,
    unpriced_items: 0,
    components: ['execution'],
    has_pricing: false,
  },
  {
    key: 'a100-gpu',
    resource: 'a100-gpu',
    budget_usd: 20,
    limits: { gpu_hour: 8 },
    metrics: { gpu_hour: 2.5 },
    reported_cost_usd: 0,
    estimated_cost_usd: 6.0,
    total_cost_usd: 6.0,
    unpriced_items: 0,
    components: ['train'],
    has_pricing: true,
  },
  {
    key: 'mystery-search-api',
    resource: 'mystery-search-api',
    budget_usd: 15,
    limits: { calls: 30_000 },
    metrics: { calls: 500 },
    reported_cost_usd: 0,
    estimated_cost_usd: 0,
    total_cost_usd: 0,
    unpriced_items: 1,
    components: ['retriever'],
    has_pricing: false,
  },
];

const sampleRun = {
  id: 'run-usage-1',
  project_id: projectId,
  task_id: 'task-1',
  parent_run_id: null,
  name: '多阶段混合算力评测',
  status: 'completed',
  stage: 'done',
  total: 100,
  completed: 100,
  cost_usd: 12.0,
  cost_reported: false,
  cost_cny: 0,
  cny_usd_rate: null,
  input_tokens: 10_000_000,
  output_tokens: 1_000_000,
  reported_cost_usd: 12.0,
  estimated_cost_usd: 7.39,
  unpriced_usage_items: 1,
  usage_breakdown: [
    {
      component: 'execution',
      resource: 'deepseek-flash',
      metrics: { calls: 200, input_tokens: 10_000_000, output_tokens: 1_000_000 },
      cost_usd: 12.0,
      cost_source: 'reported',
      estimated_cost_usd: null,
      effective_cost_usd: 12.0,
      resolved_cost_source: 'reported',
      billed_metrics: [],
    },
    {
      component: 'judge',
      resource: 'gpt-6-luna',
      metrics: {
        calls: 596,
        uncached_input_tokens: 8_000_000,
        cached_input_tokens: 4_000_000,
        output_tokens: 1_100_000,
      },
      cost_usd: null,
      cost_source: 'reported',
      estimated_cost_usd: 1.39,
      effective_cost_usd: 1.39,
      resolved_cost_source: 'estimated',
      billed_metrics: ['uncached_input_tokens', 'cached_input_tokens', 'output_tokens'],
    },
    {
      component: 'train',
      resource: 'a100-gpu',
      metrics: { gpu_hour: 2.5 },
      cost_usd: null,
      cost_source: null,
      estimated_cost_usd: 6.0,
      effective_cost_usd: 6.0,
      resolved_cost_source: 'estimated',
      billed_metrics: ['gpu_hour'],
    },
    {
      component: 'retriever',
      resource: 'mystery-search-api',
      metrics: { calls: 500 },
      cost_usd: null,
      cost_source: null,
      estimated_cost_usd: null,
      effective_cost_usd: null,
      resolved_cost_source: 'unpriced',
      billed_metrics: [],
    },
  ],
  config: { seed: 42 },
  error: null,
  created_at: created,
  heartbeat_at: created,
  finished_at: created,
  result_id: 'res-1',
  is_stale: false,
};

const gpuOnlyRun = {
  id: 'run-gpu-only',
  project_id: projectId,
  task_id: 'task-1',
  parent_run_id: null,
  name: '纯 GPU 训练实验',
  status: 'completed',
  stage: 'done',
  total: 10,
  completed: 10,
  cost_usd: 0,
  cost_reported: false,
  cost_cny: 0,
  cny_usd_rate: null,
  input_tokens: 0,
  output_tokens: 0,
  reported_cost_usd: 0,
  estimated_cost_usd: 10.8,
  unpriced_usage_items: 0,
  usage_breakdown: [
    {
      component: 'train',
      resource: 'a100-gpu',
      metrics: { gpu_hour: 4.5, steps: 2000 },
      cost_usd: null,
      cost_source: null,
      estimated_cost_usd: 10.8,
      effective_cost_usd: 10.8,
      resolved_cost_source: 'estimated',
      billed_metrics: ['gpu_hour'],
    },
  ],
  config: { epochs: 3 },
  error: null,
  created_at: created,
  heartbeat_at: created,
  finished_at: created,
  result_id: null,
  is_stale: false,
};

const mixedCnyRun = {
  ...sampleRun,
  id: 'run-mixed-cny',
  name: '混合人民币与估算运行',
  cost_usd: 10.0,
  cost_reported: true,
  cost_cny: 70.0,
  cny_usd_rate: 0.14,
  reported_cost_usd: 10.0,
  estimated_cost_usd: 7.39,
  unpriced_usage_items: 1,
};

before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], {
    cwd: web, stdio: ['ignore', 'pipe', 'pipe'],
  });
  await Promise.race([
    new Promise((resolve, reject) => {
      server.stdout.on('data', data => {
        const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/);
        if (match) { base = match[0]; resolve(); }
      });
      server.stderr.pipe(process.stderr);
      server.once('exit', code => reject(new Error(`Vite exited ${code}`)));
    }),
    new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref()),
  ]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', headless: true });
});

after(async () => {
  await browser?.close();
  if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); }
});

beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(10000);
  errors = [];
  role = 'owner';
  createdTaskPayloads = [];
  savedPricingPayloads = [];
  pricing = [
    {
      resource: 'gpt-6-luna',
      rates: [
        { metric: 'uncached_input_tokens', unit_size: 1_000_000, usd_per_unit: 0.1 },
        { metric: 'cached_input_tokens', unit_size: 1_000_000, usd_per_unit: 0.01 },
        { metric: 'output_tokens', unit_size: 1_000_000, usd_per_unit: 0.5 },
      ],
    },
  ];
  tasks = [
    {
      id: 'task-1',
      project_id: projectId,
      title: '已有对照实验',
      description: '基础背景说明',
      agent_instructions: '## 运行命令\npython run_eval.py --seed 42',
      status: 'queued',
      priority: 'p1',
      due_at: null,
      budget_usd: 90,
      budget_breakdown: [
        { component: 'execution', resource: 'deepseek-flash', limits: { input_tokens: 900_000_000 }, budget_usd: 55 },
        { component: 'train', resource: 'a100-gpu', limits: { gpu_hour: 8 }, budget_usd: 20 },
        { component: 'retriever', resource: 'mystery-search-api', limits: { calls: 30_000 }, budget_usd: 15 },
      ],
      milestone_id: null,
      assignee_user_id: null,
      assignee_name: null,
      claimed_by_user_id: null,
      claimed_by_token_id: null,
      claimed_by_member_user_id: null,
      claimed_at: null,
      claimant_name: null,
      created_at: created,
      updated_at: created,
      version: 1,
    },
  ];

  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const req = route.request();
    const u = new URL(req.url());
    const method = req.method();
    const project = {
      id: projectId,
      name: '多模型实验项目',
      description: '测试通用自由指标预算与分项统计',
      external_links: [],
      budget_usd: 200,
      created_at: created,
      role,
    };

    if (u.pathname === '/api/auth/me') {
      return route.fulfill({ json: { ok: true, id: 'acct-1', username: 'researcher', display_name: '研究员', is_admin: false, version: 1 } });
    }
    if (u.pathname === '/api/projects') {
      return route.fulfill({ json: [project] });
    }
    if (u.pathname === `/api/projects/${projectId}`) {
      return route.fulfill({ json: project });
    }
    if (u.pathname === `/api/projects/${projectId}/pricing`) {
      if (method === 'PUT') {
        const body = req.postDataJSON();
        savedPricingPayloads.push(body);
        pricing = body.items;
        return route.fulfill({ json: pricing });
      }
      return route.fulfill({ json: pricing });
    }
    if (u.pathname === `/api/projects/${projectId}/overview`) {
      return route.fulfill({
        json: {
          project,
          documents: [],
          task_counts: { total: tasks.length, done: 0 },
          upcoming_tasks: [{ id: 'task-1', title: '已有对照实验', status: 'queued', due_at: null }],
          references: [],
          budget: {
            budget_usd: 200,
            allocated_usd: 90,
            unallocated_usd: 110,
            reported_run_cost_usd: 12,
            reported_cost_usd: 12,
            estimated_cost_usd: 6.0,
            run_cost_usd: 18.0,
            expense_cost_usd: 0,
            spent_usd: 18.0,
            remaining_usd: 182.0,
            unreported_runs: 0,
            unpriced_runs: 1,
            unpriced_usage_items: 1,
            unconverted_items: 0,
            native_costs: { USD: 12, CNY: 0 },
            task_budgets_set: 1,
            task_count: 1,
            component_breakdown: sampleComponentBreakdown,
            resource_breakdown: sampleResourceBreakdown,
          },
          running_runs: [
            {
              id: gpuOnlyRun.id,
              name: gpuOnlyRun.name,
              status: 'running',
              stage: '训练中',
              total: 10,
              completed: 5,
              cost_usd: 0,
              cost_reported: false,
              cost_cny: 0,
              heartbeat_at: created,
              is_stale: false,
              reported_cost_usd: 0,
              estimated_cost_usd: 10.8,
              unpriced_usage_items: 0,
            },
          ],
        },
      });
    }
    if (u.pathname === '/api/budget') {
      return route.fulfill({
        json: {
          project_id: projectId,
          budget_usd: 200,
          allocated_usd: 90,
          unallocated_usd: 110,
          reported_run_cost_usd: 12,
          reported_cost_usd: 12,
          estimated_cost_usd: 6.0,
          run_cost_usd: 18.0,
          expense_cost_usd: 0,
          spent_usd: 18.0,
          remaining_usd: 182.0,
          unreported_runs: 0,
          unpriced_runs: 1,
          unpriced_usage_items: 1,
          unconverted_items: 0,
          native_costs: { USD: 12, CNY: 0 },
          task_budgets_set: 1,
          task_count: 1,
          component_breakdown: sampleComponentBreakdown,
          resource_breakdown: sampleResourceBreakdown,
          tasks: [
            {
              task_id: 'task-1',
              title: '已有对照实验',
              budget_usd: 90,
              spent_usd: 18.0,
              run_count: 1,
              unreported_runs: 1,
              native_costs: { USD: 12, CNY: 0 },
              unconverted_items: 0,
            },
          ],
          expenses: [],
          daily_spend: [],
        },
      });
    }
    if (u.pathname === '/api/tasks') {
      if (method === 'POST') {
        const body = req.postDataJSON();
        createdTaskPayloads.push(body);
        const sumUsd = (body.budget_breakdown || []).reduce((acc, item) => acc + (item.budget_usd || 0), 0);
        const createdTask = {
          ...tasks[0],
          id: `task-${tasks.length + 1}`,
          title: body.title,
          description: body.description || '',
          agent_instructions: body.agent_instructions || '',
          budget_usd: body.budget_usd ?? (sumUsd || null),
          budget_breakdown: body.budget_breakdown || null,
          version: 1,
        };
        tasks = [createdTask, ...tasks];
        return route.fulfill({ json: createdTask });
      }
      return route.fulfill({ json: tasks });
    }
    if (u.pathname === `/api/runs/${sampleRun.id}`) {
      return route.fulfill({ json: sampleRun });
    }
    if (u.pathname === `/api/runs/${gpuOnlyRun.id}`) {
      return route.fulfill({ json: gpuOnlyRun });
    }
    if (u.pathname === `/api/runs/${mixedCnyRun.id}`) {
      return route.fulfill({ json: mixedCnyRun });
    }
    if (u.pathname === `/api/runs/${sampleRun.id}/related`) {
      return route.fulfill({ json: [sampleRun] });
    }
    if (u.pathname === `/api/runs/${gpuOnlyRun.id}/related`) {
      return route.fulfill({ json: [gpuOnlyRun] });
    }
    if (u.pathname === `/api/runs/${mixedCnyRun.id}/related`) {
      return route.fulfill({ json: [mixedCnyRun] });
    }
    if (u.pathname === '/api/runs') {
      return route.fulfill({ json: [sampleRun, gpuOnlyRun, mixedCnyRun] });
    }
    if (u.pathname === '/api/notifications') {
      return route.fulfill({ json: { items: [], unread_count: 0, has_more: false } });
    }
    return route.fulfill({ json: [] });
  });
});

afterEach(async () => {
  assert.deepEqual(errors, []);
  await page.close();
});

test('task drawer creates freeform budget breakdown limits with auto-sum and agent instructions, and viewer can copy instructions', async () => {
  await page.goto(`${base}/projects/${projectId}/tasks`);
  await page.getByRole('button', { name: '新建任务' }).click();

  await page.getByLabel('任务名称').fill('多阶段混合算力任务');
  await page.getByRole('button', { name: '插入实验模板' }).click();
  const instructionsBox = page.locator('#task-agent-instructions');
  assert.ok((await instructionsBox.inputValue()).includes('## 运行命令与环境'));

  await page.getByRole('button', { name: '添加预算子项' }).click();
  const card1 = page.locator('.breakdown-row-card').nth(0);
  await page.getByLabel('子项 1 组件').fill('train');
  await page.getByLabel('子项 1 资源').fill('a100-gpu');
  await page.getByLabel('子项 1 美元预算').fill('55');
  await card1.getByRole('button', { name: '添加计量上限' }).click();
  await page.getByLabel('子项 1 指标名 1').fill('gpu_hour');
  await page.getByLabel('子项 1 指标上限 1').fill('20');

  await page.getByRole('button', { name: '添加预算子项' }).click();
  const card2 = page.locator('.breakdown-row-card').nth(1);
  await page.getByLabel('子项 2 组件').fill('online_monitor');
  await page.getByLabel('子项 2 资源').fill('typesafe/jev-latest');
  await page.getByLabel('子项 2 美元预算').fill('45');
  await card2.getByRole('button', { name: '添加计量上限' }).click();
  await page.getByLabel('子项 2 指标名 1').fill('calls');
  await page.getByLabel('子项 2 指标上限 1').fill('30000');

  await page.getByText('子项美元预算合计：').waitFor();
  await page.getByText('$100.00').first().waitFor();
  await page.getByText('保存时将自动汇总为任务总预算').waitFor();

  await page.getByRole('button', { name: '保存任务' }).click();
  await page.getByRole('button', { name: '多阶段混合算力任务', exact: true }).waitFor();

  assert.equal(createdTaskPayloads.length, 1);
  assert.equal(createdTaskPayloads[0].budget_usd, null);
  assert.deepEqual(createdTaskPayloads[0].budget_breakdown, [
    { component: 'train', resource: 'a100-gpu', limits: { gpu_hour: 20 }, budget_usd: 55 },
    { component: 'online_monitor', resource: 'typesafe/jev-latest', limits: { calls: 30000 }, budget_usd: 45 },
  ]);
  assert.ok(createdTaskPayloads[0].agent_instructions.includes('## 运行命令与环境'));

  // Viewer role can still read and click copy button for agent instructions
  role = 'viewer';
  await page.goto(`${base}/projects/${projectId}/tasks/task-1`);
  await page.locator('#task-agent-instructions').waitFor();
  assert.equal(await page.locator('#task-agent-instructions').getAttribute('readonly'), '');
  const copyBtn = page.getByRole('button', { name: '复制给 Agent' });
  await copyBtn.waitFor();
  assert.equal(await copyBtn.isDisabled(), false);
});

test('web claim keeps the saved task open for handoff and releases against the claimed version', async () => {
  const task = tasks[0];
  const writes = [];
  await page.route('**/api/projects/*/assignable-members', route => route.fulfill({
    json: [{ id: 'acct-1', display_name: '研究员' }],
  }));
  await page.route('**/api/tasks/task-1/*', route => {
    const request = route.request();
    const action = new URL(request.url()).pathname.split('/').at(-1);
    writes.push([action, request.postDataJSON()]);
    const claim = action === 'claim';
    Object.assign(task, { version: task.version + 1, assignee_user_id: 'acct-1', assignee_name: '研究员',
      status: claim ? 'running' : 'queued', claimed_by_user_id: claim ? 'acct-1' : null,
      claimant_name: claim ? '研究员' : null, claimed_at: claim ? created : null });
    return route.fulfill({ json: task });
  });
  await page.goto(`${base}/projects/${projectId}/tasks/${task.id}`);
  await page.getByRole('button', { name: '认领任务' }).click();
  await page.getByRole('button', { name: '释放任务' }).waitFor();
  const assignee = page.getByRole('combobox', { name: '负责人', exact: true });
  assert.equal(await assignee.innerText(), '研究员');
  await page.getByRole('button', { name: '释放任务' }).click();
  await page.getByRole('button', { name: '认领任务' }).waitFor();
  assert.deepEqual(writes, [['claim', {}], ['release', {version: 2}]]);
  assert.equal(await assignee.innerText(), '研究员');
});

test('run detail renders dynamic metric columns without hardcoded token fields on non-LLM runs', async () => {
  // Mixed LLM + GPU + API run
  await page.goto(`${base}/projects/${projectId}/runs/${sampleRun.id}`);
  await page.getByRole('heading', { name: '分项用量明细' }).waitFor();

  const table = page.getByRole('region', { name: '分项用量明细表' });
  const headers = await table.locator('thead th').allInnerTexts();
  assert.deepEqual(headers, [
    '组件 (component)',
    '资源 (resource)',
    'cached_input_tokens',
    'calls',
    'gpu_hour',
    'input_tokens',
    'output_tokens',
    'uncached_input_tokens',
    '费用（USD）',
  ]);
  await table.getByText('deepseek-flash').waitFor();
  await table.getByText('gpt-6-luna').waitFor();
  await table.getByText('a100-gpu').waitFor();
  await table.getByText('2.5').first().waitFor();
  await table.getByText('mystery-search-api').waitFor();

  await table.locator('tbody .cost-badge.reported', { hasText: '实报' }).waitFor();
  assert.equal(await table.locator('tbody .cost-badge.estimated', { hasText: '估算' }).count(), 2);
  await table.locator('tbody .cost-badge.unpriced', { hasText: '无费率待补充' }).waitFor();
  await table.locator('tfoot .cost-badge.estimated', { hasText: '估算 $7.39' }).waitFor();

  // Pure GPU run: zero Token columns and legacy token summary row hidden
  await page.goto(`${base}/projects/${projectId}/runs/${gpuOnlyRun.id}`);
  await page.getByRole('heading', { name: '分项用量明细' }).waitFor();
  const gpuHeaders = await page.getByRole('region', { name: '分项用量明细表' }).locator('thead th').allInnerTexts();
  assert.deepEqual(gpuHeaders, ['组件 (component)', '资源 (resource)', 'gpu_hour', 'steps', '费用（USD）']);
  assert.equal(await page.getByText('输入 / 输出 tokens').count(), 0);

  // Mixed CNY + cost_reported=true + estimated_cost_usd>0 must NOT hide estimated cost or unpriced warning
  await page.goto(`${base}/projects/${projectId}/runs/${mixedCnyRun.id}`);
  const actualCostDd = page.locator('.detail-list dt', { hasText: '实际费用' }).locator('+ dd');
  await actualCostDd.waitFor();
  const costText = await actualCostDd.innerText();
  assert.ok(costText.includes('实报 $10.00'), costText);
  assert.ok(costText.includes('估算 $7.39'), costText);
  assert.ok(costText.includes('1 项待补费率'), costText);
});

test('overview and budget pages show freeform metrics/limits and keep budget visible on unpriced items', async () => {
  await page.goto(`${base}/projects/${projectId}/overview`);
  await page.getByRole('region', { name: '按组件聚合预算消耗' }).waitFor();
  await page.getByRole('region', { name: '按模型与资源聚合预算消耗' }).waitFor();
  await page.getByText('含实报 $12.00 · 按费率表估算 $6.00').waitFor();
  await page.getByText('1 项资源用量无费率待补充').waitFor();
  // Running breakdown-only GPU run shows estimated cost rather than '费用未上报'
  const liveRunCard = page.locator('.live-run', { hasText: gpuOnlyRun.name });
  await liveRunCard.getByText('估算 $10.80').waitFor();

  await page.goto(`${base}/projects/${projectId}/budget`);
  const compSection = page.getByRole('region', { name: '按组件聚合预算消耗' });
  const resSection = page.getByRole('region', { name: '按模型与资源聚合预算消耗' });
  await compSection.getByText('execution').waitFor();
  await compSection.getByText('train').waitFor();
  await compSection.getByText('gpu_hour: 2.5 / 8').waitFor();
  await compSection.getByText('retriever').waitFor();
  // Unpriced item with budget_usd=15 still displays its budget and never claims 0%
  const retrieverRow = compSection.locator('.breakdown-item', { hasText: 'retriever' });
  await retrieverRow.locator('.cost-badge.unpriced', { hasText: '无费率待补充' }).waitFor();
  await retrieverRow.getByText('/ $15.00').waitFor();
  await retrieverRow.getByText('1 项用量缺少费率').waitFor();
  await retrieverRow.getByText('calls: 500 / 30.0K').waitFor();

  await resSection.getByText('a100-gpu').waitFor();
  await resSection.getByText('已配费率').waitFor();
  await resSection.getByText('mystery-search-api').waitFor();
});

test('an unavailable rate table can be retried independently of the project draft', async () => {
  await page.route(`**/api/projects/${projectId}/pricing`, route =>
    route.fulfill({ status: 503, json: { detail: '费率读取失败' } }), { times: 1 });
  await page.goto(`${base}/projects/${projectId}/settings`);
  await page.getByRole('alert').waitFor();
  const name = page.getByLabel('项目名称');
  await name.fill('研究项目草稿');
  assert.equal(await page.getByRole('button', { name: '添加费率项' }).count(), 0);
  await page.getByRole('button', { name: '重试' }).click();
  assert.equal(await page.getByLabel('资源 1 单价 1').inputValue(), '0.1');
  assert.equal(await name.inputValue(), '研究项目草稿');
});

test('revisiting settings refreshes clean data and preserves an edited rate on a conflicting save', async () => {
  const path = `/api/projects/${projectId}/pricing`;
  await page.goto(`${base}/projects/${projectId}/settings`);
  const rate = page.getByLabel('资源 1 单价 1');
  await rate.waitFor();
  const revisit = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  pricing[0].rates[0].usd_per_unit = 2;
  const expected = structuredClone(pricing);
  await revisit();
  await page.waitForFunction(() => document.querySelector('[aria-label="资源 1 单价 1"]').value === '2', null, { timeout: 2500 });
  await rate.fill('3');
  pricing[0].rates[1].usd_per_unit = 4;
  await revisit();
  await page.route(`**${path}`, async route => {
    if (route.request().method() !== 'PUT') return route.fallback();
    savedPricingPayloads.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: { detail: '费率表已有更新' } });
  });
  await page.getByRole('button', { name: '保存费率表' }).click();
  await page.getByRole('alert').waitFor();
  assert.deepEqual(savedPricingPayloads[0].expected_items, expected);
  assert.equal(await rate.inputValue(), '3');
  await page.getByLabel('项目名称').fill('项目草稿');
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: '读取最新费率表' }).click();
  await page.getByRole('alert').waitFor({ state: 'hidden' });
  assert.equal(await rate.inputValue(), '2');
  assert.equal(await page.getByLabel('资源 1 单价 2').inputValue(), '4');
  assert.equal(await page.getByLabel('项目名称').inputValue(), '项目草稿');
});

test('project settings pricing editor allows editor role to manage freeform resource rate cards', async () => {
  role = 'editor';
  await page.goto(`${base}/projects/${projectId}/settings`);
  await page.getByRole('heading', { name: '资源费率表' }).waitFor();

  // Project name input is disabled for editor, but pricing editor is enabled
  assert.equal(await page.getByLabel('项目名称').isDisabled(), true);
  const addBtn = page.getByRole('button', { name: '添加费率项' });
  assert.equal(await addBtn.isDisabled(), false);

  await addBtn.click();
  await page.getByLabel('资源标识 2').fill('a100-gpu');
  await page.getByLabel('资源 2 指标名 1').fill('gpu_hour');
  await page.getByLabel('资源 2 计价基数 1').fill('1');
  await page.getByLabel('资源 2 单价 1').fill('2.4');

  await page.getByRole('button', { name: '保存费率表' }).click();
  await page.getByText('费率表已保存').waitFor();

  assert.equal(savedPricingPayloads.length, 1);
  assert.equal(savedPricingPayloads[0].items.length, 2);
  assert.deepEqual(savedPricingPayloads[0].items[1], {
    resource: 'a100-gpu',
    rates: [{ metric: 'gpu_hour', unit_size: 1, usd_per_unit: 2.4 }],
  });

  // Overflowing number must be rejected client-side instead of silently turning into null
  await page.getByLabel('资源 2 单价 1').fill('1e309');
  await page.getByRole('button', { name: '保存费率表' }).click();
  await page.getByRole('alert').filter({ hasText: '必须是非负有限数字' }).waitFor();
  assert.equal(savedPricingPayloads.length, 1);

  // Reverting clears dirty state, and viewer sees read-only pricing cards with no inputs or orphaned labels
  await page.getByLabel('资源 2 单价 1').fill('2.4');
  role = 'viewer';
  await page.goto(`${base}/projects/${projectId}/settings`);
  await page.locator('#pricing').getByText('gpt-6-luna').waitFor();
  assert.equal(await page.locator('#pricing input').count(), 0);
  assert.equal(await page.locator('#pricing label').count(), 0);
});
