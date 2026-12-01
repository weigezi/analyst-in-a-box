const tabs=[...document.querySelectorAll('nav.tabs button')],panels=[...document.querySelectorAll('.panel')];
function go(id,anchor){
 tabs.forEach(b=>b.classList.toggle('on',b.dataset.t===id));
 panels.forEach(p=>p.classList.toggle('on',p.id==='t-'+id));
 document.querySelectorAll('tr.hl').forEach(r=>r.classList.remove('hl'));
 if(anchor){const el=document.getElementById(anchor);
  if(el){const d=el.querySelector('details.trace');if(d)d.open=true;if(el.tagName==='TR')el.classList.add('hl');el.scrollIntoView({block:'center'});return}}
 window.scrollTo(0,0)}
tabs.forEach(b=>b.onclick=()=>{go(b.dataset.t);history.replaceState(null,'','#t-'+b.dataset.t)});
document.querySelectorAll('[data-go]').forEach(a=>a.onclick=e=>{if(e.target.closest('.num'))return;e.preventDefault();go(a.dataset.go,a.dataset.anchor)});
document.querySelectorAll('.cell[data-go]').forEach(a=>a.onkeydown=e=>{if(e.key==='Enter'&&!e.target.closest('.num')){e.preventDefault();go(a.dataset.go,a.dataset.anchor)}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.activeElement&&document.activeElement.classList.contains('num'))document.activeElement.blur()});
const h=location.hash.replace('#t-','').split('&');if(h[0]&&document.getElementById('t-'+h[0]))go(h[0]);
if(location.hash.includes('open'))document.querySelectorAll('details').forEach(d=>d.open=true);
