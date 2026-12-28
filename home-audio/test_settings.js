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
            setAttribute(){},append(...children){this.children.push(...children)},
            replaceChildren(){this.children=[]},showModal(){this.open=true},close(){this.open=false},
            querySelectorAll(tag){return this.children.flatMap(n=>[...(n.tag===tag?[n]:[]),...(n.querySelectorAll?.(tag)||[])])}};
    }
    const $=id=>nodes[id]??=el();
    const state={devices:[{ip:'192.168.99.1',name:'Living',model:'R-N602',device_id:'id-a'}],
        main:'192.168.99.1',satellite:'',show_vinyl:true,settings_context:'observed',
        presets:[{id:'preset_1',name:'Radio',icon:'radio'}]};
    const context=vm.createContext({
        $,el,state,language:'nl',busy:false,device:ip=>state.devices.find(d=>d.ip===ip),
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        btn:(label,cls,onclick)=>Object.assign(el('button',cls,label),{onclick}),
        presetSlots:Array.from({length:6},(_,i)=>'preset_'+(i+1)),presetIcons:{radio:'≋'},
        options:(n,values,value,label)=>{n.options=[[ '',label],...values];n.value=value||''},
        renderVinylArtSettings(){},renderSpeakerNames(){},collectSpeakerNames:()=>({}),
        showPresetSlots(){},editPreset:id=>edits.push(id),render(){},confirm:()=>true,
        action:async(data,...args)=>{calls.push(JSON.parse(JSON.stringify({data,args})));return true}
    });
    const chunks=[
        source.slice(source.indexOf('function renderPresetSlotRows('),source.indexOf('function showPresetSlots(')),
        source.slice(source.indexOf('let settingsBeforePreset='),source.indexOf("$('cancelPreset').onclick")),
        source.slice(source.indexOf('let settingsObserved='),source.indexOf("$('refresh').onclick"))
    ];
    vm.runInContext(chunks.join('\n'),context);
    return {context,state,$,calls,edits};
}

test('Settings has four focused sections, six preset slots and empty-list guidance',()=>{
    for(const id of ['appearanceTitle','roomsSettingsTitle','vinylSettingsTitle','presetsSettingsTitle']){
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
    assert.equal(app.$('importYamahaNames').disabled,true);
    assert.equal(app.$('syncYamaha').disabled,true);
});

test('preset editor round trip keeps unsaved room and Vinyl settings',()=>{
    const app=setup();
    app.context.openSettings();
    app.$('nameFields').querySelectorAll('input')[0].value='Unsaved alias';
    app.$('showVinyl').checked=false;
    app.$('syncYamaha').checked=true;
    app.$('settingsPresetSlots').children[0].children[0].onclick();
    assert.deepEqual(app.edits,['preset_1']);
    assert.equal(app.$('presetEditor').open,true);
    app.context.returnToSettings();
    assert.equal(app.$('settings').open,true);
    assert.equal(app.$('nameFields').querySelectorAll('input')[0].value,'Unsaved alias');
    assert.equal(app.$('showVinyl').checked,false);
    assert.equal(app.$('syncYamaha').checked,true);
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
    assert.deepEqual(app.calls[0].data.names,{'192.168.99.9':'Alias','192.168.99.2':'New'});
});
