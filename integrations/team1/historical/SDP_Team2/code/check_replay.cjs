const fs=require('fs'),vm=require('vm'),path=require('path'),assert=require('assert');
const root=path.resolve(__dirname,'..');
const html=fs.readFileSync(path.join(root,'SDP_Historical_Replay.html'),'utf8');
const script=html.match(/<script>([\s\S]*)<\/script>/)[1];
const elements={};function el(id){return elements[id]??=( {textContent:'',innerHTML:'',value:id==='speed'?'1000':'0',disabled:false,click(){this.onclick()}} );}
let tick=null;const ctx={document:{getElementById:el},window:{},Intl,Date,Math,Number,setInterval(fn){tick=fn;return 1},clearInterval(){tick=null}};
vm.createContext(ctx);vm.runInContext(script,ctx);
assert.equal(el('actual').textContent,'Not available yet');
let total=0;for(let i=0;i<=336;i++){const s=ctx.window.replaySnapshot(i);for(const r of s.released)assert(Date.parse(r.target)<=s.clock);for(const r of s.forecasts)assert(Date.parse(r.issued)<=s.clock);assert.equal(s.released.length,i);total++;}
el('step').click();assert(!el('actual').textContent.includes('Not available'));
el('reset').click();assert.equal(el('actual').textContent,'Not available yet');
el('play').click();assert.equal(el('play').textContent,'Pause');tick();assert(!el('actual').textContent.includes('Not available'));
el('play').click();assert.equal(el('play').textContent,'Play');
el('seek').value='336';el('seek').oninput();assert(el('step').disabled);assert(el('clock').textContent.includes('Complete'));
const result={passed:true,timeline_states_checked:total,controls_checked:['step','reset','play','pause','seek','completion'],future_values_hidden_in_display:true,real_browser_visual_test:false,reason:'Browser binary unavailable; download blocked. JavaScript tested with minimal DOM stubs; not a browser layout test.'};
fs.writeFileSync(path.join(root,'replay_verification.json'),JSON.stringify(result,null,2));console.log(result);
