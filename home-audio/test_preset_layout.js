'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {normalizedPresetOrder,visiblePresetOrder,moveVisiblePreset,presetDragDestination,reorderPresetRooms}=require('./static/preset-layout.js');
const all=['preset_1','preset_2','preset_3','preset_4','preset_5','preset_6','vinyl','whole','repair'];

test('malformed order is sanitized; hidden slots retain their positions',()=>{
    assert.deepEqual(normalizedPresetOrder(['repair','junk','repair','whole']),['repair','whole',...all.slice(0,7)]);
    const visible=['preset_1','preset_3','whole','repair'];
    const moved=moveVisiblePreset(all,visible,'repair',0);
    assert.deepEqual(visiblePresetOrder(moved,visible),['repair','preset_1','preset_3','whole']);
    for(const id of ['preset_2','preset_4','preset_5','preset_6','vinyl'])assert.equal(moved.indexOf(id),all.indexOf(id));
    assert.deepEqual(moveVisiblePreset(moved,visible,'vinyl',1),moved);
    assert.deepEqual(moveVisiblePreset(moved,visible,'repair',-1),moved);
    assert.deepEqual(normalizedPresetOrder(JSON.parse(JSON.stringify(moved))),moved);
});

test('nearest slot follows a drag even in the gap or beyond the stack',()=>{
    const rects=[{top:0,bottom:60},{top:69,bottom:129},{top:138,bottom:198}];
    assert.equal(presetDragDestination(rects,-10),0);
    assert.equal(presetDragDestination(rects,67),1);
    assert.equal(presetDragDestination(rects,350),2);
    assert.equal(presetDragDestination([],10),-1);
});

function setup(){
    let writes=0,rendered=0,lastTimer,frame=0;
    const elements={},listeners={};
    const classes=()=>({toggle(){},remove(){},contains:s=>s==='preset-tile'});
    const nodes=['preset_1','vinyl','whole','repair'].map((id,i)=>({
        dataset:{presetTile:id},classList:classes(),style:{},hidden:false,
        getBoundingClientRect:()=>({top:i*69,bottom:i*69+60}),
        querySelector:s=>s==='b'?{textContent:id}:{removeAttribute(){}},
        setAttribute(){},removeAttribute(){},focus(){},closest:()=>null
    }));
    const container={classList:classes(),querySelectorAll:()=>nodes,
        append(tile){nodes.splice(nodes.indexOf(tile),1);nodes.push(tile)},
        addEventListener(type,fn){listeners['area:'+type]=fn}};
    const $=id=>id==='customPresets'?container:elements[id]??={setAttribute(){},focus(){}};
    const storage=new Map();
    const context=vm.createContext({
        $,busy:false,radioEditing:false,t:x=>x,
        normalizedPresetOrder,visiblePresetOrder,moveVisiblePreset,presetDragDestination,
        activePresetTile:()=>null,
        localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>{writes++;storage.set(k,v)}},
        document:{activeElement:null,addEventListener:(type,fn,capture)=>{listeners['document:'+type+':'+(capture===true?'capture':'normal')]=fn}},
        window:{scrollY:0,innerHeight:900,scrollBy(){}},
        setTimeout:fn=>{lastTimer=fn;return 1},clearTimeout(){},
        requestAnimationFrame:()=>++frame,cancelAnimationFrame(){},
        el:()=>{throw Error('unexpected tile rebuild')},
    });
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    // Keep real edit/gesture logic; replace only rendering of fresh server state.
    const start=source.indexOf('let presetEditing='),render=source.indexOf('function renderListeningPresets(',start);
    const rest=source.indexOf('function presetTiles()',render);
    context.renderListeningPresets=()=>rendered++;
    vm.runInContext(source.slice(start,render)+source.slice(rest,source.indexOf('let editingPreset=')),context);
    context.initPresetEditing();
    return {context,nodes,elements,listeners,storage,hold:()=>lastTimer(),writes:()=>writes,rendered:()=>rendered};
}

test('hold then immediate drag previews without saving; drop persists exactly once',()=>{
    const f=setup(),c=f.context,from=f.nodes[0];
    c.beginPresetGesture(from,'t1',0,30);
    f.hold();
    assert.equal(f.elements.editPresets.textContent,'Gereed');
    c.movePresetGesture('t1',0,190,{cancelable:true,preventDefault(){}});
    assert.equal(f.writes(),0);
    assert.match(from.style.transform,/translateY/);
    c.endPresetGesture('t1');
    assert.equal(f.writes(),1);
    assert.deepEqual(f.nodes.map(n=>n.dataset.presetTile),['vinyl','whole','preset_1','repair']);
    assert.equal(from.style.transform,'');
    assert.equal(f.rendered(),0);
});

