'use strict';
const byId = id => document.getElementById(id);
const data = JSON.parse(byId('archive').textContent);
function unpack({fields, rows}) {
  return rows.map(row => Object.fromEntries(fields.map((key, i) => [key, row[i]])));
}
const radial = unpack(data.radial);
const integrated = unpack(data.integrated);
const ground = unpack(data.ground);
const styles = {
  earth: {name:'Earth', colour:'#00746b', dash:''},
  mars: {name:'Mars', colour:'#bd4723', dash:'8 3'},
  moon: {name:'Moon', colour:'#6550a4', dash:'3 3'},
};
const models = Object.keys(styles);
const state = {species:'neutron', direction:'down', body:'earth', metric:'cumulative', ring:0};
let chartFrame;
const label = id => styles[id].name;
const number = x => x.toLocaleString('en-GB');
const fixed = (x, n=2) => x == null ? '—' : x.toFixed(n);
const percent = x => x == null ? '—' : (x === 1 ? '100%' : (x > 0.9995 ? '>99.95%' : fixed(x*100,1)+'%'));
const scientific = x => x == null ? '—' : (x === 0 ? '0' : x.toExponential(3).replace('e-','e−'));
const ratio = x => x < 0.1 ? fixed(x,5) : fixed(x,4);
const range = row => fixed(row.r90_low_m / 1000) + '–' + fixed(row.r90_high_m / 1000);
const subject = () => state.species === 'gamma' ? 'gamma rays' : 'neutrons';
const selected = row => row.particle === state.species && row.direction === state.direction;
const isGround = () => state.metric === 'ground';
function symbol(body, x, y, r=4) {
  const col = styles[body].colour;
  const attrs = `fill="${col}" stroke="#fffefa" stroke-width="1.1"`;
  if(body === 'earth') return `<circle cx="${x}" cy="${y}" r="${r}" ${attrs}/>`;
  if(body === 'mars') return `<rect x="${x-r}" y="${y-r}" width="${2*r}" height="${2*r}" ${attrs}/>`;
  return `<path d="M${x} ${y-r-1} l${r+1} ${r*2+1} h-${2*r+2} Z" ${attrs}/>`;
}
function modelName(body) {
  return `<svg width="15" height="15" viewBox="0 0 15 15" aria-hidden="true">${symbol(body,7.5,7.5,5)}</svg>${label(body)}`;
}
function table(id, headers, rows) {
  const root = byId(id);
  root.querySelector('thead').innerHTML = '<tr>'+headers.map(h=>`<th scope="col">${h}</th>`).join('')+'</tr>';
  root.querySelector('tbody').innerHTML = rows.map(row =>
    `<tr><th scope="row">${row[0]}</th>${row.slice(1).map((cell,i)=>
      `<td data-header="${headers[i+1]}">${cell}</td>`).join('')}</tr>`).join('');
}
const text = (x,y,s,anchor='middle',cls='') =>
  `<text class="${cls}" x="${x}" y="${y}" text-anchor="${anchor}">${s}</text>`;
const grid = (x1,y1,x2,y2) =>
  `<path d="M${x1} ${y1} L${x2} ${y2}" stroke="#dce2df" fill="none"/>`;
