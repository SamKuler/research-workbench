import test, { before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../../', import.meta.url));
let server, browser, page, base;
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5334', '--strictPort'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await page?.close(); await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  await page?.close(); page = await browser.newPage(); 
  await page.route('**/__document_links.html', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"></head><body><button id="before">Before</button><div id="editor-root" style="margin:24px"></div><button id="after">After</button><script type="module">
    import {Editor} from '/node_modules/.vite/deps/@tiptap_core.js';
    import {createDocumentExtensions} from '/src/extensions/documentExtensions.ts';
    import '/src/style.css';
    window.mount = (editable=true) => {
      window.editor?.destroy();
      window.editor = new Editor({element:document.querySelector('#editor-root'),extensions:createDocumentExtensions({editable}),editable,content:{type:'doc',content:[
        {type:'paragraph',content:[{type:'text',text:'前文 '},{type:'text',text:'实验结果',marks:[{type:'link',attrs:{href:'/projects/sample/results/result?revision=2',target:'_blank'}},{type:'bold'}]},{type:'text',text:' 后文'}]},
        {type:'paragraph',content:[{type:'text',text:'下载附件',marks:[{type:'link',attrs:{href:'/api/artifacts/sample/content?download=true',target:'_blank'}}]}]},
        {type:'paragraph',content:[{type:'text',text:'外部论文',marks:[{type:'link',attrs:{href:'https://example.test/paper',target:'_blank'}}]}]},
        {type:'paragraph',content:[{type:'text',text:'章节',marks:[{type:'link',attrs:{href:'#section',target:'_blank'}}]}]}
      ]}});
      window.original = JSON.stringify(window.editor.getJSON()); window.opens=[];
    };
    window.realOpen = window.open.bind(window);
    window.open = (...args) => { window.opens.push(args); return null; };
    window.mount();
  </script></body></html>` }));
  await page.goto(base + '/__document_links.html');
  await page.waitForFunction(() => typeof window.editor?.getJSON === 'function',undefined,{timeout:5000});
});

test('Cmd/Ctrl-click opens a nested editable link without selecting its paragraph', async () => {
  for (const modifier of ['Meta', 'Control']) {
    await page.evaluate(() => { window.editor.chain().focus().setTextSelection({from:1,to:3}).run(); window.opens=[]; });
    await page.waitForFunction(()=>window.getSelection()?.toString()==='前文');
    const target=page.getByRole('link', {name:'实验结果',exact:true});
    if (modifier==='Control' && await page.evaluate(()=>/Mac/.test(navigator.platform))) {
      // macOS treats physical Ctrl-click as a context menu; exercise the Windows modifier event.
      await target.evaluate(el=>{for(const type of ['mousedown','mouseup','click'])el.dispatchEvent(new MouseEvent(type,{bubbles:true,cancelable:true,button:0,ctrlKey:true}));});
    } else await target.click({modifiers:[modifier]});
    const state=await page.evaluate(()=>({opens:window.opens,selection:window.editor.state.selection.toJSON().type,range:window.editor.state.selection.toJSON(),selected:document.querySelectorAll('.ProseMirror-selectednode').length,content:JSON.stringify(window.editor.getJSON()),original:window.original}));
    assert.equal(state.opens.length,1);
    assert.deepEqual(state.opens[0],[base+'/projects/sample/results/result?revision=2','_blank','noopener,noreferrer']);
    assert.equal(state.selection,'text');assert.deepEqual(state.range,{type:'text',anchor:1,head:3});assert.equal(state.selected,0);assert.equal(state.content,state.original);
  }
});

test('plain clicks open links and attachment/hash links preserve exact targets', async () => {
  await page.getByRole('link',{name:'实验结果',exact:true}).click();
  assert.deepEqual(await page.evaluate(()=>window.opens),[[base+'/projects/sample/results/result?revision=2','_blank','noopener,noreferrer']]);
  assert.equal(await page.evaluate(()=>window.editor.state.selection.toJSON().type),'text');
  assert.equal(await page.locator('.ProseMirror-selectednode').count(),0);
  for (const [name,path] of [['下载附件','/api/artifacts/sample/content?download=true'],['外部论文','https://example.test/paper'],['章节','#section']]) {
    await page.getByRole('link',{name,exact:true}).click();
    const href=await page.evaluate(()=>window.opens.at(-1)[0]);
    assert.equal(href,new URL(path,base+'/__document_links.html').href);
  }
});

test('unsupported and empty URL marks cannot navigate', async () => {
  for(const href of ['javascript:alert(1)','data:text/html,unsafe','file:///tmp/private','']){
    await page.evaluate(href=>window.editor.commands.setContent({type:'doc',content:[{type:'paragraph',content:[{type:'text',text:'无效链接',marks:[{type:'link',attrs:{href}}]}]}]}),href);
    await page.getByText('无效链接',{exact:true}).click();
    await page.getByText('无效链接',{exact:true}).click({modifiers:['Meta']});
  }
  assert.equal(await page.evaluate(()=>window.opens.length),0);
  assert.equal(await page.evaluate(()=>document.querySelectorAll('.ProseMirror-selectednode').length),0);
});

test('read-only documents use native links and retain keyboard focus indication', async () => {
  await page.evaluate(()=>window.mount(false));
  await page.getByRole('button',{name:'Before',exact:true}).focus();
  await page.keyboard.press('Tab');
  const focus=await page.evaluate(()=>({tag:document.activeElement.tagName,outline:getComputedStyle(document.activeElement).outlineStyle}));
  assert.equal(focus.tag,'A');assert.notEqual(focus.outline,'none');
  await page.context().route('**/projects/sample/results/result?revision=2',route=>route.fulfill({body:'Synthetic result'}));
  const popupPromise=page.waitForEvent('popup');
  await page.getByRole('link',{name:'实验结果',exact:true}).click();
  const popup=await popupPromise;await popup.waitForLoadState();
  assert.equal(await popup.evaluate(()=>window.opener),null);await popup.close();
  assert.equal(await page.evaluate(()=>JSON.stringify(window.editor.getJSON())===window.original),true);
});


test('single click in editable content opens one real tab with no opener and leaves content unchanged', async () => {
  await page.evaluate(()=>{window.open=window.realOpen;});
  await page.context().route('**/projects/sample/results/result?revision=2',route=>route.fulfill({body:'Synthetic result'}));
  const popupPromise=page.waitForEvent('popup');
  await page.getByRole('link',{name:'实验结果',exact:true}).click();
  const popup=await popupPromise;await popup.waitForLoadState();
  assert.equal(popup.url(),base+'/projects/sample/results/result?revision=2');
  assert.equal(await popup.evaluate(()=>window.opener),null);
  assert.equal(await page.locator('.ProseMirror-selectednode').count(),0);
  assert.equal(await page.evaluate(()=>JSON.stringify(window.editor.getJSON())===window.original),true);
  await popup.close();
});