test('early scrolling cancels a hold, cancelled drag does not persist, outside taps exit',()=>{
    const f=setup(),c=f.context;
    c.beginPresetGesture(f.nodes[0],'t1',0,30);
    c.movePresetGesture('t1',0,45,{cancelable:true,preventDefault(){assert.fail('native scrolling was prevented')}});
    f.hold(); // a late timer must not enter edit mode
    assert.equal(vm.runInContext('presetEditing',c),false);
    c.beginPresetGesture(f.nodes[0],'p1',0,30);f.hold();
    c.movePresetGesture('p1',0,120,{cancelable:true,preventDefault(){}});
    c.endPresetGesture('p1',true);
    assert.equal(f.writes(),0);
    const outside={target:{closest:()=>null},preventDefault(){this.prevented=true},stopImmediatePropagation(){this.stopped=true}};
    f.listeners['document:pointerdown:capture'](outside);
    assert.equal(vm.runInContext('presetEditing',c),false);
    assert.equal(outside.prevented,true);
    const click={...outside,prevented:false,stopped:false};
    f.listeners['document:click:capture'](click);
    assert.equal(click.stopped,true);
});

test('keyboard edit reorders fixed and saved tiles without invoking playback',()=>{
    const f=setup(),c=f.context;
    c.setPresetEditing(true);
    const tile=f.nodes[3],e={key:'ArrowUp',target:{closest:s=>s==='.preset-tile'?tile:null},preventDefault(){},stopImmediatePropagation(){}};
    f.listeners['document:keydown:capture'](e);
    assert.equal(f.writes(),1);
    assert.deepEqual(f.nodes.map(n=>n.dataset.presetTile),['preset_1','vinyl','repair','whole']);
    f.listeners['document:keydown:capture']({...e,key:'Escape'});
    assert.equal(vm.runInContext('presetEditing',c),false);
});

test('room order keeps identity and volume, requires a new source only when leader changes',()=>{
    const rooms=[{device_id:'a',source:'spotify',volume:25},{device_id:'b',source:'',volume:35},{device_id:'c',source:''}];
    assert.deepEqual(reorderPresetRooms(rooms,2,1),[rooms[0],rooms[2],rooms[1]]);
    assert.deepEqual(reorderPresetRooms(rooms,1,0),[
        {device_id:'b',source:'',volume:35},{device_id:'a',source:'',volume:25},{device_id:'c',source:''}
    ]);
    assert.equal(rooms[0].source,'spotify');
    assert.equal(reorderPresetRooms(rooms,0,-1),rooms);
});

test('editor drag previews without changing draft; release moves room and clears a new leader source',()=>{
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const cards=[0,96,180].map((top,i)=>({style:{},classList:{toggle(){},remove(){}},
        getBoundingClientRect:()=>({top,bottom:top+[85,73,73][i],height:[85,73,73][i]})}));
    const body={scrollTop:0,getBoundingClientRect:()=>({top:0,bottom:400})};
    const editingPreset={rooms:[{device_id:'a',source:'spotify',volume:25},{device_id:'b',source:'',volume:35},{device_id:'c',source:''}]};
    let rendered=0;
    const context=vm.createContext({editingPreset,busy:false,reorderPresetRooms,presetDragDestination,
        $:id=>id==='presetRoomFields'?{querySelectorAll:()=>cards}:body,
        requestAnimationFrame:()=>1,cancelAnimationFrame(){},renderPresetRooms(){rendered++}});
    vm.runInContext(source.slice(source.indexOf('function movePresetRoom('),source.indexOf('let settingsBeforePreset=')),context);
    const handle={setPointerCapture(){}};
    context.bindPresetRoomHandle(handle,1);
    handle.onpointerdown({button:0,pointerId:1,clientY:130,preventDefault(){}});
    handle.onpointermove({pointerId:1,clientY:30});
    assert.equal(editingPreset.rooms[0].device_id,'a');
    assert.match(cards[1].style.transform,/translateY/);
    handle.onpointerup({pointerId:1});
    assert.equal(rendered,1);
    assert.deepEqual(editingPreset.rooms.map(r=>r.device_id),['b','a','c']);
    assert.equal(editingPreset.rooms[0].source,'');
    assert.equal(editingPreset.rooms[0].volume,35);
    assert.equal(cards[1].style.transform,'');
});
