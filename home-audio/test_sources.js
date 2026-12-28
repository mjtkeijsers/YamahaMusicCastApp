'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
const markup=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
function setup(menus) {
    const calls=[];
    const context=vm.createContext({
        state:{source_menus:menus},
        localizeSource:(v,raw)=>raw,
        t:v=>v,
        Option:class {constructor(text,value){Object.assign(this,{text,value,disabled:false})}},
        action:payload=>calls.push(JSON.parse(JSON.stringify(payload)))
    });
    vm.runInContext(
        source.slice(source.indexOf('const names='),source.indexOf('const el='))+
        source.slice(source.indexOf('function options('),source.indexOf('function btn('))+
        source.slice(source.indexOf('function selectableInputs('),source.indexOf('let nowPlaying')),
        context
    );
    const select={options:[],replaceChildren(){this.options=[]},append(o){this.options.push(o)},blur(){this.blurred=true}};
    const render=(d,menu,observed)=>context.populateSourceSelect(select,d,menu,observed);
    return {context,calls,select,render};
}

test('source controls use server choices and send the context captured at render',()=>{
    const {context,calls,select,render}=setup({ip:'leader',player:['net_radio','spotify','cd'],now_playing:['net_radio','spotify']});
    const leader={ip:'leader',status:{input:'airplay'}};
    assert.equal(render(leader,'now_playing','observed-before'),true);
    assert.deepEqual(select.options.map(o=>[o.value,o.disabled]),[['',true],['net_radio',false],['spotify',false]]);
    assert.equal(select.options[0].text,'AirPlay');
    context.state.source_menus={ip:'another',player:[],now_playing:[]};
    select.value='spotify';
    select.onchange();
    assert.equal(select.blurred,true);
    assert.deepEqual(calls,[{action:'device',ip:'leader',kind:'source',value:'spotify',menu:'now_playing',power_context:'observed-before'}]);
});

test('follower, standby and PHONO Now Playing do not render a selector',()=>{
    const {render}=setup({ip:'leader',player:['phono','net_radio'],now_playing:[]});
    assert.equal(render({ip:'follower',status:{input:'mc_link'}},'player','abc'),false);
    assert.equal(render({ip:'leader',status:{input:'phono'}},'now_playing','abc'),false);
    assert.equal(render({ip:'leader',status:{input:'phono'}},'player',null),false);
    assert.equal(render({ip:'leader',status:{input:'phono'}},'player','abc'),true);
    assert.ok(markup.includes('id="nowSourceFixed"'));
    assert.ok(!markup.includes('id="sourceTarget"'));
});

test('preset source choices are ordered and external sources excluded',()=>{
    const {context}=setup(null);
    const list=context.selectableInputs({inputs:['phono','spotify','AIRPLAY','net_radio','napster','mc_link','tidal','spotify']});
    assert.deepEqual(Array.from(list),['net_radio','spotify','phono','tidal']);
    assert.equal(vm.runInContext("title('phono',{labels:{phono:'custom'}})",context),'PHONO');
});
