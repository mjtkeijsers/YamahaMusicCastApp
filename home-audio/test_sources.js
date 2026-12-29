'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
const markup=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
function player(ip,input,role='none',power='on') {
    return {ip,online:true,status:{input,power},dist:{role}};
}
function setup(menus) {
    const calls=[];
    const focus={range:false,select:false};
    const context=vm.createContext({
        state:{source_menus:menus,power_context:'observed-before'},
        document:{querySelector:s=>s.includes('range')?focus.range:focus.select},
        localizeSource:(v,raw)=>raw,
        t:v=>v,
        Option:class {constructor(text,value){Object.assign(this,{text,value,disabled:false})}},
        action:payload=>calls.push(JSON.parse(JSON.stringify(payload)))
    });
    vm.runInContext(
        source.slice(source.indexOf('const names='),source.indexOf('const el='))+
        source.slice(source.indexOf('function sourceSignature('),source.indexOf('async function refresh(force=false,refreshNames=false)'))+
        source.slice(source.indexOf('function options('),source.indexOf('function btn('))+
        source.slice(source.indexOf('function selectableInputs('),source.indexOf('let nowPlaying')),
        context
    );
    const select={options:[],replaceChildren(){this.options=[]},append(o){this.options.push(o)},blur(){this.blurred=true}};
    const render=(d,menu,observed)=>context.populateSourceSelect(select,d,menu,observed);
    return {context,calls,select,render,focus};
}

test('source controls use server choices and send the context captured at render',()=>{
    const {context,calls,select,render}=setup({ip:'leader',player:['net_radio','spotify','cd'],now_playing:['net_radio','spotify']});
    const leader=player('leader','airplay','server');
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
    assert.equal(render(player('follower','mc_link','client'),'player','abc'),false);
    assert.equal(render(player('leader','phono'),'now_playing','abc'),false);
    assert.equal(render(player('leader','phono'),'player',null),false);
    assert.equal(render(player('leader','phono'),'player','abc'),true);
    assert.ok(markup.includes('id="nowSourceFixed"'));
    assert.ok(!markup.includes('id="sourceTarget"'));
});

test('preset source choices are ordered and external sources excluded',()=>{
    const {context}=setup(null);
    const list=context.selectableInputs({inputs:['phono','spotify','AIRPLAY','net_radio','napster','mc_link','tidal','spotify']});
    assert.deepEqual(Array.from(list),['net_radio','spotify','phono','tidal']);
    assert.equal(vm.runInContext("title('phono',{labels:{phono:'custom'}})",context),'PHONO');
});


test('an active leader retains its menu, but confirmed clients never receive a selector even if menu data is stale',()=>{
    const {context,render}=setup({ip:'rn602',player:['net_radio','spotify','cd']});
    assert.equal(render(player('rn602','spotify','server'),'player','ctx'),true);
    for(const ip of ['rn402','soundbar']){
        context.state.source_menus={ip,player:['net_radio','spotify','cd']};
        assert.equal(render(player(ip,'mc_link','client'),'player','ctx'),false);
        // Follower still rejected if the receiver's old physical input is reported.
        assert.equal(render(player(ip,'cd','client'),'player','ctx'),false);
    }
    context.state.source_menus={ip:'rn602',player:['spotify']};
    assert.equal(render(player('rn602','spotify','none','standby'),'player','ctx'),false);
});

test('a change in group or leader replaces focused obsolete source controls',()=>{
    const {context,focus}=setup({ip:'rn602',player:['spotify']});
    const old=context.sourceSignature(context.state);
    focus.select=true;
    assert.equal(context.shouldRenderAfterRefresh(old,false),false);
    // Volume doesn't invalidate the snapshot.
    context.state.volume=30;
    assert.equal(context.shouldRenderAfterRefresh(old,false),false);
    context.state.power_context='new-topology';
    context.state.source_menus={ip:'rn402',player:['spotify']};
    assert.equal(context.shouldRenderAfterRefresh(old,false),true);
    assert.equal(context.shouldRenderAfterRefresh(context.sourceSignature(context.state),true),true);
    focus.range=true;
    assert.equal(context.shouldRenderAfterRefresh(old,true),false);
});
