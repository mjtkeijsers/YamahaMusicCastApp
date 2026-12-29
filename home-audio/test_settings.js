'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');

function setup(){
    const nodes={},calls=[],edits=[];
    function el(tag='',className='',textContent=''){
        return {tag,className,textContent,dataset:{},children:[],value:'',checked:false,hidden:false,
            setAttribute(k,v){this[k]=v},removeAttribute(k){delete this[k]},append(...children){this.children.push(...children)},
            replaceChildren(){this.children=[]},showModal(){this.open=true},close(){this.open=false},
            querySelectorAll(tag){return this.children.flatMap(n=>[...(n.tag===tag?[n]:[]),...(n.querySelectorAll?.(tag)||[])])}};
    }
    const $=id=>nodes[id]??=el();
    const state={devices:[{ip:'192.168.99.1',name:'Living',model:'R-N602',device_id:'id-a'}],
        main:'192.168.99.1',satellite:'',show_vinyl:true,settings_context:'observed',
        presets:[{id:'preset_1',name:'Radio',icon:'radio'}]};
    const context=vm.createContext({
        $,el,state,document:{activeElement:null},refresh:async()=>{},language:'nl',busy:false,device:ip=>state.devices.find(d=>d.ip===ip),
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        btn:(label,cls,onclick)=>Object.assign(el('button',cls,label),{onclick}),
        presetSlots:Array.from({length:6},(_,i)=>'preset_'+(i+1)),presetIcons:{radio:'≋'},
        options:(n,values,value,label)=>{n.options=[[ '',label],...values];n.value=value||''},
        renderVinylArtSettings(){},renderSpeakerNames(){},collectSpeakerNames:()=>({}),
        activeRoomDragCancel:null,editPreset:id=>edits.push(id),render(){},confirm:()=>true,
        action:async(data,...args)=>{calls.push(JSON.parse(JSON.stringify({data,args})));return true}
    });
    const chunks=[
        source.slice(source.indexOf('function renderPresetSlotRows('),source.indexOf('function editPreset(')),
        source.slice(source.indexOf('let settingsBeforePreset='),source.indexOf("$('cancelPreset').onclick")),
        source.slice(source.indexOf('let settingsObserved='),source.indexOf("$('refresh').onclick"))
    ];
    vm.runInContext(chunks.join('\n'),context);
    return {context,state,$,calls,edits};
}

test('Settings has focused sections, About, six preset slots and empty-list guidance',()=>{
    for(const id of ['appearanceTitle','roomsSettingsTitle','vinylSettingsTitle','presetsSettingsTitle','aboutTitle']){
        assert.match(html,new RegExp('aria-labelledby="'+id+'"'));
    }
    assert.match(html,/id="settingsPresetSlots"/);
    assert.match(source,/empty-setup[\s\S]{0,300}Instellingen openen/);
    const app=setup();
    app.context.openSettings();
    assert.equal(app.$('settingsPresetSlots').children.length,6);
    assert.match(app.$('settingsPresetSlots').children[0].children[0].textContent,/Radio/);
    assert.match(app.$('settingsPresetSlots').children[5].children[0].textContent,/6/);
    app.state.devices=[];
    app.state.main='';
    app.context.settings();
    assert.doesNotMatch(html,/id="(?:importYamahaNames|syncYamaha)"/);
});

test('preset editor round trip keeps unsaved room and Vinyl settings',()=>{
    const app=setup();
    app.context.openSettings();
    app.$('nameFields').querySelectorAll('input')[0].value='Unsaved alias';
    app.$('showVinyl').checked=false;
    app.$('settingsPresetSlots').children[0].children[0].onclick();
    assert.deepEqual(app.edits,['preset_1']);
    assert.equal(app.$('presetEditor').open,true);
    app.context.returnToSettings();
    assert.equal(app.$('settings').open,true);
    assert.equal(app.$('nameFields').querySelectorAll('input')[0].value,'Unsaved alias');
    assert.equal(app.$('showVinyl').checked,false);
});

