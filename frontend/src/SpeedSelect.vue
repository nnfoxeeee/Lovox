<script setup lang="ts">
import {ChevronDown} from 'lucide-vue-next';

withDefaults(defineProps<{modelValue:number;label:string;disabled?:boolean;options?:number[]}>(),{
  options:()=>[.5,.75,1,1.25,1.5,1.75,2],
});
const emit=defineEmits<{'update:modelValue':[value:number];change:[event:Event]}>();
function change(event:Event){
  emit('update:modelValue',Number((event.target as HTMLSelectElement).value));
  emit('change',event);
}
</script>

<template>
  <span class="speed-control">
    <select :value="modelValue" :aria-label="label" :title="label" :disabled="disabled" @change="change">
      <option v-for="value in options" :key="value" :value="value">×{{value.toLocaleString('ru-RU')}}</option>
    </select>
    <ChevronDown :size="14" aria-hidden="true"/>
  </span>
</template>

<style scoped>
.speed-control{position:relative;display:inline-flex;align-items:center;width:78px;height:32px;flex-shrink:0;vertical-align:middle;}
.speed-control.speed-control select{appearance:none;box-sizing:border-box;width:100%;max-width:none;height:100%;margin:0;padding:0 28px 0 12px;border:1px solid var(--border);border-radius:8px;background:var(--panel);color:var(--text);font-size:12px;line-height:normal;font-variant-numeric:tabular-nums;cursor:pointer;transition:border-color .15s,background-color .15s;}
.speed-control select:hover:not(:disabled){border-color:var(--accent);background-color:var(--card);}
.speed-control select:focus-visible{outline:2px solid var(--accent);outline-offset:2px;}
.speed-control select:disabled{cursor:default;opacity:.5;}
.speed-control option{background:var(--panel);color:var(--text);}
.speed-control>svg{position:absolute;right:9px;top:50%;transform:translateY(-50%);color:var(--muted);pointer-events:none;}
</style>
