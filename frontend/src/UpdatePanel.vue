<script setup lang="ts">
import {onMounted,ref} from 'vue';
import {useStudio} from './store';
const s=useStudio(),busy=ref(false),error=ref('');
async function check(){busy.value=true;error.value='';try{await s.checkUpdates();}catch(e){error.value=String(e);}finally{busy.value=false;}}
onMounted(()=>{if(!s.updateBusy)void s.loadUpdateProgress().catch(e=>{error.value=String(e);});});
</script>
<template>
  <section class="card form">
    <h2>Lovox {{s.status.version}}</h2>
    <p>Проверка выполняется при открытии приложения и по вашему запросу.</p>
    <p v-if="error||s.updateError" class="error-text" role="alert">{{error||s.updateError}}</p>
    <p v-if="s.updateProgress.state==='error'" class="error-text">{{s.updateProgress.error}}</p>
    <button class="secondary" :disabled="busy||s.updateBusy||s.updateApplied" @click="check">Проверить обновления</button>
    <template v-if="s.update?.available">
      <h2>Доступна версия {{s.update.version}} {{s.update.prerelease?'· предварительная':''}}</h2>
      <p v-if="s.update.bytes">{{(s.update.bytes/1048576).toFixed(1)}} МБ</p>
      <pre>{{s.update.notes}}</pre>
      <a :href="s.update.url" target="_blank" rel="noopener">Открыть релиз на GitHub</a>
      <button class="primary" :disabled="s.updateBusy||s.updateApplied" @click="s.updatePrompt=true">Обновить</button>
    </template>
    <p v-else-if="s.update">Установлена последняя доступная версия.</p>
  </section>
</template>
