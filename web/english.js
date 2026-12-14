// Shared by the Flask dashboard and the static mobile page.
(() => {
  const local = ['localhost','127.0.0.1'].includes(location.hostname) && location.port === '17891';
  const host = document.createElement('div');
  document.body.append(host);
  const root = host.attachShadow({mode:'open'});
  root.innerHTML = `
    <style>
    *{box-sizing:border-box}dialog{background:#111623;color:#e0e6f8;border:1px solid #34405a;
    padding:0;border-radius:18px;width:min(850px,96vw);max-height:94vh;max-height:94dvh;font:15px/1.55 system-ui}
    dialog { scrollbar-width: thin; scrollbar-color: #53647e transparent; }
    @supports selector(::-webkit-scrollbar) {
      dialog { scrollbar-width: auto; scrollbar-color: auto; }
      dialog::-webkit-scrollbar { width: 5px; height: 5px; }
      dialog::-webkit-scrollbar-track { background: transparent; }
      dialog::-webkit-scrollbar-button { display: none; }
      dialog::-webkit-scrollbar-thumb { background: #53647e; border-radius: 10px; }
      dialog::-webkit-scrollbar-thumb:hover { background: #839aca; }
    }
    dialog:not([open]){display:none}
    dialog.fallback[open]{display:block;position:fixed;top:0;left:0;right:0;bottom:0;margin:auto;
      z-index:2147483647;overflow:auto;overscroll-behavior:contain;box-shadow:0 0 0 100vmax #080b15dc}
    dialog::backdrop{background:#080b15dc}header{position:sticky;top:0;background:#191f30;padding:14px 18px;z-index:1}
    nav,section{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
    strong{font-size:18px;margin-right:auto}small,summary{color:#a4b1ce}
    input,button,select{font:inherit;min-width:0;color:inherit;background:#252e44;border:1px solid #384763;
    border-radius:9px;padding:6px 10px;color-scheme:dark}button,summary{cursor:pointer}
    button:hover,button.on{color:#97caff;border-color:#7aa2f7}section{margin-top:12px}
    input[type=search]{flex:1 1 160px}main{padding:0 16px 20px}
    article{margin:12px 0;padding:15px;border-radius:13px;background:#1c2436;overflow-wrap:anywhere}
    article small{margin-right:auto}p{margin:6px 0;white-space:pre-wrap}
    .phrase{background:#122f33;border-left:3px solid #70dcc4;border-radius:8px;padding:12px;margin:10px 0}
    .phrase small{color:#85e7ce;letter-spacing:.06em;font-weight:650}
    .phrase p{font-size:18px;color:#effffb;margin-bottom:0}
    .source{color:#bfcae0}
    .old{color:#ffa6ac}.new{color:#83e6bf}.note{color:#e5c793}
    #stats{color:#a5c8ff;margin:8px 0}#more{width:100%}
    @media(max-width:550px){dialog{width:100vw;max-width:100vw;max-height:100vh;max-height:100dvh;border-radius:0;height:100vh;height:100dvh}
    header{position:static;padding:12px}input,select,button{font-size:14px}article nav{gap:5px}}
    </style>
    <dialog><header><nav><strong>English journal</strong><button id="reload">Refresh</button>
    <button id="close" aria-label="Close">✕</button></nav>
    <small id="status"></small><div id="stats"></div>
    <section><input type="search" placeholder="Search phrases and corrections" id="q">
    <select id="order" aria-label="Sort journal"><option value="natural">Natural first</option><option value="recent">Newest first</option></select>
    <select id="agent"><option value="">All agents</option><option>Codex</option><option>Devin</option>
    <option>WorkBuddy</option><option>DSH</option></select>
    <input type="date" id="date" aria-label="Date">
    <select id="type"><option value="">All types</option><option>More natural</option><option>Capitalization</option><option>Punctuation</option>
    <option>Grammar</option><option>Word choice</option><option>Spelling</option><option>Phrasing</option></select>
    <select id="filter"><option value="">All checks</option><option>Favorites</option>
    <option>Learned</option><option>To learn</option><option>Repeated</option></select>
    <button id="clear">Reset</button></section></header>
    <main><div id="count"></div><div id="list"></div><button id="more">Show more</button></main></dialog>`;
  const get = id => root.getElementById(id);
  const dialog = root.querySelector('dialog');
  let cards = [], limit = 40, busy = false;
  const filters = ['q','agent','date','filter','type','order'];
  const day = d => [d.getFullYear(),d.getMonth()+1,d.getDate()].map(n=>String(n).padStart(2,'0')).join('-');
  const normalized = s => s.trim().toLowerCase().replace(/\s+/g,' ');
  function hint(c) {
    if(c.note) return c.note;
    if(c.natural) return '这是表达方式的建议，不代表原句有语法错误。';
    const a=normalized(c.original), b=normalized(c.correction);
    if(a===b && c.original!==c.correction) return '注意英文大小写，尤其是句首、专有名词和缩写。';
    if(/\bwant to \w+/.test(b)&&!/\bwant to\b/.test(a)) return '表示想做某事时，用 want to + 动词原形。';
    if(/\bshould be \w+ed\b/.test(b)&&!/\bshould be\b/.test(a)) return '表示“应该被……”时，用 should be + 过去分词。';
    if(/\bdoes\b/.test(b)&&!/\bdoes\b/.test(a)&&b.endsWith('?')) return '一般现在时疑问句中，第三人称单数主语常用 does，后接动词原形。';
    if(category(c)==='Punctuation') return '对照两句的标点和空格。';
    return '';
  }
  function category(c) {
    if(c.natural) return 'More natural';
    const a=normalized(c.original), b=normalized(c.correction);
    if(a===b) return 'Capitalization';
    if(a.replace(/\W/g,'')===b.replace(/\W/g,'')) return 'Punctuation';
    if(/spell|拼写/i.test(c.note)) return 'Spelling';
    if(/word choice|用词/i.test(c.note)) return 'Word choice';
    if(/grammar|语法|时态/i.test(c.note) || a.split(' ').length!==b.split(' ').length) return 'Grammar';
    return 'Phrasing';
  }
  function add(parent,tag,text,cls='') {
    const el=document.createElement(tag);
    el.textContent=text; el.className=cls; parent.append(el); return el;
  }
  function prepare(cards){
    return cards.map(c=>{
      // The shared note field carries structured metadata without a cloud migration.
      const tag='natural:v1:';
      if(c.note.startsWith(tag)){
        try{
          const meta=JSON.parse(c.note.slice(tag.length));
          if(Array.isArray(meta)&&meta.length===2&&meta.every(v=>typeof v==='string')){
            return {...c,natural:c.correction,correction:meta[0],note:meta[1]};
          }
        }catch{ /* Keep unfamiliar records readable. */ }
      }
      // Older public cards kept the alternative inside the correction.
      // Decode in place so their existing favorite and learned flags survive.
      const embedded=c.correction.match(/^(.*?)\s*([（(;；/]|,\s*but|—|–)\s*(?:more natural(?: phrasing)?|更自然(?:的表达)?)\s*[:：]\s*(.+)$/i);
      if(embedded){
        const clean=s=>s.replace(/^[\s*_~“”"\x60]+|[\s*_~“”"\x60]+$/g,'');
        const natural=clean(/[（(]/.test(embedded[2])?embedded[3].replace(/[）)]$/,''):embedded[3]);
        const correction=clean(embedded[1]);
        if(natural&&correction) return {...c,natural,correction};
      }
      const inline=c.note.match(/^(?:更自然(?:的表达|的说法)?|more natural(?: phrasing)?)\s*[:：]\s*(.+)$/i);
      if(inline) return {...c,natural:inline[1].replace(/^[*"'“`]+|[*"'”`]+$/g,''),note:''};
      const match=c.correction.match(/^(.+?)\s+[（(]([^()（）]+)[）)]$/);
      return !c.note && match ? {...c,correction:match[1],note:match[2]} : c;
    });
  }
  function render() {
    const today=new Date(), monday=new Date();
    monday.setDate(today.getDate()-(today.getDay()+6)%7);
    const counts=new Map();
    for(const c of cards) {
      const k=normalized(c.original||c.natural);
      counts.set(k,(counts.get(k)||0)+1);
    }
    const repeats=c=>counts.get(normalized(c.original||c.natural));
    get('stats').textContent='Today '+cards.filter(c=>c.at.startsWith(day(today))).length+
      '   ·   This week '+cards.filter(c=>c.at>=day(monday)).length+'   ·   Natural '+cards.filter(c=>c.natural).length+'   ·   Total '+cards.length;
    const [q,agent,date,filter,type,order]=filters.map(id=>get(id).value);
    const results=cards.filter(c=>(!agent||agent===c.agent)&&c.at.startsWith(date)&&
      (!type||category(c)===type)&&normalized([c.original,c.natural,c.correction,c.note].join(' ')).includes(normalized(q))&&
      (!filter||({'Favorites':c.favorite,'Learned':c.learned,'To learn':!c.learned,'Repeated':repeats(c)>1})[filter]));
    if(filter==='Repeated') results.sort((a,b)=>repeats(b)-repeats(a));
    else if(order==='natural') results.sort((a,b)=>Number(!!b.natural)-Number(!!a.natural));
    get('count').textContent=results.length+' matches · types estimated';
    const list=get('list'); list.replaceChildren();
    for(const c of results.slice(0,limit)){
      const card=add(list,'article',''), nav=add(card,'nav','');
      add(nav,'small',c.agent+' · '+c.at.slice(0,16).replace('T',' ')+' · '+category(c)+(repeats(c)>1?' · ×'+repeats(c):''));
      for(const field of ['favorite','learned']){
        const btn=add(nav,'button',field==='favorite'?(c.favorite?'★':'☆'):(c.learned?'✓ Learned':'Mark learned'),c[field]?'on':'');
        btn.title=field; btn.onclick=()=>toggle(c,field);
      }
      if(c.natural){
        const phrase=add(card,'div','','phrase');
        add(phrase,'small','MORE NATURAL');
        add(phrase,'p',c.natural);
        if(c.original) add(card,'p','Original: '+c.original,'source');
        if(c.correction && c.correction!==c.natural) add(card,'p','Correction: '+c.correction,'new');
      }else{
        add(card,'p','−  '+c.original,'old'); add(card,'p','+  '+c.correction,'new');
      }
      const note=hint(c);
      if(note) add(card,'p',note,'note');
      if(local&&c.prompt){
        const details=add(card,'details','');
        add(details,'summary','Original message · local only'); add(details,'p',c.prompt);
      }
    }
    get('more').hidden=results.length<=limit;
  }
  async function rpc(since,edits=[]) {
    const res=await fetch(SUPABASE_URL+'/rest/v1/rpc/english_journal',{
      method:'POST',headers:{apikey:SUPABASE_KEY,'Content-Type':'application/json'},
      body:JSON.stringify({since,edits})});
    if(!res.ok){throw Error('Journal unavailable. Check Supabase setup.');}
    return res.json();
  }
  async function run(action){
    if(busy)return;
    busy=true;get('status').textContent='Updating…';
    try{get('status').textContent=await action();render();}
    catch(e){get('status').textContent=e.message;}
    finally{busy=false;}
  }
  let cloudVersion=0;
  function load(){
    return run(async()=>{
      if(local){
        const res=await fetch('/api/english');
        if(!res.ok)throw Error('Cannot read local journal.');
        const data=await res.json(); cards=prepare(data.cards);return data.status;
      }
      // Keep the last complete snapshot in memory; fetch only changed cards.
      let since=cloudVersion;
      const updates=new Map();
      while(true){
        const page=await rpc(since);
        if(!page.length)break;
        for(const card of page) updates.set(card.id,card);
        since=page[page.length-1].version;
        if(page.length<250)break; // english.sql page size
      }
      if(updates.size){
        const merged=new Map(cards.map(c=>[c.id,c]));
        for(const card of prepare([...updates.values()])) merged.set(card.id,card);
        cards=[...merged.values()].sort((a,b)=>b.at.localeCompare(a.at));
        cloudVersion=since;
      }
      return 'Public · cloud';
    });
  }
  function toggle(c,field){
    run(async()=>{
      const value=!c[field];
      if(local){
        const res=await fetch('/api/english',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({id:c.id,field,value})});
        if(!res.ok)throw Error('Save failed. Refresh and retry.');
      }else await rpc(c.version,[{id:c.id,[field]:Number(value)}]);
      c[field]=Number(value);return local?'Saved locally':'Saved to cloud';
    });
  }
  filters.forEach(id=>get(id).oninput=()=>{limit=40;render();});
  get('clear').onclick=()=>{filters.forEach(id=>get(id).value=id==='order'?'natural':'');limit=40;render();};
  get('more').onclick=()=>{limit+=40;render();};
  get('reload').onclick=load;
  const nativeDialog = typeof dialog.showModal === 'function';
  if(!nativeDialog) dialog.classList.add('fallback');
  get('close').onclick=()=>{
    if(nativeDialog) dialog.close();
    else dialog.removeAttribute('open');
  };
  function openJournal(){
    if(nativeDialog) dialog.showModal();
    else dialog.setAttribute('open','');
    load();
  }
  document.querySelectorAll('[data-english]').forEach(button=>{
    button.addEventListener('click',openJournal);
  });
})();
