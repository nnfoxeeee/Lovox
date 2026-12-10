export {};
void fetch(chrome.runtime.getURL('manifest.json')+'?refresh='+Date.now(),{cache:'no-store'}).then(r=>r.json()).then(manifest=>{if(manifest.version!==chrome.runtime.getManifest().version)chrome.runtime.reload();}).catch(()=>{});
const $=<T extends HTMLElement>(id:string)=>document.getElementById(id) as T;
async function send(action:string){const result=await chrome.runtime.sendMessage({target:'background',action});if(!result?.ok)throw Error(result?.error||'Приложение не ответило');return result.result;}
function error(value:unknown){$('error').textContent=String(value);$('error').hidden=false;}
async function status(){
  try{
    const state=await send('status'),running=state.state!=='STOPPED';
    $('status-text').textContent=running?'Приложение работает':'Приложение не запущено';
    $('status').classList.toggle('running',running);
    $<HTMLButtonElement>('shutdown').disabled=!running;
  }catch(e){$('status-text').textContent='Нет связи с приложением';$<HTMLButtonElement>('shutdown').disabled=true;error(e);}
}
async function run(action:()=>Promise<unknown>){
  $('error').hidden=true;const buttons=document.querySelectorAll<HTMLButtonElement>('button');buttons.forEach(b=>b.disabled=true);
  try{await action();}catch(e){error(e);}finally{buttons.forEach(b=>b.disabled=false);await status();}
}
$('application').onclick=()=>void run(()=>send('application'));
$('shortcuts').onclick=()=>void chrome.tabs.create({url:'chrome://extensions/shortcuts'});
$('shutdown').onclick=()=>void run(()=>send('shutdown'));
void status();
void chrome.storage.local.get('error').then(data=>{if(data.error)error(data.error);});
