'use strict';
const $=id=>document.getElementById(id);
let state={devices:[],main:'',satellite:''}, token='', busy=false, refreshTask=null;
const names={net_radio:'Internetradio',spotify:'Spotify',phono:'PHONO',cd:'CD',tv:'TV',bluetooth:'Bluetooth',server:'Muziekserver',mc_link:'MusicCast Link',airplay:'AirPlay',stereo:'Stereo',music:'Music',movie:'Movie',tv_program:'TV',optical1:'Optisch 1',line1:'LINE 1'};
const rawTitle=(v,d)=>d?.labels?.[v]||names[v]||String(v||'—').replaceAll('_',' ');
const title=(v,d)=>v==='phono'?'PHONO':localizeSource(v,rawTitle(v,d),d?.labels?.[v]);
const el=(tag,cls,text)=>{let x=document.createElement(tag);if(cls)x.className=cls;if(text!=null)x.textContent=text;return x};
const device=ip=>state.devices.find(d=>d.ip===ip);
const main=()=>device(state.main);
const target=()=>{
    const verified=device(state.group_shortcuts?.active_leader);
    if(verified?.online&&verified.status?.power==='on')return verified;
    const m=main();
    const active=state.devices.filter(d=>
        d.online && d.status?.power==='on'
    );
    if(m?.online && m.status?.power==='on') {
        if(m.dist?.role==='client') {
            const server=active.find(d=>d.dist?.role==='server' &&
                d.dist.group_id===m.dist.group_id);
            if(server)return server;
        }
        return m;
    }
    return active.find(d=>d.dist?.role==='server')||active[0]||m||state.devices[0];
};
const groupRole=d=>d?.dist?.role||'none';
function toast(msg,error=false){for(const [dialog,id] of [['presetEditor','presetMessage'],['settings','settingsMessage']]){if($(dialog)?.open){const notice=$(id);notice.textContent=msg;notice.hidden=false;notice.classList.toggle('error-line',error)}}let t=$('toast');t.textContent=msg;t.classList.toggle('error',error);t.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>{t.hidden=true},error?13000:5500)}
function sourceSignature(snapshot) {
    return JSON.stringify([snapshot.power_context,snapshot.source_menus,snapshot.group_shortcuts,snapshot.dashboard_context,snapshot.dashboard_recovery_required]);
}
function shouldRenderAfterRefresh(previous,force) {
    // Keep an ordinary focused selector stable on volume-only polls, but a
    // change of leader, source, power, or group must replace obsolete controls.
    return !document.querySelector('input[type=range]:active') &&
        (force || previous!==sourceSignature(state) ||
        !document.querySelector('.room select:focus, #nowSourceSelect:focus'));
}
async function refresh(force=false,refreshNames=false){
    // A forced post-command read must not be discarded because a poll was in flight.
    // Wait for that older snapshot, then request a new one.
    if(force)while(refreshTask)await refreshTask;
    if(refreshTask||(!force&&(volumeDragging||volumeFlight||busy||document.hidden)))return;
    const task=(async()=>{
        try{
            let r=await apiFetch(refreshNames?'/api/state?refresh_names=1':'/api/state',{cache:'no-store'});
            if(!r.ok)throw Error(t(demoBase&&r.status===404?'Demomodus verlopen.':'Server niet bereikbaar'));
            const previous=sourceSignature(state);
            state=await r.json();token=state.token;
            if($('settings')?.open)reconcileSettingsNames();
            if(!volumeDragging&&!volumeFlight&&shouldRenderAfterRefresh(previous,force))render();
        }catch(e){$('connection').textContent=t('Server niet bereikbaar');if(force)toast(e.message,true)}
    })();
    refreshTask=task;
    try{await task}finally{if(refreshTask===task)refreshTask=null}
}
function showOperationProgress(message='') {
    const dialog=$('operationProgress');
    $('operationProgressMessage').textContent=message;
    if(message){
        // Clear stale feedback from the previous command before opening the dialog.
        $('toast').hidden=true;
        // Escape must not dismiss a live device operation; the request owns its lifetime.
        dialog.oncancel=event=>event.preventDefault();
        if(!dialog.open)dialog.showModal();
    }else if(dialog.open){
        dialog.close();
    }
}
async function action(data,path='/api/action',progress=''){
    if(busy)return false;
    busy=true;
    const settling=cancelVolumeGesture();
    // Keep the live dialog outside the busy region so its message can be announced.
    const busyRegion=progress?document.querySelector('main'):document.body;
    const powerAction=data.action==='dashboard_power'||(data.action==='device'&&data.kind==='power');
    busyRegion.setAttribute('aria-busy','true');
    try{
        showOperationProgress(progress);
        if(settling)await settling;
        let r=await apiFetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Home-Token':token},body:JSON.stringify(data)});
        let j=await r.json();if(!r.ok){
            if(data.action==='settings'&&j.failed_name_ip)markNameFailure(j.failed_name_ip);
            throw Error(j.error||t('Opdracht mislukt'));
        }
        if(!progress&&!powerAction)toast(j.message);
        if(path==='/api/vinyl-art'){state.vinyl_art=j.revision;renderNowPlaying(target())}
        if(data.action==='activate_preset')rememberPresetChoice(data.id);
        else if(data.action==='whole'||data.action==='vinyl')rememberPresetChoice(data.action);
        await refresh(true);
        if(progress&&!powerAction)toast(j.message);
        return true;
    }catch(e){if(!progress)toast(e.message,true);await refresh(true);if(progress)toast(e.message,true);return false}
    finally{busy=false;busyRegion.removeAttribute('aria-busy');showOperationProgress()}
}

let volumeFlight = null;
let volumeDragging = false;
let volumeGesture = null;
let volumeEpoch = 0;
let volumeDragPending = null;
let volumePreview = null;
const volumeControls = new Map();

function cancelVolumeGesture() {
    volumeEpoch++;
    volumeGesture=null;
    volumeDragging=false;
    volumeDragPending=null;
    volumePreview=null;
    // A command already sent can finish, but no stale drag target is queued.
    return volumeFlight;
}

function requestDragTarget(rooms) {
    if(busy||document.hidden||!rooms.length)return;
    // A deliberate drag has just one newest target, never a queue of
    // intermediate positions. Send it as soon as the last write is confirmed.
    volumeDragPending=rooms;
    if(!volumeFlight)flushDragTarget();
}

function flushDragTarget() {
    if(busy||volumeFlight||document.hidden||!volumeDragPending)return;
    const rooms=volumeDragPending;
    volumeDragPending=null;
    return requestVolumeStep(rooms,true);
}

async function requestVolumeStep(rooms,drag=false) {
    if(busy||volumeFlight||document.hidden||!rooms.length)return;
    const epoch=volumeEpoch;
    const task=(async()=>{
        try {
            const requested=rooms.map(room=>{
                const d=device(room.ip);
                if(!d?.online||d.device_id!==room.device_id||d.status?.power!=='on'||
                   d.status.input!==room.source||!Number.isFinite(d.status.volume))
                    throw Error(t('Spelerstatus gewijzigd; probeer opnieuw.'));
                return {...room,expected:d.status.volume};
            });
            // A poll that started before the gesture must not overwrite
            // confirmed results. Never send a deferred gesture after a
            // conflicting change or another action.
            if(refreshTask)await refreshTask;
            if(busy||document.hidden||epoch!==volumeEpoch)return false;
            if(requested.some(room=>{
                const d=device(room.ip);
                return !d?.online||d.device_id!==room.device_id||d.status?.power!=='on'||
                    d.status.input!==room.source||d.status.volume!==room.expected;
            }))throw Error(t('Spelerstatus gewijzigd; probeer opnieuw.'));
            const r=await apiFetch(drag?'/api/volume-drag':'/api/volume-step',{
                method:'POST',
                headers:{'Content-Type':'application/json','X-Home-Token':token},
                body:JSON.stringify({rooms:requested})
            });
            const j=await r.json();
            if(!r.ok)throw Error(j.error||t('Volumefout'));
            if(!Array.isArray(j.rooms)||j.rooms.length!==requested.length||
                requested.some(room=>!j.rooms.some(row=>row.ip===room.ip&&
                    Number.isFinite(row.volume)&&row.done===true)))
                throw Error(t('Volumefout'));
            for(const room of requested) {
                const row=j.rooms.find(row=>row.ip===room.ip);
                const d=device(room.ip);
                if(d?.device_id===room.device_id)d.status.volume=row.volume;
            }
            return true;
        } catch(e) {
            toast(e.message,true);
            return false;
        }
    })();
    volumeFlight=task;
    try{
        const confirmed=await task;
        if(!confirmed)cancelVolumeGesture();
    }finally{
        volumeFlight=null;
        if(!volumeDragging&&!volumeDragPending)volumePreview=null;
        renderVolumeReadback();
        if(volumeDragPending&&!busy&&!document.hidden)flushDragTarget();
        else if(!busy&&!volumeDragging)await refresh(true);
    }
}

function renderVolumeReadback() {
    renderMaster();
    for(const [ip,{slider,output}] of volumeControls) {
        const d=device(ip);
        if(!d?.online||!Number.isFinite(d.status?.volume))continue;
        if(volumePreview?.slider!==slider)slider.value=d.status.volume;
        output.textContent=String(d.status.volume);
    }
}

