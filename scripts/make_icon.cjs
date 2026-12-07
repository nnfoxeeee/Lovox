/* Render the code-native SVG without external images or runtime imaging dependencies. */
const {chromium}=require(process.env.LOCALVOICE_PLAYWRIGHT||'../.tools/qa/node_modules/playwright');
const fs=require('node:fs/promises');
const path=require('node:path');
(async()=>{
  const root=path.resolve(__dirname,'..'),svg=await fs.readFile(path.join(root,'assets/lovox.svg'),'utf8');
  const browser=await chromium.launch({headless:true});
  try{
    const icons=[];
    for(const size of [16,24,32,48,64,128,256]){
      const page=await browser.newPage({viewport:{width:size,height:size},deviceScaleFactor:1});
      await page.setContent(`<style>html,body{margin:0;background:transparent}svg{width:${size}px;height:${size}px;display:block}</style>${svg}`);
      const png=await page.screenshot({omitBackground:true});icons.push({size,png});
      if(size===256)await fs.writeFile(path.join(root,'assets/lovox.png'),png);
      await page.close();
    }
    const directory=Buffer.alloc(6+16*icons.length);directory.writeUInt16LE(1,2);directory.writeUInt16LE(icons.length,4);
    let offset=directory.length;
    icons.forEach(({size,png},i)=>{const at=6+16*i;directory[at]=directory[at+1]=size===256?0:size;directory.writeUInt16LE(1,at+4);directory.writeUInt16LE(32,at+6);directory.writeUInt32LE(png.length,at+8);directory.writeUInt32LE(offset,at+12);offset+=png.length;});
    await fs.writeFile(path.join(root,'assets/lovox.ico'),Buffer.concat([directory,...icons.map(i=>i.png)]));
    console.log('Lovox ICO generated: 16, 24, 32, 48, 64, 128, 256 px');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
