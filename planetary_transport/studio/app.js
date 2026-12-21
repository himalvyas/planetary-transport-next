'use strict';

const el = id => document.getElementById(id);
const session = document.querySelector('meta[name="studio"]').content;
const colours = {neutron:'#48ddc5', gamma:'#ffad61'};
const fmt = n => n.toLocaleString('en-GB',{maximumFractionDigits:3});
const short = n => (n && (Math.abs(n)<.001 || Math.abs(n)>1e6)) ? n.toExponential(2) : fmt(n);
const title = s => s.charAt(0).toUpperCase()+s.slice(1);
const bodyLabels = {earth:'Earth',mars:'Mars',moon:'Moon',vacuum:'Vacuum'};
const kinds = ['all','neutron','gamma'];
let initial, live, current, baseline, view, active='tracks', body, busy=false, runningSince;
const inputs = {};
const map = (obj, fn) => Object.fromEntries(Object.entries(obj).map(fn));
const asForm = data => map(data.run.config, ([k,v]) => [k.replaceAll('_','-'), v]);
const cfg = () => current.run.config;

async function request(path, post, binary=false) {
  const init = {headers:{'X-Studio':session}, cache:'no-store'};
  if(post) {
    init.method='POST';
    init.body=JSON.stringify(post);
    init.headers['Content-Type']='application/json';
  }
  const response = await fetch('/api/'+path, init);
  if(!response.ok) throw new Error((await response.json()).error || 'Local engine unavailable');
  return binary ? response.blob() : response.json();
}

function notice(text, warn=false) {
  el('notice').textContent=text;
  el('notice').classList.toggle('warn',warn);
}

const media=['auto','concrete','silica','regolith','basalt','sand','ice'];
const specs = [
 ['Run', [
   ['events','Events',1,4096,1],['seed','Seed',1,900000000,1],
   ['source','Source',['mixed','gamma','neutron']],['direction','Emission',['cone','vertical','downward','isotropic']],
   ['height-m','Height (m)',1,70000],['cone-deg','Half-angle (°)',0.001,90],
   ['energy-mev','Energy (MeV)',.001,100],['lines','Lines · MeV:weight, …','text']]],
 ['Beam and spectrum', [
   ['mean-neutrons','Mean neutrons',0,1000],['mean-gammas','Mean gammas',0,1000],
   ['temperature-mev','Temperature (MeV)',.05,10],['disc-radius-m','Disc radius (m)',0,48999],
   ['tilt-deg','Tilt (°)',0,89.999],['azimuth-deg','Azimuth (°)',0,359.999],
   ['offset-x-m','Offset X (m)',-48999,48999],['offset-y-m','Offset Y (m)',-48999,48999],
   'For a monoenergetic beam, leave Lines empty. Relative weights set the probability of drawing each energy.']],
 ['Atmosphere', [
   ['atmosphere','Gas profile',['auto','earth','mars','none']],['layers','Layers',1,100,1],
   ['surface-pressure-pa','Pressure (Pa)',0,120000],['surface-temperature-k','Temperature (K)',0,325],
   ['density-scale','Density factor',.1,3],['scale-height-scale','Scale height factor',.75,2],
   ['top-m','Top (m)',1000,70000], 'Zero pressure or temperature selects the model default. Gas and ground are independent.']],
 ['Surface and substrate', [
   ['ground','Surface', [...media,'none']],['ground-depth-m','Total depth (m)',.1,1000],
   ['ground-density-scale','Density factor',.25,2],['water-fraction','Water mass fraction',0,.5],
   ['upper-depth-m','Interface (m)',0,1000],['lower-ground','Substrate',media],
   ['lower-density-scale','Lower density factor',.25,2],['lower-water-fraction','Lower water fraction',0,.5],
   'Set the interface depth to zero for a single material. Water fractions are between 0 and 0.5.']],
 ['Detector and bins', [
   ['radius-m','Radius (m)',1,49000],['rings','Rings',1,100,1],
   ['detector-mm','Thickness (mm)',.01,100],['depth-m','Scored depth (m)',.0001,1000],
   ['depth-bins','Depth bins',1,60,1],['energy-bins','Energy bins',1,200,1],
   ['energy-min-mev','Min. energy (MeV)',1e-9,1e4],['energy-max-mev','Max. energy (MeV)',1e-9,1e4],
   ['time-max-ns','End time (ns)',.001,1e12],['time-bins','Time bins',1,200,1]]],
 ['Transport and recording', [
   ['physics','Geant4 physics list',['FTFP_BERT_HP','QGSP_BERT_HP','FTFP_BERT']],
   ['trace-events','Events to trace',0,200,1],['trace-limit','Max. segments',1,12000,1],
   'HP lists use high-precision low-energy neutron data. A trace cap limits stored coordinates only.']]
];

