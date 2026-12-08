<script setup lang="ts">
import {nextTick,ref,watch} from 'vue';
import {AudioLines,Download,X} from 'lucide-vue-next';
import {useStudio} from './store';

const s=useStudio(),dialog=ref<HTMLDialogElement>();
function dismiss(event?:Event){
  event?.preventDefault();
  if(!s.updateBusy&&!s.updateApplied)s.updatePrompt=false;
}
watch(()=>s.updatePrompt,async visible=>{
  await nextTick();
  if(visible&&!dialog.value?.open)dialog.value?.showModal();
  else if(!visible&&dialog.value?.open)dialog.value.close();
},{immediate:true,flush:'post'});
</script>

<template>
  <dialog ref="dialog" class="update-dialog" aria-labelledby="update-title" aria-describedby="update-description" @cancel="dismiss">
    <button v-if="!s.updateBusy&&!s.updateApplied" class="icon modal-close" aria-label="Напомнить позже" @click="dismiss()"><X :size="20"/></button>
    <div class="update-dialog-logo"><AudioLines :size="28"/></div>
    <template v-if="s.updateApplied">
      <h2 id="update-title">Устанавливаем обновление</h2>
      <p id="update-description">Lovox откроется после завершения установки.</p>
    </template>
    <template v-else>
      <h2 id="update-title">Обновиииииимся?</h2>
      <p id="update-description" class="update-dialog-version">Доступна новая версия {{s.update?.version}}</p>
      <p class="muted">Lovox перезапустится. Чаты, модели и голоса сохранятся.</p>
      <div v-if="s.updateBusy" class="update-dialog-progress" role="status" aria-live="polite">
        <template v-if="s.updateProgress.state==='downloading'">
          <p>Скачиваем обновление…</p>
          <progress v-if="s.updateProgress.total" :value="s.updateProgress.bytes||0" :max="s.updateProgress.total"/>
          <p v-if="s.updateProgress.total" class="muted">{{((s.updateProgress.bytes||0)/1048576).toFixed(1)}} / {{(s.updateProgress.total/1048576).toFixed(1)}} МБ</p>
        </template>
        <p v-else>Подтвердите обновление в окне Windows.</p>
      </div>
      <p v-if="s.updateError" class="error-text" role="alert">{{s.updateError}}</p>
      <div class="actions">
        <button class="secondary" :disabled="s.updateBusy" @click="dismiss()">Позже</button>
        <button v-if="s.update?.installable" class="primary" :disabled="s.updateBusy" autofocus @click="s.installUpdate()"><Download :size="17"/>{{s.updateBusy?'Обновляем…':'Обновить'}}</button>
        <a v-else class="primary" :href="s.update?.url" target="_blank" rel="noopener">Обновить</a>
      </div>
    </template>
  </dialog>
</template>

<style scoped>
.update-dialog{position:fixed;inset:0;margin:auto;width:min(440px,calc(100vw - 32px));box-sizing:border-box;padding:32px;border:1px solid var(--border,#34363a);border-radius:20px;background:var(--panel,#202225);color:inherit;box-shadow:0 24px 80px #0008;}
.update-dialog::backdrop{background:#0009;backdrop-filter:blur(4px);}
.update-dialog-logo{display:flex;align-items:center;justify-content:center;width:52px;height:52px;margin-bottom:22px;border-radius:15px;background:#ff7818;color:#161616;}
.update-dialog h2{margin:0 0 12px;font-size:26px;line-height:1.2;overflow-wrap:anywhere;}
.update-dialog-version{font-size:16px;margin:0 0 12px;}
.update-dialog .muted{font-size:13px;line-height:1.5;}
.update-dialog .actions{display:flex;justify-content:flex-end;gap:10px;margin-top:26px;}
.update-dialog-progress{margin-top:20px;}
.update-dialog progress{width:100%;accent-color:#ff7818;}
.update-dialog a.primary{display:inline-flex;align-items:center;text-decoration:none;}
@media(max-width:420px){.update-dialog{padding:24px;}.update-dialog h2{font-size:23px;}}
</style>
