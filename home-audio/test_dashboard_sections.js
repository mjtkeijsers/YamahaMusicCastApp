'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(storage=new Map(), unavailable=false) {
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function initDashboardSections()'),source.indexOf('initDashboardSections();')+('initDashboardSections();'.length));
    const sections=['presetsContent','radioFavouritesContent','playersContent'].map(id=>{
        const attributes={'aria-controls':id,'aria-expanded':'true'};
        const action={hidden:false}, content={hidden:false}, listeners={};
        const button={getAttribute:key=>attributes[key],setAttribute:(key,value)=>{attributes[key]=value},
            closest:()=>({querySelectorAll:()=>[action]}),addEventListener:(event,fn)=>{listeners[event]=fn}};
        return {id,button,content,action,attributes,click:()=>listeners.click()};
    });
    const recent={id:'recentStations',open:true,addEventListener(event,fn){this[event]=fn;}};
    const context=vm.createContext({
        document:{querySelectorAll:()=>sections.map(s=>s.button),
            getElementById:id=>id===recent.id?recent:sections.find(s=>s.id===id).content},
        uiStorage:{getItem:key=>{if(unavailable)throw Error('blocked');return storage.get(key)},
            setItem:(key,value)=>{if(unavailable)throw Error('blocked');storage.set(key,value)}}
    });
    vm.runInContext(code,context);
    return {sections,recent,storage};
}

test('section defaults, independent toggles, action visibility and accessible state',()=>{
    const {sections}=setup();
    const [presets,radio,players]=sections;
    assert.equal(presets.content.hidden,false);
    presets.click();
    assert.equal(presets.attributes['aria-expanded'],'false');
    assert.equal(presets.content.hidden,true);
    assert.equal(presets.action.hidden,true);
    assert.equal(radio.content.hidden,false);
    assert.equal(players.content.hidden,false);
    presets.click();
    assert.equal(presets.content.hidden,false);
    assert.equal(presets.action.hidden,false);
    players.click();
    assert.equal(players.content.hidden,true);
});

test('restore each browser preference, including independently collapsed recent stations',()=>{
    const first=setup();
    first.sections[1].click();
    first.sections[2].click();
    first.recent.open=false;
    first.recent.toggle();
    const second=setup(first.storage);
    assert.equal(second.sections[1].content.hidden,true);
    assert.equal(second.sections[2].content.hidden,true);
    assert.equal(second.recent.open,false);
    const otherBrowser=setup();
    assert.equal(otherBrowser.sections[1].content.hidden,false);
    assert.equal(otherBrowser.sections[2].content.hidden,false);
    assert.equal(otherBrowser.recent.open,true);
});

test('blocked or malformed local storage never prevents toggling',()=>{
    const blocked=setup(new Map(),true);
    blocked.sections[0].click();
    assert.equal(blocked.sections[0].content.hidden,true);
    const invalid=setup(new Map([['home-audio-section-playersContent','invalid']]));
    assert.equal(invalid.sections[2].content.hidden,false);
});

