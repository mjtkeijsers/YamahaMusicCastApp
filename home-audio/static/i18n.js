'use strict';
// The Dutch source text is the stable key. All supported languages live in translations.json.
// A demo is an entirely separate page namespace, not a flag on live calls.
const pathname=typeof location==='undefined'?'':location.pathname;
const demoBase=pathname?.startsWith('/demo/')?(pathname.match(/^\/demo\/[^/]+/)?.[0]||'/demo/invalid'):'';
const demoStoragePrefix='concento-demo:'+demoBase+':';
const demoFallbackStorage=new Map();
const uiStorage={
    getItem(key){
        if(!demoBase)return localStorage.getItem(key);
        let value=null;
        try{value=sessionStorage.getItem(demoStoragePrefix+key)}catch{}
        if(value==null)value=demoFallbackStorage.get(key)??null;
        // Inherit appearance read-only; never write the original preferences.
        if(value==null&&['home-audio-language','home-audio-theme'].includes(key)){
            try{value=localStorage.getItem(key)}catch{}
        }
        return value;
    },
    setItem(key,value){
        if(!demoBase){localStorage.setItem(key,value);return}
        demoFallbackStorage.set(key,value);
        try{sessionStorage.setItem(demoStoragePrefix+key,value)}catch{}
    }
};
function clearDemoStorage(){
    if(!demoBase)return;
    demoFallbackStorage.clear();
    try{
        for(let i=sessionStorage.length-1;i>=0;i--){
            const key=sessionStorage.key(i);
            if(key?.startsWith(demoStoragePrefix))sessionStorage.removeItem(key);
        }
    }catch{}
}
function apiPath(url){return demoBase&&url.startsWith('/api/')?demoBase+url:url}
const languages = ['nl', 'en', 'de', 'fr', 'zh-Hant'];
const languageStorageKey = 'home-audio-language';
function savedLanguage() {
    try {
        const value = uiStorage.getItem(languageStorageKey);
        return languages.includes(value) ? value : 'nl';
    } catch { return 'nl'; }
}
let language = savedLanguage();

function t(key, params = {}) {
    const phrase = globalThis.HOME_TRANSLATIONS.ui[key]?.[language] ?? key;
    return phrase.replace(/\{(\w+)\}/g, (match, name) =>
        Object.hasOwn(params, name) ? String(params[name]) : match);
}
function applyLanguage(root = document) {
    document.documentElement.lang = language;
    for (const node of root.querySelectorAll('[data-i18n]')) {
        node.textContent = t(node.dataset.i18n);
    }
    for (const attr of ['aria-label', 'alt', 'placeholder']) {
        for (const node of root.querySelectorAll('[data-i18n-' + attr + ']')) {
            node.setAttribute(attr, t(node.getAttribute('data-i18n-' + attr)));
        }
    }
}
function setLanguage(value) {
    if (!languages.includes(value)) return;
    language = value;
    try { uiStorage.setItem(languageStorageKey, value); } catch { /* session only */ }
    applyLanguage();
}
function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers);
    headers.set('X-Home-Language', language);
    return fetch(apiPath(url), {...options, headers});
}

const sourceKey={net_radio:'Internetradio',server:'Muziekserver',music:'Music',movie:'Movie',stereo:'Stereo',surround:'Surround',optical1:'Optisch 1',optical2:'Optisch 2',coaxial1:'Coaxiaal 1',coaxial2:'Coaxiaal 2',game:'Game',sports:'Sport',sport:'Sport',tv_program:'TV-programma',concert:'Concert','3d_surround':'3D Surround'};
const stockSourceLabels={net_radio:['netradio','internetradio','radiointernet'],server:['server','musicserver','muziekserver','musikserver'],music:['music','muziek','musik','musique'],movie:['movie','film'],stereo:['stereo','stéréo'],surround:['surround'],optical1:['optical1','optisch1','optique1'],optical2:['optical2','optisch2','optique2'],coaxial1:['coaxial1','coaxiaal1','koaxial1'],coaxial2:['coaxial2','coaxiaal2','koaxial2'],game:['game','spiel'],sports:['sports','sport'],sport:['sport','sports'],tv_program:['tvprogram','tvprogramme','tv'],concert:['concert','konzert'],'3d_surround':['3dsurround']};
function localizeSource(id, fallback, deviceLabel) {
    const key = sourceKey[id];
    const normalized = String(deviceLabel || '').toLowerCase().replace(/[^a-z0-9é]/g, '');
    return key && (!normalized || stockSourceLabels[id]?.includes(normalized)) &&
        language !== 'nl' ? t(key) : fallback;
}
