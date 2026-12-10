import {Player,type Job,type Api} from '../../shared/player';
let connection:{url:string;token:string;session:string}|null=null;
let pending:Job[]=[];
let heartbeat:ReturnType<typeof setInterval>|null=null;
let closed=false;
let completedAt=0;
const api:Api=async(path,method='GET',body?:unknown)=>{
  if(!connection)throw Error('Нет соединения');
  const response=await fetch(connection.url+path,{method,headers:{Authorization:'Bearer '+connection.token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  const data=await response.json();if(!response.ok)throw Error(data.detail||'Ошибка LocalVoice');return data;
};
const player=new Player(api,async path=>{const response=await fetch(connection!.url+path,{headers:{Authorization:'Bearer '+connection!.token}});if(!response.ok)throw Error('Не удалось получить аудио');return response.blob();});
let lastBroadcast=0;
let lastSignature='';
player.onChange=()=>{
  if(!player.job)return;
  const signature=[player.job?.state,player.paused,player.error,player.audio.playbackRate,player.audio.volume].join('|');
  if(signature===lastSignature && Date.now()-lastBroadcast<300)return;
  lastSignature=signature;lastBroadcast=Date.now();
  const elapsed=player.saved?0:player.job?.chunks.slice(0,player.index).reduce((n,c)=>n+c.duration,0)||0;
  const duration=player.job?.duration||player.job?.chunks.reduce((n,c)=>n+c.duration,0)||0;
  const time=elapsed+(!player.saved&&player.audio.ended?0:player.audio.currentTime||0);
  chrome.runtime.sendMessage({target:'background',action:'state',state:{active:!!player.job,jobId:player.job?.id,state:player.job?.state,playing:player.playing&&!player.paused,paused:player.paused,text:player.job?.chunks[player.index]?.text||player.job?.text||'Подготовка нейросети',progress:player.job?.progress||0,index:player.index,time:Math.min(duration||time,time),duration,error:player.error,voice:player.job?.voice,rate:player.audio.playbackRate,volume:player.audio.volume}}).catch(()=>{});
};
async function finish(reason='completed'){
  if(closed)return;closed=true;
  if(player.error)await chrome.storage.local.set({error:player.error});
  if(heartbeat)clearInterval(heartbeat);heartbeat=null;
  await player.stop(false);
  if(connection)await api('/api/sessions/'+connection.session,'DELETE').catch(()=>{});
  connection=null;
  await chrome.runtime.sendMessage({target:'background',action:'finished',state:{state:reason,error:player.error}});
}
async function advance(){
  if(closed)return;
  if(pending.length){await player.attach(pending.shift()!);return;}
  await finish();
}
let operations=Promise.resolve();
function schedule<T>(operation:()=>Promise<T>):Promise<T>{const result=operations.then(operation);operations=result.then(()=>{},()=>{});return result;}
chrome.runtime.onMessage.addListener((message,_sender,respond)=>{
  if(message.target!=='offscreen')return;
  schedule(async()=>{
    if(message.action==='enqueue'||message.action==='resume'){
      if(message.preferences)player.preferences(Number(message.preferences.rate),Number(message.preferences.volume));
      if(!connection){connection=message.connection;const session=(await api('/api/sessions','POST')).id;connection={...message.connection,session};}closed=false;completedAt=0;pending.push(message.job);
      if(!heartbeat)heartbeat=setInterval(()=>{void schedule(async()=>{
        try{
          await api('/api/sessions/'+connection!.session+'/heartbeat','POST');
          if(player.job){const job=await api<Job>('/api/jobs/'+player.job.id);if(['error','cancelled'].includes(job.state))await advance();else if(job.state==='completed'&&!player.playing){if(pending.length)await advance();else{completedAt ||= Date.now();if(Date.now()-completedAt>20000)await finish();}}else completedAt=0;}
        }catch(e){player.error=String(e);await chrome.storage.local.set({error:player.error});await finish('error');}
      });},3000);
      if(message.action==='resume'){pending=[];await player.playFile(message.job);}
      else if(!player.job)await advance();
    }else if(message.action==='toggle')await player.toggle();
    else if(message.action==='pause'){if(player.job&&!player.paused)await player.toggle();}
    else if(message.action==='play'){
      completedAt=0;
      if(player.job&&player.paused){if(player.audio.ended&&['ready','completed'].includes(player.job.state))await player.playFile(player.job);else await player.toggle();}
      else if(player.job&&!player.playing&&['ready','completed'].includes(player.job.state))await player.playFile(player.job);
    }
    else if(message.action==='next')await player.seekChunk(1);
    else if(message.action==='previous')await player.seekChunk(-1);
    else if(message.action==='rate'){player.preferences(Number(message.value),player.audio.volume);player.onChange();}
    else if(message.action==='volume'){player.preferences(player.audio.playbackRate,Number(message.value));player.onChange();}
    else if(message.action==='seek'&&player.job){
      const job=await api<Job>('/api/jobs/'+player.job.id);if(['ready','completed'].includes(job.state)){const paused=player.paused;if(!player.saved)await player.playFile(job);player.seek(Number(message.value));if(paused)await player.toggle();}
    }
    else if(message.action==='download'&&player.job){
      const response=await fetch(connection!.url+`/api/export/${player.job.id}/wav`,{headers:{Authorization:'Bearer '+connection!.token}});
      if(!response.ok)throw Error('Дождитесь окончания генерации');const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download=`Lovox-${player.job.id}.wav`;link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
    }
    else if(message.action==='handoff'){closed=true;pending=[];if(heartbeat)clearInterval(heartbeat);heartbeat=null;await player.stop(false);if(connection)await api('/api/sessions/'+connection.session,'DELETE');connection=null;}
    else if(message.action==='stop'){
      const queued=pending;pending=[];player.audio.pause();player.playing=false;player.paused=true;player.onChange();
      await Promise.all(queued.map(async job=>{try{const current=await api<Job>('/api/jobs/'+job.id);if(['waiting','loading','generating'].includes(current.state))await api('/api/jobs/'+job.id+'/cancel','POST');}catch{}}));
      await player.stop(!!player.job&&['waiting','loading','generating'].includes(player.job.state));await finish('stopped');
    }
    return {ok:true};
  }).then(respond).catch(e=>respond({ok:false,error:String(e)}));return true;
});