test('remaining dashboard headings share a chevron, legacy grouping is absent, Settings is last',()=>{
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    const buttons=[...html.matchAll(/<button class="section-toggle"[^>]*>(.*?)<\/button>/g)];
    assert.equal(buttons.length,3);
    for(const [,body] of buttons)
        assert.match(body,/^<span class="section-chevron" aria-hidden="true"><\/span><span class="section-title"/);
    assert.doesNotMatch(html,/id="(?:groupContent|alloff|group|unlink|members)"/);
    assert.ok(html.indexOf('id="settingsOpen"')>html.indexOf('id="playersContent"'));
    assert.match(html,/<button id="settingsOpen" class="settings-toggle" type="button" aria-haspopup="dialog" aria-controls="settings"><svg class="settings-gear" aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" stroke="currentColor"[^>]*><path[^>]+\/><circle[^>]+\/><\/svg>/);
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    assert.match(css,/\.heading \.settings-gear\s*\{[^}]*width:20px;height:20px;[^}]*color:#deb263/);
    assert.match(css,/\.section-chevron, \.radio-recent summary::before\s*\{/);
    assert.equal((html.match(/class="[^"]*\bdashboard-card\b[^"]*"/g)||[]).length,5);
    assert.match(css,/\.dashboard-card\s*\{[^}]*border:0;background:none;padding:0/);
    assert.match(css,/\.dashboard-card:has\(> \.section-content\[hidden\]\),\s*\.radio-recent\.dashboard-card:not\(\[open\]\),\s*header\.settings-section\.dashboard-card\s*\{[^}]*linear-gradient/);

});

test('six slots and one-source preset state, with exclusive room membership',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('const presetSlots='),source.indexOf('function renderListeningPresets('));
    const a={ip:'a',device_id:'1',name:'Living room',online:true,
        status:{power:'on',input:'net_radio'},dist:{role:'server',group_id:'group',client_list:['b']}};
    const b={ip:'b',device_id:'2',name:'Dining room',online:true,
        status:{power:'on',input:'mc_link'},dist:{role:'client',group_id:'group'}};
    const c={ip:'c',device_id:'3',name:'Office',online:true,
        status:{power:'standby',input:'spotify'},dist:{role:'none'}};
    const context=vm.createContext({state:{devices:[a,b,c]},title:s=>s,t:s=>s});
    vm.runInContext(code,context);
    assert.deepEqual(Array.from(vm.runInContext('presetSlots',context)),
        ['preset_1','preset_2','preset_3','preset_4','preset_5','preset_6']);
    const preset={rooms:[{device_id:'1',source:'net_radio'},{device_id:'2',source:''}]};
    context.preset=preset;
    const active=()=>vm.runInContext('presetActive(preset)',context);
    assert.equal(active(),true);
    assert.equal(vm.runInContext('presetDescription(preset)',context),'net_radio · Living room · Dining room');
    c.status.power='on';
    assert.equal(active(),false);
    c.status.power='standby';
    b.dist.group_id='other';
    assert.equal(active(),false);
    preset.rooms.pop();
    a.dist.role='none';b.status.power='standby';
    assert.equal(active(),true);
    preset.rooms=[];
    assert.equal(active(),false);
    assert.equal(vm.runInContext('presetDescription(preset)',context),'Preset opnieuw configureren');
    preset.rooms=[{device_id:'1',source:''}];
    assert.equal(active(),false);
    assert.equal(vm.runInContext('presetDescription(preset)',context),'Preset opnieuw configureren');
});

test('a single verified selection is highlighted, preferring the last successful choice',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('const presetSlots='),source.indexOf('function renderListeningPresets('));
    const a={ip:'a',device_id:'1',online:true,status:{power:'on',input:'net_radio'},dist:{role:'server',group_id:'group',client_list:['b']}};
    const b={ip:'b',device_id:'2',online:true,status:{power:'on',input:'mc_link'},dist:{role:'client',group_id:'group'}};
    const rooms=[{device_id:'1',source:'net_radio'},{device_id:'2',source:''}];
    const state={devices:[a,b],presets:[{id:'preset_1',rooms},{id:'preset_2',rooms}],group_shortcuts:{whole:{active:true}}};
    const storage=new Map(),context=vm.createContext({state,uiStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)}});
    vm.runInContext(code,context);
    assert.equal(context.activePresetTile(),null);
    context.rememberPresetChoice('preset_2');
    assert.equal(context.activePresetTile(),'preset_2');
    context.rememberPresetChoice('whole');
    assert.equal(context.activePresetTile(),'whole');
    state.dashboard_recovery_required=true;
    assert.equal(context.activePresetTile(),null);
    state.dashboard_recovery_required=false;state.group_shortcuts={};b.status.power='standby';
    assert.equal(context.activePresetTile(),null);
    assert.equal(context.presetIconURL('tv'),'/preset-icons/tv.png');
    assert.equal(context.presetIconURL('../config.json'),'/preset-icons/music.png');
});

test('saved presets precede fixed tiles and the editor omits legacy playback switches',()=>{
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.ok(html.indexOf('id="customPresets"')<html.indexOf('id="vinyl"'));
    assert.doesNotMatch(html,/id="presetMode"|id="presetExclusive"/);
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    assert.match(css,/\.preset-grid, \.mood-grid\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/);
    assert.match(css,/\.preset-grid \.preset small, \.mood-grid \.preset small\s*\{[^}]*text-overflow: ellipsis/);
});

