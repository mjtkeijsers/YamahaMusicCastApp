'use strict';

// The server returns the saved device order. Runtime power, source, group
// membership and connectivity must never move a player's card.
function orderRoomCards(devices) {
    return [...devices];
}

if(typeof module!=='undefined')module.exports=orderRoomCards;
