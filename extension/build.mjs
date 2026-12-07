import {build} from 'esbuild';
import {cp,mkdir,readFile,writeFile} from 'node:fs/promises';
await mkdir('dist',{recursive:true});
await build({entryPoints:['src/background.ts','src/popup.ts','src/offscreen.ts','src/content.ts','src/transfer.ts'],outdir:'dist',bundle:true,format:'iife',target:'chrome116'});
for(const name of ['popup.html','offscreen.html','transfer.html','style.css'])await cp(name,'dist/'+name);
const manifest=JSON.parse(await readFile('manifest.json','utf8'));manifest.version=(await readFile('../VERSION','utf8')).trim();
await writeFile('dist/manifest.json',JSON.stringify(manifest,null,2));
await cp('../brand.json','dist/brand.json');
