import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, mkdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { chromium } from 'playwright';

// Run after npm --prefix web run build. The server and all data are isolated.
const root = fileURLToPath(new URL('../../../', import.meta.url));
let server, browser, context, page, directory, base, project, docs, references, tasks, milestones, results;
const errors = [];
const title = (kind, i) => `合成${kind} ${i} · 测试与复核`;
async function post(path, data) {
  const response = await context.request.post(base + '/api' + path, { data });
  assert.equal(response.status(), 200, await response.text()); return response.json();
}
async function goto(path) { await page.goto(`${base}/projects/${project.id}/${path}`); }
async function pin(name) {
  const button = page.getByRole('button', { name: `置顶：${name}`, exact: true }).first();
  await page.waitForFunction(name => [...document.querySelectorAll('button')].some(el => el.getAttribute('aria-label') === `置顶：${name}` && !el.disabled), name);
  await button.click();
  await page.getByRole('button', { name: `取消置顶：${name}`, exact: true }).first().waitFor();
}
async function firstContains(selector, text) {
  await page.waitForFunction(({selector, text}) => document.querySelector(selector)?.textContent.includes(text), {selector, text});
}
async function checkPinAlignment(panel) {
  const link = panel.locator('.overview-pin-row').first();
  const title = await link.locator('.pin-title').boundingBox();
  const meta = await link.locator('.pin-meta').boundingBox();
  assert(Math.abs(title.x - meta.x) < 1 && meta.width > 90, JSON.stringify({title, meta}));
}
async function capture(name) {
  if (!process.env.PINS_SCREENSHOTS) return;
  await mkdir(join(root, '.local/pins-ui'), {recursive:true});
  await page.screenshot({path:join(root, `.local/pins-ui/${name}-desktop.png`)});
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, `${name}: horizontal page overflow`);
  await page.getByRole('button',{name:'打开导航',exact:true}).waitFor();
  await page.screenshot({path:join(root, `.local/pins-ui/${name}-mobile.png`)});
  await page.setViewportSize({width:1360,height:900});
}
before(async () => {
  directory = await mkdtemp(join(tmpdir(), 'workbench-pin-browser-'));
  server = spawn(join(root, '.venv/bin/python'), ['-m','uvicorn','workbench.app:app','--host','127.0.0.1','--port','0'], {
    cwd:root, env:{...process.env,DATA_DIR:directory,WORKBENCH_TOKEN:'synthetic-pin-test-secret',WORKBENCH_SECURE_COOKIE:'false'}, stdio:['ignore','pipe','pipe'],
  });
  await Promise.race([new Promise((resolve,reject)=>{
    server.stderr.on('data', data => {const match=String(data).match(/http:\/\/127\.0\.0\.1:\d+/);if(match){base=match[0];resolve();}});
    server.once('exit', code=>reject(new Error(`Test server exited: ${code}`)));
  }),new Promise((_,reject)=>setTimeout(()=>reject(new Error('Test server did not start')),20000).unref())]);
  browser = await chromium.launch({channel:process.env.PLAYWRIGHT_CHANNEL || 'chrome',headless:true});
  context = await browser.newContext({viewport:{width:1360,height:900}});
  await post('/auth/login',{token:'synthetic-pin-test-secret'});
  project=await post('/projects',{name:'置顶交互测试'});
  docs=[];references=[];tasks=[];milestones=[];results=[];
  for(let i=0;i<2;i++) {
    docs.push(await post('/documents',{project_id:project.id,kind:i?'deck':'doc',title:title('材料',i)}));
    references.push(await post('/references',{project_id:project.id,title:title('文献',i),authors:'Research Team',year:2026}));
    tasks.push(await post('/tasks',{project_id:project.id,title:title('任务',i),priority:i?'p0':'p2',description:'验证列表与看板中的共享排序。'}));
    milestones.push(await post('/milestones',{project_id:project.id,title:title('阶段',i),start_date:i?'2026-01-01':'2027-01-01',deliverable:'完成结果复核'}));
  }
  const project_id = project.id;
  const parent = await post('/experiments',{project_id,title:'对照实验'});
  const child = await post('/experiments',{project_id,parent_id:parent.id,title:'对照条件'});
  const assigned = await post('/runs',{project_id,name:'合成实验',experiment_id:child.id});
  const standalone = await post('/runs',{project_id,name:'未归属运行'});
  const archive = await post('/runs',{project_id,name:'早期运行',config:{kind:'meeting_archive'}});
  for (const run of [standalone, ...Array(20).fill(assigned), archive]) {
    const i = results.length;
    results.push(await post(`/runs/${run.id}/results`,{key:`value-${i}`,title:title('结果',i),kind:'metrics',payload:{values:{score:i}}}));
  }
  page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
});
after(async()=>{await browser?.close();if(server && server.exitCode===null){server.kill();await once(server,'exit');}if(directory)await rm(directory,{recursive:true,force:true});assert.deepEqual(errors,[]);});

