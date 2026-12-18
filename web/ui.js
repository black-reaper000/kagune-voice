const $ = id => document.getElementById(id)
const icons = {
  mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6',
  file:'M6 2h8l5 5v15H5V2zM14 2v6h5M9 14v2m3-5v8m3-6v4',
  gpu:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2l-2 2v1m0 3h.01',
  plus:'M12 5v14M5 12h14',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2',
  tune:'M3 6h7m4 0h7M3 12h12m4 0h2M3 18h3m4 0h11M10 4v4h4V4zM15 10v4h4v-4zM6 16v4h4v-4z',
  route:'M4 3h5v5H4zm11 13h5v5h-5zM9 5.5h7a3.25 3.25 0 0 1 0 6.5H8a3.25 3.25 0 0 0 0 6.5h7',
  reset:'M4 4v6h6M4 10a8 8 0 1 1 1 7',arrow:'M5 19 19 5M6 5h13v13',
  play:'M6 3 21 12 6 21Z',stop:'M4 4h16v16H4Z',x:'M6 6l12 12M18 6 6 18',
  phones:'M3 16v-4a9 9 0 0 1 18 0v4M3 14h5v7H5a2 2 0 0 1-2-2zM21 14h-5v7h3a2 2 0 0 0 2-2z',
  upload:'M12 16V3M6 9l6-6 6 6M4 15v6h16v-6',
  trash:'M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7',
  check:'M5 12l5 5L20 7'
}
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true" fill="'+(['play','stop'].includes(name)?'currentColor':'none')+'" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[name]+'"/></svg>'
document.querySelectorAll('[data-i]').forEach(el => el.outerHTML=icon(el.dataset.i))
let info, voice, live=false, fileMode=false, waiting=false, params={}, currentFile, model, index
let state={}, messageTimer, controlTimer, lastError='', connected=true
const prefs=JSON.parse(localStorage.kagune || localStorage.voiceLab || '{}')
function persist(){
  prefs.key=voice.key
  prefs[voice.key]={...params}
  prefs.ms=$('ms').value
  for(const s of ['input','output']) prefs[s]=$(s).selectedOptions[0]?.text
  localStorage.kagune=JSON.stringify(prefs)
}
function notify(message){
  clearTimeout(messageTimer)
  $('notice').textContent=message
  $('notice').hidden=false
  messageTimer=setTimeout(()=>$('notice').hidden=true,8000)
}
$('notice').onclick=()=>$('notice').hidden=true
async function request(path,init){
  const res=await fetch('/'+path,init)
  if(!res.ok) throw Error((await res.json()).error || 'Kagune is unavailable.')
  return path==='convert'?res.blob():res.json()
}
function post(path,body,headers={}){
  return request(path,{method:'POST',headers,body})
}
// Small cut-paper emblems for the five built-ins and imported voices.
const emblems={
  studio:'<circle cx="24" cy="23" r="17" fill="#ce1631"/><path fill="#100d11" d="M0 30 Q15 12 52 15 Q30 36 0 30Z"/><circle cx="25" cy="23" r="8" fill="#fff3e4"/><circle cx="25" cy="23" r="5" fill="#1a0b11"/><path d="M4 36L45 9M8 9L45 35" stroke="#180c11" stroke-width=".8"/>',
  low:'<path fill="#e6ded5" d="M40 2 32 17 13 38 28 32 3 47 14 28 2 34 12 18Z"/><path fill="#100d11" d="M0 27 28 14 18 22 30 19 12 33 22 23Z"/><path fill="#f62b40" d="M45 10Q40 28 18 44Q39 25 19 32Z"/>',
  high:'<circle cx="24" cy="28" r="16" fill="#b9152c"/><path fill="#eee5dc" d="M15 21 Q3 3 10 1Q15 0 21 18L27 18Q32 0 38 2Q42 6 32 21L35 30Q35 39 24 42Q13 39 13 30Z"/><path d="m15 25 8 6-6-1Zm17 0-7 6 6-1Z" fill="#9f1123"/>',
  robot:'<path fill="#eee5dc" d="M4 10Q18 14 23 8Q32 17 44 10L39 29Q37 38 24 44Q9 37 8 28Z"/><path fill="#160e12" d="m10 18 11 7-8-1Zm28 0-11 7 8-1ZM12 28Q25 37 37 27Q23 47 12 28Z"/><path d="m28 7-6 15 5 4-7 17" fill="none" stroke="#c11029" stroke-width="2"/>',
  clean:'<circle cx="24" cy="24" r="18" fill="#ddd7cf"/><path d="M33 2C10 4 13 38 43 33C35 48 11 47 5 31C-1 15 17 0 33 2" fill="#ba102a"/><path fill="#16151a" d="m31 17 1 6 6 1-6 2-1 6-2-6-6-2 6-1Z"/>',
  custom:'<circle cx="24" cy="24" r="17" fill="#b5122b"/><path d="M10 22v4m5-10v16m6-23v30m6-24v18m6-21v24m5-15v6" stroke="#fff4ea" stroke-width="2.6"/>'
}
function emblem(key){
  return '<svg class="emblem" viewBox="0 0 48 48" aria-hidden="true">'+(emblems[key]||emblems.custom)+'</svg>'
}
const levels=new Float32Array(96)
let animating=false,lastDraw=0
function animateMeter(t){
  if(!live||document.hidden){
    animating=false
    levels.fill(0)
    art()
    return
  }
  if(t-lastDraw>=40){
    const wave=state.wave||[]
    let changed=false
    for(let j=0;j<levels.length;j++){
      const a=wave[j-1]||0,b=wave[j]||0,c=wave[j+1]||0
      const delta=Math.min(1,(a+2*b+c)*.75)-levels[j]
      levels[j]+=delta*(delta>0?.55:.32)
      if(Math.abs(delta)>.002)changed=true
    }
    if(changed)art()
    lastDraw=t
  }
  requestAnimationFrame(animateMeter)
}
function art(){
  const canvas=$('art'), d=window.devicePixelRatio||1
  const w=canvas.clientWidth,h=canvas.clientHeight
  if(!w||!h)return
  if(canvas.width!==Math.round(w*d))canvas.width=Math.round(w*d)
  if(canvas.height!==Math.round(h*d))canvas.height=Math.round(h*d)
  const ctx=canvas.getContext('2d')
  ctx.setTransform(d,0,0,d,0,0)
  ctx.clearRect(0,0,w,h)
  if(!live)return
  ctx.fillStyle='#ff354c'
  const step=w/levels.length
  levels.forEach((value,i)=>{
    const bar=1+value*(h-1)
    ctx.fillRect(i*step,(h-bar)/2,Math.max(1,step*.62),bar)
  })
}
new ResizeObserver(art).observe($('hero'))
function library(){
  const list=$('library')
  list.replaceChildren()
  $('count').textContent=info.voices.length
  for(const custom of [true,false]){
    const items=info.voices.filter(v=>!!v.custom===custom && v.name.toLowerCase().includes($('search').value.toLowerCase()))
    if(!items.length)continue
    const title=document.createElement('div')
    title.className='group';title.textContent=custom?'Imported':'Built-in'
    list.append(title)
    for(const v of items){
      const b=document.createElement('button')
      b.className='voice'+(v===voice?' active':'')
      b.innerHTML=emblem(v.key)+'<span><b></b><small></small></span>'+(v===voice?icon('check'):'')
      b.querySelector('b').textContent=v.name
      b.querySelector('small').textContent=v.type+(v.index?' + index':'')
      b.title=v.name
      b.onclick=()=>{if(live||waiting)return notify('Stop conversion before changing voices.');select(v)}
      list.append(b)
    }
  }
  if(!list.children.length)list.innerHTML='<p>No matching voices</p>'
}
$('search').oninput=library
const sliders=[
  ['pitch','Pitch',-24,24,' st',0],['mix','Voice mix',0,100,'%',100],
  ['gain','Output gain',-30,12,' dB',0],['gate','Noise gate',-80,-20,' dB',-56],
  ['index','Index strength',0,100,'%',50]
]
function change(){
  persist()
  if(live){
    clearTimeout(controlTimer)
    controlTimer=setTimeout(()=>post('controls',JSON.stringify(params)).catch(e=>notify(e.message)),50)
  }
}
function settings(reset=false){
  const saved=reset?{}:prefs[voice.key]||{}
  params={speaker:saved.speaker||0}
  $('sliders').replaceChildren()
  for(const [k,label,min,max,unit,init] of sliders){
    if(k==='index'&&!voice.index || k==='pitch'&&voice.f0===false)continue
    const row=document.createElement('label')
    row.className='control'
    row.innerHTML='<span class="row"><span>'+label+'</span><output></output></span><input type="range" min="'+min+'" max="'+max+'">'
    const slider=row.lastChild
    slider.value=saved[k]??(k==='pitch'?voice.pitch||0:init)
    const update=()=>{
      const n=params[k]=Number(slider.value)
      slider.style.setProperty('--pct',100*(n-min)/(max-min)+'%')
      row.querySelector('output').textContent=k==='gate'&&n===-80?'Off':(min<0&&n>0?'+':'')+n+unit
    }
    update()
    slider.oninput=()=>{update();change()}
    $('sliders').append(row)
  }
  $('speakerRow').hidden=!(voice.speakers>1)
  $('speaker').replaceChildren()
  for(let i=0;i<voice.speakers;i++)$('speaker').add(new Option('Speaker '+(i+1),i))
  $('speaker').value=params.speaker
}
$('speaker').onchange=()=>{params.speaker=Number($('speaker').value);change()}
$('reset').onclick=()=>{settings(true);change()}
function select(v){
  voice=v
  $('voice').textContent=v.name
  $('voice').title=v.name
  $('remove').hidden=!v.custom
  $('voice').classList.toggle('long',v.name.length>13)
  $('meta').replaceChildren()
  const badge=document.createElement('b')
  badge.textContent=v.type
  $('meta').append(badge,'   ·   '+(v.rate?v.rate/1000+' kHz'+(v.f0?'   ·   RMVPE':''):'48 kHz')+(v.index?'   ·   Index loaded':''))
  $('preview').hidden=true
  settings();library();art();persist();buttons()
}
function buttons(){
  const locked=waiting||live
  for(const id of ['import','input','output','ms','fileTab','remove'])$(id).disabled=locked
  $('go').disabled=waiting||!connected||(!live&&!fileMode&&(!$('input').value||!$('output').value))||(fileMode&&!currentFile)
  $('audio').disabled=waiting
  document.querySelectorAll('#sliders input,#speaker,#reset').forEach(el=>el.disabled=waiting)
  const label=waiting?(state.busy||'Preparing voice…'):live?'Stop conversion':fileMode?'Convert file':'Start conversion'
  if($('go').textContent!==label)$('go').innerHTML=icon(live?'stop':'play')+label
  $('go').classList.toggle('stop',live)
  $('hero').classList.toggle('running',live)
  $('status').textContent=!connected?'Offline':waiting?'Processing':live?'Live':'Standby'
  $('hint').textContent=fileMode?'Converted clips stay on this PC.':/cable/i.test($('output').selectedOptions[0]?.text)?'Set your chat microphone to CABLE Output.':'Use headphones to prevent feedback.'
}
function mode(file){
  if(waiting||live)return
  $('player').pause()
  fileMode=file
  $('liveTab').classList.toggle('selected',!file)
  $('fileTab').classList.toggle('selected',file)
  $('files').hidden=!file;$('routing').hidden=file
  $('dropWrap').hidden=file;buttons()
}
$('liveTab').onclick=()=>mode(false)
$('fileTab').onclick=()=>mode(true)
$('help').onclick=$('guide').onclick=()=>$('guideDialog').showModal()
document.querySelectorAll('.close').forEach(btn=>btn.onclick=()=>btn.closest('dialog').close())
$('import').onclick=()=>{
  model=index=null
  $('name').value=$('model').value=$('index').value=$('importError').textContent=''
  $('modelName').textContent='Choose a voice model'
  setIndex(null)
  $('importDialog').showModal()
}
function setIndex(f){
  index=f
  $('indexName').textContent=f?.name||'Add matching .index (optional)'
  $('clearIndex').hidden=!f
}
$('clearIndex').onclick=()=>{setIndex(null);$('index').value=''}
function pick(files){
  for(const f of files){
    if(/\.pth$/i.test(f.name)){
      model=f
      $('modelName').textContent=f.name
      $('name').value=f.name.slice(0,-4).slice(0,64)
    }else if(/\.index$/i.test(f.name))setIndex(f)
    else $('importError').textContent='Choose a .pth file and an optional .index.'
  }
}
for(const id of ['model','index'])$(id).onchange=e=>pick(e.target.files)
$('importDialog').ondragover=e=>e.preventDefault()
$('importDialog').ondrop=e=>{e.preventDefault();pick(e.dataTransfer.files)}
$('add').onclick=async()=>{
  if(!model){$('importError').textContent='Choose a .pth voice model first.';return}
  $('add').disabled=true;$('add').textContent='Checking voice…'
  $('importError').textContent=''
  try{
    const item=await post('import',new Blob(index?[model,index]:[model]),{'X-Name':encodeURIComponent($('name').value),'X-Size':model.size})
    info.voices.push(item)
    $('search').value=''
    $('importDialog').close()
    select(item)
    $('library').scrollTop=0
  }catch(e){$('importError').textContent=e.message}
  finally{$('add').disabled=false;$('add').textContent='Add to library'}
}
$('remove').onclick=async()=>{
  if(!confirm('Remove '+voice.name+' from the library? Your original files will stay in place.'))return
  try{
    await post('remove',null,{'X-Settings':JSON.stringify({key:voice.key})})
    info.voices=info.voices.filter(v=>v!==voice)
    select(info.voices[0])
  }catch(e){notify(e.message)}
}
function audio(f){
  if(!f||waiting)return
  $('player').pause()
  currentFile=f
  $('audioName').textContent=f.name
  $('preview').hidden=true;buttons()
}
$('audio').onchange=e=>audio(e.target.files[0])
$('audioDrop').ondragover=e=>e.preventDefault()
$('audioDrop').ondrop=e=>{e.preventDefault();audio(e.dataTransfer.files[0])}
$('go').onclick=async()=>{
  const cfg={key:voice.key,input:$('input').value,output:$('output').value,ms:parseInt($('ms').value),...params}
  waiting=true;buttons();lastError=''
  try{
    if(live){await post('stop');live=false}
    else{
      const result=await post(fileMode?'convert':'start',fileMode?currentFile:null,{'X-Settings':JSON.stringify(cfg)})
      if(fileMode){
        if($('player').src)URL.revokeObjectURL($('player').src)
        $('player').src=$('save').href=URL.createObjectURL(result)
        $('preview').hidden=false
      }else live=true
    }
  }catch(e){notify(e.message)}
  finally{waiting=false;buttons()}
}
async function poll(){
  try{
    state=await request('state')
    connected=true
    if(!waiting)live=state.live
    if(state.error&&lastError!==state.error){notify(state.error);lastError=state.error}
    for(const k of ['mic','out'])$(k+'Level').style.width=Math.min(100,Math.max(0,(state[k]+60)/.6))+'%'
    $('speed').textContent=(state.live?state.time:'—')+' ms'
    $('drops').textContent=state.live?state.drops:'—'
    if(live&&!animating&&!document.hidden){
      animating=true
      requestAnimationFrame(animateMeter)
    }
  }catch(e){connected=false}
  buttons()
  setTimeout(poll,live||waiting?125:1200)
}
window.addEventListener('pagehide',()=>{if(live||waiting)navigator.sendBeacon('/stop','')})
async function init(){
  info=await request('info')
  $('gpu').textContent=info.gpu==='CPU'?'CPU mode':info.gpu.replace('NVIDIA GeForce ','')+'  ·  CUDA'
  for(const key of ['input','output']){
    const items=info.devices[key]
    const target=items.find(d=>d.name===prefs[key])||items.find(d=>d.default)||items[0]
    for(const d of items)$(key).add(new Option(d.name,d.id,false,d===target))
    $(key).onchange=()=>{persist();buttons()}
  }
  if(!prefs.tunedBlocks){
    if(info.gpu!=='CPU'&&prefs.ms==='80 ms')prefs.ms='60 ms'
    prefs.tunedBlocks=true
  }
  if(prefs.ms)$('ms').value=prefs.ms
  $('ms').onchange=persist
  select(info.voices.find(v=>v.key===prefs.key)||info.voices[0])
  poll()
}
init().catch(e=>notify('Could not start Kagune. '+e.message))