function configure() {
  for(const [name,fields] of specs) {
    const wrapper=document.createElement(name==='Run'?'div':'details');
    if(name!=='Run') {
      const head=document.createElement('summary'); head.textContent=name; wrapper.append(head);
    }
    const grid=document.createElement('div'); grid.className='group';
    for(const spec of fields) {
      if(typeof spec==='string') {
        const hint=document.createElement('p'); hint.className='helper'; hint.textContent=spec;
        grid.append(hint);continue;
      }
      const [key,label,options,max,step]=spec;
      const box=document.createElement('label');box.textContent=label;
      const input=document.createElement(Array.isArray(options)?'select':'input');
      if(Array.isArray(options)) {
        for(const v of options) input.add(new Option(key==='physics'?v:title(v),v));
      } else if(options==='text') {
        input.type='text';input.placeholder='0.511:2,1.275:1';input.maxLength=1024;
      } else {
        input.type='number';input.min=options;input.max=max;input.step=step||'any';input.required=true;
      }
      input.name=key;input.id='param-'+key;
      if(['lines','physics'].includes(key)) box.className='wide';
      if(['source','direction','atmosphere','ground','upper-depth-m','lower-ground','lines'].includes(key))
        input.addEventListener('input',enableFields);
      inputs[key]=input;box.append(input);grid.append(box);
    }
    wrapper.append(grid);el('inputs').append(wrapper);
  }
  for(const button of document.querySelectorAll('[data-body]')) {
    button.onclick=()=>chooseBody(button.dataset.body);
  }
  el('setup').addEventListener('input',()=>{
    if(!busy && live) notice('Settings changed. Run to update the view.');
  });
  el('setup').addEventListener('invalid',e=>{
    const panel=e.target.closest('details'); if(panel) panel.open=true;
  },true);
}

function chooseBody(name, keep=false) {
  body=name;
  for(const b of document.querySelectorAll('[data-body]'))
    b.setAttribute('aria-pressed',String(b.dataset.body===name));
  if(!keep) {
    for(const k of ['atmosphere','ground','upper-depth-m','lower-ground','lower-density-scale',
      'water-fraction','lower-water-fraction','surface-temperature-k','surface-pressure-pa',
      'scale-height-scale','density-scale','ground-density-scale'])
      inputs[k].value=initial.defaults[k];
    notice('Applied '+title(name)+' materials. Beam and detector settings are unchanged.');
  }
  enableFields();
}

function enableFields() {
  const v=k=>inputs[k].value;
  const mixed=v('source')==='mixed';
  const collimated=['vertical','cone'].includes(v('direction'));
  const air=v('atmosphere')==='auto'?['earth','mars'].includes(body):v('atmosphere')!=='none';
  const soil=v('ground')==='auto'?body!=='vacuum':v('ground')!=='none';
  const lower=soil && +v('upper-depth-m')>0;
  function toggle(on,...keys) {
    for(const key of keys) {
      inputs[key].disabled=!on;
      inputs[key].parentElement.hidden=!on;
    }
  }
  toggle(mixed,'mean-neutrons','mean-gammas','temperature-mev');
  toggle(!mixed,'lines');toggle(!mixed && !v('lines'),'energy-mev');
  toggle(collimated,'tilt-deg','azimuth-deg');toggle(v('direction')==='cone','cone-deg');
  toggle(air,'layers','top-m','surface-temperature-k','surface-pressure-pa','density-scale','scale-height-scale');
  toggle(soil,'ground-depth-m','upper-depth-m','ground-density-scale','depth-m','depth-bins');
  toggle(soil && v('ground')!=='ice','water-fraction');
  toggle(lower,'lower-ground','lower-density-scale');
  toggle(lower && v('lower-ground')!=='ice','lower-water-fraction');
}

