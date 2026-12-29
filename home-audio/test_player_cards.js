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
        busy:false,token:'token',state:{},refreshTask:null,volumeDragging:false,volumeFlight:null,cancelVolumeGesture:()=>null,
        $:id=>({operationProgress:dialog,operationProgressMessage:message,toast:oldToast})[id],
        document:{hidden:false,body:{setAttribute(){},removeAttribute(){}},querySelector:()=>({setAttribute(){},removeAttribute(){}})},
        apiFetch,refresh,toast:(msg,error)=>toasts.push([msg,error]),
        t:(key,params={})=>key.replace(/\{(\w+)\}/g,(_,name)=>params[name]),
        sourceSignature:()=>'',shouldRenderAfterRefresh:()=>true,render:()=>{}
    });
    const firstFunction=withPolling?'async function refresh(force=false,refreshNames=false)':'function showOperationProgress(';
    vm.runInContext(source.slice(source.indexOf(firstFunction),source.indexOf('let volumeFlight')),context);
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
    const volume=source.slice(source.indexOf('async function requestVolumeStep('),source.indexOf('function allStandby('));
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
    const slider=(min,max,value)=>({min,max,value,getBoundingClientRect:()=>({left:0,width:200})});
    const elements={masterVolumeTrack:{},masterSlider:slider(0,100,20),masterValue:{},masterRooms:{}};
    const calls=[],paths=[],errors=[],reads=[];
    let reply=null;
    const context=vm.createContext({
        state,device:ip=>state.devices.find(d=>d.ip===ip),target:()=>a,
        groupIPs:()=>['a','b'],groupRole:()=> 'client',
        $:id=>elements[id],busy:false,refreshTask:null,token:'token',document:{hidden:false},t:key=>key,
        toast:(message,error)=>errors.push([message,error]),refresh:async()=>reads.push(true),
        apiFetch:async(url,options)=>{
            assert.ok(['/api/volume-step','/api/volume-drag'].includes(url));
            const args=JSON.parse(options.body);calls.push(args.rooms);paths.push(url);
            if(reply)return reply(args.rooms);
            return {ok:true,json:async()=>({rooms:args.rooms.map(room=>{
                const d=state.devices.find(d=>d.ip===room.ip);
                const max=Math.floor((d.volume_range.max-d.volume_range.min)*0.05/d.volume_range.step)*d.volume_range.step;
                const volume=url==='/api/volume-drag'
                    ? Math.min(d.volume_range.max,Math.max(d.volume_range.min,Math.round(room.value)))
                    : room.expected+Math.max(-max,Math.min(max,room.value-room.expected));
                return {ip:room.ip,volume,done:true};
            })})};
        },
    });
    vm.runInContext(source.slice(source.indexOf('let volumeFlight'),source.indexOf('function allStandby(')),context);
    vm.runInContext(source.slice(source.indexOf('function masterTargets('),source.indexOf('function selectableInputs(')),context);
    context.renderMaster();
    const settle=async()=>{do{await vm.runInContext('volumeFlight',context);await new Promise(resolve=>setImmediate(resolve))}while(vm.runInContext('volumeFlight',context))};
    const pointer=(x,y=0,type='mouse',id=1)=>({button:0,pointerId:id,isPrimary:true,pointerType:type,clientX:x,clientY:y});
    const room=(d)=>{const track={},input=slider(d.volume_range.min,d.volume_range.max,d.status.volume),output={textContent:String(d.status.volume)};context.bindRoomVolume(track,input,output,d);return {track,input,output}};
    return {context,state,a,b,elements,calls,paths,errors,reads,settle,pointer,room,reply:fn=>{reply=fn}};
}

test('mouse tap keeps thumb at confirmed value, takes one 5% step, and holding never repeats',async()=>{
    const {a,room,settle,pointer,calls,elements}=volumeContext();
    const {track,input,output}=room(a);
    track.onpointerdown(pointer(200));
    assert.equal(input.value,20);
    assert.equal(output.textContent,'20');
    assert.equal(calls.length,1);
    await settle();
    assert.equal(input.value,25);
    assert.equal(output.textContent,'25');
    assert.equal(elements.masterValue.textContent,'25%');
    for(let i=0;i<5;i++)track.onpointermove(pointer(0));
    await settle();
    assert.equal(calls.length,1);
    assert.equal(input.value,25);
    track.onpointerup(pointer(200));
    track.onpointerdown(pointer(0));
    assert.equal(input.value,25);
    await settle();
    assert.equal(input.value,20);
    track.onpointerup(pointer(0));
    assert.deepEqual(calls.map(rooms=>[rooms[0].expected,rooms[0].value]),[[20,100],[25,0]]);
});

