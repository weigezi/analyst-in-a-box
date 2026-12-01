const tabs=[...document.querySelectorAll('nav.tabs button')],panels=[...document.querySelectorAll('.panel')];
function go(id,anchor){
 tabs.forEach(b=>b.classList.toggle('on',b.dataset.t===id));
 panels.forEach(p=>p.classList.toggle('on',p.id==='t-'+id));
 document.querySelectorAll('tr.hl').forEach(r=>r.classList.remove('hl'));
 if(anchor){const el=document.getElementById(anchor);
  if(el){const d=el.querySelector('details.trace');if(d)d.open=true;if(el.tagName==='TR')el.classList.add('hl');el.scrollIntoView({block:'center'});return}}
 window.scrollTo(0,0)}
tabs.forEach(b=>b.onclick=()=>{go(b.dataset.t);history.replaceState(null,'','#t-'+b.dataset.t)});
document.querySelectorAll('[data-go]').forEach(a=>a.onclick=e=>{
 // Stage cells: clicking a dashed number should not jump; the "see in Sources" link inside the pop must.
 if(a.classList.contains('cell')&&e.target.closest('.num')&&!e.target.closest('a[data-go]'))return;
 e.preventDefault();
 e.stopPropagation();
 go(a.dataset.go,a.dataset.anchor);
 history.replaceState(null,'','#t-'+a.dataset.go+(a.dataset.anchor?'&'+a.dataset.anchor:''));
});
document.querySelectorAll('.cell[data-go]').forEach(a=>a.onkeydown=e=>{
 if(e.key==='Enter'&&!(e.target.closest('.num')&&!e.target.closest('a[data-go]'))){e.preventDefault();go(a.dataset.go,a.dataset.anchor)}
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.activeElement&&document.activeElement.classList.contains('num'))document.activeElement.blur()});
const h=location.hash.replace('#t-','').split('&');if(h[0]&&document.getElementById('t-'+h[0]))go(h[0],h[1]||null);
if(location.hash.includes('open'))document.querySelectorAll('details').forEach(d=>d.open=true);
