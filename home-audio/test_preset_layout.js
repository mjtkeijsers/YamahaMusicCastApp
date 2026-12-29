'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {normalizedPresetOrder,visiblePresetOrder,moveVisiblePreset,presetDragDestination}=require('./static/preset-layout.js');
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
