import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
const require=createRequire(new URL('../../web/package.json', import.meta.url));
const {chromium}=require('playwright');
const editorRoot=fileURLToPath(new URL('../', import.meta.url));
process.chdir(editorRoot);
const server=await createServer({ root: editorRoot, server: { host: '127.0.0.1', port: 0, open: false } });
await server.listen();
const origin=new URL(server.resolvedUrls.local[0]).origin;
const text=(id,extra={})=>({id,type:'text',left:80,top:60,width:400,height:370,rotate:0,content:'<p>Saved text dimensions</p>',defaultFontName:'Arial',defaultColor:'#333333',...extra});
const slides=[{id:'first',elements:[text('text-1')]},{id:'second',elements:[text('text-2',{height:84})]}];
let browser;
try {
browser=await chromium.launch({channel:process.env.PLAYWRIGHT_CHANNEL,headless:true});
const page=await browser.newPage({viewport:{width:1400,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.route(origin+'/text-harness',route=>route.fulfill({contentType:'text/html',body:`<script>window.messages=[];window.deck=${JSON.stringify({slides})};window.addEventListener('message',e=>{if(e.data.channel!=='research-workbench/slides')return;messages.push(e.data);if(e.data.type==='ready')document.querySelector('iframe').contentWindow.postMessage({channel:e.data.channel,type:'load',title:'Layout fixture',content:deck,canEdit:true},location.origin);if(['loaded','changed'].includes(e.data.type))deck=e.data.content;});</script><iframe style="width:100vw;height:100vh;border:0" src="/slide-editor/?mode=workbench"></iframe>`}));
const send=message=>page.evaluate(message=>document.querySelector('iframe').contentWindow.postMessage({channel:'research-workbench/slides',...message},location.origin),message);
const noChanges=async()=>{assert.equal(await page.evaluate(()=>messages.filter(x=>x.type==='changed').length),0);assert.deepEqual(await page.evaluate(()=>deck.slides),slides);};
 await page.goto(origin+'/text-harness');await page.waitForFunction(()=>messages.some(x=>x.type==='loaded'));
 await page.waitForTimeout(500);await noChanges();
 for(const slideId of ['second','first']){await send({type:'select-slide',slideId});await page.waitForTimeout(150);}await noChanges();
 await page.setViewportSize({width:1000,height:700});await page.waitForTimeout(200);await noChanges();
 await page.setViewportSize({width:560,height:850});await page.waitForTimeout(200);await noChanges();
 await page.setViewportSize({width:1400,height:900});await page.waitForTimeout(200);await noChanges();
 const frame=page.frames().find(f=>f.url().includes('/slide-editor/'));
 await frame.evaluate(async()=>{window.store=(await import('/slide-editor/src/store/index.ts')).useSlidesStore();window.main=(await import('/slide-editor/src/store/index.ts')).useMainStore();});
 // Actual keyboard editing follows the ProseMirror transaction path.
 const editor=frame.locator('.editable-element-text .ProseMirror');
 await editor.click();await editor.press('End');await editor.pressSequentially(' edited');
 await page.waitForFunction(()=>deck.slides[0].elements[0].content.includes('edited')&&deck.slides[0].elements[0].height<370);
 const baseHeight=await page.evaluate(()=>deck.slides[0].elements[0].height);
 await editor.press('ControlOrMeta+A');await editor.pressSequentially('A long paragraph repeated across multiple lines. '.repeat(8));
 await page.waitForFunction(h=>deck.slides[0].elements[0].height>h,baseHeight);
 await frame.evaluate(()=>{document.activeElement.blur();window.store.updateElement({id:'text-1',props:{width:180}});});
 await page.waitForFunction(()=>deck.slides[0].elements[0].width===180);
 const narrow=await frame.evaluate(()=>({actual:document.querySelector('.editable-element-text .element-content').offsetHeight,saved:window.store.slides[0].elements[0].height}));assert.equal(narrow.actual,narrow.saved);
 await frame.evaluate(()=>{window.store.updateElement({id:'text-1',props:{content:'<p style="font-size:48px">Larger font</p>'}});});
 await page.waitForFunction(()=>deck.slides[0].elements[0].content.includes('48px'));
 await page.waitForTimeout(100);
 const font=await frame.evaluate(()=>({actual:document.querySelector('.editable-element-text .element-content').offsetHeight,saved:window.store.slides[0].elements[0].height}));assert.equal(font.actual,font.saved);
 // Width drag defers measurement until scaling ends.
 await frame.evaluate(()=>{window.main.setScalingState(true);window.store.updateElement({id:'text-1',props:{width:110}});});
 await page.waitForTimeout(100);assert.equal(await page.evaluate(()=>deck.slides[0].elements[0].height),font.saved);
 await frame.evaluate(()=>window.main.setScalingState(false));await page.waitForTimeout(100);
 const scaled=await frame.evaluate(()=>({actual:document.querySelector('.editable-element-text .element-content').offsetHeight,saved:window.store.slides[0].elements[0].height}));assert.equal(scaled.actual,scaled.saved);
 assert.deepEqual(errors,[]);console.log('PASS: initial load/navigation/viewport resize emit no changes; keyboard editing, width, font and scaling completion update layout');
}finally{await browser?.close();await server.close();}
