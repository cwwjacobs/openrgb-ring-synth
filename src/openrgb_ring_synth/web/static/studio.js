import { api, requestJson, TelemetrySocket } from './api.js';
import { createBandMeters } from './components/bandMeters.js';
import { createLayerStack } from './components/layerStack.js';
import { createMapperPanel, ledsPerFan } from './components/mapperPanel.js';

const catalog = {
  "gemini": [
    "abyssal-cobalt-drop",
    "beat-relay-copy",
    "beat-relay-neon",
    "canonical-audio-bubbles",
    "cascade-aurora",
    "canonical-drop",
    "crimson-pulse-vu",
    "cyber-split-vu",
    "dual-counter-comet",
    "dual-ring-quad-split",
    "ice-comet-bass-flash",
    "midnight-minimal",
    "ring-split-halo",
    "solid-clean-white",
    "studio-vu-ice",
    "warm-amber-chill"
  ],
  "afterhours": [
    "ah01-event-horizon",
    "ah02-crossfire",
    "ah03-night-swim",
    "ah04-brass-knuckles",
    "ah05-switchyard",
    "ah06-prism",
    "ah07-velvet-static",
    "ah08-cold-front"
  ],
  "shared": [
    "hub-beat-relay",
    "hub-prism",
    "hub-switchyard"
  ],
  "spatial": [
    "ah05-switchyard",
    "ah06-prism",
    "beat-relay-copy",
    "beat-relay-neon",
    "cascade-aurora",
    "warm-amber-chill",
    "abyssal-cobalt-drop",
    "canonical-audio-bubbles",
    "ah03-night-swim"
  ]
};
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const make = (tag, text = '', cls = '') => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  };
  const labels = {shared:'Shared hub', afterhours:'Afterhours', gemini:'Gemini', mine:'My scenes'};
  const variants = {'ah06-prism':'hub-prism', 'ah05-switchyard':'hub-switchyard',
    'beat-relay-copy':'hub-beat-relay', 'beat-relay-neon':'hub-beat-relay'};
  const group = id => Object.keys(labels).find(k => catalog[k]?.includes(id)) || 'mine';
  const spatial = id => catalog.spatial.includes(id);
  let state, timer, chain = Promise.resolve(), meters = [], connected = false;
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem('studio') || '{}'); } catch {}
  const favorites = new Set(prefs.favorites || []);
  const savePrefs = () => {
    prefs.favorites = [...favorites];
    try { localStorage.setItem('studio', JSON.stringify(prefs)); } catch {}
  };
  const dark = matchMedia('(prefers-color-scheme: dark)');
  function appearance() {
    const theme = $('theme').value;
    document.documentElement.dataset.theme = theme === 'system' ? (dark.matches ? 'dark' : 'light') : theme;
    document.documentElement.dataset.size = $('size').value;
  }
  for (const key of ['theme','size']) {
    $(key).value = prefs[key] || document.documentElement.dataset[key];
    $(key).onchange = () => { prefs[key] = $(key).value; savePrefs(); appearance(); };
  }
  dark.addEventListener('change', appearance);
  appearance();

  function message(text) {
    $('msg').textContent = text;
    $('msg').hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => $('msg').hidden = true, 4400);
  }
  function queue(task) {
    chain = chain.then(task).catch(async err => {
      message(err.message || String(err));
      try { await refresh(); } catch { $('live').textContent = 'Engine offline'; }
    });
    return chain;
  }
  const refresh = async () => render(await api.getState());
  const change = task => queue(async () => {
    const result = await task();
    if (result?.warnings?.length) message(result.warnings.join(' '));
    if (result?.state) render(result.state);
    else await refresh();
  });
  function canLeave() {
    return !state.dirty || confirm('Discard unsaved edits to ' + state.preset.name + '? Cancel to save them first.');
  }
  function activate(id) {
    queue(async () => {
      if (id === state.preset.id || !canLeave()) return;
      if (state.mode === 'mapper') await api.exitMapper();
      render((await api.activatePreset(id)).state);
    });
  }
  function show(view) {
    for (const button of document.querySelectorAll('[data-view]')) {
      const active = button.dataset.view === view;
      $(button.dataset.view).hidden = !active;
      button.setAttribute('aria-pressed', String(active));
      if (active) $('title').textContent = button.textContent;
    }
    if (view === 'setup' && state) queue(refresh);
  }
  document.querySelectorAll('[data-view]').forEach(btn => btn.onclick = () => show(btn.dataset.view));

  function library() {
    if (!state) return;
    const filter = $('collection').value;
    const query = $('search').value.trim().toLowerCase();
    const scenes = state.presets.filter(p =>
      (filter === 'all' || filter === group(p.id) || (filter === 'favorites' && favorites.has(p.id))) &&
      [p.name, p.description, labels[group(p.id)], p.id].join(' ').toLowerCase().includes(query));
    const order = p => group(p.id) === 'shared' ? 0 : spatial(p.id) ? 2 : 1;
    scenes.sort((a,b) => order(a)-order(b) || a.name.localeCompare(b.name));
    $('count').textContent = scenes.length + (scenes.length === 1 ? ' scene' : ' scenes');
    $('list').replaceChildren();
    if (!scenes.length) $('list').append(make('p', filter === 'favorites' ? 'Star scenes to keep them here.' : 'No matches. Try another search or collection.'));
    for (const scene of scenes) {
      const active = scene.id === state.preset.id;
      const card = make('div', '', 'card' + (active ? ' on' : ''));
      const pick = make('button', '', 'pick');
      pick.setAttribute('aria-pressed', String(active));
      pick.title = scene.description;
      const star = make('button', favorites.has(scene.id) ? '★' : '☆', 'star');
      star.setAttribute('aria-pressed', String(favorites.has(scene.id)));
      star.setAttribute('aria-label','Favorite ' + scene.name);
      star.onclick = () => {
        if (!favorites.delete(scene.id)) favorites.add(scene.id);
        savePrefs();
        library();
      };
      const palette = make('div', '', 'palette');
      const colors = active ? [...new Set(state.preset.layers.filter(l => l.enabled).map(l => l.color))] : scene.colors;
      for (const color of colors) {
        const strip = make('i');
        strip.style.backgroundColor = color;
        palette.append(strip);
      }
      const count = active ? state.preset.layers.length : scene.layer_count;
      const tag = spatial(scene.id) ? 'Fan-to-fan' : count + (count === 1 ? ' layer' : ' layers');
      pick.append(make('b',scene.name), make('small', labels[group(scene.id)] + ' · ' + tag), palette);
      pick.onclick = () => activate(scene.id);
      card.append(pick, star);
      $('list').append(card);
    }
  }
  $('search').oninput = $('collection').onchange = () => {library(); $('list').scrollTop = 0;};
  $('locate').onclick = () => {
    $('search').value = '';
    $('collection').value = 'all';
    library();
    document.querySelector('.card.on')?.scrollIntoView({block:'nearest'});
  };
  $('switch').onclick = () => activate(variants[state.preset.id]);

  const ctx = $('fan').getContext('2d');
  let paths = [];
  $('wiring').value = prefs.wiring || 'auto';
  function mirrored() {
    return $('wiring').value === 'shared' ||
        ($('wiring').value === 'auto' && $('fanSelect').options.length <= 1);
  }
  function previewSetup() {
    const groups = [...new Set(state.topology.rings.map(r => r.group))];
    const selected = $('fanSelect').selectedIndex;
    $('fanSelect').replaceChildren(...groups.map((g,i) => new Option(g || 'Group '+(i+1),String(i))));
    $('fanSelect').selectedIndex = mirrored() ? 0 : Math.max(0,Math.min(selected,groups.length-1));
    $('fanSelect').hidden = mirrored() || groups.length < 2;
    $('mirror').textContent = mirrored() ? 'Mirrored · One shared signal' :
      'Independent · Group ' + ($('fanSelect').selectedIndex+1) + ' of ' + groups.length;
    $('fan').setAttribute('aria-label',$('mirror').textContent);
    $('desc').textContent = mirrored() && spatial(state.preset.id)
      ? 'Designed for separate fans. Mirrored hubs repeat the first fan’s colors.' : state.preset.description;
    $('switch').hidden = !mirrored() || !state.presets.some(item => item.id === variants[state.preset.id]);
    mapRings(state.topology,groups[$('fanSelect').selectedIndex]);
  }
  $('wiring').onchange = () => {
    prefs.wiring = $('wiring').value;
    savePrefs();
    previewSetup();
  };
  $('fanSelect').onchange = previewSetup;
  function mapRings(topology, groupId) {
    paths = [];
    const rings = topology.rings.filter(r => r.group === groupId);
    rings.forEach((r, i) => {
      const n = r.led_indices.length, step = Math.PI*2/n;
      const radius = rings.length === 1 ? 211 : 114+128*i/(rings.length-1);
      for (let k=0;k<n;k++) {
        const angle = k*step - Math.PI/2;
        const index = ((r.start_offset + (r.reverse ? -k : k))%n+n)%n;
        const path = new Path2D();
        path.arc(300,300,radius,angle-step*.46,angle+step*.46);
        paths.push({path,index:r.led_indices[index]});
      }
    });
  }
  function draw(colors, off) {
    ctx.clearRect(0,0,600,600);
    ctx.lineCap = 'butt';
    for (const {path,index} of paths) {
      const color = off ? '#000000' : colors[index];
      ctx.strokeStyle = '#282e43';
      ctx.lineWidth = 53;
      ctx.stroke(path);
      if (!color || color === '#000000') continue;
      ctx.strokeStyle = color;
      ctx.globalAlpha = .16;
      ctx.lineWidth = 88;
      ctx.stroke(path);
      ctx.globalAlpha = 1;
      ctx.lineWidth = 52;
      ctx.stroke(path);
      ctx.globalAlpha = .28;
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 9;
      ctx.stroke(path);
      ctx.globalAlpha = 1;
    }
  }
  const meterColors = ['#eb516c','#f49438','#50af76','#19b8b2','#9366eb'];
  function audioBars() {
    $('meter').replaceChildren();
    meters = state.preset.bands.map((band,i) => {
      const row = make('div'), track = make('div','','track'), fill = make('i'), value = make('span');
      fill.style.backgroundColor = meterColors[i % meterColors.length];
      track.append(fill);
      row.append(make('span',band.name), track, value);
      $('meter').append(row);
      return {id:band.id, fill, value};
    });
  }
  function telemetry(t) {
    if (!state || !t) return;
    const sdk = t.sdk, audio = t.audio;
    $('live').textContent = !connected ? 'Connecting' : !sdk.connected ? 'Preview only · SDK offline' :
      sdk.last_error ? 'Check output in Setup' : t.blackout ? 'Lights off' : t.mode === 'mapper' ? 'LED test' : 'OpenRGB connected';
    $('live').classList.toggle('ok', connected && sdk.connected && !sdk.last_error && !t.blackout);
    $('fps').textContent = Math.round(t.fps_measured) + ' fps';
    $('sourceState').textContent = !audio.enabled ? 'Disabled' : !audio.source_connected ? 'Waiting for input' : audio.is_silent ? 'Quiet' : 'Listening';
    $('sourceState').title = audio.last_error || audio.device || '';
    $('test').disabled = !sdk.connected || !sdk.controller_name;
    $('sdk').textContent = sdk.last_error || (sdk.connected ? 'Connected to ' + sdk.controller_name : 'No SDK connection');
    $('banner').hidden = t.mode !== 'mapper';
    $('off').textContent = t.blackout ? 'Lights on' : 'Lights off';
    $('off').classList.toggle('active', t.blackout);
    state.mode = t.mode;
    state.blackout = t.blackout;
    draw(t.preview_colors,t.blackout);
    for (const {id,fill,value} of meters) {
      const sig = t.bands[id];
      const pct = Math.min(100,Math.round(100*(sig?.level || 0)));
      fill.style.width = pct+'%';
      value.textContent = pct;
      value.style.fontWeight = sig?.hit_recent ? '750' : '400';
    }
    if (!$('editor').hidden) bandEditor.updateTelemetry(t);
  }
  function markDirty() {
    $('dirty').textContent = state.dirty ? 'Unsaved' : '';
    $('save').disabled = !state.dirty;
  }
  function patch(task, redraw = false) {
    const owner = state.preset.id;
    queue(async () => {
      if (state.preset.id !== owner) return;
      const result = await task();
      state.preset = result.preset;
      state.dirty = true;
      markDirty();
      if (redraw) layers.render(state);
      quickColors();
      library();
      syncBands();
    });
  }
  const layers = createLayerStack($('layers'), {
    onAddLayer: layer => change(() => api.addLayer(layer)),
    onPatchLayer: (id,edit) => patch(() => api.patchLayer(id,edit)),
    onDeleteLayer: id => change(() => api.deleteLayer(id)),
    onReorderLayers: ids => change(() => api.reorderLayers(ids))
  });
  const bandEditor = createBandMeters($('bands'), {
    onPatchBand: (id,edit) => patch(() => api.patchBand(id,edit))
  });
  const profiles = {
    punchy:[[1.72,190],[1.68,165],[1.62,130],[1.64,115],[1.65,95]],
    balanced:[[1.52,150],[1.5,130],[1.48,100],[1.5,85],[1.52,75]],
    sensitive:[[1.32,95],[1.32,85],[1.36,75],[1.39,65],[1.42,55]]
  };
  function tuned(profile) {
    return state.preset.bands.map(b => {
      const idx = ['sub_bass','kick','mids','presence','highs'].indexOf(b.id);
      if (idx < 0) return b;
      const [onset_threshold,cooldown_ms] = profiles[profile][idx];
      return {...b, onset_threshold, cooldown_ms};
    });
  }
  function syncBands() {
    const bands = state.preset.bands;
    bandEditor.setBands(bands,state.preset.id);
    $('response').value = Object.keys(profiles).find(p => tuned(p).every((b,i) =>
      b.onset_threshold === bands[i].onset_threshold && b.cooldown_ms === bands[i].cooldown_ms)) || '';
    $('beat').hidden = !bands.length;
  }
  $('response').onchange = () => {
    const profile = $('response').value;
    if (profile) patch(() => api.replaceBands(tuned(profile)));
    else { show('editor'); $('bands').parentElement.open = true; $('bands').parentElement.scrollIntoView(); }
  };
  async function sources() {
    const data = await requestJson('/api/v1/audio/sources');
    const choices = new Map([['@DEFAULT_MONITOR@','System default']]);
    for (const item of data.sources) choices.set(item.device, item.label || item.device);
    if (data.current_device && !choices.has(data.current_device)) choices.set(data.current_device,data.current_device);
    $('source').replaceChildren(...[...choices].map(([id,label]) => new Option(label,id)));
    $('source').value = data.current_device || '@DEFAULT_MONITOR@';
    $('source').title = $('source').selectedOptions[0].text;
  }
  $('reload').onclick = () => queue(sources);
  $('source').onchange = () => {
    const device = $('source').value;
    queue(async () => {
      try { await requestJson('/api/v1/audio',{method:'PATCH',body:{device}}); }
      finally { await sources(); }
    });
  };
  function quickColors() {
    $('quick').replaceChildren();
    for (const layer of state.preset.layers.filter(l => l.enabled)) {
      const swatch = (key,caption) => {
        const label = make('label');
        label.title = caption;
        const input = make('input');
        input.type = 'color';
        input.setAttribute('aria-label',caption);
        input.value = layer[key] || layer.color;
        input.onchange = () => patch(() => api.patchLayer(layer.id,{[key]:input.value}),true);
        label.prepend(input);
        $('quick').append(label);
      };
      swatch('color',layer.name);
      if (layer.secondary_color) swatch('secondary_color',layer.name + ' accent');
    }
  }
  $('solid').onclick = () => $('flatColor').click();
  $('flatColor').onchange = () => {
    const color = $('flatColor').value;
    queue(async () => {
      if (state.preset.id !== 'solid-clean-white') {
        if (!canLeave()) return;
        if (state.mode === 'mapper') await api.exitMapper();
        state = (await api.activatePreset('solid-clean-white')).state;
      }
      await api.patchLayer(state.preset.layers[0].id,{color});
      await refresh();
    });
  };
  for (const [id,key,display,scale,suffix] of [['bright','master_brightness','percent',100,'%'],['gamma','gamma','curve',1,'']]) {
    $(id).oninput = () => $(display).textContent = $(id).value+suffix;
    $(id).onchange = () => {
      const value = Number($(id).value)/scale;
      queue(async () => {
        const result = await api.patchEngine({[key]:value});
        state.preset = result.state.preset;
        state.dirty = result.state.dirty;
        markDirty();
      });
    };
  }
  $('off').onclick = () => change(() => api.patchEngine({blackout:!state.blackout}));
  $('extra').onclick = () => {
    $('menu').hidden = !$('menu').hidden;
    $('extra').setAttribute('aria-expanded',String(!$('menu').hidden));
  };
  document.addEventListener('click', e => {
    if (e.target !== $('extra') && !$('menu').hidden) $('extra').click();
  });
  $('save').onclick = () => queue(async () => {
    await api.savePreset(state.preset.id);
    await refresh();
    message('Scene saved');
  });
  $('copy').onclick = () => queue(async () => {
    const name = prompt('Name your new scene', state.preset.name+' Copy')?.trim();
    if (!name) return;
    const slug = name.toLowerCase().replace(/[^a-z0-9]+/g,'-').slice(0,48).replace(/^-|-$/g,'') || 'scene';
    let id = slug, n = 2;
    while (group(id) !== 'mine' || state.presets.some(p => p.id === id)) id = slug+'-'+n++;
    await api.duplicatePreset(state.preset.id,{new_id:id,new_name:name,overwrite:false,activate:true});
    await refresh();
    $('locate').click();
    message('Saved in My scenes');
  });
  $('delete').onclick = () => queue(async () => {
    const current = state.preset;
    const next = state.presets.find(p => p.id !== current.id);
    if (!next) return message('Keep at least one scene.');
    if (!confirm('Delete ' + current.name + ' and any unsaved edits from this library?')) return;
    await api.activatePreset(next.id);
    await api.deletePreset(current.id);
    await refresh();
  });
  $('exportBtn').onclick = () => {
    const link = make('a');
    link.download = state.preset.id+'.json';
    link.href = URL.createObjectURL(new Blob([JSON.stringify(state.preset,null,2)],{type:'application/json'}));
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href),60000);
  };
  $('importBtn').onclick = () => $('file').click();
  $('file').onchange = () => {
    const file = $('file').files[0];
    $('file').value = '';
    if (!file) return;
    queue(async () => {
      if (!canLeave()) return;
      await api.importPreset(JSON.parse(await file.text()),{overwrite:false,activate:true});
      await refresh();
      $('locate').click();
    });
  };
  const probe = payload => {
    if (state.blackout) return message('Turn the lights on before testing.');
    change(() => api.probeMapper(payload));
  };
  const exit = () => change(() => api.exitMapper());
  const mapper = createMapperPanel($('mapper'), {
    onProbe: probe, onExitMapper: exit,
    onSaveTopology: topo => change(() => api.saveTopology(topo,true)), onError:message
  });
  $('resume').onclick = exit;
  $('test').onclick = () => probe({mode:'blocks',block_size:ledsPerFan(state.topology)});
  $('refresh').onclick = () => queue(refresh);
  function setup() {
    const t = state.topology;
    const groups = new Set(t.rings.map(r => r.group)).size;
    $('mapping').textContent = t.controller_name+' · Zone '+t.zone_index+' · '+t.total_leds+' header addresses · '+groups+' logical groups';
    $('groups').value = groups;
    $('test').disabled = !state.sdk.connected || !state.sdk.controller_name;
    const options = [];
    for (const c of state.sdk.controllers || []) {
      for (const z of c.zones || []) {
        if (!z.leds_count) continue;
        const match = c.name === t.controller_name && z.index === t.zone_index;
        options.push(new Option(c.name+' / '+z.name+' ('+z.leds_count+')',
          JSON.stringify([c.name,z.index,z.leds_count]),match,match));
      }
    }
    if (!options.some(o => o.defaultSelected)) options.unshift(new Option(t.controller_name === 'Unconfigured' ? 'Select a header' : 'Current header',
      JSON.stringify([t.controller_name,t.zone_index,t.total_leds]),true,true));
    $('headers').replaceChildren(...options);
    mapper.render(state);
  }
  $('apply').onclick = () => {
    const [controller_name,zone_index,total_leds] = JSON.parse($('headers').value);
    if (controller_name === 'Unconfigured') return message('Select a detected OpenRGB header first.');
    const fan_count = Number($('groups').value);
    if (!Number.isInteger(fan_count) || fan_count < 1 || fan_count > 8 || fan_count*24 > total_leds)
      return message('Choose a group count that fits the selected header.');
    if (confirm('Replace your saved map and reset ring offsets for ' + fan_count + ' groups?'))
      change(() => requestJson('/api/v1/topology/halo2',{method:'POST',body:{controller_name,zone_index,total_leds,fan_count,persist:true}}));
  };

  function render(data) {
    state = data;
    const p = data.preset;
    $('name').textContent = p.name;
    $('group').textContent = labels[group(p.id)].toUpperCase();
    $('switch').textContent = 'Use shared version';
    $('current').textContent = p.name + ' · ' + p.description;
    $('bright').value = Math.round(data.master_brightness*100);
    $('gamma').value = data.gamma;
    $('bright').oninput();
    $('gamma').oninput();
    markDirty();
    previewSetup();
    library();
    audioBars();
    quickColors();
    layers.render(state);
    syncBands();
    setup();
    telemetry(data.telemetry);
    for (const id of ['bright','source','response','solid','apply']) $(id).disabled = false;
    $('solid').disabled = !state.presets.some(p => p.id === 'solid-clean-white');
    $('off').disabled = false;
    $('copy').disabled = false;
    $('extra').disabled = false;
  }
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('menu').hidden) $('extra').click();
    if (e.ctrlKey && e.key.toLowerCase() === 's') {e.preventDefault(); $('save').click(); return;}
    if (e.target.closest('input,select,textarea,button') || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key.toLowerCase() === 'b' && !e.repeat) $('off').click();
    if (e.key === '/') {e.preventDefault(); show('library'); $('search').focus();}
  });
  let pending = false;
  const socket = new TelemetrySocket({
    onTelemetry(t) {
      if (!state) return;
      if (t.preset_id !== state.preset.id && !pending) {
        pending = true;
        queue(refresh).finally(() => pending = false);
      }
      telemetry(t);
    },
    onStatus(status) {
      connected = status === 'connected';
      if (connected) {if (state) queue(refresh); queue(sources);}
      else { $('live').textContent = 'Reconnecting…'; $('live').classList.remove('ok'); $('fps').textContent = ''; }
    }
  });
  for (const id of ['off','copy','extra','bright','source','response','solid','test','apply']) $(id).disabled = true;
  if (navigator.userAgent.includes('RingSynthStudio')) $('quitNote').hidden = false;
  queue(refresh);
  socket.start();
  window.addEventListener('pagehide', () => socket.stop());
})();