test('materials pin across doc/deck filters, survive reload, and unpin to normal order',async()=>{
  await goto('materials');await pin(docs[0].title);await firstContains('.material-row',docs[0].title);
  await page.reload();await page.getByRole('button',{name:`取消置顶：${docs[0].title}`,exact:true}).waitFor();await firstContains('.material-row',docs[0].title);
  await page.getByRole('combobox',{name:'材料类型',exact:true}).click();await page.getByRole('option',{name:'演示稿',exact:true}).click();
  assert.equal(await page.locator('.material-row').count(),1);assert((await page.locator('.material-row').textContent()).includes(docs[1].title));
  await goto('materials?kind=all');await page.getByRole('button',{name:`取消置顶：${docs[0].title}`,exact:true}).click();await firstContains('.material-row',docs[1].title);
  await pin(docs[0].title);await capture('materials');
});
test('references pin without opening or losing an existing draft; failed changes preserve state',async()=>{
  await goto('references');await pin(references[0].title);await firstContains('.reference-rows li',references[0].title);
  assert(!page.url().endsWith(references[0].id));
  await page.locator('.reference-row').filter({hasText:references[0].title}).click();
  const titleField=page.getByPlaceholder('填写论文原始标题',{exact:true});
  await titleField.fill('未保存的文献草稿');
  await pin(references[1].title);assert.equal(await titleField.inputValue(),'未保存的文献草稿');
  await page.route('**/api/pins/reference/*',route=>route.fulfill({status:503,json:{detail:'Synthetic failure'}}));
  await page.getByRole('button',{name:`取消置顶：${references[1].title}`,exact:true}).click();
  await page.getByRole('alert').filter({hasText:'置顶操作失败'}).waitFor();
  assert.equal(await page.getByRole('button',{name:`取消置顶：${references[1].title}`,exact:true}).getAttribute('aria-pressed'),'true');
  await page.unroute('**/api/pins/reference/*');
  page.once('dialog',dialog=>dialog.accept());await goto('references');await capture('references');
});
test('tasks keep priority and status while pinning in list and board, with keyboard access',async()=>{
  await goto('tasks');await firstContains('.task-table tbody tr',tasks[1].title);await pin(tasks[0].title);await firstContains('.task-table tbody tr',tasks[0].title);
  await page.getByRole('button',{name:'看板',exact:true}).click();
  await firstContains('.board-column .task-card',tasks[0].title);
  assert.equal(await page.getByRole('dialog').count(),0);
  const unpin=page.getByRole('button',{name:`取消置顶：${tasks[0].title}`,exact:true});await unpin.focus();await page.keyboard.press('Enter');
  await firstContains('.board-column .task-card',tasks[1].title);assert.equal(await page.getByRole('dialog').count(),0);
  await pin(tasks[0].title);await capture('tasks-board');
  await page.getByRole('button',{name:tasks[0].title,exact:true}).click();await page.getByRole('dialog').waitFor();
  await page.getByRole('button',{name:'关闭任务表单',exact:true}).click();
});
test('milestones move to pinned group while retaining scheduled dates and filters',async()=>{
  await goto('roadmap');await pin(milestones[0].title);
  await firstContains('.roadmap-month h2','已置顶');await firstContains('.roadmap-month .milestone-row',milestones[0].title);
  assert((await page.locator('.roadmap-month').first().textContent()).includes('2027.01.01'));
  await capture('roadmap');
});
test('an unassigned result moves ahead of 20 assigned results and stays pinned after a revision',async()=>{
  await goto('results');await page.getByRole('button',{name:'下一页',exact:true}).click();await pin(results[0].title);
  await firstContains('.result-row',results[0].title);assert(!new URL(page.url()).searchParams.has('page'));
  await post(`/runs/${results[0].run_id}/results`,{key:results[0].key,title:results[0].title,kind:'metrics',payload:{values:{score:999}},expected_revision:1});
  await page.getByRole('button',{name:'刷新结果',exact:true}).click();await firstContains('.result-row',results[0].title);
  await page.waitForFunction(()=>document.querySelector('.result-row')?.textContent.includes('v2'));
  await capture('results');
});
test('pinning a fixed revision from page two preserves the detail heading and controls',async()=>{
  await goto('results?page=2');
  const row = page.locator('.result-title').first();
  const name = await row.innerText();
  await row.click();
  await page.locator('.result-history summary').click();
  await page.locator('.result-history [role=combobox]').click();
  await page.getByRole('option',{name:/固定 v1/}).click();
  const heading = page.locator('.page-heading');
  const copy = heading.getByRole('button',{name:'复制固定版本链接 v1'});
  await page.locator('.reference-mode').filter({hasText:'固定 v1'}).waitFor();
  await copy.waitFor();
  const path = page.url();
  await pin(name);
  assert.equal(page.url(), path);
  assert(await heading.getByRole('heading',{name,exact:true}).isVisible());
  assert(await copy.isVisible());
  await heading.getByRole('button',{name:`取消置顶：${name}`}).click();
  await heading.getByRole('button',{name:`置顶：${name}`,exact:true}).waitFor();
});
test('shared result pins refresh along with the automatic list refresh',async()=>{
  await context.request.put(base+`/api/pins/result/${results[0].id}`,{data:{pinned:true}});
  await goto('results?search='+encodeURIComponent(results[0].title));
  await page.getByRole('button',{name:`取消置顶：${results[0].title}`,exact:true}).waitFor();
  const response=await context.request.put(base+`/api/pins/result/${results[0].id}`,{data:{pinned:false}});assert.equal(response.status(),200);
  await page.getByRole('button',{name:`置顶：${results[0].title}`,exact:true}).waitFor({timeout:12000});
  assert.equal(await page.getByRole('button',{name:`置顶：${results[0].title}`,exact:true}).getAttribute('aria-pressed'),'false');
});
test('pinning an archived result from the second page reveals it at the top of the first page', async () => {
  const item = results.at(-1);
  await goto('results?page=2');
  const archive = page.getByRole('button',{name:'历史预实验'});
  await archive.click();
  await pin(item.title);
  await page.waitForURL(`**/projects/${project.id}/results`);
  await page.locator('.result-title').nth(19).waitFor();
  assert.equal(await page.locator('.result-title').first().innerText(), item.title);
  assert.equal(await archive.getAttribute('aria-expanded'), 'true');
  const reset = await context.request.put(base+`/api/pins/result/${item.id}`,{data:{pinned:false}});
  assert.equal(reset.status(),200);
});
async function createViewer(viewport) {
  const invite=await post(`/projects/${project.id}/invites`,{role:'viewer'});
  const viewer=await browser.newContext({viewport});
  const response=await viewer.request.post(base+'/api/auth/accept-invite',{data:{invite_token:invite.invite_token,username:'pin-viewer-'+viewport.width,password:'synthetic-viewer-password'}});
  assert.equal(response.status(),200);
  return viewer;
}
test('viewers see shared pins without editable controls',async()=>{
  await context.request.put(base+`/api/pins/document/${docs[0].id}`,{data:{pinned:true}});
  const viewer=await createViewer({width:1360,height:900});
  const readPage=await viewer.newPage();await readPage.goto(`${base}/projects/${project.id}/materials`);
  await readPage.getByRole('img',{name:`已置顶：${docs[0].title}`,exact:true}).waitFor();
  assert.equal(await readPage.locator('button.pin-control').count(),0);assert((await readPage.locator('.material-row').first().textContent()).includes(docs[0].title));
  await readPage.setViewportSize({width:390,height:844});
  await readPage.getByRole('button',{name:'打开导航',exact:true}).waitFor();
  assert.equal(await readPage.getByRole('img',{name:`已置顶：${docs[0].title}`,exact:true}).isVisible(),true);
  await viewer.close();
});

