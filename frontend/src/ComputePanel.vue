<script setup lang="ts">
import {onMounted,onUnmounted,reactive,ref} from 'vue';
import {useStudio} from './store';
const s=useStudio();
type Choice={backend:string;device:number;name:string};
type Device={device:number;name:string;memory:number;error?:string};
const modes=[{key:'tiny_compute',name:'Готовые русские голоса · tiny-voca',backends:['directml']},{key:'cosy_compute',name:'CosyVoice 3 · свой голос',backends:['vulkan','cuda12','cuda13']}];
const draft=reactive<Record<string,Choice>>({});
for(const mode of modes)draft[mode.key]={backend:'cpu',device:0,name:'',...s.settings[mode.key]};
const status=ref<any>({profiles:[],components:[]}),devices=reactive<Record<string,Device[]>>({}),errors=reactive<Record<string,string>>({});
const busy=ref(false),ready=ref(false),notice=ref('');let timer:number|undefined;
async function load(){status.value=await s.api('/api/compute');}
function component(id:string){return status.value.components.find((row:any)=>row.id===id);}
function componentId(backend:string){return status.value.profiles.find((row:any)=>row.id===backend)?.component||'';}
function downloading(){return status.value.components.some((row:any)=>['downloading','importing'].includes(row.progress?.state));}
function change(mode:string){draft[mode].device=0;draft[mode].name='';notice.value='';}
function select(mode:string,event:Event){const row=devices[draft[mode].backend]?.find(r=>r.device===Number((event.target as HTMLSelectElement).value));if(row&&!row.error){draft[mode].device=row.device;draft[mode].name=row.name;}}
async function probe(backend:string){busy.value=true;s.error='';errors[backend]='';try{const result=await s.api(`/api/compute/${backend}/probe`,'POST');devices[backend]=result.devices;errors[backend]=result.error||(!result.devices.length?'Подходящих GPU не найдено. Проверьте драйвер или выберите другой способ.':'');}catch(e){errors[backend]=String(e);}finally{busy.value=false;}}
async function install(id:string){busy.value=true;s.error='';try{await s.api(`/api/model-bundles/${id}/download`,'POST');await load();}catch(e){s.error=String(e);}finally{busy.value=false;}}
async function importFiles(id:string){busy.value=true;s.error='';try{const path=await s.api(`/api/model-bundles/${id}/choose-directory`,'POST');if(path.path)await s.api(`/api/model-bundles/${id}/import`,'POST',{path:path.path});await load();}catch(e){s.error=String(e);}finally{busy.value=false;}}
async function save(){busy.value=true;s.error='';notice.value='';try{const value={...s.settings,...JSON.parse(JSON.stringify(draft))};await s.api('/api/settings','PUT',value);Object.assign(s.settings,value);notice.value='Выбор сохранён. Он применяется к новым озвучиваниям.';}catch(e){s.error=String(e);}finally{busy.value=false;}}
onMounted(async()=>{try{const saved=await s.api('/api/settings');for(const mode of modes)Object.assign(draft[mode.key],saved[mode.key]);await load();ready.value=true;}catch(e){s.error=String(e);}timer=window.setInterval(()=>load().catch(()=>{}),1500);});
onUnmounted(()=>clearInterval(timer));
</script>
<template>
  <section v-if="ready" class="card form compute-panel">
    <h2>Вычисления</h2>
    <p>Выберите процессор или видеокарту отдельно для каждой модели. Если выбранный GPU недоступен, Lovox покажет ошибку. Переключиться на CPU можно вручную.</p>
    <div v-for="mode in modes" :key="mode.key" class="compute-mode form">
      <h3>{{mode.name}}</h3>
      <label>Выполнять озвучивание через
        <select v-model="draft[mode.key].backend" :aria-label="mode.name+' — способ вычислений'" @change="change(mode.key)">
          <option value="cpu">Процессор (CPU)</option>
          <option v-for="profile in status.profiles.filter((p:any)=>mode.backends.includes(p.id))" :value="profile.id">Видеокарта · {{profile.name}}</option>
        </select>
      </label>
      <template v-if="draft[mode.key].backend!=='cpu'">
        <p v-if="draft[mode.key].backend==='vulkan'" class="hint">Для AMD, Intel и NVIDIA с драйвером Vulkan. На встроенной графике используется общая память; ускорение зависит от видеокарты.</p>
        <p v-if="draft[mode.key].backend.startsWith('cuda')" class="hint">Для NVIDIA. CUDA 12 подходит для более старых карт и драйверов; CUDA 13 требует более нового оборудования. Если CUDA недоступна, попробуйте Vulkan.</p>
        <p v-if="draft[mode.key].backend.startsWith('cuda')" class="hint">Компонент CUDA распространяется по <a href="https://docs.nvidia.com/cuda/eula/index.html" target="_blank" rel="noopener">условиям NVIDIA</a>.</p>
        <p v-if="draft[mode.key].backend==='directml'" class="hint">Для видеокарт с DirectX 12. Подготовка текста и вспомогательные операции могут выполняться на CPU.</p>
        <div class="actions">
          <button v-if="!component(componentId(draft[mode.key].backend))?.installed" class="secondary" :disabled="busy||downloading()" @click="install(componentId(draft[mode.key].backend))">Загрузить компонент · {{((component(componentId(draft[mode.key].backend))?.size||0)/1048576).toFixed(0)}} МБ</button>
          <button class="secondary" :disabled="busy||downloading()" @click="importFiles(componentId(draft[mode.key].backend))">Компонент из папки</button>
          <button class="secondary" :disabled="busy||downloading()||!component(componentId(draft[mode.key].backend))?.installed" @click="probe(draft[mode.key].backend)">{{busy?'Проверка…':'Найти видеокарты'}}</button>
        </div>
        <label>Видеокарта
          <select :value="draft[mode.key].name?draft[mode.key].device:''" :aria-label="mode.name+' — видеокарта'" @change="select(mode.key,$event)">
            <option value="" disabled>Нажмите «Найти видеокарты» и выберите устройство</option>
            <option v-if="draft[mode.key].name&&!devices[draft[mode.key].backend]" :value="draft[mode.key].device">{{draft[mode.key].name}} · сохранённый выбор</option>
            <option v-for="device in devices[draft[mode.key].backend]||[]" :value="device.device" :disabled="!!device.error">#{{device.device}} · {{device.name}}{{device.memory?' · '+(device.memory/1073741824).toFixed(1)+' ГБ':''}}{{device.error?' · проверка не пройдена':''}}</option>
          </select>
        </label>
        <p v-if="errors[draft[mode.key].backend]" class="error-text" role="alert">{{errors[draft[mode.key].backend]}}</p>
        <p v-for="device in (devices[draft[mode.key].backend]||[]).filter(d=>d.error)" class="error-text">{{device.name}}: {{device.error}}</p>
        <div v-if="mode.key==='cosy_compute'" class="form">
          <p>Для GPU нужны отдельные веса CosyVoice 3 Q8 · {{((component('cosyvoice3-native')?.size||0)/1073741824).toFixed(2)}} ГБ. Уже установленные веса CPU сохраняются. Квантование может немного менять звучание.</p>
          <div class="actions"><button class="secondary" :disabled="busy||downloading()||component('cosyvoice3-native')?.installed" @click="install('cosyvoice3-native')">{{component('cosyvoice3-native')?.installed?'Веса GPU установлены':'Загрузить веса GPU'}}</button><button class="secondary" :disabled="busy||downloading()" @click="importFiles('cosyvoice3-native')">Веса GPU из папки</button></div>
        </div>
      </template>
    </div>
    <template v-for="row in status.components" :key="row.id">
      <div v-if="row.progress.total&&['downloading','importing'].includes(row.progress.state)"><p>{{row.id}} · {{((row.progress.bytes||0)/1048576).toFixed(0)}} / {{(row.progress.total/1048576).toFixed(0)}} МБ</p><progress :value="row.progress.bytes" :max="row.progress.total"/></div>
      <p v-if="row.progress.error" class="error-text" role="alert">{{row.progress.error}}</p>
    </template>
    <p class="hint">Потоки CPU регулируют работу процессора, в том числе вспомогательные этапы в режиме GPU. Сам выбор GPU не меняет скорость воспроизведения.</p>
    <button class="primary" :disabled="busy||modes.some(m=>draft[m.key].backend!=='cpu'&&!draft[m.key].name)" @click="save">Сохранить выбор CPU / GPU</button>
    <p v-if="notice" class="notice" role="status">{{notice}}</p>
  </section>
</template>
<style scoped>.compute-mode{border-top:1px solid var(--border,#34363a);padding-top:16px;margin-top:8px}.compute-mode h3{margin:0}.compute-panel select{width:100%}</style>
