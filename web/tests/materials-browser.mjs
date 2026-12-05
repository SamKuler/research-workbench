import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'vite';
import { fileURLToPath } from 'node:url';
import vue from '@vitejs/plugin-vue';
import { chromium } from 'playwright';
const root=fileURLToPath(new URL('..', import.meta.url));
const cacheDir=await mkdtemp(join(tmpdir(), 'materials-vite-'));
const harness=`import {createApp, computed, h} from 'vue';
import {createRouter,createWebHistory,RouterView,RouterLink} from 'vue-router';
import Materials from '/src/views/MaterialsView.vue';
import {projectRoleKey} from '/src/lib/access.ts';
import '/src/style.css';
const Detail={render:()=>h('div',{style:'height:1200px'},[h('h1','Material detail'),h(RouterLink,{to:'/projects/p/materials'},()=> 'Back')])};
const router=createRouter({history:createWebHistory(),routes:[{path:'/projects/:projectId/materials',component:Materials,props:true},{path:'/projects/:projectId/materials/doc/:itemId',component:Detail}]});
const app=createApp({render:()=>h(RouterView)});app.provide(projectRoleKey,computed(()=> 'owner'));app.use(router).mount('#app');window.testRouter=router;`;
const server=await createServer({root,cacheDir,configFile:false,plugins:[vue(),{name:'test-harness',resolveId(id){if(id==='/src/__materials_harness.ts')return id;},load(id){if(id==='/src/__materials_harness.ts')return harness;},configureServer(server){server.middlewares.use((req,res,next)=>{if(req.url==='/__harness.js'){res.setHeader('Content-Type','text/javascript');res.end(harness);}else if(req.url?.startsWith('/projects/')){res.setHeader('Content-Type','text/html');res.end('<!doctype html><div id="app"></div><script type="module" src="/src/__materials_harness.ts"></script>');}else next();});}}],server:{host:'127.0.0.1',port:0}});await server.listen();
const base=`http://127.0.0.1:${server.httpServer.address().port}`;
const browser=await chromium.launch({headless:true,channel:process.env.PLAYWRIGHT_CHANNEL || 'chrome'});const page=await browser.newPage({viewport:{width:1200,height:700}});
let docs=Array.from({length:50},(_,i)=>({id:`d${i}`,project_id:'p',kind:'doc',title:`Material ${String(i).padStart(2,'0')}`,version:1,archived_at:null,updated_at:'2026-12-05T00:00:00Z',content:{}}));let fail=true, consent=true;const mutations=[];const errors=[];
page.on('pageerror',e=>errors.push(String(e)));page.on('dialog',dialog=>consent ? dialog.accept() : dialog.dismiss());
await page.route('**/api/**',async route=>{const request=route.request(),url=new URL(request.url()),path=url.pathname;
if(path==='/api/pins')return route.fulfill({json:[{kind:'document',resource_id:'d0',pinned_at:'2026-12-05'}]});
if(path==='/api/documents')return route.fulfill({json:docs});
const match=path.match(/^\/api\/documents\/(d\d+)(\/archive)?$/);if(!match)return route.fulfill({status:404,json:{detail:path}});
const doc=docs.find(d=>d.id===match[1]);if(request.method()==='GET')return route.fulfill({json:doc});
mutations.push({id:doc.id,method:request.method(),body:request.postDataJSON(),version:url.searchParams.get('version')});
if(doc.id==='d1'&&fail){fail=false;doc.version++;return route.fulfill({status:409,json:{detail:'version changed'}});}
if(request.method()==='DELETE'){assert.equal(Number(url.searchParams.get('version')),doc.version);docs=docs.filter(d=>d!==doc);return route.fulfill({status:204});}
const body=request.postDataJSON();assert.equal(body.version,doc.version);doc.version++;doc.archived_at=body.archived?'2026-12-05':null;return route.fulfill({json:doc});});
try{
await page.goto(`${base}/projects/p/materials`);await page.getByRole('link',{name:'Material 00',exact:true}).waitFor();
for(const width of [320,390]) {
 await page.setViewportSize({width,height:844});
 const layout=await page.locator('.material-row').first().evaluate(row=>({titleWidth:row.querySelector('.material-info').getBoundingClientRect().width,actionsRight:row.querySelector('.material-actions').getBoundingClientRect().right,viewport:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth}));
 assert.ok(layout.titleWidth>=160,`material title is squeezed to ${layout.titleWidth}px at ${width}px`);
 assert.ok(layout.actionsRight<=layout.viewport,'material actions must remain within the viewport');
 assert.equal(layout.overflow,false);
}
await page.setViewportSize({width:1200,height:700});
await page.getByRole('checkbox',{name:'选择：Material 00',exact:true}).check();await page.getByRole('checkbox',{name:'选择：Material 01',exact:true}).check();await page.getByRole('button',{name:'归档所选',exact:true}).click();
await page.getByText('1 份材料处理失败',{exact:true}).waitFor();assert.equal(await page.getByRole('checkbox',{name:'选择：Material 01',exact:true}).isChecked(),true);assert.equal(await page.getByRole('checkbox',{name:'选择：Material 00',exact:true}).count(),0);
await page.getByRole('button',{name:'重试失败项',exact:true}).click();await page.getByRole('checkbox',{name:'选择：Material 01',exact:true}).waitFor({state:'detached'});assert.equal(mutations.at(-1).body.version,2);
await page.getByRole('button',{name:/已归档/}).click();assert.equal(await page.getByRole('button',{name:'取消置顶：Material 00',exact:true}).getAttribute('aria-pressed'),'true');await page.getByRole('checkbox',{name:'选择当前结果',exact:true}).check();await page.getByRole('button',{name:'恢复归档所选',exact:true}).click();await page.getByText('已恢复归档 2 份材料。',{exact:true}).waitFor();
await page.getByRole('button',{name:'返回当前材料',exact:true}).click();await page.getByRole('checkbox',{name:'选择：Material 00',exact:true}).check();await page.getByRole('checkbox',{name:'选择：Material 01',exact:true}).check();consent=false;const beforeCancel=mutations.length;await page.getByRole('button',{name:'将所选移入回收站',exact:true}).click();assert.equal(mutations.length,beforeCancel);consent=true;await page.getByRole('button',{name:'将所选移入回收站',exact:true}).click();await page.getByText('已移入回收站 2 份材料。',{exact:true}).waitFor();assert.equal(docs.length,48);
await page.getByRole('searchbox',{name:'搜索研究材料'}).fill('Material');await page.waitForFunction(()=>window.testRouter.currentRoute.value.query.q==='Material');await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));await page.evaluate(()=>window.scrollTo(0,900));assert.ok(await page.evaluate(()=>window.scrollY)>800);await page.locator('.material-title').nth(16).click();await page.getByRole('heading',{name:'Material detail'}).waitFor();await page.evaluate(()=>window.scrollTo(0,0));await page.getByRole('link',{name:'Back',exact:true}).click();await page.getByRole('searchbox',{name:'搜索研究材料'}).waitFor();await page.waitForFunction(()=>window.scrollY>800);assert.equal(await page.getByRole('searchbox',{name:'搜索研究材料'}).inputValue(),'Material');assert.ok(await page.evaluate(()=>window.scrollY)>800);
await page.goto(`${base}/projects/p/materials?q=02&kind=doc`);await page.getByRole('checkbox',{name:'选择：Material 02',exact:true}).waitFor();assert.equal(await page.locator('.material-row').count(),1);assert.equal(await page.getByRole('searchbox',{name:'搜索研究材料'}).inputValue(),'02');
assert.equal(await page.evaluate(()=>window.scrollY),0);await page.goto(`${base}/projects/other/materials`);await page.getByRole('searchbox',{name:'搜索研究材料'}).waitFor();assert.equal(await page.getByRole('searchbox',{name:'搜索研究材料'}).inputValue(),'');
assert.deepEqual(errors,[]);console.log('PASS: mixed batch failure + version-aware retry; archive restore; trash; filters and scroll on return; URL override; project isolation; no browser errors');
}finally{await browser.close();await server.close();await rm(cacheDir,{recursive:true,force:true});}
