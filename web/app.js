'use strict';
const $ = id => document.getElementById(id);
let token='', state=null, tab='pending', reviewing=null, busy=false, stopped=false, catalogSongs=[];
let queueMarkup='';
const esc = s => String(s ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const handle = username => username ? '@'+username : 'Usuario sin @ disponible';
const displayName = person => typeof person==='string' ? handle(person) : (person.nickname || handle(person.username));
const personHtml = person => `<bdi title="${esc(typeof person==='string'?handle(person):handle(person.username))}">${esc(displayName(person))}</bdi>`;
function songActions(r){
  if(r.discarded)return `<div class="song-actions"><button data-discard="${r.id}" data-value="false">↶ Restaurar</button></div>`;
  return `<div class="song-actions"><button data-played="${r.id}" data-value="${!r.played}">${r.played?'↶ Volver a lista':'✓ Tocada'}</button><button class="discard-button" data-discard="${r.id}" data-value="true">× Descartar</button></div>`;
}
function searchButtons(r,source='request'){
  return `<div class="search-actions" aria-label="Buscar en CustomsForge"><span>CustomsForge</span>${[['title','Buscar canción'],['artist','Buscar artista']].map(([field,label])=>`<button type="button" data-cf-search="${r.id}" data-field="${field}" data-source="${source}" ${r[field]?.trim()?'':'disabled'} title="Abrir en tu navegador habitual">↗ ${label}</button>`).join('')}</div>`;
}
function requesters(users){
  if(!users?.length)return '';
  const names=users.map(personHtml);
  const first=`<p class="requesters">Pedida por: ${names.slice(0,3).join(', ')}</p>`;
  return first+(names.length>3?`<details class="requester-more"><summary>Ver ${names.length-3} más</summary><p class="requesters">${names.slice(3).join(', ')}</p></details>`:'');
}
function notice(text){$('notice').textContent=text;$('notice').hidden=!text;}
async function api(path,body){
  const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-App-Token':token},body:JSON.stringify(body)});
  const data=await response.json(); if(!response.ok)throw Error(data.error || 'No se pudo completar la acción');return data;
}
async function action(path,body){try{await api(path,body);await refresh();}catch(e){notice(e.message);}}
function render(){
  const s=state, status=s.status,  active=['connecting','connected','offline','waiting'].includes(status.code);
  if(s.ai){$('ai-toggle').checked=s.ai.enabled;$('ai-status').textContent=s.ai.message+(s.ai.retry_at?' · Próximo intento: '+new Date(s.ai.retry_at*1000).toLocaleString():'');$('ai-usage').textContent=`Consultas de esta app en 24 h: ${s.ai.calls_24h}/${s.ai.limit} · En espera: ${s.ai.pending}${s.ai.busy?' · Procesando':''}`;$('ai-forget').disabled=!s.ai.configured&&!s.ai.saved;$('ai-key-status').textContent=s.ai.configured?(s.ai.saved?'Clave guardada en esta PC.':'Clave cargada solo para esta apertura.'):(s.ai.saved?'No se pudo leer la clave guardada. Cargá otra o borrala.':'Todavía no hay una clave cargada.');}
  $('status').textContent=status.message+(status.retry_at?' · Próxima comprobación: '+new Date(status.retry_at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}):'');
  $('dot').className='dot '+status.code;
  $('connection-title').textContent=({connected:'Conectado a @'+s.username,connecting:'Buscando tu LIVE',offline:'Esperando tu transmisión',waiting:'Esperando para reconectar',error:'Revisá la conexión',stopped:'Listo para conectar'})[status.code] || status.code;
  $('connect').hidden=active;$('disconnect').hidden=!active;$('username').disabled=active;
  const activeRequests=s.requests.filter(r=>!r.discarded), pending=activeRequests.filter(r=>!r.played), played=activeRequests.filter(r=>r.played), discarded=s.requests.filter(r=>r.discarded);
  $('pending-total').textContent=pending.length;$('votes-total').textContent=activeRequests.reduce((n,r)=>n+r.count,0);$('played-total').textContent=played.length;$('discarded-badge').textContent=discarded.length;
  $('pending-badge').textContent=pending.length;$('played-badge').textContent=played.length;$('session').textContent=String(s.session).padStart(2,'0');$('session-footer').textContent=s.session;
  $('tab-pending').classList.toggle('active',tab==='pending');$('tab-played').classList.toggle('active',tab==='played');
  $('tab-pending').setAttribute('aria-selected',tab==='pending');$('tab-played').setAttribute('aria-selected',tab==='played');
  $('tab-discarded').classList.toggle('active',tab==='discarded');$('tab-discarded').setAttribute('aria-selected',tab==='discarded');
  const rows=[...(tab==='pending'?pending:tab==='played'?played:discarded)];rows.sort($('sort').value==='votes'?(a,b)=>b.count-a.count||a.created-b.created||a.id-b.id:(a,b)=>a.created-b.created||a.id-b.id);
  const html=rows.length?rows.map(r=>`<article class="song"><div class="vote-count">${r.count}<small>${r.count===1?'PEDIDO':'PEDIDOS'}</small></div><div class="song-info"><h3>${esc(r.title||("A elección de "+r.artist))}</h3><p>${esc(r.artist||'Artista sin indicar')}</p>${requesters(r.requesters||r.requested_by)}${searchButtons(r)}</div>${songActions(r)}</article>`).join(''):`<div class="empty"><div class="empty-icon">${tab==='pending'?'♫':tab==='played'?'✓':'×'}</div><strong>${tab==='pending'?'Tu próximo tema llega del chat':tab==='played'?'Acá quedan las que ya sonaron':'Sin pedidos descartados'}</strong><p>${tab==='pending'?'Conectá tu LIVE y los pedidos claros aparecerán acá, sin cargar canciones antes. También podés probar abajo con un comentario.':tab==='played'?'Marcá una canción como tocada para sacarla de pendientes.':'Los descartados se pueden restaurar y no cuentan como tocados.'}</p></div>`;
  // Avoid replacing buttons on every poll while the operator is clicking.
  if(queueMarkup!==html){$('queue').innerHTML=html;queueMarkup=html;}
  $('review-badge').textContent=s.reviews.length;
  const reviews=s.reviews.length?s.reviews.map(r=>`<div class="review-item"><span class="muted">${r.source==='manual'?'PRUEBA MANUAL':'COMENTARIO DEL LIVE'} · ${personHtml(r)}</span><p>“${esc(r.text)}”</p><button class="secondary" data-review="${r.id}">Revisar y sumar</button><button class="quiet" data-dismiss="${r.id}">Descartar</button>${searchButtons(r,'review')}</div>`).join(''):'<p class="muted">Sin pedidos por revisar.</p>';
  if($('reviews').innerHTML!==reviews)$('reviews').innerHTML=reviews;
  const chat=s.comments.map(c=>`<div class="chat-item"><strong>${personHtml(c)}</strong>${esc(c.text)}<small>${c.source==='manual'?'PRUEBA · ':''}${new Date(c.created*1000).toLocaleTimeString()} · ${esc(({request:'Pedido sumado',repeat:'Ya había votado esta canción',review:'Por revisar',accepted:'Sumado al revisar',dismissed:'Descartado',chat:'Comentario'})[c.kind]||c.kind)}</small></div>`).join('')||'<p class="muted">Todavía no llegaron comentarios.</p>';
  if($('chat').innerHTML!==chat)$('chat').innerHTML=chat;
  $('last-comment').textContent=status.last_comment?'Último: '+new Date(status.last_comment*1000).toLocaleTimeString():'Sin comentarios del LIVE';
}
async function refresh(){if(busy||stopped)return;busy=true;try{const r=await fetch('/api/state');if(!r.ok)throw Error();state=await r.json();render();}catch(e){notice('La app local no responde. Volvé a abrir Iniciar.bat si la cerraste.');}finally{busy=false;}}
$('connect-form').onsubmit=async e=>{e.preventDefault();notice('');await action('/api/connect',{username:$('username').value});};
$('disconnect').onclick=()=>action('/api/disconnect',{});
$('tab-pending').onclick=()=>{tab='pending';render();};$('tab-played').onclick=()=>{tab='played';render();};$('sort').onchange=render;
$('tab-discarded').onclick=()=>{tab='discarded';render();};
$('queue').onclick=e=>{const b=e.target.closest('[data-played],[data-discard]');if(!b)return;if(b.dataset.discard)action('/api/discard',{id:Number(b.dataset.discard),discarded:b.dataset.value==='true'});else action('/api/played',{id:Number(b.dataset.played),played:b.dataset.value==='true'});};
$('reviews').onclick=e=>{const b=e.target.closest('button');if(!b||b.dataset.cfSearch)return;if(b.dataset.dismiss){action('/api/review',{id:Number(b.dataset.dismiss)});return;}
 reviewing=state.reviews.find(r=>r.id===Number(b.dataset.review));if(!reviewing)return;
 $('review-title').value=reviewing.title;$('review-artist').value=reviewing.artist;$('review-heading').textContent='Sumar a la lista';$('manual-requester-wrap').hidden=true;$('original-comment').textContent=displayName(reviewing)+' · '+reviewing.text;$('review-dialog').showModal();};
