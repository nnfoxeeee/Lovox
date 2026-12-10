/* Real MV3/Offscreen/Shadow DOM QA with explicit WAV fixtures; no model inference is claimed. */
import assert from 'node:assert/strict';
import {chromium} from '../.tools/qa/node_modules/playwright/index.mjs';
import {cp,mkdir,readFile,writeFile} from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';

const root=path.resolve(import.meta.dirname,'..');
const folder=path.join(root,'.runtime','extension-ui-'+Date.now());
const extension=path.join(folder,'extension');
await mkdir(folder,{recursive:true});await cp(path.join(root,'extension/dist'),extension,{recursive:true});
const brand=JSON.parse(await readFile(path.join(extension,'brand.json'),'utf8'));
const manifest=JSON.parse(await readFile(path.join(extension,'manifest.json'),'utf8'));
const jobs=new Map();let sequence=0,session=0;
function wav(){const samples=24000*3,buffer=Buffer.alloc(44+samples*2);buffer.write('RIFF');buffer.writeUInt32LE(buffer.length-8,4);buffer.write('WAVEfmt ',8);buffer.writeUInt32LE(16,16);buffer.writeUInt16LE(1,20);buffer.writeUInt16LE(1,22);buffer.writeUInt32LE(24000,24);buffer.writeUInt32LE(48000,28);buffer.writeUInt16LE(2,32);buffer.writeUInt16LE(16,34);buffer.write('data',36);buffer.writeUInt32LE(samples*2,40);for(let n=0;n<samples;n++)buffer.writeInt16LE(Math.round(1000*Math.sin(n*.08)),44+n*2);return buffer;}
const fixture=wav();
const server=http.createServer(async(req,res)=>{
  res.setHeader('Access-Control-Allow-Origin','*');res.setHeader('Access-Control-Allow-Headers','Authorization,Content-Type');res.setHeader('Access-Control-Allow-Methods','GET,POST,DELETE,OPTIONS');
  if(req.method==='OPTIONS'){res.end();return;}
  const url=new URL(req.url,'http://127.0.0.1');
  if(!url.pathname.startsWith('/api/')){res.setHeader('Content-Type','text/html; charset=utf-8');res.end('<!doctype html><html lang="ru"><body style="font:18px Segoe UI;padding:35px;background:#fafafa"><h1>Проверка расширения Lovox</h1><p>Это тестовая страница для управления плеером.</p><button id="page-action">Действие на странице</button><input aria-label="Поле страницы"><a id="navigate" href="/second">Другая страница</a><article>Тестовое выделение текста.</article></body></html>');return;}
  res.setHeader('Content-Type','application/json; charset=utf-8');
  const chunks=[];for await(const chunk of req)chunks.push(chunk);const raw=Buffer.concat(chunks).toString('utf8');const data=raw?JSON.parse(raw):{};
  let value={};
  if(url.pathname==='/api/settings')value={default_voice:'tiny-ru-F'};
  else if(url.pathname==='/api/status')value={state:'READY'};
  else if(url.pathname==='/api/voices')value=[{id:'tiny-ru-F',display_name:'Русский · женский'}];
  else if(url.pathname==='/api/sessions')value={id:'fixture-session-'+(++session)};
  else if(url.pathname==='/api/v1/extension/speak'){
    if(data.text==='ОШИБКА_ТЕСТА'){res.statusCode=400;res.end(JSON.stringify({detail:'Нет установленной модели'}));return;}
    const id='fixture-'+(++sequence);value={id,text:data.text,voice:data.voice,state:'ready',created:Date.now()/1000,chunks:[{index:0,file:'0.wav',text:data.text,duration:3}],duration:3,progress:1,playback:'waiting',error:null,parameters:{playback_mode:'streaming'}};
    if(data.text==='ОЖИДАНИЕ_ТЕСТА'){value.state='waiting';value.chunks=[];value.duration=0;value.progress=0;}jobs.set(id,value);
  }else if(/^\/api\/jobs\/[^/]+$/.test(url.pathname))value=jobs.get(url.pathname.split('/').pop());
  else if(url.pathname.endsWith('/playback')){const job=jobs.get(url.pathname.split('/')[3]);if(job&&data.state==='completed')job.state='completed';}
  else if(url.pathname.endsWith('/cancel')){const job=jobs.get(url.pathname.split('/')[3]);if(job)job.state='cancelled';}
  else if(url.pathname.startsWith('/api/audio/')){res.setHeader('Content-Type','audio/wav');res.end(fixture);return;}
  res.end(JSON.stringify(value||{}));
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
const original=await readFile(path.join(extension,'background.js'),'utf8');
const preamble=`
globalThis.__qaMenus=[];globalThis.__qaNative=[];
const originalCreate=chrome.contextMenus.create.bind(chrome.contextMenus);chrome.contextMenus.create=(row,...rest)=>{globalThis.__qaMenus.push(row);return originalCreate(row,...rest);};
const originalClicked=chrome.contextMenus.onClicked.addListener.bind(chrome.contextMenus.onClicked);chrome.contextMenus.onClicked.addListener=fn=>{globalThis.__qaContext=fn;originalClicked(fn);};
chrome.runtime.connectNative=()=>{const messages=[],disconnects=[];let closed=false;return {onMessage:{addListener:fn=>messages.push(fn)},onDisconnect:{addListener:fn=>disconnects.push(fn)},disconnect(){closed=true;disconnects.forEach(fn=>fn());},postMessage(request){globalThis.__qaNative.push(request.command);let result={};if(request.command==='get_status')result={state:globalThis.__qaRunning?'READY':'STOPPED',version:${JSON.stringify(manifest.version)}};if(request.command==='start_session'){globalThis.__qaRunning=true;result={url:${JSON.stringify(origin)},token:'fixture-only',session:'native-fixture',version:${JSON.stringify(manifest.version)}};}if(request.command==='open_studio')result={opened:true};if(request.command==='shutdown')globalThis.__qaRunning=false;setTimeout(()=>{if(!closed)messages.forEach(fn=>fn({id:request.id,ok:true,result}));},0);}};};
`;
await writeFile(path.join(extension,'background.js'),preamble+original,'utf8');
const context=await chromium.launchPersistentContext(path.join(folder,'profile'),{executablePath:chromium.executablePath(),headless:true,viewport:{width:1100,height:800},args:[`--disable-extensions-except=${extension}`,`--load-extension=${extension}`,'--autoplay-policy=no-user-gesture-required','--mute-audio']});
const report={};
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function worker(){return context.serviceWorkers()[0]||await context.waitForEvent('serviceworker');}
async function until(check,timeout=20000){const end=Date.now()+timeout;while(Date.now()<end){const result=await check();if(result)return result;await pause(100);}throw Error('Extension UI QA timed out');}
async function state(){return(await worker()).evaluate(()=>chrome.storage.local.get(['player','error']));}
let website,cdp;
function find(node,key,value){if(node.attributes){const at=node.attributes.indexOf(key);if(at>=0&&node.attributes[at+1]===value)return node;}for(const child of [...(node.children||[]),...(node.shadowRoots||[])]){const result=find(child,key,value);if(result)return result;}return null;}
async function node(key,value){const document=await cdp.send('DOM.getDocument',{depth:-1,pierce:true});const host=find(document.root,'id','localvoice-player');assert(host,'Mini-player host missing');const result=find(host,key,value);assert(result,`Mini-player node missing: ${key}=${value}`);return result;}
async function call(key,value,fn,args=[]){const target=await node(key,value);const object=await cdp.send('DOM.resolveNode',{nodeId:target.nodeId});const result=await cdp.send('Runtime.callFunctionOn',{objectId:object.object.objectId,functionDeclaration:fn,arguments:args.map(value=>({value})),returnByValue:true});if(result.exceptionDetails)throw Error(result.exceptionDetails.text);return result.result.value;}
async function click(key,value){const target=await node(key,value);const box=await cdp.send('DOM.getBoxModel',{nodeId:target.nodeId});const p=box.model.border;await website.mouse.click((p[0]+p[4])/2,(p[1]+p[5])/2);}
async function menu(id,text=''){await website.bringToFront();await(await worker()).evaluate(async({id,text,origin})=>{const tabs=await chrome.tabs.query({});const tab=tabs.find(tab=>tab.url?.startsWith(origin));await globalThis.__qaContext({menuItemId:id,selectionText:text},tab);},{id,text,origin});}
try{
  const popup=await context.newPage();await popup.goto(`chrome-extension://${brand.extension_id}/popup.html`);await popup.getByText('Приложение не запущено',{exact:true}).waitFor();
  assert.equal(await popup.locator('button').count(),3);assert.equal(await popup.locator('textarea,select,progress').count(),0);assert.equal(await popup.locator('.popup-brand img').evaluate(img=>img.complete&&img.naturalWidth>0),true);
  assert.deepEqual(await popup.locator('button').allTextContents(),['Открыть приложение Lovox','Горячие клавиши','Завершить Lovox']);
  assert.equal(await(await worker()).evaluate(()=>globalThis.__qaNative.includes('start_session')),false);report.minimalPopupAndPassiveStatus=true;
  const commands=await(await worker()).evaluate(()=>chrome.commands.getAll());for(const [name,value] of Object.entries(manifest.commands)){const command=commands.find(command=>command.name===name);assert.equal(command?.description,value.description);assert(!/\uFFFD|[ÐÑ]|(?:[РС][\u0400-\u04ff\u00a0-\u00ff]){3,}/.test(command.description));}report.chromeShortcutDescriptionsUtf8=true;
  await popup.screenshot({path:path.join(folder,'popup.png')});
  await until(async()=>{const menus=await(await worker()).evaluate(()=>globalThis.__qaMenus);return menus.length>=5;});
  const menus=await(await worker()).evaluate(()=>globalThis.__qaMenus.filter(row=>row.parentId));assert.deepEqual([...new Set(menus.map(row=>row.title))],['Озвучить текст','Добавить в очередь','Открыть плеер','Открыть приложение Lovox']);report.fourContextActions=true;
  website=await context.newPage();await website.goto(origin);cdp=await context.newCDPSession(website);await menu('player');const host=website.locator('#localvoice-player');await host.waitFor();
  assert.equal(await(await worker()).evaluate(()=>globalThis.__qaNative.includes('start_session')),false);report.openPlayerDoesNotStartAppOrReading=true;
  await click('id','collapse');assert.equal(await call('class','box collapsed','function(){return this.classList.contains("collapsed");}'),true);
  for(const action of ['play','pause','stop'])assert.equal(await call('data-action',action,'function(){return getComputedStyle(this).display!=="none"&&this.getBoundingClientRect().width>0;}'),true);
  for(const id of ['rate-button','volume-button'])assert.equal(await call('id',id,'function(){return this.getBoundingClientRect().width>0;}'),true);
  await website.screenshot({path:path.join(folder,'compact.png')});report.compactKeepsAllControls=true;
  await click('id','rate-button');await call('id','rate','function(){this.value="1.5";this.dispatchEvent(new Event("input",{bubbles:true}));}');await until(async()=>(await state()).player?.rate===1.5);
  await click('id','volume-button');await call('id','volume','function(){this.value="0.25";this.dispatchEvent(new Event("input",{bubbles:true}));}');await until(async()=>(await state()).player?.volume===.25);report.compactPreferencesWork=true;
  await website.locator('#page-action').click();await website.locator('input[aria-label="Поле страницы"]').fill('Действие на странице');await website.evaluate(()=>document.getElementById('localvoice-player').remove());await host.waitFor();
  await website.locator('#navigate').click();await host.waitFor();report.pageClicksDomReplacementAndNavigationKeepPlayer=true;
  await click('id','collapse');await website.screenshot({path:path.join(folder,'expanded.png')});
  await menu('speak','Первый фрагмент теста интерфейса.');await until(async()=>{const value=(await state()).player;return value?.playing&&value.jobId;});
  await until(async()=>(await state()).player?.rate===1.5&&(await state()).player?.volume===.25);report.savedPreferencesAppliedToAudio=true;
  await click('data-action','pause');await until(async()=>(await state()).player?.paused);await host.waitFor();await click('data-action','play');await until(async()=>(await state()).player?.playing&&!((await state()).player?.paused));report.startAndPauseWork=true;
  await menu('queue','Второй фрагмент очереди.');await until(async()=>(await state()).player?.jobId==='fixture-2',25000);report.queueAdvances=true;
  await menu('queue','ОЖИДАНИЕ_ТЕСТА');
  await click('data-action','stop');await until(async()=>!(await state()).player?.active);await host.waitFor();report.stopKeepsPlayer=true;
  assert.equal(jobs.get('fixture-3').state,'cancelled');report.stopCancelsPendingSynthesis=true;
  await until(async()=>!(await(await worker()).evaluate(()=>chrome.offscreen.hasDocument())));await click('data-action','play');await until(async()=>(await state()).player?.playing);report.playAfterStopCanReplayCompletedAudio=true;
  await until(async()=>!(await state()).player?.active,30000);await host.waitFor();report.finishedReadingKeepsPlayer=true;
  const completed=(await state()).player;assert(completed.time<=completed.duration);report.clockDoesNotOverrun=true;
  await(await worker()).evaluate(()=>chrome.runtime.sendMessage({target:'background',action:'shutdown'}));await host.waitFor();report.applicationShutdownKeepsPlayer=true;
  const before=await(await worker()).evaluate(()=>globalThis.__qaNative.filter(name=>name==='open_studio').length);
  await popup.bringToFront();await popup.getByRole('button',{name:'Открыть приложение Lovox',exact:true}).click();await until(async()=>(await(await worker()).evaluate(()=>globalThis.__qaNative.filter(name=>name==='open_studio').length))>before);
  assert.equal(context.pages().some(page=>page.url().startsWith(origin+'/api')||page.url().includes('#token=')),false);report.openAppUsesNativeCommandNotWebTab=true;
  await website.bringToFront();await click('id','close');await host.waitFor({state:'detached'});await website.reload();await website.waitForTimeout(500);assert.equal(await host.count(),0);report.onlyCrossDismissesAndStaysClosed=true;
  await menu('player');await host.waitFor();report.explicitOpenPlayerRestoresIt=true;
  await menu('speak','ОШИБКА_ТЕСТА');await until(async()=>await call('id','error','function(){return this.textContent;}')==='Error: Нет установленной модели');await host.waitFor();report.modelErrorVisibleWithoutClosingPlayer=true;
  await writeFile(path.join(folder,'report.json'),JSON.stringify(report,null,2),'utf8');console.log(JSON.stringify({folder,...report}));
}catch(error){console.error(JSON.stringify({report,last:await state().catch(()=>({}))}));throw error;}
finally{await context.close();await new Promise(resolve=>server.close(resolve));}
