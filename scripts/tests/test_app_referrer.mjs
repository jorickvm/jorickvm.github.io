import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const html=readFileSync(new URL('../../app/open/index.html',import.meta.url),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
async function redirect(query,exists=[],storageFails=false){
  const calls=[],moves=[],timers=[],storage=[];
  const context={URL,URLSearchParams,location:{search:'?'+query,origin:'https://atlasdays.app',replace:value=>moves.push(value)},
    localStorage:{setItem:(...args)=>{if(storageFails)throw Error();storage.push(args)},removeItem:(...args)=>storage.push(args)},
    setTimeout:f=>timers.push(f),fetch:async url=>{calls.push(url);return {ok:exists.includes(url)}}};
  vm.runInNewContext(script,context);
  for(let i=0;i<15;i++)await Promise.resolve();
  return {calls,moves,timers,storage};
}
assert(html.includes('<meta name="referrer" content="same-origin"'));
let r=await redirect('to=/learn/test&lang=nl-NL&theme=light&from=app&notrack=1',['/nl/learn/test']);
assert.deepEqual(r.calls,['/nl-NL/learn/test','/nl/learn/test']);
let u=new URL(r.moves[0],'https://atlasdays.app');
assert.equal(u.pathname,'/nl/learn/test');
for(const [k,v] of Object.entries({lang:'nl-NL',theme:'light',from:'app',notrack:'1'}))assert.equal(u.searchParams.get(k),v);
r.timers[0]();assert.equal(r.moves.length,1);
r=await redirect('to=/app/help/&lang=ja&from=app&notrack=1',[],true);
assert.equal(r.calls.length,0);assert(r.moves[0].startsWith('/app/help/?'));
assert(new URL(r.moves[0],'https://atlasdays.app').searchParams.has('notrack'));
for(const target of ['//evil.example','https://evil.example/','/app/open/','/app/../app/open/']){
  r=await redirect('to='+encodeURIComponent(target)+'&from=app');
  assert.equal(new URL(r.moves[0],'https://atlasdays.app').pathname,'/');
}
r=await redirect('to=/privacy&lang=xx&theme=invalid&from=elsewhere&notrack=off');
u=new URL(r.moves[0],'https://atlasdays.app');
assert.equal(u.pathname,'/privacy');assert.equal(u.searchParams.get('from'),null);assert.equal(u.searchParams.get('theme'),null);
assert.equal(u.searchParams.get('lang'),'xx');assert.equal(u.searchParams.get('notrack'),'off');
console.log('App redirect: locale fallback, context, opt-out, aliases, safe destinations and no-loop checks passed');