function apply(data) {
  const cfg=asForm(data);
  for(const [k,input] of Object.entries(inputs)) input.value=cfg[k];
  chooseBody(cfg.body,true);
}

function pending() {
  const params={body};
  for(const [k,input] of Object.entries(inputs)) {
    if(!input.disabled) params[k]=input.type==='number'?Number(input.value):input.value;
  }
  if(params['trace-events']>params.events) {
    params['trace-events']=params.events;inputs['trace-events'].value=params.events;
  }
  return params;
}

const metrics = [
  ['Primaries', d=>d.totals.emitted_neutrons+d.totals.emitted_gammas],
  ['Downward entries', d=>d.totals.neutron_down+d.totals.gamma_down],
  ['Upward entries', d=>d.totals.neutron_up+d.totals.gamma_up],
  ['Ground energy (J)', d=>d.totals.ground_J]
];

function drawComparison() {
  el('comparison').hidden=!baseline;
  el('pin').textContent=baseline?'Unpin baseline':'Pin baseline';
  if(!baseline) return;
  const a=asForm(baseline), b=asForm(current);
  const diffs=Object.keys(b).filter(k=>a[k]!==b[k]).map(k=>k+' '+a[k]+' → '+b[k]);
  const rows=metrics.map(([label,f])=>{
    const x=f(baseline)/a.events,y=f(current)/b.events;
    return '<tr><td>'+label+'</td><td>'+short(x)+'</td><td>'+short(y)+'</td><td>'+(y>x?'+':'')+short(y-x)+'</td></tr>';
  });
  el('diff').innerHTML='<table><thead><tr><th>Per event</th><th>Pinned</th><th>Current</th><th>Change</th></tr></thead><tbody>'+rows.join('')+'</tbody></table><p></p>';
  el('diff').querySelector('p').textContent=diffs.length?diffs.join('  ·  '):'This run is pinned. Change a parameter and run again.';
}

function setRun(data,id='') {
  current=data; current.id=id;
  el('heading').textContent=bodyLabels[cfg().body]+' · '+fmt(cfg().events)+(cfg().events===1?' event':' events');
  el('tag').textContent=(id?'Completed run':'Recorded run')+'   /   '+cfg().physics+'   /   seed '+cfg().seed;
  el('stats').innerHTML=metrics.map(([label,f])=>'<div class="stat"><span>'+label+'</span><strong>'+short(f(data))+'</strong></div>').join('');
  el('event').replaceChildren(new Option('All traced events',''));
  for(const e of [...new Set(current.tracks.map(r=>r.event))])
    el('event').add(new Option('Event '+e,String(e)));
  el('export').disabled=false;el('export').textContent=id?'Export run ↓':'Save settings ↓';
  el('pin').disabled=false;
  el('resolved').textContent=JSON.stringify(data.run,null,2);
  view.setData(data.run, data.tracks);
  if(!data.tracks.length && active==='tracks') active='radial';
  redraw();drawComparison();
}

function describe(row) {
  if(active!=='tracks' || !current) return;
  el('detail').textContent = row?
    title(row.particle)+'  ·  event '+row.event+' / track '+row.track+' / step '+row.step+
    '  ·  '+row.process+' in '+row.material+'  ·  '+short(row.e0_MeV)+' → '+short(row.e1_MeV)+
    ' MeV  ·  '+short(row.t1_ns)+' ns' :
    (current.tracks.length?'Point to a path for its energy, interaction and flight time.':'Tracing was disabled or no tracks were recorded.');
}

function redraw() {
  if(!current) return;
  const paths=active==='tracks', histogram=['energy','time','radial'].includes(active);
  el('paths').hidden=!paths;el('plot').hidden=paths;
  el('directionLabel').hidden=!histogram;el('particleLabel').hidden=!(histogram||paths);
  el('home').hidden=el('eventLabel').hidden=!paths;el('legend').hidden=!(histogram||paths);
  for(const b of document.querySelectorAll('[data-view]')) b.setAttribute('aria-pressed',String(b.dataset.view===active));
  if(paths) {
    const e=el('event').value;
    view.setFilter({particle:el('particle').value,event:e===''?null:Number(e)});
    const prefix=cfg().trace_events;
    el('context').textContent=fmt(current.tracks.length)+' segments · first '+prefix+' events'+(current.run.trace.truncated?' · capped':'');
    el('hint').textContent='Drag to orbit · Shift to pan · Scroll to zoom';
    describe(null);
  } else drawPlot();
}

