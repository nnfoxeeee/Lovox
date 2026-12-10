interface Connection {url:string;token:string;session:string;version:string}
let port:chrome.runtime.Port|null=null;
let pending=new Map<string,{resolve:(value:any)=>void;reject:(reason:any)=>void;timer:ReturnType<typeof setTimeout>}>();
let connection:Connection|null=null;
let connecting:Promise<Connection>|null=null;
let creatingOffscreen:Promise<void>|null=null;
let playbackEpoch=0;
let miniChanges:Promise<void>=Promise.resolve();
let stateChanges:Promise<void>=Promise.resolve();
async function miniVisibility(tabId:number,visible:boolean){
  miniChanges=miniChanges.catch(()=>{}).then(async()=>{const data=await chrome.storage.session.get('miniTabs');const ids=new Set<number>(data.miniTabs||[]);visible?ids.add(tabId):ids.delete(tabId);await chrome.storage.session.set({miniTabs:[...ids]});});
  await miniChanges;
}
async function publishState(patch:Record<string,unknown>){
  stateChanges=stateChanges.catch(()=>{}).then(async()=>{
    const cached=await chrome.storage.local.get('player');const state={...cached.player,...patch};
    await chrome.storage.local.set({player:state});
    for(const tab of await chrome.tabs.query({}))if(tab.id)chrome.tabs.sendMessage(tab.id,{target:'content',action:'state',state}).catch(()=>{});
  });
  await stateChanges;
}
async function showMini(tabId:number){
  await miniVisibility(tabId,true);
  await chrome.scripting.executeScript({target:{tabId},files:['content.js']});
  const cached=await chrome.storage.local.get('player');
  const state=cached.player||{active:false};
  if(!(await chrome.offscreen.hasDocument())){state.active=false;state.playing=false;state.paused=false;await publishState({active:false,playing:false,paused:false});}
  await chrome.tabs.sendMessage(tabId,{target:'content',action:'state',state});
}
chrome.tabs.onUpdated.addListener((tabId,change)=>{if(change.status==='complete')void chrome.storage.session.get('miniTabs').then(data=>{if(data.miniTabs?.includes(tabId))return showMini(tabId);}).catch(()=>{});});
chrome.tabs.onRemoved.addListener(tabId=>{void miniVisibility(tabId,false);});

