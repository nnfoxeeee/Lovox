/* Isolated Chromium checks the shipped UI; no installed app, network download or UAC is invoked. */
const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.LOCALVOICE_PLAYWRIGHT||'../.tools/qa/node_modules/playwright');
const distribution=path.resolve(process.env.LOCALVOICE_FRONTEND_DIST||'frontend/dist');

(async()=>{
  const server=http.createServer((request,response)=>{
    const relative=decodeURIComponent(new URL(request.url,'http://localhost').pathname);
    const file=path.resolve(distribution,'.'+(relative==='/'?'/index.html':relative));
    if(!file.startsWith(distribution+path.sep)){response.writeHead(403);response.end();return;}
    try{
      response.setHeader('Content-Type',file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'text/html');
      response.end(fs.readFileSync(file));
    }catch{response.writeHead(404);response.end();}
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  const browser=await chromium.launch({headless:true});
  const report={};
  async function scenario({available=true,downloadError=false,installable=true}={}){
    const context=await browser.newContext({viewport:{width:1000,height:740}});
    const page=await context.newPage();
    const calls={download:0,apply:0,closed:0,status:0};
    await page.routeWebSocket('**/api/v1/sessions/ws?ticket=*',socket=>socket.onMessage(()=>{}));
    await page.route('**/api/**',async route=>{
      const request=route.request(),url=new URL(request.url());
      let value={},status=200;
      if(url.pathname==='/api/status')value={state:'READY',version:'0.1.4'};
      else if(url.pathname==='/api/settings')value={default_voice:'',speech_rate:1,playback_mode:'streaming'};
      else if(url.pathname==='/api/voices'||url.pathname==='/api/v1/chats')value=[];
      else if(url.pathname==='/api/sessions')value={id:'isolated-fixture'};
      else if(url.pathname==='/api/v1/sessions/ticket')value={ticket:'fixture'};
      else if(url.pathname==='/api/v1/updates/check')value={available,installable,version:'9.0.0',bytes:1048576,url:'https://github.com/nnfoxeeee/Lovox/releases/tag/v9.0.0'};
      else if(url.pathname==='/api/v1/updates/download'){calls.download++;value={state:'downloading'};}
      else if(url.pathname==='/api/v1/updates/status'){
        calls.status++;
        value=!calls.download?{state:'idle'}:downloadError?{state:'error',error:'Проверка подписи не пройдена'}:calls.status<2?{state:'downloading',bytes:512000,total:1048576}:{state:'ready'};
      }
      else if(url.pathname==='/api/v1/updates/apply'){
        calls.apply++;
        if(calls.apply===1){status=409;value={detail:'Обновление отменено в запросе UAC'};}
        else value={ok:true,version:'9.0.0'};
      }
      else if(url.pathname==='/api/sessions/isolated-fixture'&&request.method()==='DELETE')calls.closed++;
      await route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
    });
    await page.goto(origin+'/#token=isolated-ui-fixture');
    return {page,context,calls,dialog:page.getByRole('dialog',{name:'Обновиииииимся?'})};
  }
  try{
    let test=await scenario({available:false});
    await test.page.getByRole('heading',{name:'Что сегодня озвучим?'}).waitFor();
    assert.equal(await test.page.locator('dialog[open]').count(),0);
    assert.equal(test.calls.download,0);
    await test.context.close();report.noUpdateNoPrompt=true;

    test=await scenario();
    await test.dialog.waitFor();
    assert.match(await test.dialog.innerText(),/Доступна новая версия 9\.0\.0/);
    assert.equal(test.calls.download,0,'Opening the app must not download an update');
    await test.page.screenshot({path:'.runtime/update-dialog.png'});
    await test.page.keyboard.press('Escape');
    await test.dialog.waitFor({state:'hidden'});
    assert.equal(test.calls.download,0);
    await test.page.locator('.update-later-flash').waitFor();
    await test.page.locator('.update-later-flash').waitFor({state:'detached'});
    await test.page.reload();
    await test.dialog.waitFor();
    assert.equal(test.calls.download,0,'A new launch must remind again without downloading');
    await test.dialog.getByRole('button',{name:'Напомнить позже',exact:true}).click();
    await test.dialog.waitFor({state:'hidden'});
    await test.page.locator('.update-later-flash').waitFor();
    await test.page.locator('.update-later-flash').waitFor({state:'detached'});
    assert.equal(test.calls.download,0,'The close button must postpone without downloading');
    await test.page.reload();
    await test.dialog.waitFor();
    await test.page.mouse.click(5,5);
    await test.dialog.waitFor({state:'hidden'});
    await test.page.locator('.update-later-flash').waitFor();
    await test.page.locator('.update-later-flash').waitFor({state:'detached'});
    assert.equal(test.calls.download,0,'Backdrop dismissal must not download');
    await test.context.close();report.startupPromptEscapeAndRemindOnNextLaunch=true;

    test=await scenario();
    await test.dialog.waitFor();
    await test.dialog.getByRole('button',{name:'Позже',exact:true}).click();
    await test.dialog.waitFor({state:'hidden'});
    const flash=test.page.locator('.update-later-flash');
    await flash.waitFor();
    const animation=await flash.evaluate(async element=>{
      const animation=element.getAnimations()[0];animation.pause();animation.currentTime=250;
      const image=element.querySelector('img');await image.decode();
      const frames=animation.effect.getKeyframes();
      const result={duration:animation.effect.getTiming().duration,plateau:(frames[2].offset-frames[1].offset)*500,width:image.naturalWidth,height:image.naturalHeight,opacity:getComputedStyle(element).opacity,pointerEvents:getComputedStyle(element).pointerEvents};
      animation.play();return result;
    });
    assert.equal(animation.duration,500);assert(Math.abs(animation.plateau-100)<0.001);
    assert.equal(animation.opacity,'1');assert.equal(animation.pointerEvents,'none');
    assert.equal(animation.width,1260);assert.equal(animation.height,1680);
    await flash.waitFor({state:'detached'});
    report.originalLaterImageWith100msHold=true;
    await test.page.getByRole('button',{name:'Доступна версия 9.0.0'}).click();
    await test.page.getByRole('button',{name:'Проверить обновления',exact:true}).click();
    await test.dialog.waitFor();
    await test.dialog.getByRole('button',{name:'Обновить',exact:true}).click();
    await test.dialog.getByRole('alert').waitFor();
    assert.match(await test.dialog.getByRole('alert').innerText(),/отменено в запросе UAC/);
    assert.equal(test.calls.closed,0,'UAC cancellation must keep the application session open');
    assert.equal(test.calls.download,1);assert.equal(test.calls.apply,1);
    await test.dialog.getByRole('button',{name:'Обновить',exact:true}).click();
    await test.page.getByRole('heading',{name:'Устанавливаем обновление',exact:true}).waitFor();
    await test.page.waitForFunction(()=>document.querySelector('.sidebar-caption')?.textContent.includes('Локальный режим'));
    assert.equal(test.calls.download,1,'Retry after UAC cancellation must reuse the verified package');
    assert.equal(test.calls.apply,2);assert.equal(test.calls.closed,1);
    await test.context.close();report.downloadApplyCancelRetry=true;

    test=await scenario({downloadError:true});
    await test.dialog.waitFor();
    await test.dialog.getByRole('button',{name:'Обновить',exact:true}).click();
    await test.dialog.getByRole('alert').waitFor();
    assert.equal(test.calls.apply,0);assert.equal(test.calls.closed,0);
    await test.context.close();report.badDownloadNeverApplies=true;

    test=await scenario({installable:false});
    await test.dialog.waitFor();
    assert.match(await test.dialog.getByRole('link',{name:'Обновить',exact:true}).getAttribute('href'),/github\.com\/nnfoxeeee\/Lovox/);
    await test.page.setViewportSize({width:360,height:640});
    const box=await test.dialog.boundingBox();assert(box.x>=0&&box.x+box.width<=360);
    await test.context.close();report.installerFallbackAndMobile=true;
    console.log(JSON.stringify(report));
  }finally{
    await browser.close();
    await new Promise(resolve=>server.close(resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