function drawPlot() {
  const conf=cfg(), name=active, dir=el('direction').value, particle=el('particle').value;
  const series=[];
  let xlabel='', ylabel='', note='', xLabel;
  if(name==='ground' || name==='layers') {
    const soil=name==='ground', data=soil?current.ground:current.layers;
    series.push({colour:'#48ddc5',label:soil?'Energy':'Density', values:data.map(r=>soil?r.joules/conf.events:r.density_kg_m3)});
    xlabel=soil?'Depth below surface (cm)':'Altitude (km)';
    ylabel=soil?'Deposited energy (J / event)':'Mean density (kg / m³)';
    xLabel=t=>short(t*(soil?conf.depth_m*100:conf.top_m/1000));
    note=soil?'All particle species, summed across rings.':'Column mass '+short(current.run.resolved.column_kg_m2)+' kg/m²';
  } else {
    const relevant=current.radial.filter(r=>r.direction===dir && (particle==='all'||r.particle===particle));
    for(const k of kinds.slice(1)) {
      if(particle!=='all' && particle!==k) continue;
      const values=name==='radial'?relevant.filter(r=>r.particle===k).map(r=>r.entries):current[name][k+'_'+dir];
      series.push({colour:colours[k],label:title(k),values});
    }
    xlabel={radial:'Radius (m)',time:'Flight time (ns)',energy:'Energy (MeV) · logarithmic bins'}[name];
    ylabel=title(dir==='down'?'downward':'upward')+' entries / bin';
    xLabel=t=>short(name==='energy'?conf.energy_min_mev*(conf.energy_max_mev/conf.energy_min_mev)**t:t*(name==='time'?conf.time_max_ns:conf.radius_m));
    const sum=k=>fmt(relevant.reduce((a,r)=>a+r[k],0));
    note=name==='time'?sum('late')+' later than or at the time limit':name==='energy'?
      sum('below')+' below range · '+sum('above')+' at or above upper edge':
      sum('first_primary')+' first primary · '+sum('first_secondary')+' first secondary · '+sum('repeat')+' repeat';
  }
  const box=el('plot'), w=box.clientWidth-(box.clientWidth>500?36:8), h=box.clientHeight-14;
  if(!w || w<160) return;
  const n=series[0].values.length;
  el('context').textContent=ylabel;el('hint').textContent='All '+fmt(conf.events)+' simulated events';
  el('detail').textContent=note;
  if(!n) {box.innerHTML='<p class="empty">This run has no '+(name==='ground'?'ground layer':'atmosphere')+'.</p>';return;}
  const max=Math.max(...series.flatMap(s=>s.values)), left=72, right=w-25, top=28, base=h-62;
  const rawStep=(max||1)/4;
  const unit=10**Math.floor(Math.log10(rawStep));
  const tick=unit*[1,2,2.5,5,10].find(value=>value*unit>=rawStep);
  const scale=4*(['energy','time','radial'].includes(name)?Math.ceil(tick):tick);
  const f=right-left, step=f/n;
  let svg='<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="'+ylabel+'" viewBox="0 0 '+w+' '+h+'" font-family="ui-monospace,monospace" font-size="11" fill="#bfd7db">';
  function word(x,y,value,align='middle'){svg+='<text x="'+x+'" y="'+y+'" text-anchor="'+align+'">'+value+'</text>';}
  for(let i=0;i<=4;i++) {
    const y=base-(base-top)*i/4;
    svg+='<path d="M'+left+' '+y+'H'+right+'" stroke="#304854"/>';word(left-9,y+4, short(scale*i/4),'end');
  }
  for(let i=0;i<=(w<500?2:4);i++) {
    const t=i/(w<500?2:4);word(left+f*t,base+19,xLabel(t),t===1?'end':t===0?'start':'middle');
  }
  word((left+right)/2,h-12,xlabel);
  series.forEach((s,i)=>{
    const dx=step/series.length;
    s.values.forEach((v,j)=>{
      const bh=(base-top)*v/scale;
      svg+='<rect x="'+(left+j*step+dx*i)+'" y="'+(base-bh)+'" height="'+bh+'" width="'+Math.max(.3,dx*.92)+'" fill="'+s.colour+'"><title>'+s.label+' · '+xLabel(j/n)+'–'+xLabel((j+1)/n)+' · '+short(v)+'</title></rect>';
    });
  });
  box.innerHTML=svg+'</svg>';
  if(!max) el('detail').textContent='No counts in this range. '+note;
}

