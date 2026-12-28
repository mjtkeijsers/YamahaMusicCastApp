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
        busy:false,token:'token',state:{},refreshTask:null,volumePending:new Map(),volumeDragging:false,volumeFlight:null,cancelVolumeRamp:()=>null,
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

function volumeContext(){
    const a={ip:'a',device_id:'id-a',online:true,volume_range:{min:0,max:100,step:1},
        status:{power:'on',input:'net_radio',volume:20,max_volume:100},name:'Receiver'};
    const b={ip:'b',device_id:'id-b',online:true,volume_range:{min:0,max:50,step:1},
        status:{power:'on',input:'mc_link',volume:15,max_volume:50},name:'Soundbar'};
    const state={devices:[a,b]};
    const elements={masterSlider:{},masterValue:{},masterRooms:{}};
    const timers=new Map(),calls=[],errors=[],reads=[];
    let nextTimer=0,reply=null;
    const context=vm.createContext({
        state,device:ip=>state.devices.find(d=>d.ip===ip),target:()=>a,
        groupIPs:()=>['a','b'],groupRole:()=> 'client',
        $:id=>elements[id],busy:false,refreshTask:null,token:'token',document:{hidden:false},t:key=>key,
        setTimeout:(fn,delay)=>{assert.equal(delay,200);timers.set(++nextTimer,fn);return nextTimer},
        clearTimeout:id=>timers.delete(id),
        toast:(message,error)=>errors.push([message,error]),refresh:async()=>reads.push(true),
        apiFetch:async(url,options)=>{
            assert.equal(url,'/api/volume-step');
            const args=JSON.parse(options.body);calls.push(args.rooms);
            if(reply)return reply(args.rooms);
            return {ok:true,json:async()=>({rooms:args.rooms.map(room=>{
                const d=state.devices.find(d=>d.ip===room.ip);
                const max=(d.volume_range.max-d.volume_range.min)*0.1;
                const volume=room.expected+Math.max(-max,Math.min(max,room.value-room.expected));
                return {ip:room.ip,volume,done:volume===room.value};
            })})};
        },
    });
    vm.runInContext(source.slice(source.indexOf('let volumePending'),source.indexOf('function allStandby(')),context);
    vm.runInContext(source.slice(source.indexOf('let masterSnapshot'),source.indexOf('function selectableInputs(')),context);
    context.renderMaster();
    const tick=()=>{assert.equal(timers.size,1);const [id,fn]=timers.entries().next().value;timers.delete(id);return fn()};
    return {context,state,a,b,elements,timers,calls,errors,reads,tick,reply:fn=>{reply=fn}};
}

test('room tap and drag follow confirmed values, not the tapped endpoint',async()=>{
    const {context,a,tick,calls,elements,timers}=volumeContext();
    const slider={value:a.status.volume},output={textContent:'20'};
    context.bindRoomVolume(slider,output,a);
    slider.onpointerdown();
    slider.value=100;slider.oninput();
    slider.onpointerup();
    assert.equal(slider.value,20);
    assert.equal(output.textContent,'20');
    assert.equal(calls.length,0);
    await tick();
    assert.equal(slider.value,30);
    assert.equal(output.textContent,'30');
    assert.equal(elements.masterValue.textContent,'30%');
    await tick();
    assert.equal(slider.value,40);
    assert.deepEqual(calls.map(rooms=>[rooms[0].expected,rooms[0].value]),[[20,100],[30,100]]);
    slider.onpointerdown();
    slider.value=0;slider.oninput();
    slider.value=5;slider.oninput(); // rapid drag events replace the target
    slider.onpointerup();
    await tick();
    assert.equal(slider.value,30);
    assert.equal(calls[2][0].value,5);
    while(timers.size)await tick();
    assert.equal(slider.value,5);
});

test('master sends one coalesced absolute target per room and preserves relative offset',async()=>{
    const {elements,tick,calls,a,b,timers}=volumeContext();
    const slider=elements.masterSlider;
    slider.onpointerdown();
    slider.value=70;slider.oninput();
    slider.value=80;slider.oninput();
    slider.onpointerup();
    assert.equal(slider.value,20);
    await tick();
    assert.deepEqual(calls[0].map(r=>[r.ip,r.expected,r.value]),[['a',20,80],['b',15,45]]);
    assert.equal(a.status.volume,30);
    assert.equal(b.status.volume,20);
    assert.equal(slider.value,30);
    while(timers.size)await tick();
    assert.equal(a.status.volume,80);
    assert.equal(b.status.volume,45);
});

test('a new room target discards a master ramp after the outstanding step completes',async()=>{
    const {context,a,b,elements,calls,tick,timers,reply}=volumeContext();
    let release;
    reply(()=>new Promise(resolve=>{release=resolve}));
    elements.masterSlider.onpointerdown();
    elements.masterSlider.value=90;elements.masterSlider.oninput();
    elements.masterSlider.onpointerup();
    const inFlight=tick();
    const slider={value:15},output={};
    context.bindRoomVolume(slider,output,b);
    slider.onpointerdown();slider.value=5;slider.oninput();slider.onpointerup();
    release({ok:true,json:async()=>({rooms:[
        {ip:'a',volume:30,done:false},{ip:'b',volume:20,done:false}
    ]})});
    await inFlight;
    reply(null);
    await tick();
    assert.deepEqual(calls[1].map(r=>[r.ip,r.expected,r.value]),[['b',20,5]]);
    while(timers.size)await tick();
    assert.equal(a.status.volume,30);
    assert.equal(b.status.volume,5);
});

test('cancel drops future writes and failure stops the ramp without an automatic retry',async()=>{
    const {context,a,timers,tick,calls,errors,reads,reply}=volumeContext();
    context.queueVolumeTargets([{ip:a.ip,device_id:a.device_id,source:a.status.input,value:100}]);
    context.cancelVolumeRamp();
    assert.equal(timers.size,0);
    assert.equal(calls.length,0);
    context.queueVolumeTargets([{ip:a.ip,device_id:a.device_id,source:a.status.input,value:100}]);
    reply(async()=>({ok:false,json:async()=>({error:'Yamaha-code 4'})}));
    await tick();
    assert.equal(timers.size,0);
    assert.equal(calls.length,1);
    assert.deepEqual(errors,[['Yamaha-code 4',true]]);
    assert.ok(reads.length);
});

test('power opens progress immediately, cancels remaining ramp and waits only for the in-flight step',async()=>{
    let finish;
    const calls=[];
    const {context,dialog}=progressContext(async(url,options)=>{
        calls.push(JSON.parse(options.body));
        return {ok:true,json:async()=>({message:'Alle apparaten in standby.'})};
    },async()=>{});
    let cancelled=false;
    context.cancelVolumeRamp=()=>{cancelled=true;return new Promise(resolve=>{finish=resolve})};
    const action=context.action({action:'dashboard_power'},'/api/action','Alle mediaspelers uitschakelen…');
    assert.equal(cancelled,true);
    assert.equal(dialog.open,true);
    assert.equal(calls.length,0);
    finish();
    assert.equal(await action,true);
    assert.deepEqual(calls,[{action:'dashboard_power'}]);
});
