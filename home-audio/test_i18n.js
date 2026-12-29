'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const catalogue = require('./static/translations.json');

function setup(initial) {
    let stored = initial;
    const node = {dataset:{i18n:'Media Spelers'}, textContent:''};
    const attribute = {getAttribute:()=> 'Vorig nummer',setAttribute:(k,v)=>{attribute[k]=v}};
    const root = {lang:''};
    const context=vm.createContext({
        HOME_TRANSLATIONS:catalogue,
        document:{documentElement:root, querySelectorAll: selector =>
            selector==='[data-i18n]' ? [node] : selector==='[data-i18n-aria-label]' ? [attribute] : []},
        localStorage:{getItem:()=>stored,setItem:(key,value)=>{stored=value}},
        Headers,fetch:(url,opts)=>({url,opts}),
    });
    vm.runInContext(fs.readFileSync(require.resolve('./static/i18n.js'),'utf8'),context);
    return {context,node,attribute,root,stored:()=>stored};
}

test('language switching updates text, accessibility, document language and storage',()=>{
    const app=setup('invalid');
    vm.runInContext('applyLanguage()',app.context);
    assert.equal(app.node.textContent,'Media Spelers');
    for (const [locale,expected] of Object.entries(catalogue.ui['Media Spelers'])){
        vm.runInContext('setLanguage('+JSON.stringify(locale)+')',app.context);
        assert.equal(app.node.textContent,expected);
        assert.equal(app.root.lang,locale);
        assert.equal(app.stored(),locale);
        assert.equal(app.attribute['aria-label'],catalogue.ui['Vorig nummer'][locale]);
    }
    vm.runInContext('setLanguage("invalid")',app.context);
    assert.equal(app.stored(),'zh-Hant');
});

test('placeholders, saved language, and request headers preserve user content',()=>{
    const app=setup('zh-Hant');
    assert.equal(vm.runInContext('t("{n} gekoppeld",{n:3})',app.context),'3 個已連結');
    assert.equal(vm.runInContext('t("Volume {name}",{name:"LP hoek",unused:42})',app.context),'LP hoek 音量');
    const req=vm.runInContext('apiFetch("/api/state",{headers:{"X-Home-Token":"test"}})',app.context);
    assert.equal(req.opts.headers.get('X-Home-Language'),'zh-Hant');
    assert.equal(req.opts.headers.get('X-Home-Token'),'test');
});

test('standard sources translate without replacing custom Yamaha input labels',()=>{
    const app=setup('fr');
    assert.equal(vm.runInContext('localizeSource("net_radio","Net Radio","Net Radio")',app.context),'Radio Internet');
    assert.equal(vm.runInContext('localizeSource("server","My NAS","My NAS")',app.context),'My NAS');
    assert.equal(vm.runInContext('localizeSource("stereo","stereo",undefined)',app.context),'Stéréo');
    assert.equal(vm.runInContext('localizeSource("spotify","Spotify","Spotify")',app.context),'Spotify');
});

test('favourites limit and room name sync feedback cover all five locales',()=>{
    for (const [section,key] of [
        ['server','Maximaal 8 radiofavorieten; verwijder eerst een oude.'],
        ['server','Instellingen opgeslagen; Yamaha-namen bevestigd.'],
        ['ui','Andere apps behouden lokale namen. Haal daar de Yamaha-namen opnieuw op.']
    ]) {
        assert.deepEqual(Object.keys(catalogue[section][key]).sort(),['de','en','fr','nl','zh-Hant']);
        assert.ok(Object.values(catalogue[section][key]).every(value=>typeof value==='string'&&value.length>0));
    }
});

test('demo API paths and preferences are isolated from the real browser namespace',()=>{
    const live=new Map([['home-audio-language','de'],['home-audio-theme','silver']]),session=new Map();
    const store=map=>({getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k),key:i=>[...map.keys()][i],get length(){return map.size}});
    const base='/demo/'+('A'.repeat(32)),context=vm.createContext({
        location:{pathname:base+'/'},HOME_TRANSLATIONS:catalogue,
        document:{documentElement:{},querySelectorAll:()=>[]},
        localStorage:store(live),sessionStorage:store(session),Headers,fetch:(url,opts)=>({url,opts})
    });
    vm.runInContext(fs.readFileSync(require.resolve('./static/i18n.js'),'utf8'),context);
    assert.equal(vm.runInContext('language',context),'de');
    for(const endpoint of ['/api/state?refresh_names=1','/api/action','/api/volume-drag','/api/radio-list?ip=test','/api/vinyl-art','/api/demo/exit']){
        assert.equal(context.apiFetch(endpoint).url,base+endpoint);
    }
    context.setLanguage('fr');
    vm.runInContext("uiStorage.setItem('home-audio-theme','red');uiStorage.setItem('home-audio-preset-order','test')",context);
    assert.equal(live.get('home-audio-language'),'de');
    assert.equal(live.get('home-audio-theme'),'silver');
    assert.equal(live.has('home-audio-preset-order'),false);
    assert.equal(session.size,3);
    context.clearDemoStorage();
    assert.equal(session.size,0);
    assert.equal(live.size,2);
});
