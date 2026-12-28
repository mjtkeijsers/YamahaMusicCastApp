'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(storage=new Map(), unavailable=false) {
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function initDashboardSections()'),source.indexOf('initDashboardSections();')+('initDashboardSections();'.length));
    const sections=['presetsContent','radioFavouritesContent','playersContent','groupContent'].map(id=>{
        const attributes={'aria-controls':id,'aria-expanded':String(id!=='groupContent')};
        const action={hidden:false}, content={hidden:id==='groupContent'}, listeners={};
        const button={getAttribute:key=>attributes[key],setAttribute:(key,value)=>{attributes[key]=value},
            closest:()=>({querySelectorAll:()=>[action]}),addEventListener:(event,fn)=>{listeners[event]=fn}};
        return {id,button,content,action,attributes,click:()=>listeners.click()};
    });
    const recent={id:'recentStations',open:true,addEventListener(event,fn){this[event]=fn;}};
    const context=vm.createContext({
        document:{querySelectorAll:()=>sections.map(s=>s.button),
            getElementById:id=>id===recent.id?recent:sections.find(s=>s.id===id).content},
        localStorage:{getItem:key=>{if(unavailable)throw Error('blocked');return storage.get(key)},
            setItem:(key,value)=>{if(unavailable)throw Error('blocked');storage.set(key,value)}}
    });
    vm.runInContext(code,context);
    return {sections,recent,storage};
}

test('section defaults, independent toggles, action visibility and accessible state',()=>{
    const {sections}=setup();
    const [presets,radio,players,group]=sections;
    assert.equal(group.content.hidden,true);
    assert.equal(group.attributes['aria-expanded'],'false');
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
    group.click();
    assert.equal(group.content.hidden,false);
});

test('restore each browser preference, including independently collapsed recent stations',()=>{
    const first=setup();
    first.sections[1].click();
    first.sections[3].click();
    first.recent.open=false;
    first.recent.toggle();
    const second=setup(first.storage);
    assert.equal(second.sections[1].content.hidden,true);
    assert.equal(second.sections[3].content.hidden,false);
    assert.equal(second.recent.open,false);
    const otherBrowser=setup();
    assert.equal(otherBrowser.sections[1].content.hidden,false);
    assert.equal(otherBrowser.sections[3].content.hidden,true);
    assert.equal(otherBrowser.recent.open,true);
});

test('blocked or malformed local storage never prevents toggling',()=>{
    const blocked=setup(new Map(),true);
    blocked.sections[0].click();
    assert.equal(blocked.sections[0].content.hidden,true);
    const invalid=setup(new Map([['home-audio-section-groupContent','invalid']]));
    assert.equal(invalid.sections[3].content.hidden,true);
});

test('all dashboard headings share a leading chevron and group card is content only',()=>{
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    const buttons=[...html.matchAll(/<button class="section-toggle"[^>]*>(.*?)<\/button>/g)];
    assert.equal(buttons.length,4);
    for(const [,body] of buttons)
        assert.match(body,/^<span class="section-chevron" aria-hidden="true"><\/span><span class="section-title"/);
    assert.match(html,/<div id="groupContent" class="section-content group-panel" hidden>/);
    assert.doesNotMatch(html,/<section class="group-panel/);
    assert.match(html,/<button id="settingsOpen" class="settings-toggle" type="button" aria-haspopup="dialog" aria-controls="settings"><svg class="settings-gear" aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" stroke="currentColor"[^>]*><path[^>]+\/><circle[^>]+\/><\/svg>/);
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    assert.match(css,/\.heading \.settings-gear\s*\{[^}]*width:20px;height:20px;[^}]*color:var\(--green\)/);
    assert.match(css,/\.section-chevron, \.radio-recent summary::before\s*\{/);
    assert.equal((html.match(/class="[^"]*\bdashboard-card\b[^"]*"/g)||[]).length,6);
    assert.match(css,/\.dashboard-card\s*\{[^}]*border:0;background:none;padding:0/);
    assert.match(css,/\.dashboard-card:has\(> \.section-content\[hidden\]\),\s*\.radio-recent\.dashboard-card:not\(\[open\]\),\s*header\.settings-section\.dashboard-card\s*\{[^}]*linear-gradient/);
    assert.match(css,/\.dashboard-card > \.section-content\.group-panel\s*\{[^}]*border:0;background:none;padding:0/);
});

test('six slots and one-source preset state, with exclusive room membership',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('const presetSlots='),source.indexOf('function renderListeningPresets()'));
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
    const transport=source.slice(source.indexOf('function renderTransport('),source.indexOf('async function sendPlayback('));
    const received=[], elements={};
    const context=vm.createContext({
        state:{devices:[{ip:'a',online:true,status:{power:'standby',input:'spotify'}}],dashboard_context:'resume-id'},
        action:data=>received.push(JSON.parse(JSON.stringify(data))),
        nowPlaying:{ip:'a',input:'spotify',playback:'play',attribute:29}, playbackSending:false,
        $:id=>elements[id]??=( {setAttribute(){}} ),t:key=>key,
    });
    vm.runInContext(helpers+'\n'+transport,context);
    vm.runInContext("renderTransport(state.devices[0])",context);
    assert.equal(elements.transport.hidden,false);
    for(const id of ['previousTrack','nextTrack','playPause'])assert.equal(elements[id].disabled,true);
    assert.deepEqual(received,[]);
    vm.runInContext("dashboardPower('rendered-resume-id')",context);
    assert.deepEqual(received,[{action:'dashboard_power',dashboard_context:'rendered-resume-id'}]);
});