$('add-request').onclick=()=>{reviewing=null;$('review-title').value='';$('review-artist').value='';$('manual-requester').value='';$('manual-requester-wrap').hidden=false;$('review-heading').textContent='Agregar pedido';$('original-comment').textContent='Sumalo directamente aunque no haya aparecido en el chat ni en Por revisar.';$('review-dialog').showModal();};
$('ai-toggle').onchange=async()=>{await action('/api/ai/toggle',{enabled:$('ai-toggle').checked});};
$('ai-config-open').onclick=()=>{$('ai-model').value=state?.ai?.model||'gemini-3.1-flash-lite';$('ai-free').checked=false;$('ai-remember').checked=state?.ai?.configured?!!state.ai.saved:true;$('ai-key').required=!state?.ai?.configured;$('ai-key').placeholder=state?.ai?.configured?'Dejá vacío para conservar la clave actual':'';$('ai-dialog').showModal();};
$('ai-dialog').oncancel=()=>{$('ai-key').value='';};
$('ai-config-cancel').onclick=()=>{$('ai-key').value='';$('ai-dialog').close();};
$('ai-form').onsubmit=async e=>{e.preventDefault();try{await api('/api/ai/config',{key:$('ai-key').value,model:$('ai-model').value,free_confirmed:$('ai-free').checked,remember:$('ai-remember').checked});$('ai-key').value='';$('ai-dialog').close();await refresh();notice(state?.ai?.enabled?'Configuración guardada. La IA sigue habilitada.':'Configuración guardada. Activá Usar IA cuando quieras.');}catch(error){alert(error.message);}};
$('ai-forget').onclick=async()=>{try{await api('/api/ai/forget',{});$('ai-key').value='';$('ai-key').required=true;$('ai-key').placeholder='';$('ai-dialog').close();notice('Clave borrada. Podés cargarla de nuevo cuando quieras.');await refresh();}catch(error){alert(error.message);}};
$('cancel-review').onclick=()=>$('review-dialog').close();
document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-cf-search]');if(!b||b.disabled)return;
  b.disabled=true;
  try{await api('/api/search',{id:Number(b.dataset.cfSearch),field:b.dataset.field,source:b.dataset.source});notice('Búsqueda abierta en tu navegador habitual.');}
  catch(error){notice(error.message);}finally{b.disabled=false;}
});
$('review-title').oninput=()=>{const s=catalogSongs.find(s=>s.title===$('review-title').value);if(s)$('review-artist').value=s.artist;};
$('review-form').onsubmit=async e=>{e.preventDefault();if(!$('review-title').value.trim()&&!$('review-artist').value.trim()){alert('Indicá al menos una canción o un artista.');return;}try{const result=await api(reviewing?'/api/review':'/api/request',{...(reviewing?{id:reviewing.id}:{nickname:$('manual-requester').value}),title:$('review-title').value,artist:$('review-artist').value});$('review-dialog').close();if(!reviewing)notice(result.discarded?'Este pedido está en Descartados; podés restaurarlo desde esa pestaña.':result.played?'Este pedido está en Tocadas; podés devolverlo a la lista desde esa pestaña.':result.added?'Pedido agregado manualmente.':'Ese pedido ya estaba agregado por la misma persona.');await refresh();}catch(e){alert(e.message);}};
function updateCatalogOptions(){catalogSongs=$('catalog').value.split('\n').filter(l=>l.trim()&&!l.trim().startsWith('#')).map(l=>{const p=l.split('|').map(s=>s.trim());return {title:p[0],artist:p[1]||''};});$('song-options').innerHTML=catalogSongs.map(s=>`<option value="${esc(s.title)}">${esc(s.artist)}</option>`).join('');}
$('save-catalog').onclick=async()=>{try{await api('/api/catalog',{text:$('catalog').value});updateCatalogOptions();notice('Correcciones guardadas. Se usarán en los próximos comentarios.');}catch(e){notice(e.message);}};
$('test-form').onsubmit=async e=>{e.preventDefault();try{const r=await api('/api/comment',{text:$('comment').value,viewer:$('viewer').value,nickname:$('nickname').value});notice(({request:'Pedido sumado a la lista.',review:'Quedó en «Por revisar».',chat:'Se reconoció como comentario, sin pedido.',repeat:'Esa persona ya había pedido la canción.'})[r.kind]||r.kind);await refresh();}catch(e){notice(e.message);}};
$('new-session').onclick=()=>{if(confirm('¿Empezar una sesión vacía? La anterior queda archivada en la base local.'))action('/api/session',{});};
$('exit').onclick=async()=>{if(!confirm('¿Cerrar la app y detener la lectura? Tus pedidos quedan guardados.'))return;try{await api('/api/shutdown',{});stopped=true;notice('App cerrada. Podés cerrar esta pestaña. Para volver, abrí Iniciar.bat.');$('connect-form').hidden=true;}catch(e){notice(e.message);}};
(async()=>{try{const response=await fetch('/api/config');const c=await response.json();token=c.token;$('catalog').value=c.catalog;updateCatalogOptions();await refresh();$('username').value=state?.username||'';setInterval(refresh,1200);}catch(e){notice('No se pudo abrir la configuración. Recargá la página.');}})();
