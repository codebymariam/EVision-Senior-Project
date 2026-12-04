from pathlib import Path
R=Path(__file__).resolve().parents[1]
html='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SDP historical forecast replay</title>
<style>body{font:16px system-ui,sans-serif;margin:0;background:#eef3f5;color:#183442}main{max-width:1050px;margin:auto;padding:28px}h1{font-size:29px;margin-bottom:8px}p{line-height:1.5}.tag{color:#7b4500;font-weight:700}button{padding:10px 18px;border:1px solid #176f79;border-radius:6px;background:white;color:#174550;cursor:pointer;margin:5px}button:first-child{background:#176f79;color:white}button:disabled{opacity:.5}input{width:100%}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:18px 0}.card{background:white;padding:18px;border-radius:10px}.value{font-size:27px;font-weight:700;margin:9px 0}.muted{font-size:13px;color:#4b636d}svg{width:100%;height:270px;background:white;border-radius:10px}table{width:100%;border-collapse:collapse;background:white;font-size:14px}td,th{padding:11px;text-align:left;border-bottom:1px solid #d8e1e6}th{background:#dbe9ed}details{margin-top:20px}small{line-height:1.5}#clock{font-weight:700}@media(max-width:680px){main{padding:16px}.cards{grid-template-columns:1fr}table{font-size:11px}td,th{padding:7px}}</style>
<main><span class="tag">HISTORICAL REPLAY · NOT A LIVE KU FEED</span><h1>EV forecasts and emissions</h1><p>ACN constrained reconstruction · flag-only hybrid · rolling next-hour forecasts.<br>Emissions use an Abu Dhabi reference factor on this proxy workload, not measured site emissions.</p>
<div><button id="play">Play</button><button id="step">Next hour</button><button id="reset">Reset</button><label>Speed <select id="speed"><option value="1000">1 second / hour</option><option value="250">0.25 seconds / hour</option><option value="2000">2 seconds / hour</option></select></label></div>
<p id="clock"></p><label for="seek">Historical timeline</label><input id="seek" type="range" min="0" max="336" value="0"><p class="muted">Times shown in America/Los_Angeles. Outcome availability is assumed at interval end; real logger delays are not simulated.</p>
<div class="cards"><section class="card"><div>Next-hour P50</div><div id="energy" class="value"></div><div id="interval" class="muted"></div><p id="target" class="muted"></p></section><section class="card"><div>Forecast CO₂ proxy</div><div id="co2" class="value"></div><div class="muted">0.243 kg CO₂/kWh · EWEC 2024 annual reference<br>Not live carbon intensity</div></section><section class="card"><div>Latest released reading</div><div id="actual" class="value"></div><div class="muted">Reconstructed session energy, not meter ground truth</div><p id="released" class="muted"></p></section></div>
<p><b>Recent targets</b> · teal: P50 forecast · orange: released reading · kWh</p><svg id="chart" viewBox="0 0 960 270" role="img" aria-label="Recent forecast energy and released reconstructed readings"></svg>
<h2>Forecast records available at this time</h2><table><thead><tr><th>Target hour end</th><th>P50 kWh</th><th>80% interval kWh</th><th>Released kWh</th></tr></thead><tbody id="rows"></tbody></table>
<details><summary>Scope and integration notes</summary><p>Transfer and Monitor/Invest were evaluated on separate UrbanEV zones. They are intentionally not shown as ACN decisions here. Use the separate handoff streams and scenario IDs for those experiments.</p><p>Replay reveals forecasts at their origin time and readings at target completion. Future data exist inside this offline demonstration file; display filtering is not a security barrier. The models are not retrained during playback. Summed hourly bounds do not form a calibrated interval for total emissions.</p><p>EWEC factor: <a href="https://www.ewec.ae/uploads/mediakit/0.58528900%201756278840/Statistical%20Report%202024.pdf">Statistical Report 2024, page 42</a>. Actual KU data, supply boundaries and factor confirmation remain pending.</p></details></main>
<script>
const DATA=__DATA__;
function snapshot(step){
 const clock=step<DATA.length?Date.parse(DATA[step].issued):Date.parse(DATA[DATA.length-1].target);
 const forecasts=DATA.filter(r=>Date.parse(r.issued)<=clock);
 const released=DATA.filter(r=>Date.parse(r.target)<=clock);
 return {clock,forecasts,released};
}
window.replaySnapshot=snapshot;
let current=0,timer=null;
const $=id=>document.getElementById(id);
const fmt=t=>new Intl.DateTimeFormat('en-GB',{timeZone:'America/Los_Angeles',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(t));
const num=x=>x.toFixed(2);
function render(){
 const s=snapshot(current), last=s.forecasts.at(-1), observed=s.released.at(-1), done=current===DATA.length;
 $('seek').value=current;$('clock').textContent='Replay time: '+fmt(s.clock)+(done?' · Complete':'');
 $('energy').textContent=done?'Complete':num(last.p50)+' kWh';
 $('interval').textContent=done?'All outcomes released':'80% interval: '+num(last.lo)+'–'+num(last.hi)+' kWh';
 $('target').textContent=done?'':'Target ends '+fmt(last.target);
 $('co2').textContent=done?'Complete':num(last.p50*.243)+' kg CO₂';
 $('actual').textContent=observed?num(observed.actual)+' kWh':'Not available yet';
 $('released').textContent=observed?'Hour ending '+fmt(observed.target):'No future readings shown';
 $('step').disabled=done;
 $('rows').innerHTML=s.forecasts.slice(-8).reverse().map(r=>'<tr><td>'+fmt(r.target)+'</td><td>'+num(r.p50)+'</td><td>'+num(r.lo)+' – '+num(r.hi)+'</td><td>'+(Date.parse(r.target)<=s.clock?num(r.actual):'Pending')+'</td></tr>').join('');
 const a=s.forecasts.slice(-18), vals=a.flatMap(r=>[r.p50,...(Date.parse(r.target)<=s.clock?[r.actual]:[])]), max=Math.max(1,...vals)*1.1;
 const x=i=>60+i*850/Math.max(1,a.length-1),y=v=>225-v/max*190;
 let svg='';for(let k=0;k<=4;k++){let v=max*k/4;svg+='<line x1="55" y1="'+y(v)+'" x2="930" y2="'+y(v)+'" stroke="#e0e8eb"/><text x="8" y="'+(y(v)+4)+'" font-size="12">'+v.toFixed(1)+'</text>';}
 for(let mode of ['p50','actual']){let points=a.map((r,i)=>(mode==='actual'&&Date.parse(r.target)>s.clock)?null:x(i)+','+y(r[mode])).filter(Boolean);svg+='<polyline fill="none" stroke="'+(mode==='p50'?'#117e87':'#b76b18')+'" stroke-width="3" points="'+points.join(' ')+'"/>';}
 svg+='<text x="60" y="255" font-size="12">'+fmt(a[0].target)+'</text><text x="930" y="255" text-anchor="end" font-size="12">'+fmt(a.at(-1).target)+'</text>';$('chart').innerHTML=svg;
}
function pause(){if(timer)clearInterval(timer);timer=null;$('play').textContent='Play';}
function next(){if(current<DATA.length)current++;render();if(current===DATA.length)pause();}
$('play').onclick=()=>{if(timer){pause();return;}if(current===DATA.length)current=0;$('play').textContent='Pause';timer=setInterval(next,Number($('speed').value));render();};
$('step').onclick=()=>{pause();next();};$('reset').onclick=()=>{pause();current=0;render();};$('seek').oninput=()=>{pause();current=Number($('seek').value);render();};$('speed').onchange=()=>{if(timer){pause();$('play').click();}};render();
</script></html>'''
html=html.replace('__DATA__',(R/'data/replay_data.json').read_text())
(R/'SDP_Historical_Replay.html').write_text(html)