async function native(command:string,extra:Record<string,unknown>={}):Promise<any>{
  if(!port){
    const brand=await (await fetch(chrome.runtime.getURL('brand.json'))).json();
    port=chrome.runtime.connectNative(brand.native_host);const opened=port;
    port.onMessage.addListener(message=>{const task=pending.get(message.id);if(!task)return;clearTimeout(task.timer);pending.delete(message.id);message.ok?task.resolve(message.result):task.reject(Error(message.error));});
    port.onDisconnect.addListener(()=>{
      if(port!==opened)return;
      const error=chrome.runtime.lastError?.message||'Соединение с Lovox закрыто';
      for(const task of pending.values()){clearTimeout(task.timer);task.reject(Error(error));}
      pending.clear();port=null;connection=null;
      // Desktop shutdown also stops buffered audio and removes the website player.
      // The backend has exited: tear down our audio document without waiting for dead HTTP requests.
      chrome.offscreen.hasDocument().then(async active=>{if(active&&port===null)await chrome.offscreen.closeDocument();}).catch(()=>{});
      void publishState({active:false,playing:false,paused:false,state:'stopped'}).catch(()=>{});
    });
  }
  return new Promise((resolve,reject)=>{const id=crypto.randomUUID();const timer=setTimeout(()=>{pending.delete(id);reject(Error('LocalVoice не ответил вовремя. Проверьте установку локального компонента.'));},20000);pending.set(id,{resolve,reject,timer});port!.postMessage({id,version:1,command,...extra});});
}
async function ensure():Promise<Connection>{
  if(connection){
    const current=connection;
    try{const response=await fetch(current.url+'/api/status',{headers:{Authorization:'Bearer '+current.token}});if(response.ok&&connection===current)return current;}catch{}
    // A just-closed desktop can disappear before its native-port disconnect event arrives.
    const old=port;port=null;connection=null;old?.disconnect();
    if(await chrome.offscreen.hasDocument())await chrome.offscreen.closeDocument();
    await publishState({active:false,playing:false,paused:false,state:'stopped'});
  }
  if(!connecting)connecting=native('start_session').then(async(info:Connection)=>{connection=info;await chrome.storage.session.set({connection:info});return info;}).finally(()=>{connecting=null;});
  return connecting;
}
async function api(path:string,method='GET',body?:unknown){
  const c=await ensure();const response=await fetch(c.url+path,{method,headers:{Authorization:'Bearer '+c.token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  const data=await response.json();if(!response.ok)throw Error(data.detail||'Ошибка LocalVoice');return data;
}
async function release(){
  const releasedPort=port,releasedConnection=connection;
  if(releasedPort){try{await native('release_session');}catch{/* The desktop may already have stopped the backend. */}finally{if(port===releasedPort)port=null;releasedPort.disconnect();}}
  if(connection===releasedConnection){connection=null;await chrome.storage.session.remove('connection');}
}
async function offscreen(){
  if(await chrome.offscreen.hasDocument())return;
  if(!creatingOffscreen)creatingOffscreen=chrome.offscreen.createDocument({url:'offscreen.html',reasons:[chrome.offscreen.Reason.AUDIO_PLAYBACK,chrome.offscreen.Reason.BLOBS],justification:'Воспроизведение Blob-аудиофрагментов активной пользовательской озвучки после закрытия popup'}).finally(()=>{creatingOffscreen=null;});
  await creatingOffscreen;
}
async function audio(message:Record<string,unknown>){const result=await chrome.runtime.sendMessage({target:'offscreen',...message});if(!result?.ok)throw Error(result?.error||'Плеер не ответил');return result;}
async function selected(tabId:number,article=false){
  const results=await chrome.scripting.executeScript({target:{tabId},func:(whole:boolean)=>{
    if(!whole)return window.getSelection()?.toString()||'';
    const source=document.querySelector('article')||document.querySelector('main')||document.body;
    const clone=source.cloneNode(true) as HTMLElement;clone.querySelectorAll('script,style,nav,header,footer,aside,form,[role="navigation"],.advertisement').forEach(n=>n.remove());return clone.innerText||clone.textContent||'';
  },args:[article]});return results[0]?.result||'';
}
async function speak(text:string,tabId?:number){
  if(!text.trim())throw Error('Сначала выделите текст на странице.');
  await chrome.storage.local.remove('error');
  if(tabId){try{await showMini(tabId);}catch{/* Browser-protected pages do not permit content scripts. */}}
  const settings=await api('/api/settings');
  const voice=settings.default_voice;
  if(!voice)throw Error('Сначала выберите голос в приложении Lovox.');
  const job=await api('/api/v1/extension/speak','POST',{text,voice});
  await chrome.storage.local.set({voices:await api('/api/voices'),version:(await ensure()).version});
  playbackEpoch++;await offscreen();
  const cached=await chrome.storage.local.get('player');
  await audio({action:'enqueue',connection:await ensure(),job,preferences:{rate:cached.player?.rate??1,volume:cached.player?.volume??1}});
}
async function openApplication(text='',section='chat',chatId?:string,jobId?:string,position=0,playing=false){
  await chrome.storage.local.remove('error');
  const c=await ensure();const lease=(await api('/api/sessions','POST')).id;
  let handoff='';if(text||section!=='chat'||chatId)handoff=(await api('/api/v1/extension/transfer','POST',{text,section,chat_id:chatId,job_id:jobId,position,playing})).id;
  await native('open_studio',{handoff});
  // Studio acquires its own lease. Only this bounded handover uses a temporary timer.
  setTimeout(async()=>{try{await fetch(c.url+'/api/sessions/'+lease,{method:'DELETE',headers:{Authorization:'Bearer '+c.token}});}catch{}chrome.offscreen.hasDocument().then(active=>{if(!active)release().catch(()=>{});});},15000);
}
async function menus(){
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({id:'localvoice',title:'Lovox',contexts:['selection','page']});
  for(const [id,title] of [['speak','Озвучить текст'],['queue','Добавить в очередь'],['player','Открыть плеер'],['application','Открыть приложение Lovox']])chrome.contextMenus.create({id,title,parentId:'localvoice',contexts:['selection','page']});
}
chrome.runtime.onInstalled.addListener(()=>{menus();});
chrome.runtime.onStartup.addListener(()=>{void menus();});
chrome.contextMenus.onClicked.addListener(async(info,tab)=>{
  try{
    if(info.menuItemId==='application')await openApplication();
    else if(info.menuItemId==='player'&&tab?.id)await showMini(tab.id);
    else if(info.menuItemId==='speak'||info.menuItemId==='queue')await speak(info.selectionText||'',tab?.id);
  }catch(e){await chrome.storage.local.set({error:String(e)});await release();}
});
chrome.commands.onCommand.addListener(async command=>{
  try{const [tab]=await chrome.tabs.query({active:true,currentWindow:true});if(command==='speak'&&tab?.id)await speak(await selected(tab.id),tab.id);else if(command==='studio')await openApplication();else if(command==='player'&&tab?.id)await showMini(tab.id);else if(await chrome.offscreen.hasDocument())await chrome.runtime.sendMessage({target:'offscreen',action:command==='pause'?'toggle':command});}catch(e){await chrome.storage.local.set({error:String(e)});}
});
async function updates(force=false){
  const brand=await (await fetch(chrome.runtime.getURL('brand.json'))).json();
  if(!brand.github_owner||!brand.github_repo)return {configured:false};
  const cached=await chrome.storage.local.get(['updateChecked','updateETag','update']);
  if(!force && Date.now()-(cached.updateChecked||0)<21600000)return cached.update;
  const response=await fetch(`https://api.github.com/repos/${brand.github_owner}/${brand.github_repo}/releases/latest`,{headers:cached.updateETag?{'If-None-Match':cached.updateETag}:{}});
  if(response.status===304){await chrome.storage.local.set({updateChecked:Date.now()});return cached.update;}
  if(response.status===404){await chrome.storage.local.set({updateChecked:Date.now(),update:null});return null;}
  if(!response.ok)throw Error('Не удалось проверить GitHub Releases');
  const release=await response.json();if(release.draft||release.prerelease)return null;
  const update={version:release.tag_name,url:release.html_url};
  await chrome.storage.local.set({update,updateChecked:Date.now(),updateETag:response.headers.get('etag')});return update;
}
chrome.runtime.onMessage.addListener((message,sender,respond)=>{
  if(message.target!=='background')return;
  (async()=>{
    if(message.action==='status'){
      const status=await native('get_status');
      if(!connection&&!connecting&&!pending.size&&!(await chrome.offscreen.hasDocument())){const idle=port;port=null;idle?.disconnect();}
      return status;
    }
    else if(message.action==='show-player'){const [tab]=await chrome.tabs.query({active:true,currentWindow:true});if(tab?.id)await showMini(tab.id);}
    else if(message.action==='dismiss-player'){if(sender.tab?.id)await miniVisibility(sender.tab.id,false);if(await chrome.offscreen.hasDocument())await audio({action:'stop'});}
    else if(message.action==='speak'){const [tab]=await chrome.tabs.query({active:true,currentWindow:true});await speak(message.text,tab?.id);}
    else if(message.action==='application'||message.action==='studio')await openApplication(message.text||'',message.section||'chat',message.chatId);
    else if(message.action==='chats')return api('/api/v1/chats?search='+encodeURIComponent(message.search||''));
    else if(message.action==='save-to-chat'){
      const state=await chrome.storage.local.get('player');const id=state.player?.jobId;if(!id)throw Error('Нет активной аудиозаписи');
      const result=await api('/api/v1/extension/save-to-chat','POST',{job_id:id});await openApplication('','chat',result.chat_id,id,state.player.time||0,!!state.player.playing&&!state.player.paused);
      if(await chrome.offscreen.hasDocument()){await chrome.runtime.sendMessage({target:'offscreen',action:'handoff'});await chrome.offscreen.closeDocument();}
      await publishState({active:false,playing:false,paused:false});
    }
    else if(message.action==='picker-heartbeat'){if(connection)await api(`/api/sessions/${connection.session}/heartbeat`,'POST');}
    else if(message.action==='release-picker'){setTimeout(()=>{chrome.offscreen.hasDocument().then(active=>{if(!active)void release();});},15000);}
    else if(message.action==='shutdown'){if(await chrome.offscreen.hasDocument())await audio({action:'stop'});await native('shutdown');await release();await publishState({active:false,playing:false,paused:false,state:'stopped'});}
    else if(message.action==='finished'){
      const epoch=playbackEpoch;await publishState({active:false,playing:false,paused:false,...message.state});await release();
      // Let the Offscreen stop handler send its response before disposing its document.
      setTimeout(()=>{chrome.offscreen.hasDocument().then(active=>{if(active&&epoch===playbackEpoch)void chrome.offscreen.closeDocument();});},150);
    }
    else if(message.action==='state'){
      await publishState(message.state);
    }
    else if(message.action==='control'){
      const cached=await chrome.storage.local.get('player');
      if(message.control==='play'&&(!(await chrome.offscreen.hasDocument())||!cached.player?.active)){
        if(!cached.player?.jobId)throw Error('Сначала озвучьте текст на странице.');
        const job=await api('/api/jobs/'+cached.player.jobId);
        if(!['ready','completed'].includes(job.state))throw Error('Озвучивание остановлено. Выделите текст и озвучьте его заново.');
        playbackEpoch++;await offscreen();return audio({action:'resume',connection:await ensure(),job,preferences:{rate:cached.player?.rate??1,volume:cached.player?.volume??1}});
      }
      if(await chrome.offscreen.hasDocument())return audio({action:message.control,value:message.value});
      if(message.control==='stop')await publishState({active:false,playing:false,paused:false,state:'stopped'});
      if(message.control==='rate'||message.control==='volume'){const cached=await chrome.storage.local.get('player');const preferences={rate:cached.player?.rate??1,volume:cached.player?.volume??1};preferences[message.control as 'rate'|'volume']=Number(message.value);await publishState(preferences);}
    }
    else if(message.action==='updates')return updates(message.force);
    return {ok:true};
  })().then(result=>respond({ok:true,result})).catch(async e=>{
    if(message.action==='updates')await chrome.storage.local.set({updateError:String(e)});
    else await chrome.storage.local.set({error:String(e)});
    if(message.action!=='updates' && !(await chrome.offscreen.hasDocument()))await release().catch(()=>{});
    respond({ok:false,error:String(e)});
  });
  return true;
});
