export {};
void fetch(chrome.runtime.getURL('manifest.json')+'?refresh='+Date.now(),{cache:'no-store'}).then(r=>r.json()).then(manifest=>{if(manifest.version!==chrome.runtime.getManifest().version)chrome.runtime.reload();}).catch(()=>{});
const $=<T extends HTMLElement>(id:string)=>document.getElementById(id) as T;
async function send(action:string,extra:object={}){const response=await chrome.runtime.sendMessage({target:'background',action,...extra});if(!response.ok)throw Error(response.error);return response.result;}
function safe(action:()=>Promise<any>){$('error').textContent='';void action().catch(e=>{$('error').textContent=String(e);});}
$('studio').onclick=()=>safe(()=>send('studio'));
$('voices').onclick=()=>safe(()=>send('studio',{section:'voices'}));
$('settings').onclick=()=>safe(()=>send('studio',{section:'settings'}));
$('update').onclick=()=>safe(()=>send('studio',{section:'updates'}));
$('speak').onclick=()=>safe(()=>send('speak',{text:$<HTMLTextAreaElement>('text').value}));
$('pause').onclick=()=>safe(()=>send('control',{control:'pause'}));
$('stop').onclick=()=>safe(()=>send('control',{control:'stop'}));
$('save').onclick=()=>safe(()=>send('save-to-chat'));
$('voice').onchange=()=>chrome.storage.local.set({voice:$<HTMLSelectElement>('voice').value});
$('miniPlayer').onchange=()=>chrome.storage.local.set({miniPlayer:$<HTMLInputElement>('miniPlayer').checked});
$('shortcuts').onclick=()=>chrome.tabs.create({url:'chrome://extensions/shortcuts'});
function render(player:any){$('player').hidden=!player?.active;$('status').textContent=player?.active?(player.paused?'Пауза':'Озвучивание на компьютере'):'Локальная аудиостудия';$('current').textContent=player?.text||'';$<HTMLProgressElement>('progress').value=player?.progress||0;$('pause').textContent=player?.paused?'Продолжить':'Пауза';}
chrome.storage.local.get(['voices','voice','version','player','miniPlayer','error']).then(data=>{$('version').textContent='v'+(data.version||chrome.runtime.getManifest().version);for(const v of data.voices||[]){const option=document.createElement('option');option.value=v.id;option.textContent=v.display_name||v.name;$('voice').append(option);}if(data.voice)$<HTMLSelectElement>('voice').value=data.voice;$<HTMLInputElement>('miniPlayer').checked=data.miniPlayer!==false;$('error').textContent=data.error||'';render(data.player);});
chrome.storage.onChanged.addListener(changes=>{if(changes.player)render(changes.player.newValue);});
void send('updates').then(update=>{if(!update?.version)return;const value=(v:string)=>v.replace(/^v/,'').split('.').reduce((n,p)=>n*10000+(Number(p)||0),0);if(value(update.version)>value(chrome.runtime.getManifest().version)){$('update').hidden=false;$('update').textContent='Доступна версия '+update.version;}}).catch(()=>{});