test('native range cannot receive pointer interaction; touch tap takes one step and scroll cancels',async()=>{
    assert.match(css,/\.volume-step-track input\[type=range\]\s*\{[^}]*pointer-events:\s*none/);
    assert.match(markup,/id="masterVolumeTrack" class="volume-step-track"><input type="range"/);
    const {a,room,settle,pointer,calls}=volumeContext();
    const {track,input}=room(a);
    track.onpointerdown(pointer(200,0,'touch'));
    assert.equal(input.value,20);
    assert.equal(calls.length,0);
    track.onpointermove(pointer(200,40,'touch'));
    track.onpointercancel(pointer(200,40,'touch'));
    await settle();
    assert.equal(calls.length,0);
    track.onpointerdown(pointer(200,0,'touch'));
    track.onpointerup(pointer(200,0,'touch'));
    assert.equal(input.value,20);
    await settle();
    assert.equal(input.value,25);
    assert.equal(calls.length,1);
});

test('drag from actual thumb follows pointer continuously with confirmed readout and no tap limit',async()=>{
    const {a,room,settle,pointer,calls,paths}=volumeContext();
    const {track,input,output}=room(a);
    track.onpointerdown(pointer(47)); // center of 20% thumb
    assert.equal(calls.length,0);
    track.onpointermove(pointer(70));
    assert.equal(input.value,33);
    assert.equal(output.textContent,'20');
    await settle();
    assert.equal(a.status.volume,33);
    assert.equal(output.textContent,'33');
    track.onpointermove(pointer(150));
    assert.equal(input.value,79);
    await settle();
    assert.equal(a.status.volume,79);
    track.onpointermove(pointer(150)); // holding still never repeats
    track.onpointerup(pointer(150));
    await settle();
    assert.equal(input.value,79);
    assert.deepEqual(paths,['/api/volume-drag','/api/volume-drag']);
    assert.deepEqual(calls.map(rooms=>[rooms[0].expected,rooms[0].value]),[[20,33],[33,79]]);
});

test('deliberate drag coalesces rapid motion into only the latest target, including release',async()=>{
    const {a,room,settle,pointer,calls,paths,reply}=volumeContext();
    const {track,input,output}=room(a);
    let release;
    reply(()=>new Promise(resolve=>{release=resolve}));
    track.onpointerdown(pointer(47,0,'touch'));
    track.onpointermove(pointer(70,0,'touch'));
    track.onpointermove(pointer(100,0,'touch'));
    track.onpointermove(pointer(150,0,'touch'));
    track.onpointerup(pointer(200,0,'touch'));
    assert.equal(input.value,100);
    assert.equal(output.textContent,'20');
    assert.equal(calls.length,1);
    reply(null);
    release({ok:true,json:async()=>({rooms:[{ip:'a',volume:33,done:true}]})});
    await settle();
    assert.deepEqual(calls.map(rooms=>[rooms[0].expected,rooms[0].value]),[[20,33],[33,100]]);
    assert.deepEqual(paths,['/api/volume-drag','/api/volume-drag']);
    assert.equal(a.status.volume,100);
    assert.equal(input.value,100);
    assert.equal(output.textContent,'100');
});

test('master thumb drag uses its original room offsets even after a follower reaches its maximum',async()=>{
    const {elements,settle,pointer,calls,paths,a,b}=volumeContext();
    const track=elements.masterVolumeTrack,slider=elements.masterSlider;
    track.onpointerdown(pointer(47));
    track.onpointermove(pointer(200));
    assert.equal(slider.value,100);
    await settle();
    assert.equal(a.status.volume,100);
    assert.equal(b.status.volume,50);
    track.onpointermove(pointer(47));
    await settle();
    assert.equal(a.status.volume,20);
    assert.equal(b.status.volume,15);
    track.onpointerup(pointer(47));
    assert.deepEqual(paths,['/api/volume-drag','/api/volume-drag']);
    assert.deepEqual(calls[1].map(r=>[r.ip,r.expected,r.value]),[['a',100,20],['b',50,15]]);
});

