'use strict';

const addresses = {
  chrome: 'chrome://extensions/',
  edge: 'edge://extensions/',
  brave: 'brave://extensions/',
  opera: 'opera://extensions/'
};

const extensionUrl = new URL('extension/', window.location.href);
let extensionPath = decodeURIComponent(extensionUrl.pathname);
if (extensionUrl.protocol === 'file:') {
  extensionPath = extensionPath.replace(/^\/([a-z]:\/)/i, '$1').replace(/\//g, '\\');
  if (extensionUrl.hostname) extensionPath = '\\\\' + extensionUrl.hostname + extensionPath;
}
document.getElementById('extension-path').value = extensionPath;
document.getElementById('browser').addEventListener('change', event => {
  document.getElementById('extensions-url').value = addresses[event.target.value];
});

async function copyField(id, success) {
  const field = document.getElementById(id);
  const status = document.getElementById('copy-status');
  field.focus();
  field.select();
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(field.value);
    else if (!document.execCommand('copy')) throw new Error('Clipboard unavailable');
    status.textContent = success;
  } catch {
    status.textContent = 'Текст выделен. Нажмите Ctrl+C, чтобы скопировать.';
  }
}

document.getElementById('copy-path').addEventListener('click', () => copyField('extension-path', 'Путь к папке расширения скопирован.'));
document.getElementById('copy-address').addEventListener('click', () => copyField('extensions-url', 'Адрес страницы расширений скопирован.'));