test('fixed action bars stay outside both independently scrollable dialog bodies',()=>{
    for(const [dialog,body,cancel,save] of [
        ['settings','settingsScroll','cancelSettings','save'],
        ['presetEditor','presetEditorScroll','cancelPreset','savePreset']
    ]){
        const markup=html.slice(html.indexOf('<dialog id="'+dialog+'"'),html.indexOf('</dialog>',html.indexOf('<dialog id="'+dialog+'"')));
        assert.match(markup,new RegExp('class="dialog-scroll" id="'+body+'"'));
        assert.match(markup,new RegExp('</div>\\s*<div class="dialog-actions">[\\s\\S]*id="'+cancel+'"[\\s\\S]*id="'+save+'"'));
    }
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    assert.match(css,/\.dialog-scroll\s*\{[^}]*overflow:auto/);
    assert.match(css,/\.dialog-actions\s*\{[^}]*background:var\(--panel\)/);
    const app=setup();
    app.context.openSettings();
    app.$('nameFields').querySelectorAll('input')[0].value='Unsaved';
    app.$('cancelSettings').onclick();
    app.context.openSettings();
    assert.equal(app.$('nameFields').querySelectorAll('input')[0].value,'Living');
    assert.equal(app.calls.length,0);
});

test('rediscovery retains draft by physical identity, refreshed context is sent with save',async()=>{
    const app=setup();
    app.context.openSettings();
    app.$('nameFields').querySelectorAll('input')[0].value='Alias';
    const draft=app.context.captureSettingsDraft();
    app.state.devices[0].ip='192.168.99.9';
    app.state.devices.push({ip:'192.168.99.2',name:'New',model:'YAS-306',device_id:'id-b'});
    app.state.main='192.168.99.9';
    app.state.settings_context='fresh';
    app.context.settings(draft);
    assert.deepEqual(app.$('nameFields').querySelectorAll('input').map(n=>n.value),['Alias','New']);
    assert.equal(app.$('mainRole').value,'192.168.99.9');
    app.$('satRole').value='192.168.99.9';
    app.context.updateSettingsEligibility();
    assert.equal(app.$('save').disabled,true);
    app.$('satRole').value='192.168.99.2';
    app.context.updateSettingsEligibility();
    assert.equal(app.$('save').disabled,false);
    await app.$('save').onclick();
    assert.equal(app.calls[0].data.settings_context,'fresh');
    assert.deepEqual(app.calls[0].data.name_edits,{'192.168.99.9':{identity:'id-a',original:'Living',name:'Alias'}});
});


test('late name reads preserve a focused field and deliberate edits; only edited names are submitted',async()=>{
    const app=setup();
    app.state.devices.push({ip:'192.168.99.2',name:'Office',device_id:'id-b'});
    app.context.openSettings();
    const [first,second]=app.$('nameFields').querySelectorAll('input');
    app.context.document.activeElement=first;
    app.state.devices[0].name='External living';
    app.state.devices[1].name='External office';
    app.context.reconcileSettingsNames();
    assert.equal(first.value,'Living');
    assert.equal(second.value,'External office');
    app.context.document.activeElement=null;
    first.onblur();
    assert.equal(first.value,'External living');
    first.value='Edited living';
    app.state.devices[0].name='Other external';
    app.context.reconcileSettingsNames();
    assert.equal(first.value,'Edited living');
    await app.$('save').onclick();
    assert.deepEqual(app.calls[0].data.name_edits,{'192.168.99.1':{
        identity:'id-a',original:'External living',name:'Edited living'
    }});
});

test('confirmed partial save clears only the confirmed draft, failed player remains marked',async()=>{
    const app=setup();
    app.state.devices.push({ip:'192.168.99.2',name:'Office',device_id:'id-b'});
    app.context.openSettings();
    const [first,second]=app.$('nameFields').querySelectorAll('input');
    first.value='New living';second.value='New office';
    app.context.markNameFailure('192.168.99.2');
    app.state.devices[0].name='New living';
    app.context.reconcileSettingsNames();
    assert.equal(first.dataset.original,'New living');
    assert.equal(second.value,'New office');
    assert.equal(second['aria-invalid'],'true');
    await app.$('save').onclick();
    assert.deepEqual(app.calls[0].data.name_edits,{'192.168.99.2':{
        identity:'id-b',original:'Office',name:'New office'
    }});
});
