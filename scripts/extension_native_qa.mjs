/* Real native host + real WebView2 window; uses neither the user's browser profile nor their host registration. */
import assert from 'node:assert/strict';
import {chromium} from '../.tools/qa/node_modules/playwright/index.mjs';
import {cp,mkdir,readFile,writeFile,access} from 'node:fs/promises';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..');
const folder=process.env.LOCALVOICE_NATIVE_QA_DIR;if(!folder)throw Error('Use extension_native_qa.py');
const extension=path.join(folder,'extension');await mkdir(folder,{recursive:true});await cp(path.join(root,'extension/dist'),extension,{recursive:true});
const brand=JSON.parse(await readFile(path.join(extension,'brand.json'),'utf8'));brand.native_host=process.env.LOCALVOICE_NATIVE_QA_HOST;await writeFile(path.join(extension,'brand.json'),JSON.stringify(brand),'utf8');
const connection=path.join(process.env.LOCALVOICE_HOME,'connection.json');
async function exists(file){try{await access(file);return true;}catch{return false;}}
assert.equal(await exists(connection),false);
const context=await chromium.launchPersistentContext(path.join(folder,'profile'),{executablePath:chromium.executablePath(),headless:true,args:[`--disable-extensions-except=${extension}`,`--load-extension=${extension}`,'--mute-audio']});
async function until(check,timeout=40000){const end=Date.now()+timeout;while(Date.now()<end){const result=await check();if(result)return result;await new Promise(resolve=>setTimeout(resolve,150));}throw Error('Native extension QA timed out');}
let info;
try{
  const popup=await context.newPage();await popup.goto(`chrome-extension://${brand.extension_id}/popup.html`);await popup.getByText('Приложение не запущено',{exact:true}).waitFor();assert.equal(await exists(connection),false);
  await popup.getByRole('button',{name:'Открыть приложение Lovox',exact:true}).click();
  await until(()=>exists(connection));info=JSON.parse(await readFile(connection,'utf8'));
  let desktop;await until(async()=>{try{desktop=await chromium.connectOverCDP('http://127.0.0.1:'+process.env.LOCALVOICE_DESKTOP_QA_PORT);return true;}catch{return false;}});
  const app=await until(()=>desktop.contexts().flatMap(c=>c.pages()).find(page=>page.url().startsWith(info.url)));
  await app.locator('.chat-app').waitFor({timeout:30000});
  assert.equal(context.pages().some(page=>page.url().startsWith(info.url)),false,'Application must not open in a browser tab');
  await popup.getByText('Приложение работает',{exact:true}).waitFor();await popup.screenshot({path:path.join(folder,'popup-running.png'),clip:{x:0,y:0,width:300,height:290}});
  const pageEvent=context.waitForEvent('page');await popup.getByRole('button',{name:'Горячие клавиши',exact:true}).click();const shortcuts=await pageEvent;await shortcuts.waitForLoadState();assert.equal(shortcuts.url(),'chrome://extensions/shortcuts');
  await shortcuts.getByText('Открыть приложение Lovox',{exact:true}).waitFor();await shortcuts.getByText('Озвучить выделенный текст',{exact:true}).waitFor();await shortcuts.screenshot({path:path.join(folder,'shortcuts.png')});
  await popup.bringToFront();await popup.getByRole('button',{name:'Завершить Lovox',exact:true}).click();await until(async()=>!(await exists(connection)));await popup.getByText('Приложение не запущено',{exact:true}).waitFor();
  const report={popupDoesNotStartBackend:true,realNativeHost:true,realWindowsWebView:true,noStudioBrowserTab:true,applicationStatus:true,chromeShortcutsRussian:true,shutdownStopsApplication:true,uniqueHostRegistration:true};
  await writeFile(path.join(folder,'report.json'),JSON.stringify(report,null,2),'utf8');console.log(JSON.stringify({folder,...report}));
}finally{
  if(await exists(connection)){info=JSON.parse(await readFile(connection,'utf8'));await fetch(info.url+'/api/shutdown',{method:'POST',headers:{Authorization:'Bearer '+info.token}}).catch(()=>{});}
  await context.close();
}
