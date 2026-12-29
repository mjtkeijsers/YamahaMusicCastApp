'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup() {
    const source=fs.readFileSync(require.resolve('./static/app.js'),'utf8');
    const code=source.slice(source.indexOf('function mediaLeader('),source.indexOf('function renderTransport('))+source.slice(source.indexOf('let radioData=null;'),source.indexOf("$('saveStation').onclick"));
    const nodes=new Map(), listeners={}, timers=new Map();let timerId=0;
    const mutations=[];
    function node(tag='',className='',textContent='') {
        return {tag,className,textContent,dataset:{},children:[],hidden:false,style:{},
            querySelectorAll:()=>[],getBoundingClientRect:()=>({left:0,right:100,top:0,bottom:100}),
            setAttribute(){},append(...children){this.children.push(...children)},
            replaceChildren(){this.children=[]},classList:{toggle(){}},
            showModal(){this.open=true},close(){this.open=false;this.listener?.()},
            focus(){this.focused=true},blur(){this.focused=false},addEventListener(_,fn){this.listener=fn}};
    }
    const $=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};
    const requests=[];
    const context=vm.createContext({
        $,el:node,btn:(label,cls,fn)=>Object.assign(node('button',cls,label),{onclick:fn}),
        URL,TextEncoder,apiPath:s=>s,t:key=>key, document:{querySelectorAll:()=>[],addEventListener:(name,fn)=>listeners[name]=fn},
        state:{power_context:'snapshot',source_menus:{ip:'192.168.99.4'}},target:()=>({ip:'192.168.99.4',online:true,dist:{role:'none'},status:{power:'on',input:'net_radio'}}),
        nowPlaying:null,token:'token',busy:false,volumeDragging:false,volumeFlight:null,
        setTimeout:fn=>{timers.set(++timerId,fn);return timerId},clearTimeout:id=>timers.delete(id),refreshNowPlaying:()=>{},
        action:async(data)=>{mutations.push(data);return true},
        apiFetch:async(url,options)=>{
            const data=JSON.parse(options.body);requests.push({url,...data});
            return {ok:true,json:async()=>data.operation==='play'?{message:'ok'}:
                {results:[{text:'Christmas FM',index:3,thumbnail:'http://static.airable.io:80/09/76/877062.png'}],next:8}};
        },
    });
    vm.runInContext(code,context);
    vm.runInContext('refreshRadioList=async()=>{radioData={presets:[],recent:[]}}',context);
    return {context,$,requests,listeners,timers,mutations};
}

test('show eight saved and eight recent stations with a separate dedicated search row',()=>{
    const app=setup();
    vm.runInContext("radioData={presets:Array.from({length:12},(_,i)=>({input:'net_radio',text:'Station '+i})),recent:Array.from({length:15},(_,i)=>({input:'net_radio',text:'Recent '+i}))};radioCards()",app.context);
    const favourites=app.$('radioPresets').children;
    assert.equal(favourites.length,8);
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    assert.match(html, /id="radioPresets"[^>]*><\/div>\s*<button id="radioSearchOpen"[\s\S]*?data-i18n="Zoek radiostations"[\s\S]*?<\/button>\s*<\/div>\s*<\/div>\s*<details class="radio-recent dashboard-card"/);
    assert.equal(app.$('radioRecent').children.length,8);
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
    assert.equal(button.children[0].src,'/api/radio-artwork?url='+encodeURIComponent('https://static.airable.io/09/76/877062.png'));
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
    assert.equal(app.$('logo').children[0].src,'/api/radio-artwork?url='+encodeURIComponent('https://static.airable.io/image.png'));
    vm.runInContext("appendRadioLogo($('logo'),'https://static.airable.io:444/test.png');appendRadioLogo($('logo'),'https://static.airable.io/image.png#fragment')",app.context);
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


test('long press enters edit without play, drag previews one move and drop submits only once',async()=>{
    const app=setup();
    vm.runInContext("radioIP='192.168.99.4';radioData={presets:[{input:'net_radio',text:'A'},{input:'unknown',text:''},{input:'net_radio',text:'B'}],recent:[]};radioCards()",app.context);
    const tiles=app.$('radioPresets').children;
    app.$('radioPresets').querySelectorAll=()=>tiles;
    tiles.forEach((tile,i)=>{tile.getBoundingClientRect=()=>({left:100*i,right:100*(i+1)-1,top:0,bottom:100})});
    const event=(x)=>({button:0,pointerId:1,clientX:x,clientY:50,cancelable:true,preventDefault(){}});
    tiles[0].children[0].onpointerdown(event(40));
    [...app.timers.values()][0]();
    assert.equal(vm.runInContext('radioEditing',app.context),true);
    app.listeners.pointermove(event(150));
    assert.equal(app.mutations.length,0);
    assert.equal(tiles[0].style.order,'1');
    app.listeners.pointerup(event(150));
    assert.equal(app.mutations.length,1);
    assert.equal(app.mutations[0].action,'radio_move');
    assert.equal(app.mutations[0].from,1);
    assert.equal(app.mutations[0].to,3);
    await tiles[0].children[0].onclick();
    assert.equal(app.mutations.length,1);
});

test('preview respects original slots and cancellation does not mutate receiver',()=>{
    const app=setup();
    assert.deepEqual(Array.from(vm.runInContext('previewFavouriteMove([1,3,7],7,1)',app.context)),[7,1,3]);
    vm.runInContext("radioData={presets:[{input:'net_radio',text:'Station'}],recent:[]};radioCards();setRadioEditing(true)",app.context);
    const tile=app.$('radioPresets').children[0];
    app.$('radioPresets').querySelectorAll=()=>[tile];
    tile.children[0].onpointerdown({button:0,pointerId:1,clientX:10,clientY:10});
    app.listeners.pointercancel({pointerId:1});
    assert.equal(app.mutations.length,0);
    let consumed=false;
    app.listeners.click({target:{closest:()=>null},preventDefault(){consumed=true},stopImmediatePropagation(){}});
    assert.equal(consumed,true);
    assert.equal(vm.runInContext('radioEditing',app.context),false);
});

test('radio follows Now Playing and precedes listening presets; reduced-motion edit mode is supported',()=>{
    const html=fs.readFileSync(require.resolve('./static/index.html'),'utf8');
    const css=fs.readFileSync(require.resolve('./static/style.css'),'utf8');
    assert.ok(html.indexOf('class="hero"')<html.indexOf('id="radioPanel"'));
    assert.ok(html.indexOf('id="radioPanel"')<html.indexOf('id="presetsContent"'));
    assert.match(css,/@media\(prefers-reduced-motion:reduce\)\s*\{\s*\.radio-grid\.editing[^}]*animation:none/);
});

test('radio commands stop when another active scope makes the leader ambiguous', async()=>{
    const app=setup();
    vm.runInContext("radioIP='192.168.99.4';radioData={presets:[{input:'net_radio',text:'Station'}],recent:[]};radioCards();openRadioSearch();state.source_menus=null",app.context);
    await app.$('radioPresets').children[0].children[0].onclick();
    await assert.rejects(vm.runInContext("radioSearchRequest({operation:'play'})",app.context),/Spelerstatus gewijzigd/);
    assert.equal(app.requests.length,0);
    assert.equal(app.mutations.length,0);
});
