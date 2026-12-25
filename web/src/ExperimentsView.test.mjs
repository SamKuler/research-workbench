import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
let server, browser, page, base, experiments, runs, requests, errors, role, conflict;
const created = '2026-12-01T01:00:00+00:00';
const summary = () => ({ runs_total: 0, running: 0, completed: 0, failed: 0, cancelled: 0, stale: 0, cost_usd: 0, cost_cny: 0, total_cost_usd: 0, estimated_cost_usd: 0, unreported_runs: 0, unconverted_runs: 0, target_runs: 1, achieved_runs: 0, percent: 0 });
const makeExperiment = (id, title, parent_id = null) => ({ id, project_id: 'alpha', title, parent_id, description: '', config: {}, task_id: null, milestone_id: null, budget_usd: null, budget_cny: null, target_runs: 1, due_at: null, created_at: created, updated_at: created, version: 1, deleted_at: null, summary: summary() });
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host','127.0.0.1','--port','0'], { cwd: web, stdio: ['ignore','pipe','pipe'] });
  await Promise.race([new Promise((resolve,reject) => { server.stdout.on('data', data => { const m = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if(m) { base = m[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }),new Promise((_,reject) => setTimeout(() => reject(new Error('Vite timeout')),20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', headless: true });
});
after(async () => { await browser?.close(); if(server && server.exitCode === null) { server.kill(); await once(server,'exit'); } });
beforeEach(async () => {
  page = await browser.newPage({ viewport: {width:1440,height:950} });page.setDefaultTimeout(10000);
  experiments = [makeExperiment('root','合成检测评测'), makeExperiment('child','合成条件 A','root')];
  runs = [{ id:'run', project_id:'alpha', experiment_id:null, parent_run_id:null, task_id:null, name:'合成历史运行', status:'completed', stage:'完成', config:{seed:1}, total:20,completed:20,cost_usd:2,cost_cny:0,cost_reported:true,input_tokens:0,output_tokens:0,result_id:'output',created_at:created,heartbeat_at:created,finished_at:created,is_stale:false }];
  requests=[];errors=[];role='owner';conflict=false;page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/**',async route=>{
    const req=route.request(),u=new URL(req.url()),method=req.method(),body=req.postDataJSON();requests.push({path:u.pathname,query:u.searchParams,method,body});
    if(u.pathname==='/api/auth/me') return route.fulfill({json:{ok:true,id:'account',username:'synthetic',display_name:'合成账号',is_admin:false,version:1}});
    if(u.pathname==='/api/projects') return route.fulfill({json:[{id:'alpha',name:'合成项目',description:'',role,external_links:[],budget_usd:null,created_at:created}]});
    if(u.pathname==='/api/tasks') return route.fulfill({json:[{id:'task',title:'合成任务'}]});
    if(u.pathname==='/api/milestones') return route.fulfill({json:[{id:'milestone',title:'合成里程碑'}]});
    if(u.pathname==='/api/experiments') {
      if(method==='POST') {const row={...makeExperiment(`new-${experiments.length}`,body.title,body.parent_id),...body};experiments.push(row);return route.fulfill({json:row});}
      return route.fulfill({json:experiments});
    }
    if(/^\/api\/experiments\/[^/]+$/.test(u.pathname)) {
      const row=experiments.find(r=>r.id===u.pathname.split('/')[3]);if(!row) return route.fulfill({status:404,json:{detail:'实验不存在'}});
      if(method==='PATCH') {if(conflict)return route.fulfill({status:409,json:{detail:'version changed'}});Object.assign(row,body,{version:row.version+1});}
      if(method==='DELETE') {experiments=experiments.filter(e=>e.id!==row.id);return route.fulfill({status:204});}
      return route.fulfill({json:{...row,children:experiments.filter(c=>c.parent_id===row.id)}});
    }
    if(u.pathname==='/api/runs') {let data=runs;if(u.searchParams.get('unassigned')==='true')data=data.filter(r=>!r.experiment_id);const eid=u.searchParams.get('experiment_id');if(eid)data=data.filter(r=>r.experiment_id===eid||experiments.some(e=>e.id===r.experiment_id&&e.parent_id===eid));return route.fulfill({json:data});}
    if(u.pathname==='/api/runs/run/experiment'){runs[0].experiment_id=body.experiment_id;return route.fulfill({json:runs[0]});}
    if(u.pathname==='/api/runs/run/related')return route.fulfill({json:runs});
    if(u.pathname==='/api/runs/run')return route.fulfill({json:runs[0]});
    if(u.pathname==='/api/results')return route.fulfill({json:[]});
    if(u.pathname==='/api/results/output')return route.fulfill({json:{id:'output',project_id:'alpha',run_id:'run',title:'合成结果',kind:'metrics',key:'score',revision:1,status:'final',metrics:{score:0.9},counts:{},payload:{values:{score:0.9}},source_config:{},created_at:created}});
    return route.fulfill({json:[]});
  });
});
afterEach(async()=>{assert.deepEqual(errors,[]);await page.close();});
const select=async(name,label)=>{await page.getByRole('combobox',{name,exact:true}).click();await page.getByRole('option',{name:label,exact:true}).click();};
const open=async(id='')=>{await page.goto(`${base}/projects/alpha/experiments${id?'/'+id:''}`);await page.getByRole('button',{name:'刷新实验',exact:true}).waitFor();};
test('create root and child with task, milestone, budgets and configuration',async()=>{
  await open();await page.getByRole('button',{name:'新建实验',exact:true}).click();await page.getByLabel('名称',{exact:true}).fill('合成新实验');await page.getByRole('button',{name:'保存',exact:true}).click();await page.getByRole('heading',{name:'合成新实验',exact:true}).waitFor();
  await page.getByRole('button',{name:'新建子实验',exact:true}).click();await page.getByLabel('名称',{exact:true}).fill('合成消融条件');await select('实验关联任务','合成任务');await select('实验里程碑','合成里程碑');await page.getByLabel('预算（USD）',{exact:true}).fill('15');await page.getByLabel('预算（CNY）',{exact:true}).fill('25');await page.getByLabel('目标成功运行数').fill('3');await page.locator('.experiment-fields summary').click();await page.getByLabel('JSON 配置').fill('{"temperature":0.3}');await page.getByRole('button',{name:'保存',exact:true}).click();await page.getByRole('heading',{name:'合成消融条件',exact:true}).waitFor();
  const payload=requests.filter(r=>r.path==='/api/experiments'&&r.method==='POST').at(-1).body;assert.equal(payload.parent_id,'new-2');assert.equal(payload.task_id,'task');assert.equal(payload.milestone_id,'milestone');assert.equal(payload.budget_usd,15);assert.equal(payload.budget_cny,25);assert.equal(payload.target_runs,3);assert.deepEqual(payload.config,{temperature:0.3});
  await page.getByRole('button',{name:'Python 接入',exact:true}).click();assert.match(await page.locator('.experiment-code').innerText(),/experiment_id="new-3"/);assert.match(await page.locator('.experiment-code').innerText(),/execute_experiment\(/);
});
test('editing preserves deleted links and timestamp precision; stale save retains draft',async()=>{
  experiments[1].task_id='deleted-task';experiments[1].due_at='2026-12-30T02:13:44.123Z';await open('child');await page.getByRole('button',{name:'编辑',exact:true}).click();await page.getByLabel('名称',{exact:true}).fill('改名条件');conflict=true;await page.getByRole('button',{name:'保存',exact:true}).click();await page.getByRole('alert').filter({hasText:'已被其他成员修改'}).waitFor();assert.equal(await page.getByLabel('名称',{exact:true}).inputValue(),'改名条件');assert.deepEqual(requests.filter(r=>r.method==='PATCH').at(-1).body,{title:'改名条件',version:1});
});
test('assign a completed run and reach experiment-scoped results at desktop and mobile widths',async()=>{
  await open('child');await page.getByRole('button',{name:'关联已有运行',exact:true}).click();await page.getByRole('button',{name:'关联',exact:true}).click();await page.getByRole('status').filter({hasText:'已关联'}).waitFor();await page.getByRole('button',{name:'关闭运行关联'}).click();await page.getByRole('link',{name:'合成历史运行',exact:true}).waitFor();assert.equal(runs[0].experiment_id,'child');
  for(const width of [1440,390,320]){await page.setViewportSize({width,height:950});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));}
  await page.getByRole('link',{name:'结果与对比',exact:true}).click();await page.getByRole('link',{name:'返回所属实验',exact:true}).waitFor();assert(requests.some(r=>r.path==='/api/results'&&r.query.get('experiment_id')==='child'));await page.getByRole('link',{name:'返回所属实验',exact:true}).click();await page.getByRole('link',{name:'合成历史运行',exact:true}).click();await page.getByRole('button',{name:'设置归属',exact:true}).click();await select('运行所属子实验','未归属');await page.getByRole('button',{name:'保存归属',exact:true}).click();await page.getByRole('button',{name:'设置归属',exact:true}).waitFor();assert.equal(runs[0].experiment_id,null);
});
test('viewers can inspect hierarchy and results without management controls',async()=>{
  role='viewer';await open('root');await page.getByRole('link',{name:'合成条件 A',exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'编辑',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'新建子实验',exact:true}).count(),0);await page.getByRole('link',{name:'合成条件 A',exact:true}).click();assert.equal(await page.getByRole('button',{name:'关联已有运行',exact:true}).count(),0);await page.getByRole('link',{name:'结果与对比',exact:true}).waitFor();
});

test('relation labels distinguish pending, failed and successfully missing options',async()=>{
  experiments[1].task_id='task';experiments[1].milestone_id='milestone';
  let release;const held=new Promise(resolve=>release=resolve);
  await page.route(/\/api\/tasks\?/,async route=>{await held;await route.fulfill({status:503,json:{detail:'任务选项暂时不可用'}});});
  await open('child');await page.getByRole('button',{name:'编辑',exact:true}).click();
  assert.match(await page.getByRole('combobox',{name:'实验关联任务',exact:true}).innerText(),/读取中/);
  assert.equal(await page.getByText('原关联任务（已移至回收站）',{exact:true}).count(),0);
  release();await page.getByRole('alert').filter({hasText:'任务选项暂时不可用'}).waitFor();
  assert.match(await page.getByRole('combobox',{name:'实验关联任务',exact:true}).innerText(),/读取失败/);
  await page.unroute(/\/api\/tasks\?/);await page.getByRole('button',{name:'重试选项',exact:true}).click();
  await page.getByRole('combobox',{name:'实验关联任务',exact:true}).filter({hasText:'合成任务'}).waitFor();
  assert.equal(await page.getByRole('combobox',{name:'实验里程碑',exact:true}).innerText(),'合成里程碑');
});

test('run relation read failure never presents the child as deleted',async()=>{
  runs[0].experiment_id='child';
  let release;const held=new Promise(resolve=>release=resolve);
  await page.route(/\/api\/experiments\?/,async route=>{await held;await route.fulfill({status:503,json:{detail:'实验归属读取失败'}});});
  await page.goto(`${base}/projects/alpha/runs/run`);
  await page.getByText('所属子实验读取中…',{exact:true}).waitFor();assert.equal(await page.getByText('子实验已移至回收站',{exact:true}).count(),0);
  release();await page.getByText('所属子实验读取失败',{exact:true}).waitFor();assert.equal(await page.getByText('子实验已移至回收站',{exact:true}).count(),0);
  await page.unroute(/\/api\/experiments\?/);await page.locator('.run-experiment-link').getByRole('button',{name:'重试',exact:true}).click();
  await page.locator('.run-experiment-link').getByRole('link',{name:'合成条件 A',exact:true}).waitFor();
});

test('failed assignment fetch has a retry state; mobile child actions remain beside titles',async()=>{
  await open('root');await page.setViewportSize({width:320,height:950});
  const row=page.locator('.child-list > li').first();await row.waitFor();
  const title = await row.locator('.experiment-row-main').boundingBox();
  const progress = await row.locator('.experiment-row-progress').boundingBox();
  const actions = await row.locator('.row-links').getByRole('link').all();
  assert.equal(actions.length, 2);
  for (const action of actions) {
    const bounds = await action.boundingBox();
    assert(bounds.x >= title.x + title.width && bounds.x + bounds.width <= 320);
    assert(bounds.y < progress.y && title.y < progress.y);
  }
  await page.getByRole('link',{name:'合成条件 A',exact:true}).click();
  let fail=true;
  await page.route(/\/api\/runs\?/,async route=>{if(new URL(route.request().url()).searchParams.get('unassigned')==='true'&&fail)return route.fulfill({status:503,json:{detail:'待关联运行暂时不可用'}});return route.fallback();});
  await page.getByRole('button',{name:'关联已有运行',exact:true}).click();await page.getByRole('alert').filter({hasText:'待关联运行暂时不可用'}).waitFor();
  assert.equal(await page.getByText('没有匹配的未归属运行。',{exact:true}).count(),0);
  fail=false;runs=[];await page.locator('.assign-dialog').getByRole('button',{name:'重试',exact:true}).click();await page.getByText('没有匹配的未归属运行。',{exact:true}).waitFor();
});

test('linked instructions copy the task source, update on refresh and disappear after unlinking', async () => {
  const text = '## 交付\n运行 `python check.py`\n\n记录实际 Token。';
  const task = { id: 'task', title: '验收', agent_instructions: text };
  Object.assign(experiments[1], {task_id: task.id, task});
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: async value => { window.copied = value; } },
  }));
  await open('child');
  const copy = page.getByRole('button', {name:'复制指令'});
  await page.getByRole('heading', {name:'交付'}).waitFor();
  await copy.click();
  assert.equal(await page.evaluate(() => window.copied), text);
  task.agent_instructions = '更新后的验收范围';
  await page.getByRole('button', {name:'刷新实验'}).click();
  await page.getByText(task.agent_instructions, {exact:true}).waitFor();
  await copy.click();
  assert.equal(await page.evaluate(() => window.copied), task.agent_instructions);
  experiments[1].task = null;
  await page.getByRole('button', {name:'刷新实验'}).click();
  await copy.waitFor({state:'detached'});
  assert.equal(await page.getByText(task.agent_instructions).count(), 0);
});

test('results separate experiments, unassigned runs and archives and retain the disclosure on return', async () => {
  const result = {project_id:'alpha', key:'score', kind:'metrics', revision:1, status:'final',
    created_at:created, run_id:'run', run_name:'普通运行', source_config:{}};
  const rows = [
    {...result, id:'output', title:'有效指标', parent_id:'root', parent_title:'合成检测评测', experiment_id:'child', experiment_title:'合成条件 A'},
    {...result, id:'ordinary', title:'未分组指标'},
    {...result, id:'history', title:'早期指标', run_id:'old', run_name:'先导验证', is_archive:true},
  ];
  await page.route('**/api/results?*', route => {
    const query = new URL(route.request().url()).searchParams;
    const visible = query.get('hide_empty_summaries') === 'true' ? rows : [...rows,
      {...rows[2], id:'empty', key:'summary', kind:'classification', title:'导入摘要'}];
    return route.fulfill({json:visible.filter(row => row.title.includes(query.get('search') || ''))});
  });
  await page.goto(base+'/projects/alpha/results');
  const history = page.getByRole('button',{name:'历史预实验'});
  await history.waitFor();
  assert.equal(await history.getAttribute('aria-expanded'), 'false');
  const latest = page.getByRole('region',{name:'合成检测评测'});
  assert.equal(await latest.getByRole('link',{name:'合成条件 A'}).getAttribute('href'), '/projects/alpha/experiments/child');
  assert.equal(await page.getByRole('region',{name:'未归属实验'}).locator('.result-title').count(), 1);
  await history.click();
  assert.equal(await page.getByRole('link',{name:'导入摘要',exact:true}).count(), 0);
  await latest.getByRole('link',{name:'有效指标',exact:true}).click();
  await page.getByRole('button',{name:'返回结果列表'}).click();
  await page.getByRole('link',{name:'早期指标',exact:true}).waitFor();
  await page.getByLabel('显示空摘要').check();
  await page.getByRole('link',{name:'导入摘要',exact:true}).waitFor();
  await page.getByRole('link',{name:'研究材料',exact:true}).click();
  await page.getByRole('heading',{name:'研究材料',exact:true}).waitFor();
  await page.getByRole('link',{name:'结果与图表',exact:true}).click();
  await page.getByRole('link',{name:'导入摘要',exact:true}).waitFor();
  assert(await page.getByLabel('显示空摘要').isChecked());
  await page.getByLabel('显示空摘要').uncheck();
  await page.getByRole('link',{name:'导入摘要',exact:true}).waitFor({state:'detached'});
  await page.getByRole('searchbox').fill('早期');
  await page.getByRole('link',{name:'早期指标',exact:true}).waitFor();
  for (const width of [390,320]) {
    await page.setViewportSize({width,height:800});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
});

test('a condition in trash stays under its parent and collapsing page one leaves page two open', async () => {
  const rows = Array.from({length:21}, (_, i) => ({
    id:'result-'+i, project_id:'alpha', key:'key-'+i, kind:'metrics', title:'评测 '+i, revision:1,
    status:'final', created_at:created, run_id:'run', run_name:'原始运行', source_config:{},
    parent_id:'root', parent_title:'合成检测评测', experiment_id:'child', experiment_title:null,
  }));
  await page.route('**/api/results?*', route => {
    const query = new URL(route.request().url()).searchParams;
    const offset = Number(query.get('offset'));
    return route.fulfill({json:rows.slice(offset, offset + Number(query.get('limit')))});
  });
  await page.goto(base+'/projects/alpha/results?experiment_id=root');
  const parent = page.getByRole('region',{name:'合成检测评测'});
  await parent.getByText('已移至回收站的子实验',{exact:true}).waitFor();
  assert.equal(await parent.locator('a[href$="/experiments/child"]').count(), 0);
  assert.equal(await parent.locator('.result-title').count(), 20);
  await page.getByRole('button',{name:'折叠本页'}).click();
  assert.equal(await parent.locator('.result-title').count(), 0);
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await parent.getByRole('link',{name:'评测 20',exact:true}).waitFor();
  assert.equal(await parent.locator('.result-title').count(), 1);
});

test('a reassigned run opens its results without the previous list scope', async () => {
  runs[0].experiment_id = 'child';
  await page.goto(base+'/projects/alpha/runs?experiment_id=child');
  await page.getByRole('link',{name:'合成历史运行',exact:true}).click();
  await page.getByRole('button',{name:'设置归属'}).click();
  await select('运行所属子实验', '未归属');
  await page.getByRole('button',{name:'保存归属'}).click();
  await page.locator('.assignment-current').getByText('未归属',{exact:true}).waitFor();
  await page.getByRole('link',{name:'查看结果',exact:true}).click();
  await page.locator('.results-page .empty').waitFor();
  const query = requests.filter(r => r.path === '/api/results').at(-1).query;
  assert.equal(query.get('run_id'), 'run');
  assert.equal(query.has('experiment_id'), false);
});

test('matching a child opens its experiment and scopes the run and result shortcuts', async () => {
  runs[0].experiment_id = 'child';
  await open();
  await page.getByRole('link', { name: '合成检测评测', exact: true }).waitFor();
  const input = page.getByRole('searchbox', { name: '搜索实验' });
  await input.fill('条件 A');
  const child = page.getByRole('link', { name: '合成条件 A', exact: true });
  await child.waitFor();
  await page.getByRole('button', { name: '收起合成检测评测的子实验' }).click();
  assert.equal(await child.count(), 0);
  await page.getByRole('button', { name: '展开合成检测评测的子实验' }).click();
  await page.getByRole('link', { name: '查看合成条件 A的运行' }).click();
  await page.locator('.run-table tbody tr').waitFor();
  assert.equal(requests.filter(r => r.path === '/api/runs').at(-1).query.get('experiment_id'), 'child');
  await page.getByRole('link', { name: '查看合成历史运行的结果' }).click();
  await page.locator('.results-page .empty').waitFor();
  const query = requests.filter(r => r.path === '/api/results').at(-1).query;
  assert.equal(query.get('experiment_id'), 'child');
  assert.equal(query.get('run_id'), 'run');
});

test('adding a result from a filtered list posts to the selected run, not the newest run', async () => {
  runs.unshift({ ...runs[0], id: 'recent', name: '另一条运行' });
  const submissions = [];
  await page.route('**/api/runs/*/results', route => {
    submissions.push({ url: new URL(route.request().url()), body: route.request().postDataJSON() });
    return route.fulfill({ json: { id: 'output', title: '指标', revision: 1 } });
  });
  await page.goto(base + '/projects/alpha/results?run=run');
  await page.getByRole('button', { name: '添加结果', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('结果标题', { exact: true }).fill('指标');
  await dialog.getByLabel('结果标识', { exact: true }).fill('test-score');
  await dialog.getByLabel('指标名称', { exact: true }).fill('accuracy');
  await dialog.getByLabel('数值', { exact: true }).fill('0.92');
  await dialog.getByRole('button', { name: '保存结果' }).click();
  await page.waitForURL('**/projects/alpha/results/output?run=run');
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].url.pathname, '/api/runs/run/results');
  assert.deepEqual(submissions[0].body.payload.values, { accuracy: 0.92 });
});

test('experiment, run and result names share typography across desktop and narrow lists', async () => {
  const result = { id: 'score', project_id: 'alpha', key: 'score', kind: 'metrics', revision: 1,
    status: 'final', created_at: created, run_id: 'run', run_name: runs[0].name, title: '验证指标', source_config: {} };
  await page.route('**/api/results?*', route => route.fulfill({ json: [result] }));
  let baseline;
  for (const [path, name] of [['experiments', experiments[0].title], ['runs', runs[0].name], ['results', result.title]]) {
    await page.goto(`${base}/projects/alpha/${path}`);
    const link = page.getByRole('link', { name, exact: true });
    await link.waitFor();
    for (const width of [1440, 320]) {
      await page.setViewportSize({ width, height: 900 });
      const typography = await link.evaluate(element => {
        const css = getComputedStyle(element);
        return [css.fontFamily, css.fontSize, css.fontWeight, css.lineHeight, css.letterSpacing, css.color, css.textDecorationLine];
      });
      baseline ??= typography;
      assert.deepEqual(typography, baseline, `${path} at ${width}px`);
    }
  }
});
