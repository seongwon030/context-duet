const $ = s=>document.querySelector(s)
const dialog=$('dialog'), video=$('video'), nav=$('nav'), menu=$('#menu')
$('#watch').addEventListener('click',()=>{
  dialog.showModal()
  video.currentTime=0
  video.play().catch(()=>{})
})
function dismiss(){video.pause();dialog.close()}
$('#close').onclick=dismiss
dialog.oncancel=()=>video.pause()
dialog.onclick=e=>{
 const r=dialog.getBoundingClientRect()
 if(e.target===dialog && (e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dismiss()
}
dialog.onclose=()=>video.pause()
function toggle(open){nav.classList.toggle('open',open);menu.setAttribute('aria-expanded',String(open))}
menu.onclick=()=>toggle(!nav.classList.contains('open'))
document.addEventListener('click',e=>{if(!menu.contains(e.target))toggle(false)})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&nav.classList.contains('open')){toggle(false);menu.focus()}})
const steps=[...document.querySelectorAll('.step')]
steps.forEach((s,i)=>s.onclick=()=>{
  steps.forEach((step,j)=>step.setAttribute('aria-pressed',String(i===j)))
  document.querySelectorAll('article').forEach((a,j)=>a.hidden=i!==j)
  $('.example').dataset.stage=i
})
let timer
for(const btn of document.querySelectorAll('[data-copy]')) btn.onclick=async()=>{
  const code=btn.previousElementSibling,text=code.textContent,ko=document.documentElement.lang==='ko'
  let ok=false
  try{await navigator.clipboard.writeText(text);ok=true}
  catch{
    const field=document.createElement('textarea')
    field.value=text;field.style='position:fixed;left:-9999px';document.body.append(field)
    field.select();try{ok=document.execCommand('copy')}catch{}field.remove();btn.focus()
  }
  if(!ok){const r=document.createRange();r.selectNodeContents(code);getSelection().removeAllRanges();getSelection().addRange(r)}
  const status=$('[role=status]')
  status.textContent=ok?(ko?'명령어를 복사했어요':'Command copied'):(ko?'선택한 명령어를 복사하세요':'Copy the selected command')
  clearTimeout(timer);timer=setTimeout(()=>status.textContent='',2300)
}
$('#lang').addEventListener('click',e=>{if(location.hash)e.currentTarget.hash=location.hash})
