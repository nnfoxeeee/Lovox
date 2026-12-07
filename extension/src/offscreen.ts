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
  const signature=[player.job?.state,player.paused,player.error].join('|');
  if(signature===lastSignature && Date.now()-lastBroadcast<300)return;
  lastSignature=signature;lastBroadcast=Date.now();
  const elapsed=player.saved?0:player.job?.chunks.slice(0,player.index).reduce((n,c)=>n+c.duration,0)||0;
  chrome.runtime.sendMessage({target:'background',action:'state',state:{active:!!player.job,jobId:player.job?.id,state:player.job?.state,playing:player.playing,paused:player.paused,text:player.job?.chunks[player.index]?.text||player.job?.text||'Подготовка нейросети',progress:player.job?.progress||0,index:player.index,time:elapsed+(player.audio.currentTime||0),duration:player.job?.duration||player.job?.chunks.reduce((n,c)=>n+c.duration,0)||0,error:player.error,voice:player.job?.voice}}).catch(()=>{});
};
async function finish(){
  if(closed)return;closed=true;
  if(player.error)await chrome.storage.local.set({error:player.error});
  if(heartbeat)clearInterval(heartbeat);heartbeat=null;
  await player.stop(false);
  if(connection)await api('/api/sessions/'+connection.session,'DELETE').catch(()=>{});
  await chrome.runtime.sendMessage({target:'background',action:'finished'});
}
async function advance(){
  if(closed)return;
  if(pending.length){await player.attach(pending.shift()!);return;}
  await finish();
}
chrome.runtime.onMessage.addListener((message,_sender,respond)=>{
  if(message.target!=='offscreen')return;
  (async()=>{
    if(message.action==='enqueue'){
      if(!connection){connection=message.connection;const session=(await api('/api/sessions','POST')).id;connection={...message.connection,session};}closed=false;completedAt=0;pending.push(message.job);
      if(!heartbeat)heartbeat=setInterval(async()=>{
        try{
          await api('/api/sessions/'+connection!.session+'/heartbeat','POST');
          if(player.job){const job=await api<Job>('/api/jobs/'+player.job.id);if(['error','cancelled'].includes(job.state))await advance();else if(job.state==='completed'&&!player.playing){if(pending.length)await advance();else{completedAt ||= Date.now();if(Date.now()-completedAt>20000)await finish();}}else completedAt=0;}
        }catch(e){await chrome.storage.local.set({error:String(e)});await finish();}
      },3000);
      if(!player.job)await advance();
    }else if(message.action==='pause')await player.toggle();
    else if(message.action==='next')await player.seekChunk(1);
    else if(message.action==='previous')await player.seekChunk(-1);
    else if(message.action==='rate')player.preferences(Number(message.value),player.audio.volume);
    else if(message.action==='volume')player.preferences(player.audio.playbackRate,Number(message.value));
    else if(message.action==='seek'&&player.job){
      const job=await api<Job>('/api/jobs/'+player.job.id);if(['ready','completed'].includes(job.state)){const paused=player.paused;if(!player.saved)await player.playFile(job);player.seek(Number(message.value));if(paused)await player.toggle();}
    }
    else if(message.action==='download'&&player.job){
      const response=await fetch(connection!.url+`/api/export/${player.job.id}/wav`,{headers:{Authorization:'Bearer '+connection!.token}});
      if(!response.ok)throw Error('Дождитесь окончания генерации');const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download=`Lovox-${player.job.id}.wav`;link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
    }
    else if(message.action==='handoff'){closed=true;pending=[];if(heartbeat)clearInterval(heartbeat);heartbeat=null;await player.stop(false);if(connection)await api('/api/sessions/'+connection.session,'DELETE');connection=null;}
    else if(message.action==='stop'){pending=[];await player.stop();await finish();}
    return {ok:true};
  })().then(respond).catch(e=>respond({ok:false,error:String(e)}));return true;
});