// The wrapper owns pointer events so tapping the track cannot move the native
// thumb. Only a gesture that starts on the thumb can continuously drag it.
function bindVolumeGesture(track,slider,confirmed,request,capture=()=>null) {
    const canStep=()=>!slider.disabled&&!busy&&!volumeFlight&&!document.hidden;
    function selected(g,x) {
        const ratio=Math.max(0,Math.min(1,(x-g.left)/g.width));
        return g.min+ratio*(g.max-g.min);
    }
    function issueTap(g,value) {
        if(g.issued||!canStep())return;
        g.issued=true;
        if(Number.isFinite(value)&&Math.abs(value-g.current)>1e-8)request(value,false,g);
    }
    function moveThumb(g,x) {
        if(busy||document.hidden||slider.disabled)return;
        // Keep the relative grab offset, with native step rounding, instead
        // of jumping the thumb's center under the pointer on first movement.
        const raw=g.current+(x-g.x)/g.width*(g.max-g.min);
        const step=Number(slider.step)||1;
        const maxTicks=Math.floor((g.max-g.min)/step+1e-9);
        const ticks=Math.min(maxTicks,Math.max(0,Math.round((raw-g.min)/step)));
        const value=Number((g.min+ticks*step).toFixed(10));
        if(value===g.lastTarget)return;
        g.dragged=true;
        g.lastTarget=value;
        volumePreview=g;
        slider.value=value;
        request(value,true,g);
    }
    function finish(event,cancel=false) {
        const g=volumeGesture;
        if(!g||g.track!==track||g.id!==event.pointerId)return;
        if(cancel){
            cancelVolumeGesture();
            renderVolumeReadback();
            return;
        }
        const dx=event.clientX-g.x,dy=event.clientY-g.y;
        if(g.nearThumb) {
            if(g.dragged||(Math.abs(dx)>=4&&Math.abs(dx)>Math.abs(dy)))
                moveThumb(g,event.clientX);
        }else if(!g.issued && Math.abs(dy)<=Math.max(8,Math.abs(dx))){
            issueTap(g,selected(g,event.clientX));
        }
        volumeGesture=null;
        volumeDragging=false;
        if(!volumeFlight&&!volumeDragPending){
            volumePreview=null;
            renderVolumeReadback();
        }
    }
    track.onpointerdown=event=>{
        if(event.button!==0||event.isPrimary===false||volumeGesture||!canStep())return;
        const current=confirmed(),min=Number(slider.min),max=Number(slider.max);
        const box=slider.getBoundingClientRect();
        // Native thumbs travel within the ends of the input's border box.
        const inset=Math.min(12,box.width/4),width=box.width-2*inset;
        if(!Number.isFinite(current)||max<=min||width<=0)return;
        const left=box.left+inset,center=left+(current-min)/(max-min)*width;
        const g={track,slider,id:event.pointerId,x:event.clientX,y:event.clientY,
            current,min,max,left,width,nearThumb:Math.abs(event.clientX-center)<=inset,
            issued:false,dragged:false,lastTarget:current,snapshot:capture()};
        volumeGesture=g;
        volumeDragging=true;
        track.setPointerCapture?.(event.pointerId);
        // Mouse track clicks take one step immediately. Touch track taps
        // wait for release/horizontal intent so scrolling does not raise volume.
        if(event.pointerType!=='touch'&&!g.nearThumb)issueTap(g,selected(g,event.clientX));
    };
    track.onpointermove=event=>{
        const g=volumeGesture;
        if(!g||g.track!==track||g.id!==event.pointerId)return;
        const dx=event.clientX-g.x,dy=event.clientY-g.y;
        if(g.nearThumb) {
            if(g.dragged||(Math.abs(dx)>=4&&Math.abs(dx)>Math.abs(dy)))
                moveThumb(g,event.clientX);
        }else if(!g.issued&&Math.abs(dx)>=4&&Math.abs(dx)>Math.abs(dy))
            issueTap(g,selected(g,event.clientX));
    };
    track.onpointerup=event=>finish(event);
    track.onpointercancel=event=>finish(event,true);
    track.onlostpointercapture=event=>finish(event,true);
    slider.onkeydown=event=>{
        const direction={ArrowRight:1,ArrowUp:1,PageUp:1,End:1,
            ArrowLeft:-1,ArrowDown:-1,PageDown:-1,Home:-1}[event.key];
        if(!direction)return;
        event.preventDefault();
        if(event.repeat||!canStep())return;
        request(Number(direction>0?slider.max:slider.min));
    };
    // Accessibility technology may adjust the range without a keyboard event.
    slider.oninput=()=>{
        const value=Number(slider.value);
        slider.value=confirmed();
        if(canStep())request(value);
    };
}

function bindRoomVolume(track,slider,output,d) {
    volumeControls.set(d.ip,{slider,output});
    bindVolumeGesture(track,slider,()=>device(d.ip)?.status?.volume,(value,drag=false)=>{
        const rooms=[{ip:d.ip,device_id:d.device_id,source:d.status.input,value}];
        if(drag)requestDragTarget(rooms);
        else requestVolumeStep(rooms);
    });
}

function allStandby(){return state.devices.length>0&&state.devices.every(d=>d.online&&d.status?.power==='standby')}
function dashboardPower(observed=state.dashboard_context,resuming=allStandby()&&!state.dashboard_recovery_required){
    return action({action:'dashboard_power',dashboard_context:observed},'/api/action',resuming?t('Luisterselectie hervatten…'):t('Alle mediaspelers uitschakelen…'));
}
function renderDashboardPower(active){
    const button=$('mainPower'), observed=state.dashboard_context;
    button.disabled=!state.dashboard_power_available;
    button.classList.toggle('on',active||Boolean(state.dashboard_recovery_required));
    const resuming=allStandby()&&!state.dashboard_recovery_required;
    const label=resuming?t('Luisterselectie hervatten'):t('Alles uit');
    button.setAttribute('aria-label',label);
    button.title=label;
    button.onclick=()=>dashboardPower(observed,resuming);
}
function cmd(ip,kind,value,observed=state.power_context){return action({action:'device',ip,kind,value,...(kind==='power'?{power_context:observed}:{})})}
function options(select,values,value,label){select.replaceChildren();if(label)select.append(new Option(label,''));for(const [v,t] of values)select.append(new Option(t,v));select.value=value||''}
function btn(label,cls,fn){let b=el('button',cls,label);b.onclick=fn;return b}
function groupIPs(d){if(!d?.dist||groupRole(d)==='none')return [];return state.devices.filter(x=>x.dist?.group_id===d.dist.group_id).map(x=>x.ip)}

function masterTargets() {
    const m = target();
    if (!m?.online || m.status?.power !== 'on')
        return [];

    let ips = groupIPs(m);
    if (!ips.length) {
        ips = [m.ip];
        const sat = device(state.satellite);

        if (m.ip === state.main &&
            m.status.input === 'phono' &&
            sat && groupRole(sat) === 'none' &&
            ['cd','line_cd'].includes(sat.status?.input))
            ips.push(sat.ip);
    }

    return ips.map(device).filter(d =>
        d?.online &&
        d.status?.power === 'on' &&
        Number.isFinite(d.status.volume) &&
        Number.isFinite(d.volume_range?.min) &&
        Number.isFinite(d.volume_range?.max)
    );
}

function masterRange(d) {
    const r = d.volume_range;
    return {
        min: r.min,
        max: Math.min(r.max, d.status.max_volume ?? r.max)
    };
}

function masterPercent(d) {
    const r = masterRange(d);
    return Math.max(0, Math.min(100,
        100 * (d.status.volume-r.min) /
        Math.max(1,r.max-r.min)
    ));
}

function snapshotMaster() {
    const ds = masterTargets();
    const m = ds.find(d => d.ip === target()?.ip);
    if (!m) return null;

    return {
        start: Math.round(masterPercent(m)),
        rooms: ds.map(d => ({
            ip: d.ip,
            device_id: d.device_id,
            source: d.status.input,
            percent: masterPercent(d),
            range: masterRange(d)
        }))
    };
}

function renderMaster() {
    const ds = masterTargets();
    const m = ds.find(d => d.ip === target()?.ip);
    const slider = $('masterSlider');

    slider.disabled = !m;
    const percent = m ? Math.round(masterPercent(m)) : 0;
    if(volumePreview?.slider!==slider)slider.value = percent;
    $('masterValue').textContent = m ? percent+'%' : '--';
    $('masterRooms').textContent = ds.length
        ? ds.map(d=>d.name).join(' · ')
        : t('Geen actieve ruimtes');
}

function moveMaster(value,drag=false,gesture=null) {
    const snapshot=gesture?.snapshot||snapshotMaster();
    if(!snapshot)return;
    const delta=value-snapshot.start;
    const rooms=snapshot.rooms.map(room=>{
        const r=room.range;
        const pct=Math.max(0,Math.min(100,room.percent+delta));
        return {ip:room.ip,device_id:room.device_id,source:room.source,
            value:r.min+(r.max-r.min)*pct/100};
    });
    if(drag)requestDragTarget(rooms);
    else requestVolumeStep(rooms);
}

bindVolumeGesture($('masterVolumeTrack'),$('masterSlider'),
    ()=>snapshotMaster()?.start,moveMaster,snapshotMaster);


function selectableInputs(d) {
    const inputs=[...new Set((d?.inputs||[]).filter(s=>!['','mc_link','airplay','napster'].includes(s.toLowerCase())))];
    return ['net_radio','spotify'].filter(s=>inputs.includes(s)).concat(inputs.filter(s=>!['net_radio','spotify'].includes(s)));
}

function populateSourceSelect(select,d,menu,observed) {
    // Never render a dropdown for a client, even if an old menu snapshot
    // still names that player as leader. The server verifies this independently.
    const role=d?.dist?.role;
    if(!observed||!d?.online||d.status?.power!=='on'||
        !['none','server'].includes(role)||state.source_menus?.ip!==d.ip) return false;
    const choices=state.source_menus[menu];
    if(!Array.isArray(choices)||!choices.length) return false;
    const current=d.status?.input;
    const values=choices.map(s=>[s,title(s,d)]);
    if(!choices.includes(current)) values.unshift(['',title(current,d)||t('Bron kiezen')]);
    options(select,values,choices.includes(current)?current:'');
    if(select.options[0]?.value==='') select.options[0].disabled=true;
    select.onchange=()=>{
        const value=select.value;
        select.blur();
        if(choices.includes(value)) action({action:'device',ip:d.ip,kind:'source',value,menu,power_context:observed});
    };
    return true;
}

let nowPlaying = null;
let npLoading = false;


let playbackSending = false;

function mediaLeader(d){
    return Boolean(state.power_context&&d?.online&&d.status?.power==='on'&&
        ['none','server'].includes(d.dist?.role)&&state.source_menus?.ip===d.ip);
}
function renderTransport(m) {
    const p = nowPlaying;
    const valid = mediaLeader(m) && p &&
        p.ip === m.ip &&
        p.input === m.status?.input &&
        m.status?.power === 'on' &&
        ['spotify','net_radio','server',
         'usb','airplay','bluetooth'].includes(p.input);

    const flags = valid ? Number(p.attribute || 0) : 0;
    const playing = valid && p.playback === 'play';

    $('transport').hidden = !allStandby() && !(flags & 29);
    $('previousTrack').disabled =
        playbackSending || !(flags & 8);
    $('nextTrack').disabled =
        playbackSending || !(flags & 16);
    $('playPause').disabled =
        playbackSending || !(flags & (playing ? 4 : 1));

    $('playPause').textContent = playing ? 'Ⅱ' : '▶';
    $('playPause').setAttribute(
        'aria-label', playing ? t('Pauzeren') : t('Afspelen')
    );
}

async function sendPlayback(command) {
    const m = target();
    if (!mediaLeader(m) || busy || playbackSending) return;

    playbackSending = true;
    renderTransport(m);

    try {
        await action({
            action:'playback',
            ip:m.ip,
            command,power_context:state.power_context
        });

        await refreshNowPlaying();

    } finally {
        playbackSending = false;
        renderTransport(target());
        setTimeout(refreshNowPlaying,1200);
    }
}

$('previousTrack').onclick =
    () => sendPlayback('previous');

$('nextTrack').onclick =
    () => sendPlayback('next');

$('playPause').onclick = () => sendPlayback(
    nowPlaying?.playback === 'play' ? 'pause' : 'play'
);


let radioData=null;
let radioIP='';
let radioLoading=false;
let radioLastRequest=0;

let radioEditing=false, radioEditBusy=false, radioGesture=null;

function setRadioEditing(value) {
    radioEditing=Boolean(value);
    $('radioPresets').classList.toggle('editing',radioEditing);
    $('editFavourites').textContent=radioEditing?t('Gereed'):t('Bewerk favorieten');
    $('editFavourites').setAttribute('aria-pressed',String(radioEditing));
}

function visibleFavourites() {
    return (radioData?.presets||[]).map((station,i)=>({...station,slot:i+1}))
        .filter(x=>x.input==='net_radio' && x.text).slice(0,8);
}