test('overview gathers all pin kinds, filters and expands them, and links directly to details',async()=>{
  for (const [kind,item] of [['document',docs[0]],['document',docs[1]],['reference',references[0]],['reference',references[1]],['result',results[0]],['task',tasks[0]],['milestone',milestones[0]]]) {
    const response=await context.request.put(base+`/api/pins/${kind}/${item.id}`,{data:{pinned:true}});assert.equal(response.status(),200);
  }
  await goto('overview');
  const panel=page.getByRole('region',{name:'项目置顶',exact:true});
  await panel.getByRole('button',{name:'展开全部（7）',exact:true}).click();
  assert.equal(await panel.locator('.overview-pin-row').count(),7);
  await checkPinAlignment(panel);
  for (const [item,suffix] of [[docs[0],`materials/doc/${docs[0].id}`],[docs[1],`materials/deck/${docs[1].id}`],[references[0],`references/${references[0].id}`],[results[0],`results/${results[0].id}`],[tasks[0],`tasks/${tasks[0].id}`],[milestones[0],`roadmap/${milestones[0].id}`]]) {
    assert.equal(await panel.getByRole('link').filter({hasText:item.title}).getAttribute('href'),`/projects/${project.id}/${suffix}`);
  }
  await panel.getByRole('combobox',{name:'置顶类型',exact:true}).click();await page.getByRole('option',{name:'材料（2）',exact:true}).click();
  assert.equal(await panel.locator('.overview-pin-row').count(),2);
  await panel.getByRole('combobox',{name:'置顶类型',exact:true}).click();await page.getByRole('option',{name:'全部类型（7）',exact:true}).click();
  assert.equal(await panel.locator('.overview-pin-row').count(),6);
  await capture('overview');
  await panel.getByRole('link').filter({hasText:tasks[0].title}).click();await page.getByRole('dialog').waitFor();
  assert(page.url().endsWith('/tasks/'+tasks[0].id));await page.getByRole('button',{name:'关闭任务表单',exact:true}).click();
});