function series(body) {
  return (isGround() ? ground : radial).filter(r => r.body === body && r.ring !== 'all' && (isGround() || selected(r)));
}
function renderChart() {
  const titles = {
    cumulative:['How far do the entries spread?', 'Share of all entries inside 49 km, accumulated at each ring’s outer edge.'],
    proxy:['How concentrated is the signal?', 'Entries per emitted particle per m², on a logarithmic scale. Zero counts are omitted.'],
    coverage:['What fraction has a recorded energy?', 'Share of entries in each ring within the 0.001 to 20 MeV energy window. Gaps mean no entries.'],
    ground:['Where does the ground absorb energy?', 'Cumulative share of energy deposited by all particles in the 2 cm ground layer.'],
  };
  const [title, note] = titles[state.metric];
  byId('plotTitle').textContent = title;
  byId('chartNote').textContent = note;
  const proxy = state.metric === 'proxy';
  const coverage = state.metric === 'coverage';
  const steps = !proxy && !coverage;
  if(coverage && state.species==='gamma') {
    byId('chartNote').textContent = 'Every observed gamma entry fell inside the energy window. The curves coincide at 100%. A missing point indicates a ring without observations.';
  }
  const plot = byId('plot');
  const w = Math.max(230, Math.floor(plot.clientWidth)), h = w < 580 ? 285 : 305;
  const left = proxy ? 59 : 49, right = 15, top = 26, bottom = h-58;
  chartFrame = {left, right:w-right, width:w};
  const x = v => left + v/49*(w-left-right);
  const prop = proxy ? 'proxy_per_m2' : (coverage ? 'coverage' : 'cumulative');
  const sets = models.map(body => ({body, rows:series(body)}));
  const values = sets.flatMap(s => s.rows.map(r => r[prop])).filter(v => v > 0);
  const low = proxy ? Math.floor(Math.log10(Math.min(...values))) : 0;
  const high = proxy ? Math.ceil(Math.log10(Math.max(...values))) : 1;
  const y = v => bottom - ((proxy ? Math.log10(v) : v) - low)/(high-low)*(bottom-top);
  const x1 = x(state.ring*.98), x2 = x((state.ring+1)*.98);
  let svg = `<svg role="img" aria-label="${title} ${note}" viewBox="0 0 ${w} ${h}"><title>${title}</title>`;
  svg += `<rect x="${x1}" y="${top-8}" width="${x2-x1}" height="${bottom-top+8}" fill="#dde5e2"/>`;
  const ticks = [];
  if(proxy) {
    for(let v=high; v>=low; v-=high-low > 6 ? 2 : 1) ticks.push(10**v);
  } else ticks.push(0, .25, .5, .75, 1);
  for(const tick of ticks) {
    svg += grid(left,y(tick),w-right,y(tick));
    svg += text(left-8,y(tick)+4,proxy ? tick.toExponential(0).replace('e-','e−') : fixed(tick*100,0)+'%', 'end');
  }
  const marks = w < 520 ? [0, 10, 20, 30, 40, 49] : [0,5,10,15,20,25,30,35,40,45,49];
  for(const km of marks) {
    svg += grid(x(km),bottom,x(km),bottom+5) + text(x(km),bottom+20,String(km));
  }
  svg += text((w+left-right)/2,h-6,'Radius (km)');
  if(steps) svg += `<path d="M${left} ${y(.9)} H${w-right}" stroke="#81918c" stroke-dasharray="3 4"/>`
    + text(w-right-4,y(.9)+15,'90%', 'end');
  let focus = '';
  for(const {body, rows} of sets) {
    let path = steps ? `M${left} ${y(0)}` : '', joined = false;
    let markers = '';
    for(const row of rows) {
      const v = row[prop];
      if(v == null || (proxy && v <= 0)) { joined=false; continue; }
      const px = x((steps ? row.outer_m : (row.inner_m+row.outer_m)/2)/1000);
      const py = y(v);
      path += steps ? ` H${px} V${py}` : ` ${joined ? 'L':'M'}${px} ${py}`;
      joined = true;
      if(row.ring === state.ring) focus += symbol(body,px,py,5);
      else if((body === 'earth' && !steps) || row.ring % 8 === 3) markers += symbol(body,px,py,3.2);
    }
    svg += `<path d="${path}" fill="none" stroke="${styles[body].colour}" stroke-width="2.35" stroke-linejoin="round" stroke-dasharray="${styles[body].dash}"/>${markers}`;
  }
  plot.innerHTML = svg + focus + '</svg>';
}
function renderSelected() {
  const rows = models.map(body=>series(body)[state.ring]);
  byId('index').textContent = String(state.ring).padStart(2,'0');
  byId('limits').textContent = `${fixed(rows[0].inner_m / 1000)}–${fixed(rows[0].outer_m / 1000)} km`;
  byId('ring').setAttribute('aria-valuetext', `Ring ${state.ring}, ${byId('limits').textContent}`);
  if(isGround()) {
    table('ringTable', ['Model','Energy (J)','Share to edge','Material dose (Gy)','Dose SE (Gy)','Active batches'],
      rows.map(r=>[modelName(r.body),scientific(r.deposited_J),percent(r.cumulative),scientific(r.dose_Gy),
                   scientific(r.dose_se_Gy),r.active_batches+' / 25']));
    byId('tableNote').textContent = 'Absorbed dose is the total energy deposited in the selected ring divided by its material mass. Each value represents 250,000 events.';
  } else {
    table('ringTable',['Model','Entries','Share to edge','Per emitted per m²','SE per m²','In window','Active batches'],
      rows.map(r=>[modelName(r.body),number(r.entries),percent(r.cumulative),scientific(r.proxy_per_m2),
                   scientific(r.proxy_se),percent(r.coverage),r.active_batches+' / 25']));
    byId('tableNote').textContent = 'SE is the standard error from 25 batches. A dash marks an undefined fraction or too few contributing batches. Share to edge includes all inner rings.';
  }
}
function renderWhole() {
  if(isGround()) {
    const totals = ground.filter(r=>r.ring==='all');
    byId('contextTitle').textContent = 'Material response across all 50 rings';
    byId('summary').textContent = 'The models use different ground materials. Dividing each total by its own scored mass changes the comparison.';
    table('wholeTable',['Model','Energy (J)','Energy SE (J)','Mass (kg)','Mean dose (Gy)','Dose SE (Gy)'],
      totals.map(r=>[modelName(r.body),scientific(r.deposited_J),scientific(r.deposited_se_J),scientific(r.mass_kg),
                    scientific(r.dose_Gy),scientific(r.dose_se_Gy)]));
    byId('wholeNote').textContent = 'The disc mean is mass-weighted. Ground tallies include every particle species and direction.';
    return;
  }
  const rows=integrated.filter(selected);
  const down = state.direction==='down';
  byId('contextTitle').textContent = (down ? 'Downward ' : 'Upward ') + subject();
  byId('summary').textContent = `In the Mars model, the ${range(rows[1])} km ring contains the 90% threshold. On the Moon that threshold lies in the ${range(rows[2])} km ring. The positions within each ring are unknown.`;
  table('wholeTable',['Model','Entries','Per emitted',down ? 'Vacuum ratio' : 'SE per emitted',
    down ? 'Ratio SE' : 'Active rings','90% radius (km)','In window'],rows.map(r=>
    [modelName(r.body),number(r.entries),fixed(r.entries_per_emitted,6),down ? ratio(r.vacuum_ratio):scientific(r.entry_se),
     down ? scientific(r.vacuum_ratio_se) : r.active_rings+' / 50',range(r),percent(r.coverage)]));
  byId('wholeNote').textContent = down ?
    'The vacuum reference predicts 0.489798 direct arrivals per emitted particle. Repeated and secondary entries can lift the ratio above one.' :
    'Upward entries include particles returning from the ground and particles generated in the medium. The direct vacuum prediction applies to downward travel only.';
}
function renderSpectrum() {
  byId('energy').hidden = isGround();
  if(isGround()) return;
  const row = series(state.body)[state.ring];
  const heading = `${label(state.body)} · ring ${state.ring} · ${state.direction==='down'?'downward':'upward'} ${subject()}`;
  byId('energyNote').textContent = `${heading}. Recorded energies cover ${number(row.recorded)} of ${number(row.entries)} entries. ${number(row.outside)} fall outside the window.`;
  const frame = byId('spectrum');
  if(!row.recorded) {
    frame.innerHTML = '';
    byId('bandNote').textContent = row.entries ? 'No in-window entries. Try an inner ring.' : 'No observations in this ring. Try an inner ring.';
    return;
  }
  const bins = data.bins[state.body][state.ring][(state.species==='neutron'?0:2) + (state.direction==='down'?0:1)];
  const w=Math.max(230, Math.floor(frame.clientWidth)), h=227, left=54, right=18, base=h-51, top=19;
  const x=e=>left+Math.log(e/.001)/Math.log(20000)*(w-left-right);
  const supremum = Math.ceil(Math.max(...bins)/row.recorded*20)/20;
  const y=t=>base-(base-top)*t/supremum;
  let svg=`<svg role="img" aria-label="${heading}. Percent of recorded entries per logarithmic energy bin." viewBox="0 0 ${w} ${h}">`;
  for(const v of [0,supremum/2,supremum]) {
    svg+=grid(left,y(v),w-right,y(v))+text(left-7,y(v)+4,String(Math.round(v*1000)/10)+'%', 'end');
  }
  bins.forEach((n,i)=>{
    if(!n) return;
    const a=data.edges[i], b=data.edges[i+1], px=x(a), py=y(n/row.recorded);
    svg+=`<rect x="${px}" y="${py}" width="${Math.max(1,x(b)-px-.65)}" height="${base-py}" fill="${styles[state.body].colour}"><title>${a.toPrecision(4)} to ${b.toPrecision(4)} MeV · ${number(n)} entries</title></rect>`;
  });
  for(const tick of [.001,.01,.1,1,...(w>460?[10]:[]),20]) svg+=text(x(tick),base+19,String(tick));
  frame.innerHTML=svg+text((w+left-right)/2,h-5,'Energy (MeV) · log scale')+'</svg>';
  byId('bandNote').textContent = `Each bar shows a fraction of the in-window count. The in-window mean lies between ${row.mean_low.toPrecision(4)} and ${row.mean_high.toPrecision(4)} MeV at this bin resolution. The fraction below ${row.threshold_MeV} MeV is bounded by ${percent(row.band_low)} and ${percent(row.band_high)}. These bounds reflect bin widths only.`;
}
function updateRing(value) {
  state.ring=Math.max(0,Math.min(49,Number(value)));
  byId('ring').value=state.ring;
  renderChart();
  renderSelected();
  renderSpectrum();
}
function update() {
  for(const key of ['species','direction']) {
    for(const button of byId(key).querySelectorAll('button')) {
      button.setAttribute('aria-pressed',String(button.dataset.value===state[key]));
      button.disabled=isGround();
    }
  }
  updateRing(state.ring);
  renderWhole();
}
for(const key of ['species','direction']) {
  byId(key).addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(!button || button.disabled) return;
    state[key]=button.dataset.value;
    update();
  });
}
byId('ring').addEventListener('input',event=>updateRing(event.target.value));
byId('metric').addEventListener('change',event=>{state.metric=event.target.value; update();});
byId('body').addEventListener('change',event=>{state.body=event.target.value; renderSpectrum();});
function pick(event) {
  const rect=byId('plot').getBoundingClientRect();
  const px=(event.clientX-rect.left)*chartFrame.width/rect.width;
  updateRing(Math.floor((px-chartFrame.left)/(chartFrame.right-chartFrame.left)*50));
}
byId('plot').addEventListener('pointerdown',event=>{
  if(event.button!==0) return;
  byId('plot').setPointerCapture(event.pointerId);
  pick(event);
});
byId('plot').addEventListener('pointermove',event=>{
  if(byId('plot').hasPointerCapture(event.pointerId)) pick(event);
});
byId('download').addEventListener('click',()=>{
  const rows=isGround()?ground:radial.filter(selected);
  const csv=[Object.keys(rows[0]),...rows.map(row=>Object.values(row))].map(row=>row.join(',')).join('\r\n')+'\r\n';
  const link=document.createElement('a');
  const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  link.href=url;
  link.download=isGround()?'ground.csv':`${state.species}-${state.direction}.csv`;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
byId('legend').innerHTML=models.map(body=>`<span>${modelName(body)}</span>`).join('');
update();
window.addEventListener('resize',()=>{renderChart();renderSpectrum();});
