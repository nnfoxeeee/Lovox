<script setup lang="ts">
import {onMounted,ref,watch,onUnmounted} from 'vue';
const props=defineProps<{src:string;audio?:HTMLAudioElement}>();
const canvas=ref<HTMLCanvasElement|null>(null),message=ref('');
let generation=0,context:AudioContext|null=null;
async function draw(){
  const seq=++generation;if(!props.src)return;
  try{
    context ||= new AudioContext();
    const data=await (await fetch(props.src)).arrayBuffer();
    const buffer=await context.decodeAudioData(data);
    if(seq!==generation||!canvas.value)return;
    const c=canvas.value;const ctx=c.getContext('2d')!;const samples=buffer.getChannelData(0);
    c.width=Math.floor(c.clientWidth*devicePixelRatio);c.height=90*devicePixelRatio;
    ctx.clearRect(0,0,c.width,c.height);ctx.fillStyle='#ff781f';
    const count=Math.floor(c.width/4),stride=Math.max(1,Math.floor(samples.length/count));
    for(let i=0;i<count;i++){let peak=0;for(let j=i*stride;j<Math.min(samples.length,(i+1)*stride);j++)peak=Math.max(peak,Math.abs(samples[j]));const h=Math.max(2,peak*c.height*.9);ctx.fillRect(i*4,(c.height-h)/2,2,h);}
    message.value='';
  }catch{message.value='Не удалось построить звуковую волну';}
}
function seek(event:MouseEvent){if(props.audio&&Number.isFinite(props.audio.duration)){const rect=canvas.value!.getBoundingClientRect();props.audio.currentTime=Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width))*props.audio.duration;}}
watch(()=>props.src,draw);onMounted(draw);onUnmounted(()=>{generation++;context?.close();});
</script>
<template><div><canvas ref="canvas" style="width:100%;height:90px;display:block" @click="seek" aria-label="Звуковая волна текущего фрагмента"/><small v-if="message">{{message}}</small></div></template>
