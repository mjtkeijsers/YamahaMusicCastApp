'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(storage=new Map(), unavailable=false) {
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function initDashboardSections()'),source.indexOf('initDashboardSections();')+('initDashboardSections();'.length));
    const sections=['presetsContent','radioFavouritesContent','playersContent','groupContent'].map(id=>{
        const attributes={'aria-controls':id,'aria-expanded':String(id!=='groupContent')};
        const action={hidden:false}, content={hidden:id==='groupContent'}, listeners={};
        const button={getAttribute:key=>attributes[key],setAttribute:(key,value)=>{attributes[key]=value},
            closest:()=>({querySelectorAll:()=>[action]}),addEventListener:(event,fn)=>{listeners[event]=fn}};
        return {id,button,content,action,attributes,click:()=>listeners.click()};
    });
    const recent={id:'recentStations',open:true,addEventListener(event,fn){this[event]=fn;}};
    const context=vm.createContext({
        document:{querySelectorAll:()=>sections.map(s=>s.button),
            getElementById:id=>id===recent.id?recent:sections.find(s=>s.id===id).content},
        localStorage:{getItem:key=>{if(unavailable)throw Error('blocked');return storage.get(key)},
            setItem:(key,value)=>{if(unavailable)throw Error('blocked');storage.set(key,value)}}
    });
    vm.runInContext(code,context);
    return {sections,recent,storage};
}

test('section defaults, independent toggles, action visibility and accessible state',()=>{
    const {sections}=setup();
    const [presets,radio,players,group]=sections;
    assert.equal(group.content.hidden,true);
    assert.equal(group.attributes['aria-expanded'],'false');
    assert.equal(presets.content.hidden,false);
    presets.click();
    assert.equal(presets.attributes['aria-expanded'],'false');
    assert.equal(presets.content.hidden,true);
    assert.equal(presets.action.hidden,true);
    assert.equal(radio.content.hidden,false);
    assert.equal(players.content.hidden,false);
    presets.click();
    assert.equal(presets.content.hidden,false);
    assert.equal(presets.action.hidden,false);
    group.click();
    assert.equal(group.content.hidden,false);
});

test('restore each browser preference, including independently collapsed recent stations',()=>{
    const first=setup();
    first.sections[1].click();
    first.sections[3].click();
    first.recent.open=false;
    first.recent.toggle();
    const second=setup(first.storage);
    assert.equal(second.sections[1].content.hidden,true);
    assert.equal(second.sections[3].content.hidden,false);
    assert.equal(second.recent.open,false);
    const otherBrowser=setup();
    assert.equal(otherBrowser.sections[1].content.hidden,false);
    assert.equal(otherBrowser.sections[3].content.hidden,true);
    assert.equal(otherBrowser.recent.open,true);
});

test('blocked or malformed local storage never prevents toggling',()=>{
    const blocked=setup(new Map(),true);
    blocked.sections[0].click();
    assert.equal(blocked.sections[0].content.hidden,true);
    const invalid=setup(new Map([['home-audio-section-groupContent','invalid']]));
    assert.equal(invalid.sections[3].content.hidden,true);
});
