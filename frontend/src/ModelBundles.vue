<script setup lang="ts">
import {onMounted,onUnmounted,ref} from 'vue';
import {useStudio} from './store';
const s=useStudio(),rows=ref<any[]>([]),busy=ref(false),notice=ref('');
const paths=ref<Record<string,string>>({}),importing=ref('');
let timer:number|undefined;
async function load(){rows.value=await s.api('/api/model-bundles');}
async function act(id:string,operation:string){
  busy.value=true;s.error='';notice.value='';
  try{await s.api(`/api/model-bundles/${id}/${operation}`,'POST');await load();await s.refresh();if(operation==='verify')notice.value='Целостность проверена';}
  catch(e){s.error=String(e);}finally{busy.value=false;}
}
async function choose(id:string){busy.value=true;s.error='';try{const result=await s.api(`/api/model-bundles/${id}/choose-directory`,'POST');if(result.path)paths.value[id]=result.path;}catch(e){s.error=String(e);}finally{busy.value=false;}}
async function install(id:string){busy.value=true;s.error='';notice.value='';try{await s.api(`/api/model-bundles/${id}/import`,'POST',{path:paths.value[id]});await load();await s.refresh();notice.value='Веса проверены и установлены. Выберите голос в чате.';importing.value='';}catch(e){s.error=String(e);}finally{busy.value=false;}}
onMounted(async()=>{try{await load();}catch(e){s.error=String(e);}timer=window.setInterval(()=>{load().then(()=>s.refresh()).catch(()=>{});},1500);});
onUnmounted(()=>clearInterval(timer));
</script>
<template>
  <section class="card form" v-for="row in rows" :key="row.id">
    <span class="tag">ONNX · CPU · РУССКАЯ РЕЧЬ</span>
    <h2>{{row.name}}</h2>
    <p v-if="row.id==='tiny-voca-ru'">Два готовых голоса: женский и мужской. Быстрая русская речь. Клонирование вашего голоса эта модель не поддерживает. После загрузки выберите голос в библиотеке или в чате.</p>
    <p v-else-if="row.id==='kokoro-ru'">Два готовых русских голоса: Маша и Света. После установки выберите голос в чате и озвучьте свой текст. На тестовом CPU синтез примерно со скоростью речи. Ваш голос эта модель не клонирует.</p>
    <p v-else>Русское клонирование по записи 3–30 секунд и точному тексту этой записи. После установки создайте или выберите свой профиль в «Моих голосах». На CPU около 100 секунд генерации на 4 секунды речи. Только некоммерческое использование.</p>
    <p>{{row.installed?'Файлы установлены':'Требуется установка'}} · {{(row.size/1048576).toFixed(1)}} МБ · {{row.license}}</p>
    <progress v-if="row.progress.total" :value="row.progress.bytes" :max="row.progress.total"/>
    <p v-if="row.progress.state==='downloading'">{{((row.progress.bytes||0)/1048576).toFixed(1)}} МБ · {{row.progress.file}}</p>
    <p v-if="row.progress.error" class="error-text">{{row.progress.error}}</p>
    <div class="actions">
      <button class="primary" :disabled="busy||rows.some(r=>r.progress.state==='downloading')" @click="act(row.id,'download')">{{row.installed?'Восстановить файлы':'Загрузить модель'}}</button>
      <button class="secondary" :disabled="busy||!row.installed" @click="act(row.id,'verify')">Проверить файлы</button>
      <button class="secondary" :disabled="busy||rows.some(r=>['downloading','importing'].includes(r.progress.state))" @click="importing=importing===row.id?'':row.id">Из папки</button>
    </div>
    <div v-if="importing===row.id" class="form"><p>Выберите папку с заранее скачанными весами {{row.id}}. Перед установкой проверяются закреплённые SHA-256 всех файлов. Интернет не требуется.</p><label>Папка с весами<input v-model="paths[row.id]" aria-label="Папка с весами"></label><div class="actions"><button class="secondary" :disabled="busy" @click="choose(row.id)">Выбрать папку</button><button class="primary" :disabled="busy||!paths[row.id]?.trim()" @click="install(row.id)">Проверить и установить</button></div></div>
  </section>
  <p v-if="notice" class="notice">{{notice}}</p>
</template>
