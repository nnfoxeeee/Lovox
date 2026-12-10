import {icon,logo} from './icons';

(()=>{
  const version=chrome.runtime.getManifest().version,previous=document.getElementById('localvoice-player');
  if(previous?.dataset.version===version)return;
  previous?.remove();
  const host=document.createElement('div');host.id='localvoice-player';host.dataset.version=version;
  for(const [key,value] of Object.entries({position:'fixed',bottom:'24px',right:'24px',zIndex:'2147483647',display:'block',margin:'0',padding:'0',border:'0',font:"12px/1.5 'Segoe UI',sans-serif",color:'#f4f4f5',boxSizing:'border-box',opacity:'1',visibility:'visible'}))host.style.setProperty(key.replace(/[A-Z]/g,c=>'-'+c.toLowerCase()),value,'important');
  const root=host.attachShadow({mode:'closed'});
  root.innerHTML=`<style>
    :host{font:12px/1.5 'Segoe UI',sans-serif;color:#f4f4f5;--accent:#ff781f}*{box-sizing:border-box}button,input,select{font:inherit}button{display:inline-flex;align-items:center;justify-content:center;cursor:pointer;background:transparent;color:#c6c6cc;border:0;border-radius:6px;padding:5px;width:28px;height:28px;flex-shrink:0}button:hover{background:#303238;color:white}button:disabled{opacity:.35;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:2px}[hidden]{display:none!important}.box{width:352px;max-width:calc(100vw - 24px);background:#191a1c;border:1px solid #35363a;border-radius:13px;box-shadow:0 12px 40px #0005;padding:13px 15px}.title{display:flex;align-items:center;gap:6px;cursor:move}.brand{display:flex;align-items:center;gap:6px;font-weight:650;font-size:13px;white-space:nowrap;user-select:none}.spacer{flex:1}.window-actions{display:flex;gap:2px}.window-actions button{width:24px;height:24px}.body{margin-top:13px}.voice{color:#d8d8dc;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#text{font-size:11px;color:#a1a1aa;max-height:36px;overflow:auto;margin:6px 0 12px}.time{display:flex;justify-content:space-between;font-size:10px;color:#a1a1aa;margin-top:3px}input{accent-color:var(--accent)}#seek{display:block;width:100%;height:4px;margin:0;cursor:pointer}.controls{display:flex;align-items:center;justify-content:space-between;margin-top:13px;gap:10px}.transport,.preferences{display:flex;align-items:center;gap:4px}.transport .start{background:var(--accent);color:#171717}.transport .start:hover{background:#ff934d}.preferences{gap:7px}.preference{position:relative}.rate-button{width:auto;min-width:45px;gap:4px;font-size:10px}.popover{position:absolute;bottom:calc(100% + 10px);right:0;background:#24262b;border:1px solid #42444a;border-radius:9px;padding:10px;box-shadow:0 8px 25px #0007;min-width:115px;cursor:default}.popover label{display:block;font-size:11px;color:#c6c6cc}.popover select{display:block;margin-top:7px;background:#191a1c;color:white;border:1px solid #42444a;border-radius:6px;width:100%;padding:5px}.popover input{display:block;width:110px;margin:9px 0 3px}#error{font-size:11px;color:#f99;margin-top:8px;overflow-wrap:anywhere}.footer{border-top:1px solid #35363a;padding-top:8px;margin-top:11px}.footer button{width:auto;height:26px;gap:6px;color:#ff9a54;font-size:11px;padding:3px 4px}.collapsed{display:flex;align-items:center;gap:9px;width:max-content;padding:8px 10px}.collapsed .title{display:contents}.collapsed .spacer,.collapsed .body,.collapsed .footer{display:none}.collapsed .brand{order:0;font-size:12px}.collapsed .controls{order:1;margin:0;gap:5px}.collapsed .window-actions{order:2}.collapsed .preferences{gap:3px}.collapsed .transport{gap:1px}.collapsed button{width:25px;height:25px}.collapsed .rate-button{width:35px;min-width:35px}.collapsed .rate-button svg{display:none}.collapsed .brand svg{width:22px;height:22px}@media(max-width:380px){.collapsed{gap:4px;padding:7px}.collapsed .brand{gap:3px}.collapsed .controls{gap:3px}}
    </style><section class="box" aria-label="Миниплеер Lovox"><div class="title"><span class="brand">${logo}<span>Lovox</span></span><span class="spacer"></span><span class="window-actions"><button id="collapse" title="Свернуть плеер" aria-label="Свернуть плеер">${icon('minus')}</button><button id="close" title="Закрыть плеер и остановить озвучивание" aria-label="Закрыть плеер">${icon('close')}</button></span></div>
    <div class="body"><div class="voice">Готов к озвучиванию</div><p id="text">Выделите текст на странице и выберите «Озвучить текст».</p><input id="seek" aria-label="Перемотка" type="range" min="0" max="1" step="0.001" value="0"><div class="time"><span id="time">0:00</span><span id="duration">0:00</span></div><div id="error" role="alert"></div></div>
    <div class="controls"><div class="transport"><button class="start" data-action="play" title="Воспроизвести" aria-label="Воспроизвести">${icon('play')}</button><button data-action="pause" title="Пауза" aria-label="Пауза">${icon('pause')}</button><button data-action="stop" title="Остановить" aria-label="Остановить">${icon('stop')}</button></div><div class="preferences"><div class="preference"><button class="rate-button" id="rate-button" aria-label="Скорость воспроизведения" aria-expanded="false" title="Скорость воспроизведения">${icon('rate')}<span id="rate-label">×1</span></button><div class="popover" id="rate-popover" hidden><label>Скорость<select id="rate" aria-label="Скорость"><option value="0.5">×0,5</option><option value="0.75">×0,75</option><option value="1" selected>×1</option><option value="1.25">×1,25</option><option value="1.5">×1,5</option><option value="2">×2</option></select></label></div></div><div class="preference"><button id="volume-button" title="Громкость" aria-label="Громкость" aria-expanded="false">${icon('volume')}</button><div class="popover" id="volume-popover" hidden><label>Громкость<input id="volume" aria-label="Уровень громкости" type="range" min="0" max="1" step="0.05" value="1"></label></div></div></div></div>
    <div class="footer"><button id="open">${icon('app')}Открыть приложение</button></div></section>`;
  const $=<T extends HTMLElement>(selector:string)=>root.querySelector<T>(selector)!;
  let dismissed=false,collapsed=false,state:any={active:false},dragged=false,operationError='';
  const send=(action:string,extra:object={})=>chrome.runtime.sendMessage({target:'background',action,...extra});
  const safe=(promise:Promise<any>)=>promise.then(result=>{if(result?.ok===false)$('#error').textContent=result.error;}).catch(e=>{$('#error').textContent=String(e);});
  const control=(name:string,value?:string)=>safe(send('control',{control:name,value}));
  function closePreferences(){for(const name of ['rate','volume']){$('#'+name+'-popover').hidden=true;$('#'+name+'-button').setAttribute('aria-expanded','false');}}
  for(const name of ['rate','volume'])$('#'+name+'-button').onclick=()=>{const open=$('#'+name+'-popover').hidden;closePreferences();$('#'+name+'-popover').hidden=!open;$('#'+name+'-button').setAttribute('aria-expanded',String(open));};
  root.querySelectorAll<HTMLButtonElement>('[data-action]').forEach(button=>button.onclick=()=>void control(button.dataset.action!));
  $('#open').onclick=()=>void safe(send('application'));
  for(const name of ['rate','volume','seek'])$<HTMLInputElement>('#'+name).oninput=event=>void control(name,(event.target as HTMLInputElement).value);
  function clamp(){const rect=host.getBoundingClientRect();host.style.setProperty('left',Math.max(0,Math.min(innerWidth-rect.width,rect.x))+'px','important');host.style.setProperty('top',Math.max(0,Math.min(innerHeight-rect.height,rect.y))+'px','important');host.style.setProperty('right','auto','important');host.style.setProperty('bottom','auto','important');}
  $('#collapse').onclick=()=>{collapsed=!collapsed;$('.box').classList.toggle('collapsed',collapsed);$('#collapse').innerHTML=icon(collapsed?'expand':'minus');$('#collapse').title=collapsed?'Развернуть плеер':'Свернуть плеер';$('#collapse').setAttribute('aria-label',$('#collapse').title);closePreferences();clamp();void chrome.storage.local.set({playerCollapsed:collapsed});};
  const outside=(event:PointerEvent)=>{if(!event.composedPath().includes(host))closePreferences();};
  document.addEventListener('pointerdown',outside);
  const observer=new MutationObserver(()=>{if(!dismissed&&!host.isConnected&&document.documentElement)document.documentElement.append(host);});
  const listener=(message:any)=>{if(message.target!=='content')return;if(message.action==='state')render(message.state);else if(message.action==='remove')render({...state,active:false,playing:false,paused:false});};
  chrome.runtime.onMessage.addListener(listener);
  const errors=(changes:{[key:string]:chrome.storage.StorageChange},area:string)=>{if(area==='local'&&changes.error){operationError=changes.error.newValue||'';render({});}};
  chrome.storage.onChanged.addListener(errors);
  $('#close').onclick=()=>{dismissed=true;observer.disconnect();chrome.runtime.onMessage.removeListener(listener);chrome.storage.onChanged.removeListener(errors);document.removeEventListener('pointerdown',outside);removeEventListener('resize',clamp);host.remove();void send('dismiss-player').catch(()=>{});};
  function clock(n:number){return `${Math.floor(n/60)}:${String(Math.floor(n%60)).padStart(2,'0')}`;}
  function render(value:any){
    state={...state,...value};const status=state.error?'Ошибка':state.paused?'Пауза':state.playing?'Воспроизведение':['ready','completed'].includes(state.state)?'Готово':state.active?'Подготовка речи':'Остановлено';
    $('.voice').textContent=state.voice?`${state.voice} · ${status}`:state.active?status:'Готов к озвучиванию';
    $('#text').textContent=state.text||'Выделите текст на странице и выберите «Озвучить текст».';$('#time').textContent=clock(state.time||0);$('#duration').textContent=clock(state.duration||0);$('#error').textContent=state.error||operationError;
    $<HTMLInputElement>('#seek').value=String((state.time||0)/(state.duration||1));
    const rate=state.rate??1,volume=state.volume??1;$('#rate-label').textContent='×'+Number(rate).toLocaleString('ru-RU');
    if(root.activeElement!==$('#rate'))$<HTMLSelectElement>('#rate').value=String(rate);
    if(root.activeElement!==$('#volume'))$<HTMLInputElement>('#volume').value=String(volume);
    const ended=!state.playing&&state.duration>0&&state.time>=state.duration-.05&&['ready','completed'].includes(state.state);
    $<HTMLButtonElement>('[data-action="play"]').disabled=!state.jobId||!!state.playing||!!state.error;
    $<HTMLButtonElement>('[data-action="pause"]').disabled=!state.active||!!state.paused||!!state.error||ended;
    $<HTMLButtonElement>('[data-action="stop"]').disabled=!state.active;
  }
  chrome.storage.local.get(['playerPosition','playerCollapsed','player']).then(data=>{
    if(dismissed)return;
    if(data.playerCollapsed&&!collapsed)$('#collapse').click();
    if(data.playerPosition){host.style.setProperty('left',data.playerPosition.x+'px','important');host.style.setProperty('top',data.playerPosition.y+'px','important');host.style.setProperty('right','auto','important');host.style.setProperty('bottom','auto','important');clamp();}
    render(data.player||{});
  }).catch(()=>{});
  $('.title').onpointerdown=event=>{
    if((event.target as Element).closest('button,input,select'))return;
    const rect=host.getBoundingClientRect(),x=event.clientX-rect.x,y=event.clientY-rect.y;dragged=false;host.setPointerCapture(event.pointerId);
    host.onpointermove=e=>{dragged=true;host.style.setProperty('left',e.clientX-x+'px','important');host.style.setProperty('top',e.clientY-y+'px','important');host.style.setProperty('right','auto','important');host.style.setProperty('bottom','auto','important');clamp();};
    host.onpointerup=()=>{host.onpointermove=null;if(dragged){const bounds=host.getBoundingClientRect();void chrome.storage.local.set({playerPosition:{x:bounds.x,y:bounds.y}});}};
  };
  addEventListener('resize',clamp);
  document.documentElement.append(host);observer.observe(document,{subtree:true,childList:true});
})();
