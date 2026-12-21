'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup() {
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('let radioData=null;'),source.indexOf("$('saveStation').onclick"));
    const nodes=new Map();
    function node(tag='',className='',textContent='') {
        return {tag,className,textContent,dataset:{},children:[],hidden:false,
            setAttribute(){},append(...children){this.children.push(...children)},
            replaceChildren(){this.children=[]},classList:{toggle(){}},
            showModal(){this.open=true},close(){this.open=false;this.listener?.()},
            focus(){this.focused=true},blur(){this.focused=false},addEventListener(_,fn){this.listener=fn}};
    }
    const $=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};
    const requests=[];
    const context=vm.createContext({
        $,el:node,btn:(label,cls,fn)=>Object.assign(node('button',cls,label),{onclick:fn}),
        URL,t:key=>key, document:{querySelectorAll:()=>[]},
        target:()=>({ip:'192.168.99.4',online:true,status:{power:'on',input:'net_radio'}}),
        nowPlaying:null,token:'token',setTimeout:()=>{},refreshNowPlaying:()=>{},
        apiFetch:async(url,options)=>{
            const data=JSON.parse(options.body);requests.push({url,...data});
            return {ok:true,json:async()=>data.operation==='play'?{message:'ok'}:
                {results:[{text:'Christmas FM',index:3,thumbnail:'http://static.airable.io:80/09/76/877062.png'}],next:8}};
        },
    });
    vm.runInContext(code,context);
    return {context,$,requests};
}

test('show nine saved and nine recent stations with a separate dedicated search row',()=>{
    const app=setup();
    vm.runInContext("radioData={presets:Array.from({length:12},(_,i)=>({input:'net_radio',text:'Station '+i})),recent:Array.from({length:15},(_,i)=>({input:'net_radio',text:'Recent '+i}))};radioCards()",app.context);
    const favourites=app.$('radioPresets').children;
    assert.equal(favourites.length,9);
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.match(html, /id="radioPresets"[^>]*><\/div>\s*<button id="radioSearchOpen"[\s\S]*?data-i18n="Zoek radiostations"[\s\S]*?<\/button>\s*<\/div>\s*<\/div>\s*<details class="radio-recent dashboard-card"/);
    assert.equal(app.$('radioRecent').children.length,9);
    assert.equal(vm.runInContext('radioData.presets.length',app.context),12);
    vm.runInContext('radioData=null;radioCards()',app.context);
    assert.equal(app.$('radioPresets').children.length,0);
    app.$('radioSearchOpen').onclick();
    assert.equal(app.$('radioSearchDialog').open,true);
});

test('search dialog uses currently playing soundbar and plays selected result only on click',async()=>{
    const app=setup();
    vm.runInContext('openRadioSearch()',app.context);
    app.$('radioSearchInput').value='CHRISTMAS';
    assert.equal(app.$('radioSearchInput').focused,true);
    let prevented=false;
    await app.$('radioSearchForm').onsubmit({preventDefault(){prevented=true;}});
    assert.equal(prevented,true);
    assert.equal(app.$('radioSearchInput').focused,false);
    assert.equal(app.requests[0].ip,'192.168.99.4');
    assert.equal(app.requests[0].query,'CHRISTMAS');
    const button=app.$('radioSearchResults').children[0];
    assert.equal(button.children[0].src,'http://static.airable.io/09/76/877062.png');
    assert.equal(button.children[1].textContent,'Christmas FM');
    assert.equal(app.requests.length,1);
    await app.$('radioSearchResults').children[0].onclick();
    assert.equal(app.requests[1].operation,'play');
    assert.equal(app.requests[1].name,'Christmas FM');
    assert.equal(app.requests[1].offset,3);
    assert.equal(app.$('radioSearchDialog').open,false);
});

test('station logos use only the permitted artwork host',()=>{
    const app=setup();
    vm.runInContext("appendRadioLogo($('logo'),'https://example.com/image.png');appendRadioLogo($('logo'),'javascript:alert(1)');appendRadioLogo($('logo'),'https://static.airable.io@evil.example/logo.png')",app.context);
    assert.equal(app.$('logo').children.length,0);
    vm.runInContext("appendRadioLogo($('logo'),'https://static.airable.io/image.png')",app.context);
    assert.equal(app.$('logo').children.length,1);
});

test('radio search keeps a compact dialog with mobile margins and a non-zooming input',()=>{
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.match(css,/#radioSearchDialog\s*\{[^}]*width:min\(calc\(100% - 32px\),480px\)/);
    assert.match(css,/#radioSearchInput\s*\{[^}]*font-size:16px/);
    assert.match(css,/.radio-search-result\s*\{[^}]*min-height:44px/);
    assert.match(html,/id="radioSearchInput"[^>]*enterkeyhint="search"/);
});
