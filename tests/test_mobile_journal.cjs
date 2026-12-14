// Run with Node: verify the mobile file alone includes the current journal.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname,'../web',name),'utf8').replace(/\r\n/g,'\n');
const html=read('mobile.html');
const script=html.match(/<script id="english-journal">([\s\S]*?)<\/script>/)[1];
assert.equal(script.trim(),read('english.js').trim(),'Run python web/embed_journal.py');
assert.match(html,/<button[^>]+data-english/);
for(const native of [true,false]){
  const button={addEventListener:(event,fn)=>{button[event]=fn;}};
  const dialog={classList:{add(){}},setAttribute(){this.open=true;},removeAttribute(){this.open=false;}};
  if(native){
    dialog.showModal=()=>{dialog.open=true;};
    dialog.close=()=>{dialog.open=false;};
  }
  const fields={};
  const root={querySelector:()=>dialog,getElementById:id=>fields[id]??={}};
  const document={createElement:()=>({attachShadow:()=>root}),body:{append(){}},
    querySelectorAll:()=>[button]};
  let requests=0;
  vm.runInNewContext(script,{document,location:{hostname:'example.org'},SUPABASE_URL:'https://example.org',
    SUPABASE_KEY:'public',fetch:()=>{requests++;return new Promise(()=>{});}});
  button.click();
  assert.equal(dialog.open,true);
  assert.equal(requests,1);
  fields.close.onclick();
  assert.equal(dialog.open,false);
}
console.log('PASS: standalone EN opens, requests data and closes with and without native dialog support');
