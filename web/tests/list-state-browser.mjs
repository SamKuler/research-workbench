import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import vue from '@vitejs/plugin-vue';
import { chromium } from 'playwright';
const root=fileURLToPath(new URL('..',import.meta.url)), cacheDir=await mkdtemp(join(tmpdir(),'list-state-vite-'));
const entry='/src/__list_state_harness.ts';
const harness=`import {createApp,computed,h} from 'vue';import {createRouter,createWebHistory,RouterView} from 'vue-router';import Results from '/src/views/ResultsView.vue';import Roadmap from '/src/views/RoadmapView.vue';import {projectRoleKey} from '/src/lib/access.ts';import '/src/style.css';const router=createRouter({history:createWebHistory(),routes:[{path:'/projects/:projectId/results/:itemId?',component:Results,props:true},{path:'/projects/:projectId/roadmap/:itemId?',component:Roadmap,props:true},{path:'/other',component:{render:()=>h('div',{style:'height:1500px'},'Other module')}}]});const app=createApp({render:()=>h(RouterView)});app.provide(projectRoleKey,computed(()=> 'viewer'));app.use(router).mount('#app');window.testRouter=router;`;
const server=await createServer({root,cacheDir,configFile:false,plugins:[vue(),{name:'list-state-harness',resolveId(id){if(id===entry)return id;},load(id){if(id===entry)return harness;},configureServer(server){server.middlewares.use((req,res,next)=>{if(req.url?.startsWith('/projects/')||req.url==='/other'){res.setHeader('Content-Type','text/html');res.end(`<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><div id="app"></div><script type="module" src="${entry}"></script>`);}else next();});}}],server:{host:'127.0.0.1',port:0,watch:{ignored:['**/*.html']}}});
await server.listen();const base=`http://127.0.0.1:${server.httpServer.address().port}`;
const browser=await chromium.launch({headless:true,channel:process.env.PLAYWRIGHT_CHANNEL||'chrome'});
const stamp='2026-12-05T00:00:00Z';
const results=Array.from({length:65},(_,i)=>({id:`result${i}`,project_id:'p',run_id:'run1',title:`Result ${String(i).padStart(2,'0')}`,kind:'text',key:`text-${i}`,revision:1,status:'final',created_at:stamp,payload:{text:'Evidence body',format:'plain'},metrics:{},counts:{},source_config:{}}));
const milestones=Array.from({length:36},(_,i)=>({id:`milestone${i}`,project_id:'p',title:`Milestone ${String(i).padStart(2,'0')}`,description:'Research objective',deliverable:'Experiment evidence',start_date:'2026-12-01',due_date:'2026-12-20',created_at:stamp,updated_at:stamp,version:1,deleted_at:null,status:'running',overdue:false,progress:{total:5,done:2,running:1,failed:0,percent:40},tasks:[]}));
const errors=[];
try {
  for(const viewport of [{width:1280,height:760},{width:390,height:844}]) {
    const page=await browser.newPage({viewport});page.on('pageerror',error=>errors.push(String(error)));let listRequests=0;
    await page.route('**/api/**',route=>{
      const url=new URL(route.request().url()),path=url.pathname,query=url.searchParams;
      if(path==='/api/pins'||path==='/api/artifacts')return route.fulfill({json:[]});
      if(path==='/api/runs')return route.fulfill({json:[{id:'run1',name:'Run one'}]});
      if(path==='/api/results') {listRequests++;const rows=results.filter(row=>(!query.get('search')||row.title.includes(query.get('search')))&&(!query.get('kind')||row.kind===query.get('kind'))&&(!query.get('run_id')||row.run_id===query.get('run_id')));const offset=Number(query.get('offset'));return route.fulfill({json:rows.slice(offset,offset+Number(query.get('limit')||100))});}
      if(path.startsWith('/api/results/'))return route.fulfill({json:results.find(row=>path===`/api/results/${row.id}`)});
      if(path==='/api/milestones'){listRequests++;return route.fulfill({json:milestones});}
      if(path.startsWith('/api/milestones/'))return route.fulfill({json:milestones.find(row=>path===`/api/milestones/${row.id}`)});
      return route.fulfill({status:404,json:{detail:path}});
    });
    const navigate=path=>page.evaluate(path=>window.testRouter.push(path),path);
    const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const scroll=async top=>{await settle();await page.evaluate(top=>window.scrollTo(0,top),top);return page.evaluate(()=>window.scrollY);};
    for(const scope of ['results','roadmap']) {
      console.log(`Checking ${scope} at ${viewport.width}px`);
      const path=`/projects/p/${scope}`,query=scope==='results'?'?search=Result&kind=text&run=run1&page=2':'?search=Milestone&status=running';
      const row=scope==='results'?'.result-row':'.milestone-row',title=scope==='results'?'.result-title':'.milestone-title > a';
      const search=scope==='results'?page.getByRole('searchbox'):page.getByRole('searchbox',{name:'搜索里程碑'});
      await page.goto(`${base}${path}${query}`);await page.locator(row).first().waitFor();
      if(scope==='results')assert.ok((await page.locator('.result-pagination').textContent()).includes('第 2 页'));
      const before=await scroll(650);assert.ok(before>500);
      const visible=await page.locator(title).evaluateAll(nodes=>nodes.findIndex(node=>{const box=node.getBoundingClientRect();return box.top>0&&box.bottom<innerHeight;}));assert.ok(visible>=0);
      await page.locator(title).nth(visible).click();const back=scope==='results'?page.getByRole('button',{name:'返回结果列表'}):page.getByRole('link',{name:'返回路线图'});
      await back.waitFor();const detailPath=await page.evaluate(()=>window.testRouter.currentRoute.value.fullPath);await scroll(0);await back.click();await page.waitForFunction(top=>Math.abs(window.scrollY-top)<2,before);
      assert.equal(await search.inputValue(),scope==='results'?'Result':'Milestone');
      await navigate(detailPath);await back.waitFor();await page.goBack();await page.waitForFunction(top=>Math.abs(window.scrollY-top)<2,before);await page.goForward();await back.waitFor();await scroll(0);await page.goBack();await page.waitForFunction(top=>Math.abs(window.scrollY-top)<2,before);
      await navigate('/other');await scroll(100);await navigate(path);await page.locator(row).first().waitFor();await page.waitForFunction(top=>Math.abs(window.scrollY-top)<2,before);
      assert.equal(await search.inputValue(),scope==='results'?'Result':'Milestone');if(scope==='results')assert.ok((await page.locator('.result-pagination').textContent()).includes('第 2 页'));
      if(viewport.width>700){const current=await scroll(850),requestsBefore=listRequests;for(let i=0;i<120&&listRequests===requestsBefore;i++)await page.waitForTimeout(100);assert.ok(listRequests>requestsBefore);await settle();assert.equal(await page.evaluate(()=>window.scrollY),current);}
      await page.getByRole('button',{name:'清除筛选',exact:true}).click();await page.waitForFunction(()=>!window.testRouter.currentRoute.value.query.search);
      await navigate('/other');await navigate(path);await page.locator(row).first().waitFor();assert.equal(await search.inputValue(),'');if(scope==='results')assert.ok((await page.locator('.result-pagination').textContent()).includes('第 1 页'));
      await navigate(`${path}?search=${scope==='results'?'Result 01':'Milestone 01'}`);await page.waitForFunction(selector=>document.querySelectorAll(selector).length===1,row);assert.equal(await search.inputValue(),scope==='results'?'Result 01':'Milestone 01');await settle();assert.equal(await page.evaluate(()=>window.scrollY),0);
      await navigate(`/projects/other/${scope}`);await page.locator(row).first().waitFor();assert.equal(await search.inputValue(),'');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    await page.close();
  }
  assert.deepEqual(errors,[]);console.log('PASS: results + roadmap desktop/mobile list/detail/forward/cross-module scroll; filters/page persistence; clear/URL/project isolation; poll keeps user scroll; no browser errors');
} finally {await browser.close();await server.close();await rm(cacheDir,{recursive:true,force:true});}
