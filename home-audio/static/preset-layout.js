'use strict';

// Preserve positions of absent preset slots and temporarily hidden Vinyl.
const standardPresetOrder=[...Array.from({length:6},(_,i)=>'preset_'+(i+1)),'vinyl','whole','repair'];
function normalizedPresetOrder(order) {
    return [...new Set([...(Array.isArray(order)?order:[]),...standardPresetOrder])]
        .filter(id=>standardPresetOrder.includes(id));
}
function visiblePresetOrder(order,visible) {
    return normalizedPresetOrder(order).filter(id=>visible.includes(id));
}
function moveVisiblePreset(order,visible,id,destination) {
    const full=normalizedPresetOrder(order), shown=visiblePresetOrder(full,visible);
    const from=shown.indexOf(id);
    if(from<0||!Number.isInteger(destination)||destination<0||destination>=shown.length||from===destination)return full;
    shown.splice(destination,0,shown.splice(from,1)[0]);
    let index=0;
    return full.map(slot=>visible.includes(slot)?shown[index++]:slot);
}
function presetDragDestination(rects,y) {
    // Drop into the nearest slot, including whitespace between adjacent cards.
    if(!rects.length)return -1;
    return rects.reduce((best,r,i)=>Math.abs(y-(r.top+r.bottom)/2)<
        Math.abs(y-(rects[best].top+rects[best].bottom)/2)?i:best,0);
}
function reorderPresetRooms(rooms,from,to) {
    if(!Number.isInteger(from)||!Number.isInteger(to)||from<0||to<0||
        from>=rooms.length||to>=rooms.length||from===to)return rooms;
    const updated=rooms.slice(),leader=rooms[0];
    updated.splice(to,0,updated.splice(from,1)[0]);
    // A changed leader needs an explicit new source. Room-specific starting
    // volumes and physical identities travel with their original rooms.
    return updated.map((room,i)=>({...room,source:i===0&&room===leader?room.source:''}));
}
if(typeof module!=='undefined')module.exports={normalizedPresetOrder,visiblePresetOrder,moveVisiblePreset,presetDragDestination,reorderPresetRooms};