function lock(running) {
  busy=running;el('run').hidden=running;el('stop').hidden=!running;
  for(const elem of [el('inputs'),el('bodies'),el('reset')]) elem.inert=running;
}

async function run(event) {
  event.preventDefault();
  if(busy || !live) return;
  lock(true);runningSince=performance.now();
  try {
    let state=await request('run',pending());
    const targetId=state.id;
    while(state.state==='running') {
      const secs=Math.floor((performance.now()-runningSince)/1000);
      notice('Transport running · '+secs+' s. Showing the previous run until checks pass.');
      await new Promise(resolve=>setTimeout(resolve,550));
      state=await request('state');
      if(state.id && state.id!==targetId) throw new Error('Another session started a new run. Your previous view is unchanged.');
    }
    if(state.state==='cancelled') {notice('Run cancelled. No results replaced.');return;}
    if(state.state!=='ready') throw new Error(state.error||'Run failed');
    setRun(await request('result/'+state.id),state.id);
    notice(state.cached?'Reused an identical verified run.':'Verified all files in '+state.seconds.toFixed(2)+' s.');
    if(innerWidth<=820) document.querySelector('article').scrollIntoView();
  } catch(err) {notice(err.message,true);}
  finally {lock(false);}
}

async function save() {
  try {
    const raw=current.id?await request('export/'+current.id,null,true):
      new Blob([JSON.stringify({version:1,mode:'factorial',events:cfg().events,seeds:[cfg().seed],
          max_total_events:cfg().events,base:Object.fromEntries(Object.entries(asForm(current)).filter(([k])=>!['events','seed'].includes(k))),vary:{}},null,2)],{type:'application/json'});
    const link=document.createElement('a');link.href=URL.createObjectURL(raw);
    link.download='transport-'+cfg().body+'-'+cfg().seed+(current.id?'.zip':'.json');
    link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),2000);
  } catch(err) {notice(err.message,true);}
}

async function boot() {
  const embedded=el('embedded-run');
  initial=embedded?JSON.parse(embedded.textContent):await request('init');
  live=initial.live;
  configure();apply(initial.sample);
  const v=initial.sample.run.geant4;
  el('engine').textContent=live?'Geant4 · live':'Offline replay';
  el('engine').classList.toggle('live',live);
  el('scope').textContent=live?'Local session':'Geant4 '+Math.floor(v/100)+'.'+Math.floor(v/10)%10;
  view=new window.TrackView(el('paths'),describe);
  setRun(initial.sample);
  el('run').disabled=!live;
  if(!live) {
    el('run').textContent='Preview only';
    for(const field of Object.values(inputs)) field.disabled=true;
    for(const b of document.querySelectorAll('[data-body]')) b.disabled=true;
    el('pin').hidden=el('reset').hidden=true;
    document.querySelector('.formtop h2').textContent='Recorded settings';
  }
  if(!live) el('policy').textContent='Recorded Geant4 data. Drag to orbit. Zoom out for long tracks. Dashed arcs show clipping, solid arcs show the detector rim.';
  const ready=live?'Ready. Edit parameters or run the recorded settings.':'This replay uses recorded tracks. The live engine runs separately on a computer with Geant4.';
  notice(ready);
  el('setup').onsubmit=run;el('export').onclick=save;
  el('stop').onclick=()=>request('stop',{}).catch(err=>notice(err.message,true));
  el('reset').onclick=()=>{apply(initial.sample);notice('Initial parameters restored.');};
  el('pin').onclick=()=>{baseline=baseline?null:current;drawComparison();};
  el('home').onclick=()=>view.reset();
  for(const b of document.querySelectorAll('[data-view]')) b.onclick=()=>{active=b.dataset.view;redraw();};
  for(const k of ['particle','event','direction']) el(k).onchange=redraw;
  const resize=new ResizeObserver(()=>{if(active!=='tracks')drawPlot();});
  resize.observe(el('stage'));
}
boot().catch(err=>notice(err.message,true));
