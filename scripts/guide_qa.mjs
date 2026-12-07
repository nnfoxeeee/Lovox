import {chromium} from '../.tools/qa/node_modules/playwright/index.mjs';
import assert from 'node:assert/strict';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const guide=path.resolve(process.argv[2]||'installer/guide/install-extension.html');
const browser=await chromium.launch({executablePath:chromium.executablePath(),headless:true});
try {
  const page=await browser.newPage({viewport:{width:1100,height:950}});
  const errors=[];page.on('pageerror',error=>errors.push(String(error)));
  await page.goto(pathToFileURL(guide).href);
  await page.getByRole('heading',{name:'Расширение — по желанию'}).waitFor();
  const expected=path.join(path.dirname(guide),'extension')+path.sep;
  assert.equal(await page.locator('#extension-path').inputValue(),expected);
  // Isolate clipboard side effects so QA never replaces the user's Windows clipboard.
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.__guideCopied=text;}}}));
  await page.getByRole('button',{name:'Скопировать путь'}).click();
  assert.equal(await page.evaluate(()=>window.__guideCopied),expected);
  await page.locator('#browser').selectOption('edge');
  await page.getByRole('button',{name:'Скопировать адрес'}).click();
  assert.equal(await page.evaluate(()=>window.__guideCopied),'edge://extensions/');
  await page.locator('#browser').selectOption('chrome');
  assert.equal(await page.locator('#extensions-url').inputValue(),'chrome://extensions/');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('Clipboard denied for QA');}}}));
  await page.getByRole('button',{name:'Скопировать путь'}).click();
  await page.getByRole('status').filter({hasText:'Нажмите Ctrl+C'}).waitFor();
  assert.equal(await page.locator('#extension-path').evaluate(input=>input.selectionEnd-input.selectionStart),expected.length);
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);
  console.log('Installed guide passed: actual folder path, copy actions, Chrome/Edge addresses, clipboard fallback, mobile layout');
} finally { await browser.close(); }
