'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
const markup=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');

function playerContext(){
    const calls=[];
    const context=vm.createContext({
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        action:(...args)=>{calls.push(JSON.parse(JSON.stringify(args)));return true},
        btn:(text,cls,onclick)=>({text,cls,onclick,attributes:{},setAttribute(key,value){this.attributes[key]=value}})
    });
    vm.runInContext(source.slice(source.indexOf('function roomPower('),source.indexOf('const presetSlots=')),context);
    return {context,calls};
}

test('mute is an identity-bound independent icon control with pressed state and name',()=>{
    const {context,calls}=playerContext();
    const d={ip:'follower',device_id:'id-follower',name:'Dining room',online:true,functions:['mute'],status:{mute:false},dist:{role:'client'}};
    const b=context.roomMuteButton(d,true);
    assert.equal(b.attributes['aria-label'],'Dempen Dining room');
    assert.equal(b.attributes['aria-pressed'],'false');
    assert.equal(b.disabled,false);
    assert.match(b.innerHTML,/<svg .*aria-hidden="true"/);
    b.onclick();
    assert.deepEqual(calls,[[{action:'device',ip:'follower',kind:'mute',value:true,device_id:'id-follower'}]]);
    d.status.mute=true;
    const muted=context.roomMuteButton(d,true);
    assert.equal(muted.attributes['aria-pressed'],'true');
    assert.match(muted.cls,/muted/);
    muted.onclick();
    assert.equal(calls[1][0].value,false);
    assert.equal(context.roomMuteButton(d,false).disabled,true);
    d.functions=[];
    assert.equal(context.roomMuteButton(d,true),null);
    d.functions=['mute'];d.status.mute=null;
    assert.equal(context.roomMuteButton(d,true),null);
    d.status.mute=false;d.device_id=null;
    assert.equal(context.roomMuteButton(d,true),null);
});

test('named wake notice is explicit, never used for standby',()=>{
    const {context,calls}=playerContext();
    const d={ip:'a',name:'Bedroom'};
    context.roomPower(d,false,'snapshot-a');
    context.roomPower(d,true,'snapshot-b');
    assert.deepEqual(calls,[
        [{action:'device',ip:'a',kind:'power',value:'on',power_context:'snapshot-a'},'/api/action','Mediaspeler Bedroom inschakelen…'],
        [{action:'device',ip:'a',kind:'power',value:'standby',power_context:'snapshot-b'},'/api/action','']
    ]);
});

function progressContext(apiFetch,refresh){
    const events=[],toasts=[];
    const dialog={
        open:false,
        showModal(){this.open=true;events.push('open')},
        close(){this.open=false;events.push('close')}
    };
    const message={textContent:''};
    const context=vm.createContext({
        busy:false,token:'token',$:id=>id==='operationProgress'?dialog:message,
        document:{body:{setAttribute(){},removeAttribute(){}},querySelector:()=>({setAttribute(){},removeAttribute(){}})},
        apiFetch,refresh,toast:(msg,error)=>toasts.push([msg,error]),
        t:k=>k
    });
    vm.runInContext(source.slice(source.indexOf('function showOperationProgress('),source.indexOf('let volumePending')),context);
    return {context,dialog,message,events,toasts};
}

test('centered modal opens before wake, blocks dismissal and lasts through refresh',async()=>{
    let release,finishRefresh;
    const request=new Promise(resolve=>{release=resolve});
    const refresh=new Promise(resolve=>{finishRefresh=resolve});
    const {context,dialog,message,events,toasts}=progressContext(()=>request,()=>refresh);
    const result=context.action({action:'device'},'/api/action','Switching on Bedroom…');
    assert.equal(dialog.open,true);
    assert.equal(message.textContent,'Switching on Bedroom…');
    let prevented=false;
    dialog.oncancel({preventDefault(){prevented=true}});
    assert.equal(prevented,true);
    assert.equal(await context.action({action:'device'}),false);
    release({ok:true,json:async()=>({message:'OK'})});
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(dialog.open,true);
    assert.deepEqual(toasts,[]);
    finishRefresh();
    assert.equal(await result,true);
    assert.equal(dialog.open,false);
    assert.deepEqual(events,['open','close']);
    assert.deepEqual(toasts,[['OK',undefined]]);
    const volume=source.slice(source.indexOf('async function flushVolume('),source.indexOf('function allStandby('));
    assert.doesNotMatch(volume,/showOperationProgress/);
    assert.match(css,/#operationProgress\s*\{[^}]*position:fixed;inset:0;margin:auto/);
    assert.match(css,/#operationProgress::backdrop\s*\{[^}]*65%/);
    assert.match(css,/@media \(prefers-reduced-motion: reduce\)\s*\{\s*\.operation-spinner\s*\{animation:none/);
    assert.match(markup,/<dialog id="operationProgress" aria-modal="true" aria-labelledby="operationProgressMessage"/);
    assert.match(markup,/id="operationProgressMessage" role="status" aria-live="polite"/);
    assert.match(markup,/class="operation-spinner" aria-hidden="true"/);
});

test('failed activation closes progress after refresh and preserves error; ordinary controls do not open it',async()=>{
    let finishRefresh;
    const refresh=new Promise(resolve=>{finishRefresh=resolve});
    const {context,dialog,events,toasts}=progressContext(
        async()=>({ok:false,json:async()=>({error:'Yamaha error'})}),()=>refresh
    );
    const result=context.action({action:'device'},'/api/action','Switching on Bedroom…');
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(dialog.open,true);
    assert.deepEqual(toasts,[]);
    finishRefresh();
    assert.equal(await result,false);
    assert.equal(dialog.open,false);
    assert.deepEqual(toasts,[['Yamaha error',true]]);
    assert.equal(await context.action({action:'device',kind:'mute'}),false);
    assert.deepEqual(events,['open','close']);
});

test('player rows have a shared mute and power cluster and source rows only when eligible',()=>{
    const render=source.slice(source.indexOf('function render(){'),source.indexOf('function vinylArtURL('));
    assert.match(render,/if\(mute\)powerControls.append\(mute\);\s*powerControls.append\(p\)/);
    assert.match(render,/if\(populateSourceSelect\(src,d,'player',state.power_context\)\)\{const controls=/);
    assert.doesNotMatch(source,/function quickLinkButton\(/);
});
