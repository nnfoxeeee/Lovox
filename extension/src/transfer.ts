export {};
const transferKey='transfer-'+location.hash.slice(1);
let text='',timer:ReturnType<typeof setTimeout>;
const heartbeat=setInterval(()=>void chrome.runtime.sendMessage({target:'background',action:'picker-heartbeat'}),8000);
const send=async(action:string,extra:object={})=>{const response=await chrome.runtime.sendMessage({target:'background',action,...extra});if(!response.ok)throw Error(response.error);return response.result;};
async function load(){try{const chats=await send('chats',{search:(document.getElementById('search') as HTMLInputElement).value});const root=document.getElementById('chats')!;root.replaceChildren();if(!chats.length)root.textContent='Чаты не найдены. Создайте чат в Lovox.';for(const chat of chats){const button=document.createElement('button');button.style.cssText='display:block;width:100%;margin-top:8px;text-align:left';button.textContent=chat.title;button.onclick=async()=>{try{await send('studio',{text,chatId:chat.id});await chrome.storage.session.remove(transferKey);window.close();}catch(e){document.getElementById('error')!.textContent=String(e);}};root.append(button);}}catch(e){document.getElementById('error')!.textContent=String(e);}}
chrome.storage.session.get(transferKey).then(async data=>{text=data[transferKey]||'';await load();});
document.getElementById('search')!.oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>void load(),250);};
addEventListener('pagehide',()=>{clearInterval(heartbeat);void chrome.storage.session.remove(transferKey);void send('release-picker');});