function previewFavouriteMove(slots,from,to) {
    const order=[...slots], start=order.indexOf(from), end=order.indexOf(to);
    if(start<0 || end<0 || start===end)return order;
    order.splice(end,0,order.splice(start,1)[0]);
    return order;
}

function clearRadioGesture() {
    const g=radioGesture;
    if(!g)return;
    clearTimeout(g.timer);
    for(const tile of g.tiles) {
        tile.style.order='';
        tile.classList.toggle('dragging',false);
    }
    radioGesture=null;
}

function beginRadioGesture(e,slot) {
    if(e.button!==0 || radioGesture || radioEditBusy || busy || radioLoading)return;
    const tiles=[...$('radioPresets').querySelectorAll('.radio-favourite')];
    const g={pointer:e.pointerId,from:slot,to:slot,x:e.clientX,y:e.clientY,
        tiles,rects:tiles.map(tile=>tile.getBoundingClientRect()),started:radioEditing};
    radioGesture=g;
    if(!g.started)g.timer=setTimeout(()=>{
        if(radioGesture===g) {
            g.started=true;
            setRadioEditing(true);
            g.rects=g.tiles.map(tile=>tile.getBoundingClientRect());
        }
    },500);
}

function moveRadioGesture(e) {
    const g=radioGesture;
    if(!g || g.pointer!==e.pointerId)return;
    if(!g.started) {
        if(Math.hypot(e.clientX-g.x,e.clientY-g.y)>10)clearRadioGesture();
        return;
    }
    if(!g.moved && Math.hypot(e.clientX-g.x,e.clientY-g.y)<=10)return;
    g.moved=true;
    if(e.cancelable)e.preventDefault();
    const i=g.rects.findIndex(r=>e.clientX>=r.left && e.clientX<=r.right &&
        e.clientY>=r.top && e.clientY<=r.bottom);
    g.to=i<0?null:Number(g.tiles[i].dataset.slot);
    const slots=g.tiles.map(tile=>Number(tile.dataset.slot));
    const order=previewFavouriteMove(slots,g.from,g.to);
    for(const tile of g.tiles) {
        tile.style.order=String(order.indexOf(Number(tile.dataset.slot)));
        tile.classList.toggle('dragging',Number(tile.dataset.slot)===g.from);
    }
}

function endRadioGesture(e,cancel=false) {
    const g=radioGesture;
    if(!g || g.pointer!==e.pointerId)return;
    if(g.started && !cancel)moveRadioGesture(e);
    const move=g.started && g.moved && !cancel && g.to!==null && g.from!==g.to;
    clearRadioGesture();
    if(move)void editFavourite('radio_move',g.from,g.to);
}

async function editFavourite(kind,from,to) {
    if(!radioEditing || radioEditBusy || busy || !radioData ||
        !mediaLeader(target())||target()?.ip!==radioIP)return;
    const ip=radioIP;
    const snapshot=radioData.presets.map(x=>[x.input,x.text??'']);
    radioEditBusy=true;
    $('radioPresets').classList.toggle('saving',true);
    try {
        await action({action:kind,ip,from,to,snapshot,power_context:state.power_context});
    } finally {
        radioEditBusy=false;
        $('radioPresets').classList.toggle('saving',false);
        if(radioIP===ip) {
            // Never assume a write succeeded, even after an error response.
            // Remove stale slots until the receiver list can be read again.
            radioData=null;
            radioCards();
            await refreshRadioList(true);
            if(!radioData)setRadioEditing(false);
        }
    }
}

function radioEditControl(e) {
    return Boolean(e.target.closest?.('.radio-favourite, #editFavourites'));
}

// Consume an outside tap instead of activating another dashboard control.
document.addEventListener('pointerdown',e=>{
    if(radioEditing && !radioEditControl(e)) {
        e.preventDefault();
        e.stopImmediatePropagation();
    }
},true);
document.addEventListener('click',e=>{
    if(radioEditing && !radioEditControl(e)) {
        e.preventDefault();
        e.stopImmediatePropagation();
        clearRadioGesture();
        setRadioEditing(false);
    }
},true);
document.addEventListener('pointermove',moveRadioGesture,{passive:false});
document.addEventListener('pointerup',e=>endRadioGesture(e));
document.addEventListener('pointercancel',e=>endRadioGesture(e,true));
document.addEventListener('keydown',e=>{
    if(e.key==='Escape' && radioEditing) {
        e.preventDefault();
        e.stopImmediatePropagation();
        clearRadioGesture();
        setRadioEditing(false);
        $('editFavourites').focus();
    }
},true);
$('editFavourites').onclick=()=>{
    if(!radioEditBusy && visibleFavourites().length)setRadioEditing(!radioEditing);
};

function stationKey(name) {
    return String(name||'').split(' (')[0]
        .trim().toLowerCase();
}