test('cancelling an active drag discards its unsent target and restores confirmed thumb',async()=>{
    const {a,room,settle,pointer,calls,reply}=volumeContext();
    const {track,input}=room(a);
    let release;
    reply(()=>new Promise(resolve=>{release=resolve}));
    track.onpointerdown(pointer(47,0,'touch'));
    track.onpointermove(pointer(70,0,'touch'));
    track.onpointermove(pointer(200,0,'touch'));
    track.onpointercancel(pointer(200,0,'touch'));
    assert.equal(input.value,20);
    release({ok:true,json:async()=>({rooms:[{ip:'a',volume:33,done:true}]})});
    await settle();
    assert.equal(calls.length,1);
    assert.equal(input.value,33);
});
test('master sends one step batch with relative targets, even when held',async()=>{
    const {elements,settle,pointer,calls,a,b}=volumeContext();
    const track=elements.masterVolumeTrack,slider=elements.masterSlider;
    track.onpointerdown(pointer(200));
    assert.equal(slider.value,20);
    await settle();
    assert.equal(a.status.volume,25);
    assert.equal(b.status.volume,17);
    assert.equal(slider.value,25);
    track.onpointermove(pointer(200));
    await settle();
    assert.equal(calls.length,1);
    track.onpointerup(pointer(200));
    track.onpointerdown(pointer(0));
    await settle();
    assert.equal(a.status.volume,20);
    assert.equal(b.status.volume,15);
    track.onpointerup(pointer(0));
    assert.equal(calls.length,2);
});

test('press during outstanding step is ignored, never queued or replayed',async()=>{
    const {a,b,room,elements,calls,settle,pointer,reply}=volumeContext();
    let release;
    reply(()=>new Promise(resolve=>{release=resolve}));
    const track=elements.masterVolumeTrack;
    track.onpointerdown(pointer(200));track.onpointerup(pointer(200));
    const individual=room(b);
    individual.track.onpointerdown(pointer(0));individual.track.onpointerup(pointer(0));
    release({ok:true,json:async()=>({rooms:[
        {ip:'a',volume:25,done:true},{ip:'b',volume:17,done:true}
    ]})});
    await settle();
    assert.equal(calls.length,1);
    assert.equal(a.status.volume,25);
    assert.equal(b.status.volume,17);
});

test('keyboard repeat is suppressed and assistive input restores confirmed thumb immediately',async()=>{
    const {a,room,settle,calls}=volumeContext();
    const {input}=room(a);
    let prevented=0;
    input.onkeydown({key:'ArrowRight',repeat:false,preventDefault:()=>prevented++});
    await settle();
    assert.equal(input.value,25);
    input.onkeydown({key:'ArrowRight',repeat:true,preventDefault:()=>prevented++});
    await settle();
    assert.equal(input.value,25);
    assert.equal(calls.length,1);
    assert.equal(prevented,2);
    input.value=0;input.oninput();
    assert.equal(input.value,25);
    await settle();
    assert.equal(input.value,20);
    assert.equal(calls.length,2);
});

test('failure leaves confirmed readout unchanged and does not retry',async()=>{
    const {a,room,settle,pointer,calls,errors,reads,reply}=volumeContext();
    const {track,input}=room(a);
    reply(async()=>({ok:false,json:async()=>({error:'Yamaha-code 4'})}));
    track.onpointerdown(pointer(200));track.onpointerup(pointer(200));
    await settle();
    assert.equal(input.value,20);
    assert.equal(calls.length,1);
    assert.deepEqual(errors,[['Yamaha-code 4',true]]);
    assert.ok(reads.length);
});

test('power opens progress immediately and waits only for the in-flight step',async()=>{
    let finish;
    const calls=[];
    const {context,dialog}=progressContext(async(url,options)=>{
        calls.push(JSON.parse(options.body));
        return {ok:true,json:async()=>({message:'Alle apparaten in standby.'})};
    },async()=>{});
    let cancelled=false;
    context.cancelVolumeGesture=()=>{cancelled=true;return new Promise(resolve=>{finish=resolve})};
    const action=context.action({action:'dashboard_power'},'/api/action','Alle mediaspelers uitschakelen…');
    assert.equal(cancelled,true);
    assert.equal(dialog.open,true);
    assert.equal(calls.length,0);
    finish();
    assert.equal(await action,true);
    assert.deepEqual(calls,[{action:'dashboard_power'}]);
});
