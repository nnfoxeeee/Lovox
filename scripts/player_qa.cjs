/* Isolated Chromium exercises the real shared Player with short WAV test fixtures. */
const assert=require('node:assert/strict');
const {chromium}=require(process.env.LOCALVOICE_PLAYWRIGHT||'../.tools/qa/node_modules/playwright');
const {build}=require('../frontend/node_modules/esbuild');
(async()=>{
  const bundle=await build({entryPoints:['shared/player.ts'],bundle:true,write:false,format:'iife',globalName:'PlayerQA'});
  const browser=await chromium.launch({headless:true,args:['--autoplay-policy=no-user-gesture-required']});
  try{
    const page=await browser.newPage();
    await page.route('http://127.0.0.1/player-qa',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><title>Player QA</title>'}));
    await page.goto('http://127.0.0.1/player-qa');
    await page.addScriptTag({content:bundle.outputFiles[0].text});
    const results=await page.evaluate(async()=>{
      const sleep=ms=>new Promise(r=>setTimeout(r,ms));
      const check=(v,m)=>{if(!v)throw Error(m);};
      const until=async(fn)=>{for(let n=0;n<100;n++){if(fn())return;await sleep(30);}throw Error('Playback timed out');};
      const wav=()=>{
        const bytes=new ArrayBuffer(44+4800*2),view=new DataView(bytes);
        const str=(at,s)=>[...s].forEach((c,i)=>view.setUint8(at+i,c.charCodeAt(0)));
        str(0,'RIFF');view.setUint32(4,bytes.byteLength-8,true);str(8,'WAVE');str(12,'fmt ');view.setUint32(16,16,true);
        view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,24000,true);view.setUint32(28,48000,true);
        view.setUint16(32,2,true);view.setUint16(34,16,true);str(36,'data');view.setUint32(40,9600,true);
        return new Blob([bytes],{type:'audio/wav'});
      };
      for(const mode of ['streaming','after_generation']){
        let ready=false;const fetched=[],events=[];
        const job={id:mode,state:'generating',chunks:[{index:0,file:'0.wav',text:'fixture',duration:.2}],parameters:{playback_mode:mode}};
        const player=new PlayerQA.Player(async(path,method,body)=>{
          if(method==='POST'){events.push(body?.state);return {};}
          return {...job,state:ready?'ready':'generating'};
        },async(path)=>{fetched.push(path);return wav();});
        player.audio.muted=true;
        await player.attach(job);
        if(mode==='streaming'){
          await until(()=>events.includes('playing'));
          check(!ready&&fetched[0].endsWith('/0.wav'),'Streaming must play a chunk before completion');
        }else{
          await sleep(650);
          check(!fetched.length&&!events.includes('playing'),'Deferred mode fetched or played before completion');
        }
        ready=true;
        await until(()=>events.includes('completed'));
        check(fetched.length===1,'Audio played more than once');
        check(fetched[0].endsWith(mode==='streaming'?'/0.wav':'/full.wav'),'Incorrect audio source');
        await player.stop(false);
      }
      // A late full-file response must never revive stopped playback.
      let finish;const late=new Promise(r=>finish=r);
      const player=new PlayerQA.Player(async()=>({}),()=>late);
      const pending=player.playFile({id:'late',chunks:[]});await sleep(10);await player.stop(false);finish(wav());await pending;
      check(!player.job&&!player.audio.getAttribute('src')&&!player.playing,'Late fetch revived stopped audio');
      // An old stop response must not erase a newer attachment.
      let release;let delayed=false;
      const p=new PlayerQA.Player(async(path,method)=>{
        if(method==='POST'&&path.includes('/old/')){delayed=true;await new Promise(r=>release=r);return {};}
        return {id:'new',state:'cancelled',chunks:[]};
      },async()=>wav());
      p.job={id:'old',chunks:[]};const stale=p.attach({id:'stale',chunks:[]});
      await until(()=>delayed);await p.attach({id:'new',chunks:[]});release();await stale;
      check(p.job?.id==='new','Delayed stop overwrote a newer selection');await p.stop(false);
      return {streamingBeforeReady:true,fullFileAfterReady:true,noDuplicatePlayback:true,cancelLateFetch:true,delayedStopRace:true};
    });
    assert.equal(Object.values(results).every(Boolean),true);
    console.log(JSON.stringify(results));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