function radioArtworkURL(logo){
    if(typeof logo!=='string'||new TextEncoder().encode(logo).length>4096)return '';
    try {
        const value=logo.trim();
        if(/[\x00-\x20\x7f\\#]/.test(value))return '';
        const url=new URL(value);
        if(url.hostname!=='static.airable.io'||url.username||url.password||
            !['http:','https:'].includes(url.protocol)||url.port||!url.pathname.startsWith('/'))return '';
        url.protocol='https:';
        return apiPath('/api/radio-artwork?url='+encodeURIComponent(url.href));
    }catch(e){return ''}
}
function appendRadioLogo(button,logo) {
    const src=radioArtworkURL(logo);
    if(!src)return;
    const img=el('img');
    img.alt='';
    img.referrerPolicy='no-referrer';
    img.loading='lazy';
    img.draggable=false;
    img.onerror=()=>{img.hidden=true};
    img.src=src;
    button.append(img);
}

function radioCards() {
    for(const [kind,items,id] of [
        ['preset',radioData?.presets,'radioPresets'],
        ['recent',radioData?.recent,'radioRecent']
    ]) {
        const container=$(id);
        container.replaceChildren();

        const stations=kind==='preset'?visibleFavourites():(items||[]).filter(x=>
            x.input==='net_radio' && x.text
        ).slice(0,8);

        if(radioData && !stations.length) {
            container.append(el('div','radio-empty',
                kind==='preset'
                    ? t('Nog geen opgeslagen favorieten.')
                    : t('Geen recente stations.')));
        }

        for(const station of stations) {
            const b=btn('','radio-station',async()=>{
                if(radioEditing || radioEditBusy || radioGesture||!mediaLeader(target())||target()?.ip!==radioIP)return;
                if(await action({
                    action:'radio_select',
                    ip:radioIP,
                    kind:kind,
                    name:station.text,power_context:state.power_context
                })) {
                    setTimeout(refreshNowPlaying,300);
                    setTimeout(()=>refreshRadioList(true),1200);
                }
            });

            b.dataset.station=stationKey(station.text);
            b.setAttribute('aria-label',station.text);

            const match=(radioData.recent||[]).find(x=>
                stationKey(x.text)===stationKey(station.text)
            );

            const logo=station.albumart_url||match?.albumart_url;

            appendRadioLogo(b,logo);

            b.append(el('span',null,
                station.text.split(' (')[0]));

            if(kind==='preset') {
                const tile=el('div','radio-favourite');
                tile.dataset.slot=String(station.slot);
                b.onpointerdown=e=>beginRadioGesture(e,station.slot);
                b.ondragstart=e=>e.preventDefault();
                b.oncontextmenu=e=>{e.preventDefault();if(!radioEditBusy)setRadioEditing(true)};
                const remove=btn('−','radio-remove',()=>editFavourite('radio_remove',station.slot));
                remove.setAttribute('aria-label',t('Verwijder favoriet {name}',{name:station.text}));
                const controls=el('div','radio-edit-controls');
                const index=stations.indexOf(station);
                for(const [delta,label,key] of [[-1,'←','Verplaats {name} naar voren'],[1,'→','Verplaats {name} naar achteren']]) {
                    const peer=stations[index+delta];
                    const move=btn(label,'radio-move',()=>peer&&editFavourite('radio_move',station.slot,peer.slot));
                    move.disabled=!peer;
                    move.setAttribute('aria-label',t(key,{name:station.text}));
                    controls.append(move);
                }
                tile.append(b,remove,controls);
                container.append(tile);
            } else container.append(b);
        }

    }
    $('editFavourites').hidden=!visibleFavourites().length;
    // Keep edit mode across successful moves/deletions; no stations means done.
    if(radioData && !visibleFavourites().length)setRadioEditing(false);
    highlightRadio();
}

function highlightRadio() {
    const current=stationKey(nowPlaying?.artist);

    document.querySelectorAll('.radio-station').forEach(b=>{
        b.classList.toggle(
            'active',current && b.dataset.station===current
        );
    });
}

async function refreshRadioList(force=false) {
    const m=target();

    if(!mediaLeader(m) ||
       m.status?.input!=='net_radio' ||
       radioLoading || busy || volumeFlight || radioEditBusy || radioGesture || (radioEditing && !force) || volumeDragging ||
       document.hidden) return;

    if(!force && Date.now()-radioLastRequest<15000) return;

    radioLoading=true;
    radioLastRequest=Date.now();

    try {
        const r=await apiFetch(
            '/api/radio-list?ip='+encodeURIComponent(m.ip),
            {cache:'no-store'}
        );
        const data=await r.json();

        if(!r.ok) throw Error(data.error);

        if(mediaLeader(target())&&target()?.ip===m.ip &&
           target()?.status?.input==='net_radio' && !radioGesture && !radioEditBusy &&
           (!radioEditing || force)) {
            radioIP=m.ip;
            radioData=data;
            radioCards();
        }

    } catch(e) {
        $('radioRecent').textContent=e.message;
        if(!radioData)setRadioEditing(false);
    } finally {
        radioLoading=false;
    }
}

function renderRadioPanel(m) {
    const visible=Boolean(
        mediaLeader(m) && m.status?.input==='net_radio'
    );

    $('radioPanel').hidden=!visible;
    if($('radioFavouritesContent').hidden && radioEditing) {clearRadioGesture();setRadioEditing(false);}
    if($('radioSearchDialog').open && (!visible || m.ip!==searchIP)) $('radioSearchDialog').close();

    if(!visible) {
        clearRadioGesture();
        setRadioEditing(false);
        radioData=null;
        radioIP='';
        radioLastRequest=0;
        return;
    }

    if(radioIP!==m.ip) {
        clearRadioGesture();
        setRadioEditing(false);
        radioIP=m.ip;
        radioData=null;
        radioLastRequest=0;
        radioCards();
    }

    $('saveStation').disabled=!(
        nowPlaying?.ip===m.ip &&
        nowPlaying?.input==='net_radio' &&
        nowPlaying?.playback==='play'
    );

    highlightRadio();

    if(!radioData) refreshRadioList();
}

// Browse the active Yamaha device, not the local favourites or recent history.
let searchIP='', searchContext=null, searchQuery='', searchNext=null, searchGeneration=0, searchBusy=false;

function openRadioSearch() {
    const m=target();
    if(!mediaLeader(m) || m.status?.input!=='net_radio') return;
    searchIP=m.ip;searchContext=state.power_context;
    searchQuery='';
    searchNext=null;
    searchGeneration++;
    searchBusy=false;
    $('radioSearchInput').value='';
    $('radioSearchResults').replaceChildren();
    $('radioSearchStatus').textContent='';
    $('radioSearchMore').hidden=true;
    $('radioSearchSubmit').disabled=false;
    $('radioSearchDialog').showModal();
    $('radioSearchInput').focus();
}

async function radioSearchRequest(data) {
    if(!mediaLeader(target())||target()?.ip!==searchIP)throw Error(t('Spelerstatus gewijzigd; probeer opnieuw.'));
    const response=await apiFetch('/api/radio-search',{
        method:'POST',
        headers:{'Content-Type':'application/json','X-Home-Token':token},
        body:JSON.stringify({ip:searchIP,power_context:searchContext,...data})
    });
    const result=await response.json();
    if(!response.ok) throw Error(result.error||t('Opdracht mislukt'));
    return result;
}

async function loadRadioSearch(more=false) {
    if(searchBusy || (more && searchNext===null)) return;
    if(!more) {
        searchQuery=$('radioSearchInput').value.trim();
        if(!searchQuery) return;
        $('radioSearchResults').replaceChildren();
        searchNext=null;
    }
    const generation=searchGeneration;
    searchBusy=true;
    $('radioSearchSubmit').disabled=true;
    $('radioSearchMore').disabled=true;
    $('radioSearchStatus').textContent=t('Radiostations zoeken…');
    try {
        const response=await radioSearchRequest({
            query:searchQuery,offset:more?searchNext:0
        });
        if(generation!==searchGeneration || !$('radioSearchDialog').open) return;
        for(const station of response.results) {
            const b=btn('','radio-search-result',()=>playRadioSearch(station));
            appendRadioLogo(b,station.thumbnail);
            b.append(el('span',null,station.text));
            $('radioSearchResults').append(b);
        }
        searchNext=response.next;
        $('radioSearchMore').hidden=searchNext===null;
        $('radioSearchStatus').textContent=$('radioSearchResults').children.length
            ? '' : searchNext===null?t('Geen radiostations gevonden.'):t('Geen resultaten op deze pagina.');
    } catch(e) {
        if(generation===searchGeneration) $('radioSearchStatus').textContent=e.message;
    } finally {
        if(generation===searchGeneration) {
            searchBusy=false;
            $('radioSearchSubmit').disabled=false;
            $('radioSearchMore').disabled=false;
        }
    }
}

async function playRadioSearch(station) {
    if(searchBusy) return;
    searchBusy=true;
    const generation=searchGeneration;
    $('radioSearchStatus').textContent=t('Station starten…');
    try {
        await radioSearchRequest({operation:'play',query:searchQuery,offset:station.index,name:station.text});
        if(generation!==searchGeneration) return;
        $('radioSearchDialog').close();
        setTimeout(refreshNowPlaying,300);
        setTimeout(()=>refreshRadioList(true),1200);
    } catch(e) {
        if(generation===searchGeneration) $('radioSearchStatus').textContent=e.message;
    } finally {
        if(generation===searchGeneration) searchBusy=false;
    }
}

$('radioSearchOpen').onclick=openRadioSearch;
$('radioSearchForm').onsubmit=e=>{
    e.preventDefault();
    // iOS keeps the software keyboard open unless the input loses focus.
    $('radioSearchInput').blur();
    return loadRadioSearch();
};
$('radioSearchMore').onclick=()=>loadRadioSearch(true);
$('radioSearchDialog').addEventListener('close',()=>{searchGeneration++;searchBusy=false;});

$('saveStation').onclick=async()=>{
    const m=target();
    if(!mediaLeader(m) || busy) return;

    if(await action({action:'radio_save',ip:m.ip,power_context:state.power_context})) {
        setTimeout(()=>refreshRadioList(true),800);
        setTimeout(()=>refreshRadioList(true),2200);
    }
};

$('refreshRadio').onclick=()=>refreshRadioList(true);

setInterval(refreshRadioList,20000);


function renderScrollingTitle(text) {
    const heading = $('now');
    let span = heading.firstElementChild;

    if (!span ||
        !span.classList.contains('np-title-text') ||
        span.textContent !== text) {

        span = document.createElement('span');
        span.className = 'np-title-text';
        span.textContent = text;
        heading.replaceChildren(span);
    }

    function measure() {
        const current = heading.firstElementChild;
        if (!current || !heading.clientWidth) return;

        const overflow = Math.max(0,
            Math.ceil(current.scrollWidth - heading.clientWidth));

        if (current.dataset.overflow === String(overflow)) return;
        current.dataset.overflow = String(overflow);

        current.style.setProperty('--np-shift',
            '-'+overflow+'px');

        current.style.setProperty('--np-duration',
            Math.max(6, overflow / 24 + 3)+'s');

        current.classList.toggle('np-marquee', overflow > 2);
    }

    if (!heading._npObserver &&
        typeof ResizeObserver !== 'undefined') {
        heading._npObserver = new ResizeObserver(measure);
        heading._npObserver.observe(heading);
    }

    measure();
}

function renderNowPlaying(m) {
renderRadioPanel(m);
renderTransport(m);
    const p = nowPlaying;
    const valid = m && p &&
        p.ip === m.ip &&
        p.input === m.status?.input &&
        m.status?.power === 'on' &&
        ['play','pause'].includes(p.playback);

    const idle=allStandby();
    renderScrollingTitle(idle ? t('Standby') : valid && p.track
        ? p.track
        : m ? title(m.status?.input,m) : t('Geen apparaat'));

    $('npArtist').textContent = valid ? p.artist || '' : '';
    $('npAlbum').textContent = valid ? p.album || '' : '';

    $('mainName').textContent = state.dashboard_recovery_required
        ? t('Herstel MusicCast met Alles uit of een luisterpreset.')
        : idle
        ? (state.dashboard_power_available?t('Hervat vorige luisterselectie'):t('Kies een luisterpreset of speler.'))
        : m
        ? title(m.status?.input,m)+' · '+m.name
        : t('Kies je hoofdversterker in Instellingen');

    $('mainName').hidden = !state.dashboard_recovery_required && Boolean(valid && p.track);

    const image = $('albumArt');

    const vinyl = m?.online && m.ip === state.main &&
        m.status?.power === 'on' && m.status?.input === 'phono';
    const url = vinyl ? vinylArtURL() :
        valid && p.albumart_url?.startsWith('/YamahaRemoteControl/AlbumART/')
            ? 'http://'+m.ip+p.albumart_url : '';

    if (url) {
        if (image.getAttribute('src') !== url) {
            image.hidden = true;
            $('artFallback').hidden = false;
            image.onload = () => {
                image.hidden = false;
                $('artFallback').hidden = true;
            };
            image.onerror = () => {
                image.hidden = true;
                $('artFallback').hidden = false;
            };
            image.src = url;
        }
    } else {
        image.onload = image.onerror = null;
        image.hidden = true;
        image.removeAttribute('src');
        $('artFallback').hidden = false;
    }
}

async function refreshNowPlaying() {
    if (npLoading || busy || volumeFlight || volumeDragging ||
        document.hidden) return;

    const m = target();
    const sources = [
        'spotify','net_radio','server',
        'usb','airplay','bluetooth'
    ];

    if (!m?.online ||
        m.status?.power !== 'on' ||
        !sources.includes(m.status?.input)) {
        nowPlaying = null;
        renderNowPlaying(m);
        return;
    }

    npLoading = true;

    try {
        const response = await apiFetch(
            '/api/now-playing?ip='+encodeURIComponent(m.ip),
            {cache:'no-store'}
        );
        const data = await response.json();

        if (!response.ok)
            throw Error(data.error);

        nowPlaying = {...data,ip:m.ip};
        renderNowPlaying(target());

    } catch(e) {
        nowPlaying = null;
        renderNowPlaying(target());

    } finally {
        npLoading = false;
    }
}

setInterval(refreshNowPlaying,2000);
setTimeout(refreshNowPlaying,1500);


function roomPower(d,active,observed) {
    return action({action:'device',ip:d.ip,kind:'power',value:active?'standby':'on',power_context:observed},
        '/api/action',t(active?'Mediaspeler {name} uitschakelen…':'Mediaspeler {name} inschakelen…',{name:d.name}));
}

function roomMuteButton(d,active) {
    const muted=d.status?.mute;
    if(!d.online||!d.device_id||!d.functions?.includes('mute')||typeof muted!=='boolean')return null;
    const b=btn('','icon room-mute'+(muted?' muted':''),()=>action({action:'device',ip:d.ip,kind:'mute',value:!muted,device_id:d.device_id}));
    b.type='button';
    b.setAttribute('aria-label',t('Dempen {name}',{name:d.name}));
    b.setAttribute('aria-pressed',String(muted));
    b.title=t(muted?'Geluid aan':'Mute');
    b.disabled=!active;
    b.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M3 9h4l5-4v14l-5-4H3z"/>'+
        (muted?'<path d="m16 9 5 6m0-6-5 6"/>':'<path d="M16 9a4 4 0 0 1 0 6m3-9a8 8 0 0 1 0 12"/>')+'</svg>';
    return b;
}

const presetSlots=Array.from({length:6},(_,i)=>'preset_'+(i+1));
const presetIcons={sun:'☀',music:'♫',radio:'≋',home:'⌂',moon:'☾',record:'▣',tv:'▣'};
function presetIconURL(id) {
    return '/preset-icons/'+(Object.hasOwn(presetIcons,id)||id==='resync'?id:'music')+'.png';
}
function presetArtwork(id) {
    const image=el('img','preset-icon');
    image.src=presetIconURL(id);image.alt='';image.setAttribute('aria-hidden','true');
    return image;
}
let lastPresetChoice=null;
function rememberPresetChoice(id) {
    lastPresetChoice=id;
    try{uiStorage.setItem('home-audio-preferred-preset',id)}catch{}
}
function preferredPresetChoice() {
    try{return uiStorage.getItem('home-audio-preferred-preset')||lastPresetChoice}catch{return lastPresetChoice}
}

function presetIconName(id) {
    const keys={sun:'Zon',music:'Music',radio:'Radio',home:'Huis',moon:'Maan',record:'Vinyl',tv:'Televisie'};
    return t(keys[id]||id);
}
function presetDevice(id) {
    const matches=state.devices.filter(d=>d.device_id===id);
    return matches.length===1 ? matches[0] : undefined;
}
function presetSource(src,d) {
    return src==='cd' && d?.inputs?.includes('line_cd') ? 'line_cd' : src;
}
function presetActive(p) {
    if(state.dashboard_recovery_required||!p.rooms?.[0]?.source)return false;
    const rooms=p.rooms.map(r=>presetDevice(r.device_id));
    if(!rooms.every(d=>d?.online && d.status?.power==='on'))return false;
    const m=rooms[0];
    if(!state.devices.every(d=>rooms.includes(d) ||
        (d.online && d.status?.power==='standby')))return false;
    if(rooms.length===1)return m.dist?.role==='none' &&
        m.status.input===presetSource(p.rooms[0].source,m);
    const peers=(m.dist?.client_list||[]).map(x=>typeof x==='string'?x:x.ip_address);
    return m.status.input===presetSource(p.rooms[0].source,m) &&
        m.dist?.role==='server' && peers.length===rooms.length-1 &&
        rooms.slice(1).every(d=>peers.includes(d.ip) && d.dist?.role==='client' &&
            d.dist.group_id===m.dist.group_id);
}
function presetDescription(p) {
    if(!p.rooms?.[0]?.source)return t('Preset opnieuw configureren');
    const first=presetDevice(p.rooms[0].device_id);
    const src=title(p.rooms[0].source,first);
    return [src,...p.rooms.map(r=>presetDevice(r.device_id)?.name||t('Onbekende ruimte'))].join(' · ');
}
function vinylPresetActive() {
    if(!state.show_vinyl||state.dashboard_recovery_required)return false;
    const a=state.devices.find(d=>d.ip===state.main);
    const b=state.devices.find(d=>d.ip===state.satellite);
    return Boolean(a?.online&&a.status?.power==='on'&&a.status?.input==='phono'&&
        a.dist?.role==='none'&&(!state.satellite||(b?.online&&b.status?.power==='on'&&
        ['cd','line_cd'].includes(b.status?.input)&&b.dist?.role==='none'))&&
        state.devices.every(d=>d.ip===state.main||d.ip===state.satellite||
            (d.online&&d.status?.power==='standby'&&d.dist?.role==='none')));
}
function activePresetTile() {
    if(state.dashboard_recovery_required)return null;
    const saved=(state.presets||[]).filter(presetActive).map(p=>p.id);
    const vinyl=vinylPresetActive(), whole=Boolean(state.group_shortcuts?.whole?.active);
    const choice=preferredPresetChoice();
    if(saved.includes(choice)||(choice==='vinyl'&&vinyl)||(choice==='whole'&&whole))return choice;
    if(vinyl)return 'vinyl';
    if(saved.length===1)return saved[0];
    if(!saved.length&&whole)return 'whole';
    return null;
}
// Keep mounted tile nodes from initial touch until drop. Ordinary refreshes
// still update the rest of the dashboard, but cannot tear down the gesture.
let presetEditing=false,presetGesture=null,presetOrder=null,presetOutsideTap=false;
const presetSpecials={};
function loadPresetOrder() {
    if(presetOrder)return presetOrder;
    try{presetOrder=normalizedPresetOrder(JSON.parse(uiStorage.getItem('home-audio-preset-order')||'null'))}
    catch{presetOrder=normalizedPresetOrder(null)}
    return presetOrder;
}
function savePresetOrder(order) {
    presetOrder=order;
    try{uiStorage.setItem('home-audio-preset-order',JSON.stringify(order))}catch{}
}
function renderListeningPresets(selected=activePresetTile()) {
    if(presetEditing||presetGesture)return;
    const container=$('customPresets');
    for(const id of ['vinyl','whole','repair']){
        if(!presetSpecials[id])presetSpecials[id]=$(id).closest('.preset-tile');
    }
    const items={whole:presetSpecials.whole,repair:presetSpecials.repair};
    if(state.show_vinyl)items.vinyl=presetSpecials.vinyl;
    // Keep the hidden special button mounted for other dashboard renderers.
    presetSpecials.vinyl.hidden=!state.show_vinyl;
    $('vinyl').hidden=!state.show_vinyl;
    for(const p of state.presets||[]) {
        const active=selected===p.id;
        const b=btn('', 'preset mood'+(active?' active':''),()=>action({action:'activate_preset',id:p.id},'/api/action',t('Preset {name} activeren…',{name:p.name})));
        b.setAttribute('aria-pressed',String(active));
        b.disabled=!p.rooms?.[0]?.source||!p.rooms.every(r=>presetDevice(r.device_id)?.online);
        const description=presetDescription(p);
        b.append(presetArtwork(p.icon),el('b',null,p.name),el('small',null,description));
        b.title=description;
        const tile=el('div','preset-tile');tile.dataset.presetTile=p.id;tile.append(b);items[p.id]=tile;
    }
    const order=visiblePresetOrder(loadPresetOrder(),Object.keys(items));
    container.replaceChildren(...order.map(id=>items[id]),...(!state.show_vinyl?[presetSpecials.vinyl]:[]));
}
function presetTiles(){
    return [...$('customPresets').querySelectorAll('.preset-tile:not([hidden])')];
}
function setPresetEditing(value) {
    presetEditing=Boolean(value);
    $('customPresets').classList.toggle('editing',presetEditing);
    $('editPresets').textContent=t(presetEditing?'Gereed':'Herschik presets');
    $('editPresets').setAttribute('aria-pressed',String(presetEditing));
    $('presetReorderHint').hidden=!presetEditing;
    for(const tile of presetTiles()){
        if(presetEditing){
            tile.tabIndex=0;
            tile.setAttribute('role','group');
            tile.setAttribute('aria-describedby','presetReorderHint');
            tile.setAttribute('aria-label',tile.querySelector('b').textContent);
            tile.querySelector('button').tabIndex=-1;
        }else{
            tile.removeAttribute('tabindex');
            tile.removeAttribute('role');
            tile.removeAttribute('aria-describedby');
            tile.removeAttribute('aria-label');
            tile.querySelector('button').removeAttribute('tabindex');
        }
    }
    if(!presetEditing)renderListeningPresets();
}
function clearPresetGesture() {
    const g=presetGesture;
    if(!g)return;
    clearTimeout(g.timer);
    if(g.frame)cancelAnimationFrame(g.frame);
    for(const tile of g.tiles){tile.style.transform='';tile.classList.remove('dragging','shifting')}
    presetGesture=null;
}
function beginPresetGesture(tile,key,x,y) {
    if(!tile||presetGesture||busy||radioEditing)return;
    const tiles=presetTiles(),from=tiles.indexOf(tile);
    if(from<0)return;
    const g={key,x,y,lastY:y,tiles,from,to:from,started:presetEditing,scroll:window.scrollY};
    presetGesture=g;
    function start(){
        if(presetGesture!==g)return;
        g.started=true;
        setPresetEditing(true);
        g.rects=tiles.map(t=>t.getBoundingClientRect());
        g.scroll=window.scrollY;
    }
    if(g.started)start();else g.timer=setTimeout(start,500);
}
function previewPresetDrag(g){
    if(!g.moved)return;
    const delta=g.lastY-g.y+window.scrollY-g.scroll;
    const origin=g.rects[g.from];
    g.to=presetDragDestination(g.rects,(origin.top+origin.bottom)/2+delta);
    for(const [i,tile] of g.tiles.entries()){
        const destination=i===g.from?i:
            g.from<i&&i<=g.to?i-1:g.to<=i&&i<g.from?i+1:i;
        tile.classList.toggle('dragging',i===g.from);
        tile.classList.toggle('shifting',i!==g.from);
        tile.style.transform='translateY('+(i===g.from?delta:g.rects[destination].top-g.rects[i].top)+'px)';
    }
}
function presetAutoScroll(g){
    if(presetGesture!==g||!g.moved)return;
    const edge=65,y=g.lastY;
    if(y<edge)window.scrollBy(0,-Math.min(14,(edge-y)/3));
    else if(y>window.innerHeight-edge)window.scrollBy(0,Math.min(14,(y-window.innerHeight+edge)/3));
    previewPresetDrag(g);
    g.frame=requestAnimationFrame(()=>presetAutoScroll(g));
}
function movePresetGesture(key,x,y,event) {
    const g=presetGesture;
    if(!g||g.key!==key)return;
    if(!g.started){
        if(Math.hypot(x-g.x,y-g.y)>10)clearPresetGesture();
        return;
    }
    if(event?.cancelable)event.preventDefault();
    if(!g.moved&&Math.hypot(x-g.x,y-g.y)<=8)return;
    g.lastY=y;g.moved=true;
    previewPresetDrag(g);
    if(!g.frame)g.frame=requestAnimationFrame(()=>presetAutoScroll(g));
}
function commitPresetMove(tiles,from,to) {
    if(from===to||to<0||to>=tiles.length)return;
    const ids=tiles.map(tile=>tile.dataset.presetTile);
    savePresetOrder(moveVisiblePreset(loadPresetOrder(),ids,ids[from],to));
    // Reorder DOM once on release, preserving each button and keyboard focus.
    const focused=document.activeElement;
    const container=$('customPresets'),byId=Object.fromEntries(tiles.map(tile=>[tile.dataset.presetTile,tile]));
    for(const id of visiblePresetOrder(loadPresetOrder(),ids))container.append(byId[id]);
    if(focused?.classList?.contains('preset-tile'))focused.focus({preventScroll:true});
}
function endPresetGesture(key,cancel=false) {
    const g=presetGesture;
    if(!g||g.key!==key)return;
    const move=g.started&&g.moved&&!cancel;
    clearPresetGesture();
    if(move)commitPresetMove(g.tiles,g.from,g.to);
}
function initPresetEditing(){
    const area=$('customPresets'),edit=$('editPresets');
    const tileAt=e=>e.target.closest?.('.preset-tile');
    edit.onclick=()=>{if(!busy){clearPresetGesture();setPresetEditing(!presetEditing)}};
    // Touch needs a non-passive move listener after the hold, but scrolling
    // remains native before the hold. Mouse/pen use pointer events.
    area.addEventListener('touchstart',e=>{
        if(e.touches.length!==1){clearPresetGesture();return}
        const p=e.changedTouches[0];beginPresetGesture(tileAt(e),'t'+p.identifier,p.clientX,p.clientY);
    },{passive:true});
    document.addEventListener('touchmove',e=>{
        if(e.touches.length!==1){clearPresetGesture();return}
        for(const p of e.changedTouches)movePresetGesture('t'+p.identifier,p.clientX,p.clientY,e);
    },{passive:false});
    for(const kind of ['touchend','touchcancel'])document.addEventListener(kind,e=>{
        for(const p of e.changedTouches)endPresetGesture('t'+p.identifier,kind==='touchcancel');
    });
    area.addEventListener('pointerdown',e=>{
        if(e.pointerType!=='touch'&&e.button===0)beginPresetGesture(tileAt(e),'p'+e.pointerId,e.clientX,e.clientY);
    });
    document.addEventListener('pointermove',e=>{
        if(e.pointerType!=='touch')movePresetGesture('p'+e.pointerId,e.clientX,e.clientY,e);
    },{passive:false});
    for(const kind of ['pointerup','pointercancel'])document.addEventListener(kind,e=>{
        if(e.pointerType!=='touch')endPresetGesture('p'+e.pointerId,kind==='pointercancel');
    });
    area.addEventListener('contextmenu',e=>{if(tileAt(e))e.preventDefault()});
    const inside=e=>Boolean(tileAt(e)||e.target.closest?.('#editPresets'));
    document.addEventListener('pointerdown',e=>{
        presetOutsideTap=false;
        if(presetEditing&&!inside(e)){
            presetOutsideTap=true;e.preventDefault();e.stopImmediatePropagation();
            clearPresetGesture();setPresetEditing(false);
        }
    },true);
    document.addEventListener('click',e=>{
        if(presetOutsideTap||(presetEditing&&!e.target.closest?.('#editPresets'))){
            e.preventDefault();e.stopImmediatePropagation();presetOutsideTap=false;
            if(presetEditing&&!inside(e)){clearPresetGesture();setPresetEditing(false)}
        }
    },true);
    document.addEventListener('keydown',e=>{
        if(!presetEditing)return;
        if(e.key==='Escape'){
            e.preventDefault();e.stopImmediatePropagation();clearPresetGesture();setPresetEditing(false);edit.focus();return;
        }
        // The focused tile is an accessible keyboard reorder handle.
        const tile=tileAt(e);
        if(tile&&['ArrowUp','ArrowDown'].includes(e.key)){
            e.preventDefault();e.stopImmediatePropagation();
            const tiles=presetTiles(),index=tiles.indexOf(tile);
            commitPresetMove(tiles,index,index+(e.key==='ArrowUp'?-1:1));
        }else if(tile&&['Enter',' '].includes(e.key)){
            e.preventDefault();e.stopImmediatePropagation();
        }
    },true);
    document.addEventListener('visibilitychange',()=>{
        if(document.hidden&&presetGesture)clearPresetGesture();
    });
}
let editingPreset=null;
function renderPresetSlotRows(container,onEdit,onRemove) {
    container.replaceChildren();
    for(const [i,id] of presetSlots.entries()) {
        const p=(state.presets||[]).find(x=>x.id===id);
        const row=el('div','preset-slot');
        row.append(btn(p ? (presetIcons[p.icon]||'♫')+'  '+p.name+(!p.rooms?.[0]?.source?' · '+t('Preset opnieuw configureren'):'') : t('+ Nieuwe preset {n}',{n:i+1}),'',()=>onEdit(id)));
        if(p)row.append(btn(t('Verwijder'),'text-btn',()=>onRemove(id)));
        container.append(row);
    }
}
function editPreset(id) {
    const p=(state.presets||[]).find(x=>x.id===id);
    $('presetMessage').hidden=true;
    editingPreset={id,rooms:p?JSON.parse(JSON.stringify(p.rooms)):[]};
    $('presetName').value=p?.name||'';
    options($('presetIcon'),Object.keys(presetIcons).map(v=>[v,presetIconName(v)]),p?.icon||'music');
    const setIconPreview=()=>{$('presetIconPreview').src=presetIconURL($('presetIcon').value)};
    $('presetIcon').onchange=setIconPreview;setIconPreview();
    if(!editingPreset.rooms.length)editingPreset.rooms.push({device_id:'',source:''});
    $('presetEditorScroll').scrollTop=0;
    renderPresetRooms();
}
function renderPresetRooms(focusIndex=null) {
    $('presetHint').textContent=t('De eerste ruimte levert de bron. Andere ruimtes worden gekoppeld; niet gekozen ruimtes gaan in standby.');
    const list=$('presetRoomFields');
    list.replaceChildren();
    editingPreset.rooms.forEach((room,i)=>{
        const card=el('div','preset-room-edit');
        const heading=el('div','heading');
        const remove=btn('−','icon',()=>{
            editingPreset.rooms.splice(i,1);
            if(i===0 && editingPreset.rooms.length)editingPreset.rooms[0].source='';
            renderPresetRooms();
        });
        remove.setAttribute('aria-label',t('Verwijder ruimte {n}',{n:i+1}));
        const controls=el('div','preset-room-controls');
        const handle=btn('⠿','icon room-drag-handle',()=>{});
        handle.type='button';
        handle.disabled=editingPreset.rooms.length<2;
        handle.setAttribute('aria-label',t('Verplaats ruimte {n}',{n:i+1}));
        handle.setAttribute('aria-describedby','roomOrderHint');
        bindPresetRoomHandle(handle,i);
        controls.append(handle,remove);
        heading.append(el('b',null,i===0?t('Groepsleider'):t('Ruimte {n}',{n:i+1})),controls);
        card.append(heading);
        const selection=el('select');
        selection.setAttribute('aria-label',t('Ruimte {n}',{n:i+1}));
        const values=state.devices.filter(d=>d.device_id &&
            !editingPreset.rooms.some((r,j)=>j!==i&&r.device_id===d.device_id))
            .map(d=>[d.device_id,d.name]);
        if(room.device_id&&!values.some(([id])=>id===room.device_id))
            values.push([room.device_id,t('Onbekende ruimte')]);
        options(selection,values,room.device_id,t('Kies ruimte'));
        selection.onchange=()=>{room.device_id=selection.value;room.source='';renderPresetRooms()};
        card.append(selection);
        if(i===0) {
            const d=presetDevice(room.device_id);
            const source=el('select');
            source.setAttribute('aria-label',t('Bron'));
            const sources=selectableInputs(d).map(s=>[s,title(s,d)]);
            if(room.source&&!sources.some(([s])=>s===room.source))room.source='';
            options(source,sources,room.source,t('Kies bron'));
            source.onchange=()=>room.source=source.value;
            card.append(source);
        }
        const label=el('label',null,t('Startvolume (%)'));
        const volume=el('input');
        volume.type='number';volume.min='0';volume.max='100';volume.placeholder=t('Ongewijzigd');
        volume.value=room.volume??'';
        volume.oninput=()=>{if(volume.value==='')delete room.volume;else room.volume=Number(volume.value)};
        label.append(volume);card.append(label);
        list.append(card);
        if(i===focusIndex)handle.focus({preventScroll:true});
    });
    $('addPresetRoom').disabled=editingPreset.rooms.length>=Math.min(10,state.devices.length);
}
function movePresetRoom(from,to,keyboard=false){
    if(!editingPreset)return;
    const rooms=reorderPresetRooms(editingPreset.rooms,from,to);
    if(rooms===editingPreset.rooms)return;
    editingPreset.rooms=rooms;
    renderPresetRooms(keyboard?to:null);
}
let activeRoomDragCancel=null;
function bindPresetRoomHandle(handle,from){
    let drag=null;
    const clear=()=>{
        if(!drag)return;
        if(drag.frame)cancelAnimationFrame(drag.frame);
        for(const card of drag.cards){card.classList.remove('dragging','shifting');card.style.transform=''}
        drag=null;
        if(activeRoomDragCancel===clear)activeRoomDragCancel=null;
    };
    const preview=()=>{
        if(!drag||!drag.moved)return;
        const {rects,cards,y,scroll,body,lastY}=drag,origin=rects[from];
        const dy=lastY-y+body.scrollTop-scroll;
        drag.to=presetDragDestination(rects,(origin.top+origin.bottom)/2+dy);
        // Cards can be different heights (only the leader has a source).
        // Shift neighbours by the dragged card's height plus the row gap.
        const gap=rects.length>1?(from===0?rects[1].top-origin.bottom:origin.top-rects[from-1].bottom):0;
        const stride=origin.height+gap;
        for(const [i,card] of cards.entries()){
            card.classList.toggle('dragging',i===from);card.classList.toggle('shifting',i!==from);
            card.style.transform='translateY('+(i===from?dy:
                from<i&&i<=drag.to?-stride:drag.to<=i&&i<from?stride:0)+'px)';
        }
    };
    const autoScroll=()=>{
        if(!drag||!drag.moved)return;
        const {body,lastY}=drag,r=body.getBoundingClientRect();
        if(lastY<r.top+48)body.scrollTop-=Math.min(14,(r.top+48-lastY)/3);
        else if(lastY>r.bottom-48)body.scrollTop+=Math.min(14,(lastY-r.bottom+48)/3);
        preview();drag.frame=requestAnimationFrame(autoScroll);
    };
    handle.onpointerdown=e=>{
        if(e.button!==0||handle.disabled||drag||busy)return;
        e.preventDefault();
        const cards=[...$('presetRoomFields').querySelectorAll('.preset-room-edit')],body=$('presetEditorScroll');
        drag={pointer:e.pointerId,y:e.clientY,lastY:e.clientY,to:from,cards,body,
            rects:cards.map(card=>card.getBoundingClientRect()),scroll:body.scrollTop,moved:false};
        activeRoomDragCancel=clear;
        handle.setPointerCapture(e.pointerId);
    };
    handle.onpointermove=e=>{
        if(!drag||e.pointerId!==drag.pointer)return;
        if(!drag.moved&&Math.abs(e.clientY-drag.y)<6)return;
        drag.lastY=e.clientY;drag.moved=true;preview();
        if(!drag.frame)drag.frame=requestAnimationFrame(autoScroll);
    };
    handle.onpointerup=e=>{
        if(!drag||e.pointerId!==drag.pointer)return;
        const to=drag.to,moved=drag.moved;
        clear();if(moved)movePresetRoom(from,to);
    };
    handle.onpointercancel=handle.onlostpointercapture=clear;
    handle.onkeydown=e=>{
        if(!['ArrowUp','ArrowDown'].includes(e.key))return;
        e.preventDefault();movePresetRoom(from,from+(e.key==='ArrowUp'?-1:1),true);
    };
}
let settingsBeforePreset=null,settingsBeforePresetScroll=0;
function openSettingsPreset(id){
    settingsBeforePreset=captureSettingsDraft();
    settingsBeforePresetScroll=$('settingsScroll').scrollTop;
    $('settings').close();
    editPreset(id);
    $('presetEditor').showModal();
}
function returnToSettings(){
    activeRoomDragCancel?.();
    $('presetEditor').close();
    settings(settingsBeforePreset);
    settingsBeforePreset=null;
    $('settings').showModal();
    $('settingsScroll').scrollTop=settingsBeforePresetScroll;
}
$('presetEditor').oncancel=e=>{e.preventDefault();if(!busy)returnToSettings()};
$('cancelPreset').onclick=()=>{if(!busy)returnToSettings()};
$('addPresetRoom').onclick=()=>{editingPreset.rooms.push({device_id:'',source:''});renderPresetRooms()};
$('savePreset').onclick=async()=>{
    const preset={...editingPreset,name:$('presetName').value,icon:$('presetIcon').value,
        rooms:editingPreset.rooms.map((r,i)=>({...r,source:i===0?r.source:''}))};
    if(await action({action:'save_preset',preset}))returnToSettings()
};

function speakerLabel(d,channel) {
    return d.speaker_names?.[channel]||'Speakers '+channel.toUpperCase();
}
function speakerIcon(channel) {
    const icon=el('span','speaker-cabinet');
    icon.setAttribute('aria-hidden','true');
    icon.append(el('span','speaker-tweeter'),el('span','speaker-driver',channel.toUpperCase()));
    return icon;
}
function renderSpeakers(d,active) {
    const channels=Object.entries(d.speakers||{});
    if(!channels.length)return null;
    const row=el('div','speaker-outputs');
    for(const [channel,enabled] of channels) {
        const label=speakerLabel(d,channel);
        const b=btn('', 'speaker-output'+(enabled===true?' on':''),async()=>{
            b.disabled=true;
            await action({action:'speaker',ip:d.ip,device_id:d.device_id,
                channel,enabled:!enabled});
            // Only a freshly rendered status can confirm a relay change.
            await refresh(true);
        });
        b.disabled=!active||typeof enabled!=='boolean'||!d.device_id;
        if(typeof enabled==='boolean')b.setAttribute('aria-pressed',String(enabled));
        b.setAttribute('aria-label',d.name+' · '+label+' · '+t('Speakers {channel}',{channel:channel.toUpperCase()}));
        b.append(speakerIcon(channel));
        if(label!=='Speakers '+channel.toUpperCase())
            b.append(el('b','speaker-label',label));
        row.append(b);
    }
    return row;
}
function renderSpeakerNames() {
    const container=$('speakerNameFields');
    container.replaceChildren();
    for(const d of state.devices) {
        if(!d.device_id||!Object.keys(d.speakers||{}).length)continue;
        const group=el('div','speaker-name-group');
        group.append(el('b',null,d.name));
        for(const channel of Object.keys(d.speakers)) {
            const label=el('label',null,t('Speakers {channel}',{channel:channel.toUpperCase()}));
            const input=el('input');
            input.value=d.speaker_names?.[channel] === 'Speakers '+channel.toUpperCase() ? '' : d.speaker_names?.[channel]||'';input.placeholder=t('Speakers {channel}',{channel:channel.toUpperCase()});input.maxLength=40;
            input.dataset.identity=d.device_id;input.dataset.channel=channel;
            label.append(input);group.append(label);
        }
        container.append(group);
    }
    $('speakerNameSettings').hidden=!container.children.length;
}
function collectSpeakerNames() {
    const result=Object.create(null);
    for(const input of $('speakerNameFields').querySelectorAll('input')){
        const names=result[input.dataset.identity]??=Object.create(null);
        names[input.dataset.channel]=input.value;
    }
    return result;
}

function renderGroupShortcuts(selected=activePresetTile()) {
    const shortcuts=state.group_shortcuts||{};
    const observed=state.power_context;
    const active=device(shortcuts.active_leader);
    const description=active?.status?.input ? t('Alle spelers, {source}',{
        source:title(active.status.input,active)
    }) : t('Alle spelers');
    $('wholeSubtitle').textContent=description;
    $('whole').title=description;
    $('whole').classList.toggle('active',selected==='whole');
    $('whole').setAttribute('aria-pressed',String(selected==='whole'));
    for(const [kind,id] of [['whole','whole'],['resync','repair']]){
        const plan=shortcuts[kind];
        const control=$(id);
        control.disabled=!observed||!plan;
        control.onclick=()=>{
            if(!observed||!plan)return;
            const progress=kind==='whole'?t('Preset {name} activeren…',{name:t('Hele huis')}):t('Synchronisatie herstellen…');
            return action({action:kind,leader:plan.leader,source:plan.source,power_context:observed},'/api/action',progress);
        };
    }
}

function render(){
 if ($('settings').open) renderVinylArtSettings();
 $('vinylSubtitle').textContent=state.satellite?t('PHONO + CD via RCA'):'PHONO';
 const selectedPreset=activePresetTile();
 renderListeningPresets(selectedPreset);
 renderMaster();
 let ds=state.devices,m=target(),on=ds.filter(d=>d.online&&d.status?.power==='on');
 $('demo').hidden=!state.demo;$('connection').textContent=ds.length?t('{active} actief · {online} bereikbaar',{active:on.length,online:ds.filter(d=>d.online).length}):t('Nog geen apparaten');
 renderNowPlaying(m);
 $('active').textContent=(on.length===1?t('1 actieve zone'):t('{n} actieve zones',{n:on.length}));$('linkInfo').textContent=groupIPs(m).length?t('{n} gekoppeld',{n:groupIPs(m).length}):t('Niet gekoppeld');
 renderDashboardPower(on.length>0);
 $('count').textContent=ds.length;

 const sourceSelect=$('nowSourceSelect');
 const sourceAvailable=populateSourceSelect(sourceSelect,m,'now_playing',state.power_context);
 sourceSelect.hidden=!sourceAvailable;
 $('nowSourceFixed').hidden=sourceAvailable||!m||m.status?.power!=='on';
 $('nowSourceFixed').textContent=m?title(m.status?.input,m):'';
 $('nowSource').hidden=sourceSelect.hidden&&$('nowSourceFixed').hidden;

 volumeControls.clear();
 $('rooms').replaceChildren();
 for(let d of orderRoomCards(ds)){
  let s=d.status||{},r=d.volume_range||{},active=d.online&&s.power==='on',card=el('article','room'),row=el('div','room-top'),icon=el('div','device-icon',d.model?.includes('YAS')?'▰':'▥'),info=el('div','room-title'),name=el('b',null,d.name);
  info.append(name);let sub=el('small');sub.append(el('span','status-dot'+(active?' on':'')),document.createTextNode((d.model||d.ip)+' · '+(!d.online?t('Offline'):!active?t('Standby'):groupRole(d)==='client'?t('Link'):title(s.input,d))+(groupRole(d)==='server'?' · '+t('Leider'):'')));info.append(sub);
  const observedPower=state.power_context;
  let p=btn('⏻','icon power'+(active?' on':''),()=>roomPower(d,active,observedPower));p.setAttribute('aria-label',t('{name} aan of uit',{name:d.name}));p.disabled=!d.online||!observedPower||!d.functions?.includes('power');
  icon.setAttribute('aria-hidden','true');
  const powerControls=el('div','room-power-controls'), mute=roomMuteButton(d,active);
  if(mute)powerControls.append(mute);
  powerControls.append(p);row.append(icon,info,powerControls);card.append(row);
  if(d.online&&Number.isFinite(r.min)&&Number.isFinite(r.max)&&Number.isFinite(s.volume)){
   let vr=el('div','vol'),sl=el('input');sl.type='range';sl.min=r.min;sl.max=Math.min(r.max,s.max_volume??r.max);sl.step=r.step||1;sl.value=s.volume;sl.disabled=!active;sl.setAttribute('aria-label',t('Volume {name}',{name:d.name}));
   let v=el('output',null,String(s.volume));
   let track=el('div','volume-step-track');track.append(sl);
   bindRoomVolume(track,sl,v,d);vr.append(el('span',null,'♪'),track,v);card.append(vr)
  }
  if(d.online){
   let src=el('select');src.setAttribute('aria-label',t('Bron {name}',{name:d.name}));if(populateSourceSelect(src,d,'player',state.power_context)){const controls=el('div','room-controls room-source');controls.append(src);card.append(controls);}
   if(d.modes?.length){let lab=el('div','room-controls'),label=el('label',null,t('Sound Field')),mode=el('select');mode.setAttribute('aria-label',t('Sound Field {name}',{name:d.name}));options(mode,d.modes.map(x=>[x,title(x)]),s.sound_program,t('Kies modus'));mode.disabled=!active;mode.onchange=()=>{if(mode.value)cmd(d.ip,'mode',mode.value)};lab.append(label,mode);card.append(lab)}
  }else if(d.error)card.append(el('div','error-line',d.error));
  const speakers=renderSpeakers(d,active);if(speakers)card.append(speakers);
  $('rooms').append(card)
 }
 if(!ds.length){
  const guidance=el('div','empty empty-setup',t('Nog geen Yamaha’s gevonden. Open Instellingen om apparaten te zoeken of een IP-adres toe te voegen.'));
  guidance.append(btn(t('Instellingen openen'),'primary',openSettings));$('rooms').append(guidance);
 }
const vinylMain = device(state.main);
const vinylSat = device(state.satellite);
const vinylActive = selectedPreset==='vinyl';
$('vinyl').classList.toggle('active',vinylActive);
$('vinyl').setAttribute('aria-pressed',String(vinylActive));

renderGroupShortcuts(selectedPreset);
$('vinyl').disabled=!vinylMain?.online|| (Boolean(state.satellite) && !vinylSat?.online);
$('vinyl').onclick=()=>action({action:'vinyl'},'/api/action',t('Preset {name} activeren…',{name:t('Vinyl')}));

}
function vinylArtURL() {
    return state.vinyl_art ? apiPath('/api/vinyl-art?v='+encodeURIComponent(state.vinyl_art)) : '';
}

function renderVinylArtSettings() {
    const preview = $('vinylArtPreview'), url = vinylArtURL();
    preview.hidden = !url;
    if (url && preview.getAttribute('src') !== url) preview.src = url;
    if (!url) preview.removeAttribute('src');
    $('removeVinylArt').disabled = !url || vinylArtBusy;
    $('vinylArtFile').disabled = vinylArtBusy;
    $('chooseVinylArt').disabled = vinylArtBusy;
}

let vinylArtBusy = false;

async function resizeVinylArt(file) {
    if (file.size > 20*1024*1024)
        throw Error(t('Kies een afbeelding kleiner dan 20 MB.'));
    const url = URL.createObjectURL(file);
    try {
        const image = new Image();
        await new Promise((resolve,reject) => {
            image.onload = resolve;
            image.onerror = () => reject(Error(t('Afbeelding niet leesbaar. Probeer JPEG of PNG.')));
            image.src = url;
        });
        const scale = Math.min(1,512/Math.max(image.naturalWidth,image.naturalHeight));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1,Math.round(image.naturalWidth*scale));
        canvas.height = Math.max(1,Math.round(image.naturalHeight*scale));
        const ctx = canvas.getContext('2d');
        if (!ctx) throw Error(t('Afbeelding verwerken niet mogelijk.'));
        ctx.fillStyle = '#131719';
        ctx.fillRect(0,0,canvas.width,canvas.height);
        ctx.drawImage(image,0,0,canvas.width,canvas.height);
        for (const quality of [.85,.65,.45]) {
            const data = canvas.toDataURL('image/jpeg',quality);
            const encoded = data.slice('data:image/jpeg;base64,'.length);
            if (data.startsWith('data:image/jpeg;base64,') &&
                encoded.length <= 4*(192*1024/3)) return encoded;
        }
        throw Error(t('Afbeelding is te groot na verkleinen.'));
    } finally {
        URL.revokeObjectURL(url);
    }
}

async function changeVinylArt(file) {
    if (vinylArtBusy) return;
    if (busy) {
        $('vinylArtMessage').textContent = t('Even wachten, probeer opnieuw.');
        $('vinylArtFile').value = '';
        return;
    }
    vinylArtBusy = true;
    const notice = $('vinylArtMessage');
    notice.textContent = file ? t('Afbeelding verwerken…') : t('Afbeelding verwijderen…');
    renderVinylArtSettings();
    try {
        const image = file ? await resizeVinylArt(file) : null;
        if (!await action({image},'/api/vinyl-art'))
            throw Error(t('Opslaan mislukt. Probeer opnieuw.'));
        notice.textContent = file ? t('Afbeelding opgeslagen.') : t('Afbeelding verwijderd.');
    } catch (e) {
        notice.textContent = e.message;
    } finally {
        vinylArtBusy = false;
        $('vinylArtFile').value = '';
        renderVinylArtSettings();
    }
}

$('chooseVinylArt').onclick = () => $('vinylArtFile').click();
$('vinylArtFile').onchange = e => {
    const file = e.target.files[0];
    if (file) changeVinylArt(file);
};
$('removeVinylArt').onclick = () => changeVinylArt(null);

// Appearance is a browser-local preference, independent of language and playback.
function initColourTheme() {
    const key = 'home-audio-theme';
    const themes = ['green', 'blue', 'red', 'silver'];
    const selector = $('themeSelect');
    let theme = 'green';
    try {
        const saved = uiStorage.getItem(key);
        if (themes.includes(saved)) theme = saved;
    } catch { /* Default theme when storage is unavailable. */ }
    function apply(value) {
        document.documentElement.dataset.theme = value;
        selector.value = value;
        const background = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
        document.querySelector('meta[name="theme-color"]').setAttribute('content', background);
    }
    apply(theme);
    selector.addEventListener('change', () => {
        if (!themes.includes(selector.value)) {
            selector.value = theme;
            return;
        }
        theme = selector.value;
        apply(theme);
        try { uiStorage.setItem(key, theme); }
        catch { /* Appearance still works for the current page. */ }
    });
}

function refreshSettingsLanguage() {
    $('languageSelect').value=language;
    for(const id of ['mainRole','satRole']) {
        if($(id).options[0]) $(id).options[0].textContent=t('Niet ingesteld');
    }
    for(const b of $('nameFields').querySelectorAll('button')) b.textContent=t('Vergeet');
    renderSettingsPresetSlots();
    for(const input of $('speakerNameFields').querySelectorAll('input')){
        const label=t('Speakers {channel}',{channel:input.dataset.channel.toUpperCase()});
        input.parentElement.firstChild.textContent=label;
        input.placeholder=label;
    }
}
$('languageSelect').onchange=()=>{
    setLanguage($('languageSelect').value);
    refreshSettingsLanguage();
    $('toast').hidden=true;
    $('vinylArtMessage').textContent='';
    render();
    radioCards();
    refresh(true);
};

let settingsObserved=null;
function settingsRoomKey(d){return d?.device_id||d?.ip||''}
function roleKey(ip){return settingsRoomKey(device(ip))||ip||''}
function captureSettingsDraft(){
    const names=Object.create(null);
    for(const input of $('nameFields').querySelectorAll('input')){
        if(input.value!==input.dataset.original)names[input.dataset.identity]={value:input.value,original:input.dataset.original};
    }
    return {names,speakers:collectSpeakerNames(),main:roleKey($('mainRole').value),
        satellite:roleKey($('satRole').value),showVinyl:$('showVinyl').checked};
}
function renderSettingsPresetSlots(){
    renderPresetSlotRows($('settingsPresetSlots'),openSettingsPreset,async id=>{
        if(!confirm(t('Preset verwijderen?')))return;
        const draft=captureSettingsDraft();
        if(await action({action:'delete_preset',id}))settings(draft);
    });
}
function updateSettingsEligibility(){
    $('save').disabled=Boolean($('mainRole').value&&$('mainRole').value===$('satRole').value);
}
function settings(draft=null){
    settingsObserved=state.settings_context;
    $('languageSelect').value=language;
    renderVinylArtSettings();
    if(!draft){$('vinylArtMessage').textContent='';$('settingsMessage').hidden=true}
    renderSpeakerNames();
    for(const input of $('speakerNameFields').querySelectorAll('input')){
        const value=draft?.speakers?.[input.dataset.identity]?.[input.dataset.channel];
        if(value!==undefined)input.value=value;
    }
    $('showVinyl').checked=draft?.showVinyl??Boolean(state.show_vinyl);
    const ds=state.devices;
    const findRole=key=>ds.find(d=>settingsRoomKey(d)===key)?.ip||'';
    options($('mainRole'),ds.map(d=>[d.ip,d.name]),draft?findRole(draft.main):state.main,t('Niet ingesteld'));
    options($('satRole'),ds.map(d=>[d.ip,d.name]),draft?findRole(draft.satellite):state.satellite,t('Niet ingesteld'));
    $('nameFields').replaceChildren();
    for(const d of ds){
        const label=el('label',null,(d.model||d.ip)+' · '+d.ip),row=el('div','inline settings-name-row'),input=el('input');
        const edit=draft?.names?.[settingsRoomKey(d)];
        input.value=edit?.value??d.name;
        input.dataset.original=edit?.original??d.name;
        input.dataset.ip=d.ip;input.dataset.identity=settingsRoomKey(d);
        input.onblur=()=>reconcileSettingsNames();
        input.oninput=()=>input.removeAttribute('aria-invalid');
        const remove=btn(t('Vergeet'),'',async()=>{
            if(!confirm(t('Apparaat vergeten en uit presets verwijderen?')))return;
            const savedDraft=captureSettingsDraft();
            if(await action({action:'forget',ip:d.ip,device_id:d.device_id}))settings(savedDraft);
        });
        row.append(input,remove);label.append(row);$('nameFields').append(label);
    }
    $('diagnostics').textContent=JSON.stringify(ds.map(d=>({ip:d.ip,model:d.model,online:d.online,firmware:d.firmware,api_version:d.api_version,inputs:d.inputs,volume_range:d.volume_range,sound_fields:d.modes,functions:d.functions,speakers:d.speakers,speaker_error:d.speaker_error,link:d.dist,error:d.error||d.link_error})),null,2);
    renderSettingsPresetSlots();
    updateSettingsEligibility();
}
function reconcileSettingsNames(){
    for(const input of $('nameFields').querySelectorAll('input')){
        const room=state.devices.find(d=>settingsRoomKey(d)===input.dataset.identity);
        if(!room)continue;
        // A confirmed change is no longer an outstanding edit. An untouched
        // field may follow an external name, but never move a focused caret.
        if(input.value.trim()===room.name){input.value=room.name;input.dataset.original=room.name;input.removeAttribute('aria-invalid')}
        else if(input.value===input.dataset.original&&document.activeElement!==input){
            input.value=room.name;input.dataset.original=room.name;
        }
    }
}
function markNameFailure(ip){
    for(const input of $('nameFields').querySelectorAll('input')){
        if(input.dataset.ip===ip)input.setAttribute('aria-invalid','true');
    }
}
function openSettings(){
    if(busy||$('settings').open)return;
    settings();$('settings').showModal();$('settingsScroll').scrollTop=0;
    refresh(true,true);
}
$('settingsOpen').onclick=openSettings;
$('cancelSettings').onclick=()=>{if(!busy)$('settings').close()};
$('settings').oncancel=e=>{if(busy)e.preventDefault()};
$('mainRole').onchange=$('satRole').onchange=updateSettingsEligibility;
$('discover').onclick=async()=>{
    const draft=captureSettingsDraft();
    if(await action({action:'discover'},'/api/action',t('Apparaten zoeken…')))settings(draft);
};
$('add').onclick=async()=>{
    const draft=captureSettingsDraft();
    if(await action({action:'add',ip:$('ip').value.trim()},'/api/action',t('Apparaat toevoegen…'))){$('ip').value='';settings(draft)}
};
$('save').onclick=async()=>{
    const name_edits=Object.create(null);
    for(const input of $('nameFields').querySelectorAll('input')){
        input.removeAttribute('aria-invalid');
        if(input.value!==input.dataset.original){
            name_edits[input.dataset.ip]={identity:input.dataset.identity,original:input.dataset.original,name:input.value};
        }
    }
    if(await action({action:'settings',settings_context:settingsObserved,main:$('mainRole').value,
        satellite:$('satRole').value,name_edits,speaker_names:collectSpeakerNames(),
        show_vinyl:$('showVinyl').checked},
        '/api/action',t('Instellingen opslaan…'))){render();$('settings').close()}
};
$('refresh').onclick=async()=>{const settling=cancelVolumeGesture();if(settling)await settling;refresh(true,true)};
async function openDemo(){
    if(busy||demoBase||!token)return;
    busy=true;
    try{
        const settling=cancelVolumeGesture();if(settling)await settling;
        const response=await apiFetch('/api/demo/start',{method:'POST',
            headers:{'Content-Type':'application/json','X-Home-Token':token},body:'{}'});
        const data=await response.json();
        if(!response.ok||!/^\/demo\/[A-Za-z0-9_-]{32}\/$/.test(data.path||''))throw Error(data.error||t('Demomodus niet beschikbaar.'));
        location.assign(data.path);
    }catch(error){busy=false;toast(error.message,true)}
}
async function exitDemo(){
    if(busy||!demoBase)return;
    busy=true;
    try{
        const settling=cancelVolumeGesture();if(settling)await settling;
        await apiFetch('/api/demo/exit',{method:'POST',
            headers:{'Content-Type':'application/json','X-Home-Token':token},body:'{}'});
    }catch{/* An expired or disconnected demo is still safe to leave. */}
    finally{clearDemoStorage();location.replace('/')}
}
$('startDemo').onclick=openDemo;
$('exitDemo').onclick=$('exitDemoSettings').onclick=exitDemo;
// Dashboard disclosure preferences belong to the browser, not the server.
function initDashboardSections() {
    function restore(id, fallback) {
        try {
            const value=uiStorage.getItem('home-audio-section-'+id);
            return value==='open' ? true : value==='closed' ? false : fallback;
        } catch { return fallback; }
    }
    function remember(id, open) {
        try { uiStorage.setItem('home-audio-section-'+id,open?'open':'closed'); }
        catch { /* The controls still work if storage is unavailable. */ }
    }
    for (const button of document.querySelectorAll('.section-toggle')) {
        const id=button.getAttribute('aria-controls');
        const content=document.getElementById(id);
        const actions=button.closest('.heading').querySelectorAll('[data-collapse-action]');
        function setExpanded(open) {
            button.setAttribute('aria-expanded',String(open));
            content.hidden=!open;
            for (const action of actions) action.hidden=!open;
        }
        setExpanded(restore(id,button.getAttribute('aria-expanded')==='true'));
        button.addEventListener('click',()=>{
            const open=button.getAttribute('aria-expanded')!=='true';
            setExpanded(open);
            remember(id,open);
        });
    }
    const recent=document.getElementById('recentStations');
    recent.open=restore(recent.id,recent.open);
    recent.addEventListener('toggle',()=>remember(recent.id,recent.open));
}

initDashboardSections();
initPresetEditing();
initColourTheme();
applyLanguage();refresh(true);setInterval(()=>refresh(),4500);document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelVolumeGesture();else refresh(true)});

// Consistent playback icons on iPhone and desktop
{
    const hero = document.querySelector('.hero');

    function fixTransportIcons() {
        hero?.querySelectorAll('button').forEach(button => {
            const symbol = button.textContent
                .replace(/[\uFE0E\uFE0F]/g, '').trim();

            if (symbol !== '⏮' && symbol !== '⏭') return;

            const prev = symbol === '⏮';
            const path = prev
                ? 'M3 4H6V20H3Z M21 4L7 12L21 20Z'
                : 'M18 4H21V20H18Z M3 4L17 12L3 20Z';

            button.innerHTML = `
                <svg width="26" height="26"
                     viewBox="0 0 24 24"
                     aria-hidden="true"
                     style="vertical-align:middle;pointer-events:none">
                    <path fill="currentColor" d="${path}"/>
                </svg>`;

            button.style.color = 'var(--transport-icon)';
            button.setAttribute('aria-label',
                prev ? t('Vorig nummer') : t('Volgend nummer'));
        });
    }

    if (hero) {
        fixTransportIcons();
        new MutationObserver(fixTransportIcons)
            .observe(hero, {childList:true, subtree:true});
    }
}

