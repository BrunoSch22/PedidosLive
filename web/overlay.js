'use strict';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function update(){try{const r=await fetch('/api/overlay');if(!r.ok)throw Error();const s=await r.json();document.getElementById('songs').innerHTML=s.requests.map(r=>`<div class="song"><div class="vote-count">${r.count}<small>PEDIDOS</small></div><div class="song-info"><h3>${esc(r.title||("A elección de "+r.artist))}</h3><p>${esc(r.artist)}</p></div></div>`).join('')||'<p class="muted">¿Qué querés escuchar?</p>';document.getElementById('offline').hidden=s.connected;}catch(e){document.getElementById('offline').hidden=false;document.getElementById('offline').textContent='Lista sin conexión';}}
update();setInterval(update,1500);
