import {chromium} from '../.tools/qa/node_modules/playwright/index.mjs';
import {mkdir,readFile,access,writeFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..'),profile=path.join(root,'.runtime/extension-qa-'+Date.now());
const extension=path.join(root,'extension/dist'),brand=JSON.parse(await readFile(path.join(root,'brand.json'),'utf8'));
const connection=path.join(process.env.LOCALVOICE_HOME,'connection.json');
async function exists(file){try{await access(file);return true;}catch{return false;}}
if(await exists(connection))throw Error('Existing QA session must be closed first');
await mkdir(profile,{recursive:true});
const server=http.createServer((req,res)=>{res.setHeader('Content-Type','text/html; charset=utf-8');res.end('<html lang="ru"><body style="font:18px Segoe UI;padding:40px;background:#fafafa"><article><h1>Нейросетевые технологии</h1><p>Современные технологии искусственного интеллекта открывают новые возможности для работы с информацией.</p><p>Нейросетевой синтез речи позволяет преобразовывать обычный текст в естественный человеческий голос.</p></article></body></html>');});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const site='http://127.0.0.1:'+server.address().port;
const context=await chromium.launchPersistentContext(profile,{executablePath:chromium.executablePath(),headless:true,args:[`--disable-extensions-except=${extension}`,`--load-extension=${extension}`,'--autoplay-policy=no-user-gesture-required']});
let info;
async function worker(){return context.serviceWorkers()[0]||await context.waitForEvent('serviceworker');}
async function state(){return (await worker()).evaluate(()=>chrome.storage.local.get(['error','player']));}
async function until(test,timeout=120000){const end=Date.now()+timeout;while(Date.now()<end){const data=await state();if(data.error)throw Error(data.error);if(data.player?.error)throw Error(data.player.error);if(await test(data.player))return data.player;await new Promise(r=>setTimeout(r,200));}throw Error('Timed out waiting for extension state');}
async function api(url,method='GET',body){info=JSON.parse(await readFile(connection,'utf8'));const response=await fetch(info.url+url,{method,headers:{Authorization:'Bearer '+info.token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});if(!response.ok)throw Error(await response.text());return response.json();}
try{
  await (await worker()).evaluate(()=>chrome.storage.local.remove('error'));
  let website=await context.newPage();await website.goto(site);await website.setViewportSize({width:1100,height:800});
  const popup=await context.newPage();await popup.goto(`chrome-extension://${brand.extension_id}/popup.html`);await popup.locator('#status').waitFor();await popup.waitForTimeout(500);
  if(await exists(connection))throw Error('Popup started backend');
  await popup.locator('summary').click();await popup.locator('#text').fill('Современные технологии помогают услышать текст. Это настоящая локальная нейросетевая речь.');await popup.locator('#speak').click();
  const running=await until(p=>p?.active&&p.progress>0);const originalId=running.jobId;
  await (await worker()).evaluate(async site=>{const tabs=await chrome.tabs.query({});const tab=tabs.find(t=>t.url?.startsWith(site));await chrome.scripting.executeScript({target:{tabId:tab.id},files:['content.js']});},site);
  await website.bringToFront();let host=website.locator('#localvoice-player');await host.waitFor();
  await mkdir(path.join(root,'docs/screenshots'),{recursive:true});await website.screenshot({path:path.join(root,'docs/screenshots/extension-player.png')});
  let box=await host.boundingBox();await website.mouse.click(box.x+box.width-44,box.y+24);const smaller=await host.boundingBox();if(smaller.height>=box.height)throw Error('Collapse did not collapse');
  if(!(await state()).player.active)throw Error('Collapse stopped playback');await website.mouse.click(smaller.x+smaller.width-44,smaller.y+24);
  box=await host.boundingBox();await website.mouse.move(box.x+80,box.y+24);await website.mouse.down();await website.mouse.move(150,160);await website.mouse.up();
  if(!(await (await worker()).evaluate(()=>chrome.storage.local.get('playerPosition'))).playerPosition)throw Error('Drag position not remembered');
  const cdp=await context.newCDPSession(website);await cdp.send('ServiceWorker.enable');await cdp.send('ServiceWorker.stopAllWorkers');await cdp.detach();
  await website.close();
  const ready=await until(async p=>p?.active&&['ready','completed'].includes((await api('/api/jobs/'+originalId)).state));
  const before=await api('/api/jobs/'+originalId);if(!(before.duration>.1))throw Error('No real speech');
  await popup.bringToFront();await popup.locator('#save').click();
  let desktop;for(let i=0;i<100;i++){try{desktop=await chromium.connectOverCDP('http://127.0.0.1:'+process.env.LOCALVOICE_DESKTOP_QA_PORT);break;}catch{await popup.waitForTimeout(100);}}if(!desktop)throw Error('Native Lovox window did not open');
  let studio;for(let i=0;i<100;i++){studio=desktop.contexts().flatMap(c=>c.pages()).find(p=>p.url().startsWith(info.url));if(studio)break;await popup.waitForTimeout(100);}if(!studio)throw Error('Chat did not open in the native window');
  await studio.getByRole('button',{name:'Воспроизвести',exact:true}).or(studio.getByRole('button',{name:'Пауза',exact:true})).waitFor({timeout:30000});
  const chats=await api('/api/v1/chats'),messages=await api(`/api/v1/chats/${chats[0].id}/messages`);
  if(messages.items[0].generations.length!==1||messages.items[0].generations[0].id!==originalId)throw Error('Handover regenerated audio');
  if(studio.url().includes('Современные'))throw Error('Text leaked into URL');
  if(await (await worker()).evaluate(()=>chrome.offscreen.hasDocument()))throw Error('Offscreen survived handover');
  await api('/api/shutdown','POST');await popup.close();
  for(let i=0;i<250&&await exists(connection);i++)await new Promise(r=>setTimeout(r,100));if(await exists(connection))throw Error('Backend remains after handover tabs close');
  website=await context.newPage();await website.goto(site);await website.setViewportSize({width:1100,height:800});host=website.locator('#localvoice-player');
  const popup2=await context.newPage();await popup2.goto(`chrome-extension://${brand.extension_id}/popup.html`);await popup2.locator('summary').click();await popup2.locator('#text').fill('Это проверка закрытия плеера во время генерации. '.repeat(6));await popup2.locator('#speak').click();await until(p=>p?.active);await popup2.close();
  await (await worker()).evaluate(async site=>{const tabs=await chrome.tabs.query({});const tab=tabs.find(t=>t.url?.startsWith(site));await chrome.scripting.executeScript({target:{tabId:tab.id},files:['content.js']});},site);
  await host.waitFor();box=await host.boundingBox();await website.mouse.click(box.x+box.width-22,box.y+24);
  await until(p=>!p?.active,15000);
  for(let i=0;i<100&&await exists(connection);i++)await new Promise(r=>setTimeout(r,100));if(await exists(connection))throw Error('Close did not stop backend');
  // A native-window close must stop the extension's independent playback lease too.
  const popup3=await context.newPage();await popup3.goto(`chrome-extension://${brand.extension_id}/popup.html`);await popup3.locator('summary').click();await popup3.locator('#text').fill('Это проверка закрытия приложения во время озвучивания сайта. '.repeat(8));await popup3.locator('#speak').click();await until(p=>p?.active);
  const opened=await popup3.evaluate(()=>chrome.runtime.sendMessage({target:'background',action:'studio'}));if(!opened?.ok)throw Error(opened?.error||'Native studio command did not respond');
  info=JSON.parse(await readFile(connection,'utf8'));
  let closedNative=false;for(let i=0;i<50;i++){try{execFileSync(process.env.LOCALVOICE_PYTHON,[path.join(root,'scripts/close_window_qa.py'),'--data-home',process.env.LOCALVOICE_HOME],{stdio:'pipe'});closedNative=true;break;}catch{await popup3.waitForTimeout(200);}}if(!closedNative)throw Error('Second native window was not visible');
  for(let i=0;i<200;i++){if(!(await (await worker()).evaluate(()=>chrome.offscreen.hasDocument()))&&!(await exists(connection)))break;await popup3.waitForTimeout(100);}
  if(await (await worker()).evaluate(()=>chrome.offscreen.hasDocument()))throw Error('Desktop close left extension audio alive: '+JSON.stringify({backendFile:await exists(connection),state:await state()}));
  if(await exists(connection))throw Error('Desktop close left backend alive');
  const report={frozen:true,popup_no_autostart:true,real_cpu_audio:true,floating_player:true,collapse_keeps_audio:true,position_saved:true,source_tab_closed:true,service_worker_restarted:true,handover_same_generation:true,offscreen_closed:true,close_stops:true,backend_stopped:true,native_window_handover:true,desktop_close_stops_extension:true};
  await writeFile(path.join(root,'docs/extension-qa.json'),JSON.stringify(report,null,2)+'\n','utf8');console.log(JSON.stringify(report));
}finally{await context.close();await new Promise(r=>server.close(r));if(await exists(connection)){info=JSON.parse(await readFile(connection,'utf8'));await fetch(info.url+'/api/shutdown',{method:'POST',headers:{Authorization:'Bearer '+info.token}}).catch(()=>{});}}
