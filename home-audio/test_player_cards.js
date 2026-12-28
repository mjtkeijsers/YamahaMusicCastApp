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

test('both wake and standby show explicit named progress',()=>{
    const {context,calls}=playerContext();
    const d={ip:'a',name:'Bedroom'};
    context.roomPower(d,false,'snapshot-a');
    context.roomPower(d,true,'snapshot-b');
    assert.deepEqual(calls,[
        [{action:'device',ip:'a',kind:'power',value:'on',power_context:'snapshot-a'},'/api/action','Mediaspeler Bedroom inschakelen…'],
        [{action:'device',ip:'a',kind:'power',value:'standby',power_context:'snapshot-b'},'/api/action','Mediaspeler Bedroom uitschakelen…']
    ]);
});

function progressContext(apiFetch,refresh,withPolling=false){
    const events=[],toasts=[];
    const dialog={
        open:false,
        showModal(){this.open=true;events.push('open')},
        close(){this.open=false;events.push('close')}
    };
    const message={textContent:''},oldToast={hidden:false};
    const context=vm.createContext({
        busy:false,token:'token',state:{},refreshTask:null,volumePending:new Map(),volumeDragging:false,
        $:id=>({operationProgress:dialog,operationProgressMessage:message,toast:oldToast})[id],
        document:{hidden:false,body:{setAttribute(){},removeAttribute(){}},querySelector:()=>({setAttribute(){},removeAttribute(){}})},
        apiFetch,refresh,toast:(msg,error)=>toasts.push([msg,error]),
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        sourceSignature:()=>'',shouldRenderAfterRefresh:()=>true,render:()=>{}
    });
    const firstFunction=withPolling?'async function refresh(force=false)':'function showOperationProgress(';
    vm.runInContext(source.slice(source.indexOf(firstFunction),source.indexOf('let volumePending')),context);
    vm.runInContext(source.slice(source.indexOf('function roomPower('),source.indexOf('const presetSlots=')),context);
    return {context,dialog,message,oldToast,events,toasts};
}

for(const active of [false,true]){
    test(`centered modal opens before ${active?'standby':'wake'}, blocks dismissal, waits for refresh and never repeats success`,async()=>{
        let release,finishRefresh;
        const request=new Promise(resolve=>{release=resolve});
        const refresh=new Promise(resolve=>{finishRefresh=resolve});
        const {context,dialog,message,oldToast,events,toasts}=progressContext((url,options)=>{
            assert.equal(dialog.open,true,'Dialog must already be open when sending the request');
            assert.equal(url,'/api/action');
            assert.deepEqual(JSON.parse(options.body),{action:'device',ip:'a',kind:'power',value:active?'standby':'on',power_context:'snapshot'});
            return request;
        },()=>refresh);
        const result=context.roomPower({ip:'a',name:'Bedroom'},active,'snapshot');
        assert.equal(dialog.open,true);
        assert.equal(message.textContent,active?'Mediaspeler Bedroom uitschakelen…':'Mediaspeler Bedroom inschakelen…');
        assert.equal(oldToast.hidden,true);
        let prevented=false;
        dialog.oncancel({preventDefault(){prevented=true}});
        assert.equal(prevented,true);
        assert.equal(await context.action({action:'device'}),false);
        release({ok:true,json:async()=>({message:'Opdracht verzonden.'})});
        await new Promise(resolve=>setImmediate(resolve));
        assert.equal(dialog.open,true);
        assert.deepEqual(toasts,[]);
        finishRefresh();
        assert.equal(await result,true);
        assert.equal(dialog.open,false);
        assert.deepEqual(events,['open','close']);
        assert.deepEqual(toasts,[]);
    });
}

test('power progress waits for a new state read even when polling overlapped the command',async()=>{
    let oldRead,finalRead;
    const first=new Promise(resolve=>{oldRead=resolve});
    const second=new Promise(resolve=>{finalRead=resolve});
    let reads=0;
    const {context,dialog,toasts}=progressContext((url)=>{
        if(url==='/api/action'){
            assert.equal(dialog.open,true);
            return Promise.resolve({ok:true,json:async()=>({message:'Opdracht verzonden.'})});
        }
        assert.equal(url,'/api/state');
        reads++;
        return reads===1?first:second;
    },undefined,true);
    const poll=context.refresh();
    const result=context.roomPower({ip:'a',name:'Bedroom'},true,'snapshot');
    assert.equal(dialog.open,true);
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(reads,1);
    oldRead({ok:true,json:async()=>({token:'old'})});
    await poll;
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(reads,2);
    assert.equal(dialog.open,true);
    finalRead({ok:true,json:async()=>({token:'fresh'})});
    assert.equal(await result,true);
    assert.equal(context.state.token,'fresh');
    assert.equal(dialog.open,false);
    assert.deepEqual(toasts,[]);
});

test('progress is a centered standalone dialog with a vertical spinner and reduced motion',()=>{
    const volume=source.slice(source.indexOf('async function flushVolume('),source.indexOf('function allStandby('));
    assert.doesNotMatch(volume,/showOperationProgress/);
    assert.match(css,/#operationProgress\s*\{[^}]*position:fixed;inset:0;margin:auto/);
    assert.match(css,/#operationProgress::backdrop\s*\{[^}]*65%/);
    assert.match(css,/\.operation-progress-content\s*\{[^}]*flex-direction:column/);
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
    const result=context.roomPower({ip:'a',name:'Bedroom'},false,'snapshot');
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

test('whole-house power success uses only the dialog, not a trailing toast',async()=>{
    const {context,dialog,events,toasts}=progressContext(
        async()=>({ok:true,json:async()=>({message:'Alle apparaten in standby.'})}),async()=>{}
    );
    const result=context.action({action:'dashboard_power',dashboard_context:'observed'},'/api/action','Alle mediaspelers uitschakelen…');
    assert.equal(dialog.open,true);
    assert.equal(await result,true);
    assert.equal(dialog.open,false);
    assert.deepEqual(events,['open','close']);
    assert.deepEqual(toasts,[]);
});

test('non-power actions retain ordinary success feedback',async()=>{
    const {context,events,toasts}=progressContext(
        async()=>({ok:true,json:async()=>({message:'Settings saved'})}),async()=>{}
    );
    assert.equal(await context.action({action:'settings'}),true);
    assert.deepEqual(events,[]);
    assert.deepEqual(toasts,[['Settings saved',undefined]]);
});

test('player rows have a shared mute and power cluster and source rows only when eligible',()=>{
    const render=source.slice(source.indexOf('function render(){'),source.indexOf('function vinylArtURL('));
    assert.match(render,/if\(mute\)powerControls.append\(mute\);\s*powerControls.append\(p\)/);
    assert.match(render,/if\(populateSourceSelect\(src,d,'player',state.power_context\)\)\{const controls=/);
    assert.doesNotMatch(source,/function quickLinkButton\(/);
});
