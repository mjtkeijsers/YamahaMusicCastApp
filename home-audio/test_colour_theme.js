'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('./static/app.js'), 'utf8');
const code = source.slice(source.indexOf('function initColourTheme()'), source.indexOf('function refreshSettingsLanguage()'));
const css = fs.readFileSync(require.resolve('./static/style.css'), 'utf8');
const palettes = [...css.matchAll(/:root(?:\[data-theme="([^"]+)"\])?\s*\{([^}]*--bg:[^}]+)\}/g)];
const colors = Object.fromEntries(palettes.map(([, theme, body]) =>
    [theme || 'green', Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*(#[\da-f]{6});/g)].map(([,key,value])=>[key,value]))]));

function setup(storage = new Map(), blocked = false) {
    const root = {dataset:{}};
    const selector = {value:'',addEventListener(_,fn){this.change=fn;}};
    const meta = {setAttribute(_,value){this.content=value;}};
    const context = vm.createContext({
        $: () => selector,
        document: {documentElement:root,querySelector:()=>meta},
        getComputedStyle: () => ({getPropertyValue: key=>colors[root.dataset.theme][key]}),
        localStorage: {
            getItem(key){if(blocked)throw Error('blocked');return storage.get(key);},
            setItem(key,value){if(blocked)throw Error('blocked');storage.set(key,value);}
        }
    });
    vm.runInContext(code+'\ninitColourTheme();',context);
    return {root,selector,meta,choose(value){selector.value=value;selector.change();}};
}
test('theme changes immediately, persists independently, and restores after reload',()=>{
    const storage = new Map([['home-audio-language','fr'],['home-audio-section-playersContent','closed']]);
    const app = setup(storage);
    assert.equal(app.root.dataset.theme,'green');
    for (const theme of ['blue','red','silver','green']) {
        app.choose(theme);
        assert.equal(app.root.dataset.theme,theme);
        assert.equal(app.meta.content,colors[theme]['--bg']);
        assert.equal(setup(storage).selector.value,theme);
    }
    app.choose('silver');
    assert.equal(storage.get('home-audio-language'),'fr');
    assert.equal(storage.get('home-audio-section-playersContent'),'closed');
    assert.equal(setup(storage).root.dataset.theme,'silver');
});
test('unknown preferences cannot select an invalid theme; blocked storage still permits changes',()=>{
    const storage = new Map([['home-audio-theme','unknown']]);
    const app=setup(storage);
    assert.equal(app.root.dataset.theme,'green');
    app.choose('red');
    app.choose('bogus');
    assert.equal(app.root.dataset.theme,'red');
    assert.equal(app.selector.value,'red');
    assert.equal(storage.get('home-audio-theme'),'red');
    const blocked=setup(storage,true);
    assert.equal(blocked.root.dataset.theme,'green');
    blocked.choose('blue');
    assert.equal(blocked.root.dataset.theme,'blue');
});
function luminance(hex) {
    const rgb=hex.slice(1).match(/../g).map(x=>parseInt(x,16)/255)
        .map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4);
    return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;
}
test('every theme defines the full palette, with readable text and accent buttons',()=>{
    assert.deepEqual(Object.keys(colors),['green','blue','red','silver']);
    for (const [name,palette] of Object.entries(colors)) {
        assert.deepEqual(Object.keys(palette),Object.keys(colors.green));
        for (const [a,b] of [
            ['--text','--bg'],['--text','--panel'],['--muted','--panel'],
            ['--green','--panel'],['--green','--section-start'],['--on-primary','--green'],
            ['--on-accent','--green'],['--hero-muted','--hero-start'],
            ['--text','--selected-bg'],['--green','--green-d']
        ]) {
            const levels=[luminance(palette[a]),luminance(palette[b])].sort((x,y)=>y-x);
            assert.ok((levels[0]+.05)/(levels[1]+.05)>=4.5,name+' '+a+' '+b);
        }
    }
});
test('theme selector only appears in Settings, after Language, with all translations',()=>{
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.equal((html.match(/id="themeSelect"/g)||[]).length,1);
    const settings=html.match(/<dialog id="settings"[^>]*>([\s\S]*?)<\/dialog>/)[1];
    assert.match(settings,/id="languageSelect"[\s\S]*id="themeSelect"[\s\S]*id="discover"/);
    const selector=settings.match(/<select id="themeSelect">([\s\S]*?)<\/select>/)[1];
    const catalogue=require('./static/translations.json').ui;
    const keys=['Kleurthema',...[...selector.matchAll(/data-i18n="([^"]+)"/g)].map(m=>m[1])];
    assert.equal(keys.length,5);
    for(const key of keys)for(const locale of ['nl','en','de','fr','zh-Hant'])
        assert.ok(catalogue[key][locale]);
});
