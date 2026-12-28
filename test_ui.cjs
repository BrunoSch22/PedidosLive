'use strict';
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const elements=new Map();
function element(id){
  if(!elements.has(id))elements.set(id,{innerHTML:'',textContent:'',value:id==='sort'?'arrival':'',
    classList:{toggle(){}},setAttribute(){}});
  return elements.get(id);
}
const code=fs.readFileSync(path.join(__dirname,'web','app.js'),'utf8');
const helpers=vm.runInNewContext(code.slice(0,code.indexOf('async function refresh'))+
  '\n({displayName,personHtml,renderWith:(data,selected)=>{state=data;tab=selected;render();}})',
  {document:{getElementById:element},Date});
assert.equal(helpers.displayName({nickname:'小明 🎸',username:'x'}),'小明 🎸');
assert.equal(helpers.displayName({nickname:'',username:'x'}),'@x');
assert.equal(helpers.personHtml({nickname:'<b>محمد 🎶</b>',username:'x'}).includes('&lt;b&gt;محمد 🎶&lt;/b&gt;'),true);
const active={id:1,title:'Midnight Train',artist:'Gary Moore',count:2,played:0,discarded:0,
  requesters:[{nickname:'Ana 👩🏽‍🎤',username:'a'},{nickname:'小明 🎸',username:'b'}]};
const discarded={...active,id:2,title:'Old false positive',count:8,played:0,discarded:1};
const data={requests:[active,discarded],reviews:[],comments:[],session:3,
  status:{code:'stopped',message:'Test'},username:'usuario_ejemplo'};
helpers.renderWith(data,'pending');
assert.equal(element('pending-total').textContent,1);
assert.equal(element('votes-total').textContent,2);
assert.equal(element('played-total').textContent,0);
assert.ok(element('queue').innerHTML.includes('Ana 👩🏽‍🎤'));
assert.ok(element('queue').innerHTML.includes('× Descartar'));
assert.ok(!element('queue').innerHTML.includes('Old false positive'));
helpers.renderWith(data,'discarded');
assert.ok(element('queue').innerHTML.includes('Old false positive'));
assert.ok(element('queue').innerHTML.includes('↶ Restaurar'));
assert.ok(!element('queue').innerHTML.includes('✓ Tocada'));
helpers.renderWith({...data,requests:[{...active,title:'',artist:'Airbag'}]},'pending');
assert.ok(element('queue').innerHTML.includes('A elección de Airbag'));
assert.ok(!fs.readFileSync(path.join(__dirname,'web','index.html'),'utf8').match(/id="review-title"\s+required/));
const page=fs.readFileSync(path.join(__dirname,'web','index.html'),'utf8');
assert.ok(page.includes('<option value="arrival" selected>'));
assert.ok(page.includes('id="add-request"'));
const chronological={...data,requests:[{...active,id:3,title:'Later popular',created:20,count:9},{...active,id:1,title:'Earlier quiet',created:10,count:1}],reviews:[{id:1,text:'Maybe Queen',title:'',artist:'Queen'}]};
helpers.renderWith(chronological,'pending');
assert.ok(element('queue').innerHTML.indexOf('Earlier quiet')<element('queue').innerHTML.indexOf('Later popular'));
assert.ok(!element('reviews').innerHTML.includes('Analizar con IA'));
element('sort').value='votes';helpers.renderWith(chronological,'pending');
assert.ok(element('queue').innerHTML.indexOf('Later popular')<element('queue').innerHTML.indexOf('Earlier quiet'));
console.log('PASS: names, Unicode, counts, controls, default arrival ordering and no manual AI button.');
