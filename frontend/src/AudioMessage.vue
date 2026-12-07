<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
import {Play,Pause,Download,RefreshCw,Trash2,Square,Volume2,AudioLines} from 'lucide-vue-next';
import {useStudio} from './store';
import type {Job} from '../../shared/player';
const props=defineProps<{job:Job & {voice_name?:string}}>();
const emit=defineEmits<{retry:[];remove:[];cancel:[]}>();
const s=useStudio(),root=ref<HTMLElement>(),peaks=ref<number[]>([]),format=ref('wav'),error=ref('');
const ready=computed(()=>['ready','completed'].includes(props.job.state));
const active=computed(()=>{s.tick;return s.player.job?.id===props.job.id;});
const playing=computed(()=>{s.tick;return active.value&&s.player.playing&&!s.player.paused;});
const position=computed(()=>{s.tick;return active.value?s.player.audio.currentTime||0:0;});
const duration=computed(()=>props.job.duration||props.job.chunks.reduce((n,c)=>n+c.duration,0));
const rate=ref(s.player.audio.playbackRate),volume=ref(s.player.audio.volume);let visible=false,observer:IntersectionObserver|undefined;
function clock(n:number){return `${Math.floor(n/60)}:${String(Math.floor(n%60)).padStart(2,'0')}`;}
async function load(){if(!visible||!ready.value||peaks.value.length)return;try{peaks.value=(await s.api(`/api/v1/audio/${props.job.id}/waveform`)).peaks;}catch(e){error.value=String(e);}}
async function play(){try{if(active.value&&!s.player.audio.ended)await s.player.toggle();else await s.player.playFile(props.job);s.player.audio.playbackRate=rate.value;s.player.audio.volume=volume.value;}catch(e){s.error=String(e);}}
async function seek(e:MouseEvent){const box=e.currentTarget as HTMLElement;const fraction=Math.max(0,Math.min(1,(e.clientX-box.getBoundingClientRect().left)/box.clientWidth));try{if(active.value&&s.player.saved)s.player.seek(fraction);else await s.player.playFile(props.job,fraction*duration.value,!active.value||playing.value);s.player.preferences(rate.value,volume.value);}catch(e){s.error=String(e);}}
watch(ready,load);watch([rate,volume],()=>s.player.preferences(rate.value,volume.value));
onMounted(()=>{observer=new IntersectionObserver(entries=>{visible=entries[0]?.isIntersecting||false;if(visible)void load();});if(root.value)observer.observe(root.value);});onUnmounted(()=>observer?.disconnect());
</script>
<template><article ref="root" class="audio-message">
  <div class="audio-author"><span class="mini-brand"><AudioLines :size="17"/></span><b>Lovox</b><span>{{job.voice_name||job.voice}}</span><small v-if="job.parameters?.speech_rate&&job.parameters.speech_rate!==1">Речь ×{{job.parameters.speech_rate.toLocaleString('ru-RU')}}</small></div>
  <div class="audio-bubble">
    <div v-if="ready" class="audio-main"><button class="round" :aria-label="playing?'Пауза':'Воспроизвести'" @click="play"><Pause v-if="playing" :size="18"/><Play v-else :size="18"/></button>
      <div class="wave" @click="seek" :title="error||'Звуковая волна'">
        <svg v-if="peaks.length" viewBox="0 0 640 64" preserveAspectRatio="none" aria-label="Звуковая волна аудиозаписи"><line v-for="(peak,i) in peaks" :key="i" :x1="i*640/peaks.length" :x2="i*640/peaks.length" :y1="32-Math.max(1,peak*30)" :y2="32+Math.max(1,peak*30)" :stroke="i/peaks.length<=position/(duration||1)?'var(--accent)':'var(--muted)'" stroke-width="2" stroke-linecap="round"/></svg>
        <span v-else class="muted">{{error?'Волна недоступна':'Загрузка звуковой волны…'}}</span>
      </div>
    </div>
    <div v-else class="generation-state"><span>{{({waiting:'В очереди',loading:'Подготовка нейросети…',generating:'Генерируется речь…',cancelled:'Генерация остановлена',error:'Ошибка генерации'} as Record<string,string>)[job.state]||job.state}}</span><progress v-if="['waiting','loading','generating'].includes(job.state)" :value="job.progress" max="1"/><p v-if="job.error" class="error-text">{{job.error}}</p></div>
    <div class="audio-meta"><span>{{clock(position)}} / {{clock(duration)}}</span><div class="audio-settings"><select v-model="rate" aria-label="Скорость воспроизведения"><option v-for="n in [.5,.75,1,1.25,1.5,2]" :key="n" :value="n">{{n}}×</option></select><Volume2 :size="14"/><input v-model.number="volume" aria-label="Громкость" type="range" min="0" max="1" step=".05"/></div></div>
  </div>
  <div class="message-actions"><template v-if="ready"><button class="icon" title="Скачать" @click="s.download(`/api/v1/audio/${job.id}/download?format=${format}`,`Lovox-${job.id}.${format}`).catch(e=>s.error=String(e))"><Download :size="14"/></button><select v-model="format" aria-label="Формат экспорта"><option v-for="f in ['wav','mp3','flac','ogg']" :key="f" :value="f">{{f.toUpperCase()}}</option></select></template><button v-if="['waiting','loading','generating'].includes(job.state)" class="icon" title="Остановить генерацию" @click="emit('cancel')"><Square :size="14"/></button><button v-else class="icon" title="Сгенерировать ещё раз" @click="emit('retry')"><RefreshCw :size="14"/></button><button class="icon" title="Удалить аудиозапись" @click="emit('remove')"><Trash2 :size="14"/></button></div>
</article></template>