test('overview unpins without navigating and preserves content on transient read errors',async()=>{
  await goto('overview');
  const panel=page.getByRole('region',{name:'项目置顶',exact:true});
  await panel.getByRole('button',{name:`取消置顶：${milestones[0].title}`,exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.overview-pin-row').length===6);
  assert(page.url().endsWith('/overview'));
  const entries=await (await context.request.get(base+`/api/pins?project_id=${project.id}`)).json();assert(!entries.some(item=>item.resource_id===milestones[0].id));
  await page.route('**/api/pins?**',route=>route.fulfill({status:503,json:{detail:'Synthetic failure'}}));
  await panel.getByRole('button',{name:'刷新项目置顶',exact:true}).click();await panel.getByRole('alert').waitFor();
  assert.equal(await panel.locator('.overview-pin-row').count(),6);
  await page.reload();await panel.getByRole('alert').waitFor();assert.equal(await panel.locator('.pin-empty').count(),0);
  await page.unroute('**/api/pins?**');await panel.getByRole('button',{name:'刷新置顶状态',exact:true}).click();await panel.locator('.overview-pin-row').first().waitFor();
  await page.route('**/api/pins?**',route=>route.fulfill({status:404,json:{detail:'Resource not found'}}));
  await panel.getByRole('button',{name:'刷新项目置顶',exact:true}).click();await panel.getByRole('alert').waitFor();assert.equal(await panel.locator('.overview-pin-row').count(),0);
  await page.unroute('**/api/pins?**');
});

test('overview shared links remain usable for viewers on mobile and empty projects explain pinning',async()=>{
  await context.request.put(base+`/api/pins/reference/${references[1].id}`,{data:{pinned:true}});
  const reader=await createViewer({width:390,height:844});
  const readPage=await reader.newPage();await readPage.goto(`${base}/projects/${project.id}/overview`);
  const panel=readPage.getByRole('region',{name:'项目置顶',exact:true});await panel.locator('.overview-pin-row').first().waitFor();
  await checkPinAlignment(panel);
  assert.equal(await panel.locator('button.pin-control').count(),0);
  assert.equal(await readPage.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await panel.getByRole('link').filter({hasText:references[1].title}).click();await readPage.waitForURL(`**/references/${references[1].id}`);await reader.close();
  const emptyProject=await post('/projects',{name:'Empty synthetic project'});
  await page.goto(`${base}/projects/${emptyProject.id}/overview`);
  await page.locator('.pin-empty').waitFor();assert.equal(await page.locator('.overview-pin-row').count(),0);
});
