/* Isolated native WebView2 acceptance. Never connect to a user's browser. */
const {chromium}=require(process.env.LOCALVOICE_PLAYWRIGHT||'playwright');
(async()=>{
  const browser=await chromium.connectOverCDP('http://127.0.0.1:'+process.argv[2]);
  const page=browser.contexts().flatMap(c=>c.pages()).find(p=>p.url().startsWith(process.argv[3]));
  if(!page)throw Error('Native window did not load the local studio');
  const errors=[];page.on('pageerror',e=>errors.push(String(e)));
  await page.waitForSelector('textarea');
  for(const name of ['CosyVoice · женский','CosyVoice · мужской']){
    await page.getByRole('option',{name,exact:true}).first().waitFor({state:'attached'});
  }
  if(await page.getByRole('option',{name:/Ava|Saki|Qwen/}).count())throw Error('Foreign voice is still offered');
  const speed=page.getByRole('combobox',{name:'Скорость речи',exact:true});
  await speed.selectOption('1.5');
  await page.waitForFunction(()=>document.querySelector('.speech-rate select')?.value==='1.5');
  const deferred=page.getByRole('button',{name:'После генерации',exact:true});
  const streaming=page.getByRole('button',{name:'По мере готовности',exact:true});
  await deferred.click();
  await page.waitForFunction(()=>document.querySelector('.playback-mode button:last-child')?.getAttribute('aria-pressed')==='true');
  await page.reload();await page.waitForSelector('textarea');
  if(await speed.inputValue()!=='1.5')throw Error('Narration speed did not survive reload');
  if(await deferred.getAttribute('aria-pressed')!=='true')throw Error('Playback mode did not survive reload');
  await streaming.click();
  await page.waitForFunction(()=>document.querySelector('.playback-mode button:first-child')?.getAttribute('aria-pressed')==='true');
  await page.getByRole('button',{name:'Настройки',exact:true}).first().click();
  await page.getByRole('button',{name:'Модели',exact:true}).click();
  await page.getByRole('heading',{name:'tiny-voca-ru · готовые русские F/M'}).waitFor();
  await page.getByRole('heading',{name:'CosyVoice 3',exact:true}).waitFor();
  if(await page.getByRole('heading',{name:/Kokoro|F5/}).count())throw Error('Retired model still visible');
  if(await page.getByText('MOSS-TTS-Nano',{exact:true}).count())throw Error('Retired model still visible');
  if(process.argv[5]){
    const tiny=page.locator('section.card').filter({has:page.getByRole('heading',{name:'tiny-voca-ru · готовые русские F/M',exact:true})});
    await tiny.getByRole('button',{name:'Из папки',exact:true}).click();
    await page.getByRole('textbox',{name:'Папка с весами',exact:true}).fill(process.argv[5]);
    await page.getByRole('button',{name:'Проверить и установить',exact:true}).click();
    await page.getByText('Веса проверены и установлены. Выберите голос в чате.',{exact:true}).waitFor();
  }
  await page.getByRole('button',{name:'Настройки',exact:true}).last().click();
  await page.getByText('Персональные голоса озвучиваются CosyVoice 3.',{exact:false}).waitFor();
  if(await page.getByRole('option',{name:/F5|Kokoro/}).count())throw Error('Retired clone engine still offered');
  if(process.env.LOCALVOICE_QA_GPU){
    const compute=page.locator('.compute-panel');
    for(const [name,backend] of [['Готовые русские голоса · tiny-voca','directml'],['CosyVoice 3 · свой голос','vulkan']]){
      await compute.getByRole('combobox',{name:name+' — способ вычислений',exact:true}).selectOption(backend);
      const mode=compute.locator('.compute-mode').filter({has:page.getByRole('heading',{name,exact:true})});
      await mode.getByRole('button',{name:'Найти видеокарты',exact:true}).click();
      await mode.getByRole('option',{name:/#0 · AMD Radeon/}).waitFor({state:'attached',timeout:90000});
      await mode.getByRole('combobox',{name:name+' — видеокарта',exact:true}).selectOption('0');
    }
    await compute.getByRole('button',{name:'Сохранить выбор CPU / GPU',exact:true}).click();
    await compute.getByText('Выбор сохранён. Он применяется к новым озвучиваниям.',{exact:true}).waitFor();
    await page.reload();await page.waitForSelector('textarea');
    await page.getByRole('button',{name:'Настройки',exact:true}).first().click();
    const saved=page.getByRole('combobox',{name:'CosyVoice 3 · свой голос — способ вычислений',exact:true});
    await saved.waitFor();
    if(await saved.inputValue()!=='vulkan')throw Error('GPU selection did not persist: '+await saved.inputValue());
  }
  await page.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.screenshot({path:process.argv[4]});
  const result=await page.evaluate(async()=>{
    const token=sessionStorage.getItem('localvoice-token');
    const headers={Authorization:'Bearer '+token,'Content-Type':'application/json'};
    const voices=await (await fetch('/api/voices',{headers})).json();
    if(!voices.some(v=>v.id==='tiny-ru-F'))throw Error('Russian model voices missing');
    // Keep an extra extension-like lease alive: closing the window must still stop everything.
    await fetch('/api/sessions',{method:'POST',headers});
    const response=await fetch('/api/v1/chats',{method:'POST',headers,body:JSON.stringify({text:'Доброе утро! '.repeat(400),voice:'cosyvoice3-F'})});
    if(!response.ok)throw Error(await response.text());
    return {chatCreated:true};
  });
  if(errors.length)throw Error(errors.join('\n'));
  console.log(JSON.stringify({...result,gpuChoicePersisted:!!process.env.LOCALVOICE_QA_GPU,speechRatePersisted:true,russianCatalogOnly:true,cosyvoiceVoicesVisible:true,f5AndKokoroRemoved:true,playbackModePersisted:true,modelSettingsVisible:true,offlineImportUi:!!process.argv[5],pageErrors:errors}));
  // Drop the QA transport without sending Browser.close to embedded WebView2.
  process.exit(0);
})().catch(e=>{console.error(e);process.exit(1);});
