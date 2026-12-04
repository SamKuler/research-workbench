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
  const run=await post('/runs',{project_id:project.id,name:'合成实验'});
  for(let i=0;i<22;i++) results.push(await post(`/runs/${run.id}/results`,{key:`value-${i}`,title:title('结果',i),kind:'metrics',payload:{values:{score:i}}}));
  page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
});
after(async()=>{await browser?.close();if(server && server.exitCode===null){server.kill();await once(server,'exit');}if(directory)await rm(directory,{recursive:true,force:true});assert.deepEqual(errors,[]);});

test('materials pin across doc/deck filters, survive reload, and unpin to normal order',async()=>{
  await goto('materials');await pin(docs[0].title);await firstContains('.material-row',docs[0].title);
  await page.reload();await page.getByRole('button',{name:`取消置顶：${docs[0].title}`,exact:true}).waitFor();await firstContains('.material-row',docs[0].title);
  await page.getByRole('combobox',{name:'材料类型',exact:true}).click();await page.getByRole('option',{name:'演示稿',exact:true}).click();
  assert.equal(await page.locator('.material-row').count(),1);assert((await page.locator('.material-row').textContent()).includes(docs[1].title));
  await goto('materials');await page.getByRole('button',{name:`取消置顶：${docs[0].title}`,exact:true}).click();await firstContains('.material-row',docs[1].title);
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
test('a result on page two is pinned ahead of page one and remains pinned after publishing a revision',async()=>{
  await goto('results');await page.getByRole('button',{name:'下一页',exact:true}).click();await pin(results[0].title);
  await firstContains('.result-row',results[0].title);assert(!new URL(page.url()).searchParams.has('page'));
  await post(`/runs/${results[0].run_id}/results`,{key:results[0].key,title:results[0].title,kind:'metrics',payload:{values:{score:999}},expected_revision:1});
  await page.getByRole('button',{name:'刷新结果',exact:true}).click();await firstContains('.result-row',results[0].title);
  await page.waitForFunction(()=>document.querySelector('.result-row')?.textContent.includes('v2'));
  await capture('results');
});
test('shared result pins refresh along with the automatic list refresh',async()=>{
  await goto('results');
  await page.getByRole('button',{name:`取消置顶：${results[0].title}`,exact:true}).waitFor();
  const response=await context.request.put(base+`/api/pins/result/${results[0].id}`,{data:{pinned:false}});assert.equal(response.status(),200);
  await page.getByRole('button',{name:`置顶：${results[0].title}`,exact:true}).waitFor({timeout:12000});
  assert.equal(await page.getByRole('button',{name:`置顶：${results[0].title}`,exact:true}).getAttribute('aria-pressed'),'false');
});
test('viewers see shared pins without editable controls',async()=>{
  await context.request.put(base+`/api/pins/document/${docs[0].id}`,{data:{pinned:true}});
  const invite=await post(`/projects/${project.id}/invites`,{role:'viewer'});
  const viewer=await browser.newContext({viewport:{width:1360,height:900}});
  const response=await viewer.request.post(base+'/api/auth/accept-invite',{data:{invite_token:invite.invite_token,username:'pin-viewer',password:'synthetic-viewer-password'}});assert.equal(response.status(),200);
  const readPage=await viewer.newPage();await readPage.goto(`${base}/projects/${project.id}/materials`);
  await readPage.getByRole('img',{name:`已置顶：${docs[0].title}`,exact:true}).waitFor();
  assert.equal(await readPage.locator('button.pin-control').count(),0);assert((await readPage.locator('.material-row').first().textContent()).includes(docs[0].title));
  await readPage.setViewportSize({width:390,height:844});
  await readPage.getByRole('button',{name:'打开导航',exact:true}).waitFor();
  assert.equal(await readPage.getByRole('img',{name:`已置顶：${docs[0].title}`,exact:true}).isVisible(),true);
  await viewer.close();
});