test('power commands carry the observed server context, volume commands do not',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function cmd('),source.indexOf('function options('));
    const received=[];
    const context=vm.createContext({state:{power_context:'snapshot-id'}, action:data=>received.push(JSON.parse(JSON.stringify(data)))});
    vm.runInContext(code,context);
    vm.runInContext("cmd('room','power','on'); cmd('room','volume',40); cmd('room','power','standby','rendered-id')",context);
    assert.deepEqual(received,[
        {action:'device',ip:'room',kind:'power',value:'on',power_context:'snapshot-id'},
        {action:'device',ip:'room',kind:'volume',value:40},
        {action:'device',ip:'room',kind:'power',value:'standby',power_context:'rendered-id'},
    ]);
});

test('dashboard power is explicit and distinct from room power; standby transport is inert',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const helpers=source.slice(source.indexOf('function allStandby('),source.indexOf('function options('));
    const transport=source.slice(source.indexOf('function mediaLeader('),source.indexOf('async function sendPlayback('));
    const received=[], elements={};
    const context=vm.createContext({
        state:{devices:[{ip:'a',online:true,status:{power:'standby',input:'spotify'}}],dashboard_context:'resume-id'},
        action:(...args)=>received.push(JSON.parse(JSON.stringify(args))),
        nowPlaying:{ip:'a',input:'spotify',playback:'play',attribute:29}, playbackSending:false,
        $:id=>elements[id]??=( {setAttribute(){}} ),t:key=>key,
    });
    vm.runInContext(helpers+'\n'+transport,context);
    vm.runInContext("renderTransport(state.devices[0])",context);
    assert.equal(elements.transport.hidden,false);
    for(const id of ['previousTrack','nextTrack','playPause'])assert.equal(elements[id].disabled,true);
    assert.deepEqual(received,[]);
    vm.runInContext("dashboardPower('rendered-resume-id')",context);
    assert.deepEqual(received,[[{action:'dashboard_power',dashboard_context:'rendered-resume-id'},'/api/action','Luisterselectie hervatten…']]);
});

test('Now Playing power remains an explicit all-off recovery control for multiple active scopes',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const helpers=source.slice(source.indexOf('function allStandby('),source.indexOf('function options('));
    const received=[], attributes={};
    const button={classList:{toggle(){}},setAttribute:(key,value)=>attributes[key]=value};
    const state={
        devices:[{online:true,status:{power:'on'}},{online:true,status:{power:'on'}}],
        dashboard_context:'all-off-observed',dashboard_power_available:true,source_menus:null
    };
    const context=vm.createContext({state,$:()=>button,t:key=>key,action:(...args)=>received.push(JSON.parse(JSON.stringify(args)))});
    vm.runInContext(helpers,context);
    context.renderDashboardPower(true);
    assert.equal(button.disabled,false);
    assert.equal(attributes['aria-label'],'Alles uit');
    state.dashboard_context='new-observation';
    button.onclick();
    assert.deepEqual(received,[[{action:'dashboard_power',dashboard_context:'all-off-observed'},'/api/action','Alle mediaspelers uitschakelen…']]);
    for(const device of state.devices) device.status.power='standby';
    state.dashboard_power_available=false;
    context.renderDashboardPower(false);
    assert.equal(button.disabled,true);
    assert.equal(attributes['aria-label'],'Luisterselectie hervatten');
});

