'use strict';

// Rank presentation only; leave discovery/configuration order untouched.
function orderRoomCards(devices, primary) {
    const active=d=>d?.online && d.status?.power==='on';
    const soundbar=d=>/^(YAS|YSP|ATS|SR)-/i.test(d.model||'');
    const server=d=>active(d) && d.dist?.role==='server';
    const focused=(server(primary) ? primary : devices.find(server)) ||
        (active(primary) ? primary : devices.find(active));
    const gid=focused?.dist?.group_id;
    const linked=server(focused) && Boolean(gid) && !/^0+$/.test(gid);
    const rank=d=>{
        if(!d.online)return 6;
        if(!active(d))return 5;
        if(d.ip===focused?.ip)return 0;
        // A Yamaha client may report role "none" despite a live group ID.
        if(linked && d.dist?.group_id===gid)return soundbar(d)?2:1;
        return soundbar(d)?4:3;
    };
    return [...devices].sort((a,b)=>rank(a)-rank(b));
}

if(typeof module!=='undefined')module.exports=orderRoomCards;
