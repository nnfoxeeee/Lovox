import {defineStore} from 'pinia';
import {ref,markRaw} from 'vue';
import {Player,type Api} from '../../shared/player';

export const useStudio=defineStore('studio',()=>{
  const fragment=new URLSearchParams(location.hash.slice(1));
  const token=fragment.get('token')||sessionStorage.getItem('localvoice-token')||'';
  if(token)sessionStorage.setItem('localvoice-token',token);
  const handoff=fragment.get('handoff');
  const destination=ref({chat_id:fragment.get('chat')||'',section:fragment.get('section')||'chat',autosend:false,job_id:'',position:0,playing:false});
  history.replaceState(null,'',location.pathname);
  const error=ref(''),status=ref<any>({state:'READY'}),voices=ref<any[]>([]),settings=ref<any>({}),tick=ref(0);
  const text=ref(''),voice=ref(''),session=ref('');
  const update=ref<any>(null);
  const updatePrompt=ref(false),updateBusy=ref(false),updateApplied=ref(false);
  const updateProgress=ref<any>({state:'idle'}),updateError=ref('');
  const api:Api=async(path,method='GET',body?:unknown)=>{
    const response=await fetch(path,{method,headers:{Authorization:'Bearer '+token,...(body && !(body instanceof FormData)?{'Content-Type':'application/json'}:{})},
      body:body instanceof FormData?body:body?JSON.stringify(body):undefined});
    if(!response.ok){const data=await response.json().catch(()=>({detail:'Сервер недоступен'}));throw new Error(typeof data.detail==='string'?data.detail:'Проверьте введённые данные');}
    return response.json();
  };
  const blob=async(path:string)=>{
    const response=await fetch(path,{headers:{Authorization:'Bearer '+token}});
    if(!response.ok){const data=await response.json();throw new Error(data.detail||'Аудиофайл недоступен');}
    return response.blob();
  };
  const player=markRaw(new Player(api,blob));player.onChange=()=>tick.value++;
  let heartbeat:number|undefined;
  let socket:WebSocket|null=null;
  async function refresh(){status.value=await api('/api/status');voices.value=await api('/api/voices');if(voices.value.length&&!voices.value.some(v=>v.id===voice.value))voice.value=voices.value.some(v=>v.id===settings.value.default_voice)?settings.value.default_voice:voices.value[0].id;}
  async function checkUpdates(){
    update.value=await api('/api/v1/updates/check','POST');
    if(update.value.available)updatePrompt.value=true;
    return update.value;
  }
  async function loadUpdateProgress(){updateProgress.value=await api('/api/v1/updates/status');}
  async function installUpdate(){
    if(updateBusy.value)return;
    updateBusy.value=true;updateError.value='';updatePrompt.value=true;
    try{
      if(!update.value?.installable)throw new Error('Скачайте установщик со страницы релиза.');
      if(updateProgress.value.state!=='ready'){
        updateProgress.value={state:'downloading'};
        await api('/api/v1/updates/download','POST');
        do{
          await new Promise(resolve=>setTimeout(resolve,700));
          await loadUpdateProgress();
        }while(updateProgress.value.state==='downloading');
        if(updateProgress.value.state!=='ready')throw new Error(updateProgress.value.error||'Не удалось скачать обновление.');
      }
      await player.stop();
      updateProgress.value={...updateProgress.value,state:'consent'};
      try{await api('/api/v1/updates/apply','POST');}
      catch(e){updateProgress.value={...updateProgress.value,state:'ready'};throw e;}
      updateApplied.value=true;
      await close().catch(()=>{});
    }catch(e){updateError.value=String(e);}
    finally{updateBusy.value=false;}
  }
  async function init(){
    if(!token){error.value='Запустите Lovox через ярлык Windows или Lovox.exe.';return;}
    try{
      session.value=(await api('/api/sessions','POST')).id;
      settings.value=await api('/api/settings');
      await refresh();voice.value=voices.value.some(v=>v.id===settings.value.default_voice)?settings.value.default_voice:(voices.value[0]?.id||'');
      void checkUpdates().catch(()=>{});
      void loadUpdateProgress().then(()=>{if(updateProgress.value.state==='error')updateError.value=updateProgress.value.error;}).catch(()=>{});
      if(handoff){const transfer=await api('/api/handoff/'+handoff);text.value=transfer.text||'';destination.value={...destination.value,...transfer};}
      const {ticket}=await api('/api/v1/sessions/ticket','POST');
      socket=new WebSocket(location.origin.replace('http','ws')+'/api/v1/sessions/ws?ticket='+encodeURIComponent(ticket));
      socket.onmessage=event=>{const value=JSON.parse(event.data);status.value.state=value.state;socket?.send('pong');};
      heartbeat=window.setInterval(async()=>{try{await api(`/api/sessions/${session.value}/heartbeat`,'POST');await refresh();}catch(e){error.value=String(e);clearInterval(heartbeat);}},8000);
    }catch(e){error.value=String(e);}
  }
  async function speak(start=true){
    const job=await api('/api/jobs','POST',{text:text.value,voice:voice.value,start});
    if(start)await player.attach(job);
    return job;
  }
  async function download(path:string,filename:string){const url=URL.createObjectURL(await blob(path));const a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}
  async function close(){clearInterval(heartbeat);socket?.close();await player.stop();if(session.value)await api('/api/sessions/'+session.value,'DELETE');status.value={state:'STOPPED'};}
  async function shutdown(){await close();await api('/api/shutdown','POST');}
  addEventListener('pagehide',()=>{clearInterval(heartbeat);socket?.close();if(session.value)fetch('/api/sessions/'+session.value,{method:'DELETE',headers:{Authorization:'Bearer '+token},keepalive:true}).catch(()=>{});});
  return {api,blob,error,status,voices,settings,text,voice,player,tick,init,refresh,speak,download,close,shutdown,destination,update,updatePrompt,updateBusy,updateApplied,updateProgress,updateError,checkUpdates,loadUpdateProgress,installUpdate};
});