test('Whole House and Resync send only server-selected leader, source and rendered context',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function renderGroupShortcuts('),source.indexOf('function render(){'));
    const devices=[{ip:'main',status:{input:'phono'}},{ip:'leader',status:{input:'spotify'}}];
    const elements={},calls=[];
    const context=vm.createContext({
        state:{devices,power_context:'observed-group',group_shortcuts:{
            active_leader:'leader',whole:{leader:'leader',source:'spotify',active:false},
            resync:{leader:'leader',source:'spotify',active:true}
        }},
        device:ip=>devices.find(d=>d.ip===ip),title:s=>s,activePresetTile:()=>null,
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        $:id=>elements[id]??={classList:{toggle(){}},setAttribute(){}},
        action:(...args)=>calls.push(JSON.parse(JSON.stringify(args)))
    });
    vm.runInContext(code,context);
    context.renderGroupShortcuts();
    assert.equal(elements.wholeSubtitle.textContent,'Alle spelers, spotify');
    assert.equal(elements.whole.disabled,false);
    assert.equal(elements.repair.disabled,false);
    context.state.power_context='newer-topology';
    elements.whole.onclick();
    elements.repair.onclick();
    assert.deepEqual(calls,[
        [{action:'whole',leader:'leader',source:'spotify',power_context:'observed-group'},'/api/action','Preset Hele huis activeren…'],
        [{action:'resync',leader:'leader',source:'spotify',power_context:'observed-group'},'/api/action','Synchronisatie herstellen…']
    ]);
    context.state.group_shortcuts={active_leader:null,whole:null,resync:null};
    context.renderGroupShortcuts();
    assert.equal(elements.wholeSubtitle.textContent,'Alle spelers');
    assert.equal(elements.whole.disabled,true);
    assert.equal(elements.repair.disabled,true);
    elements.whole.onclick();
    assert.equal(calls.length,2);
});

test('presets include their actual names in operation progress and leave no All off or manual-group listeners',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function renderListeningPresets('),source.indexOf('let editingPreset='));
    const calls=[],children=[];
    const special=id=>({closest:()=>({dataset:{presetTile:id}})});
    const nodes={vinyl:special('vinyl'),whole:special('whole'),repair:special('repair'),
        customPresets:{replaceChildren(...nodes){children.splice(0,children.length,...nodes)}}};
    const context=vm.createContext({
        state:{presets:[{id:'preset_1',name:'Morning, CD',icon:'music',rooms:[{device_id:'1',source:'cd'}]}]},
        presetEditing:false,presetGesture:null,presetSpecials:{},loadPresetOrder:()=>[],
        visiblePresetOrder:(_,ids)=>['preset_1','whole','repair'].filter(id=>ids.includes(id)),
        presetSlots:['preset_1'],activePresetTile:()=>null,presetDevice:()=>({online:true}),presetDescription:()=>'CD',presetArtwork:()=>({}),
        btn:(text,cls,onclick)=>({onclick,setAttribute(){},append(){}}),
        el:()=>({dataset:{},children:[],append(...items){this.children.push(...items)}}),$:id=>nodes[id],
        t:(key,params)=>key.replace('{name}',params.name),
        action:(...args)=>calls.push(JSON.parse(JSON.stringify(args)))
    });
    vm.runInContext(code,context);
    context.renderListeningPresets();
    children[0].children[0].onclick();
    assert.deepEqual(calls,[[{action:'activate_preset',id:'preset_1'},'/api/action','Preset Morning, CD activeren…']]);
    assert.doesNotMatch(source,/\$\('(group|unlink|alloff|members|leader)'\)/);
    const markup=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.doesNotMatch(markup,/id="(groupContent|alloff)"/);
    assert.ok(markup.indexOf('id="customPresets"')<markup.indexOf('id="vinyl"'));
    assert.ok(markup.indexOf('id="vinyl"')<markup.indexOf('id="whole"'));
    assert.ok(markup.indexOf('id="whole"')<markup.indexOf('id="repair"'));
});

test('inconsistent topology keeps All off enabled even if every player reports standby',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const helpers=source.slice(source.indexOf('function allStandby('),source.indexOf('function options('));
    const received=[], attributes={};
    const button={classList:{toggle(){}},setAttribute:(key,value)=>attributes[key]=value};
    const state={
        devices:[{online:true,status:{power:'standby'}}],
        dashboard_context:'recovery-observed',dashboard_power_available:true,dashboard_recovery_required:true
    };
    const context=vm.createContext({state,$:()=>button,t:key=>key,action:(...args)=>received.push(JSON.parse(JSON.stringify(args)))});
    vm.runInContext(helpers,context);
    context.renderDashboardPower(false);
    assert.equal(button.disabled,false);
    assert.equal(attributes['aria-label'],'Alles uit');
    button.onclick();
    assert.deepEqual(received,[[{action:'dashboard_power',dashboard_context:'recovery-observed'},'/api/action','Alle mediaspelers uitschakelen…']]);
});
