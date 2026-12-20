'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const orderRoomCards=require('./static/room-order.js');

const room=(ip,model='R-N602',power='on',role='none',group_id='',online=true)=>
    ({ip,model,online,status:{power},dist:{role,group_id}});
const ids=rooms=>rooms.map(d=>d.ip);

test('leader, linked receivers, linked soundbars, other active, standby, offline',()=>{
    const leader=room('leader','R-N602','on','server','group');
    const receiver=room('receiver','R-N402D','on','none','group');
    const bar=room('bar','YAS-306','on','client','group');
    const outside=room('outside','R-N602');
    const standby=room('standby','R-N602','standby');
    const offline=room('offline','YAS-306','on','none','',false);
    const devices=[standby,bar,offline,outside,receiver,leader];
    assert.deepEqual(ids(orderRoomCards(devices,leader)),
        ['leader','receiver','bar','outside','standby','offline']);
    assert.deepEqual(ids(devices),['standby','bar','offline','outside','receiver','leader']);
});

test('a different active group leader takes priority over an independent primary',()=>{
    const primary=room('main');
    const leader=room('leader','YAS-306','on','server','group');
    const receiver=room('receiver','R-N602','on','client','group');
    assert.deepEqual(ids(orderRoomCards([primary,receiver,leader],primary)),
        ['leader','receiver','main']);
});

test('the current standalone playback device is first; standby order is stable',()=>{
    const standbyA=room('standbyA','R-N602','standby');
    const standbyB=room('standbyB','YAS-306','standby');
    const primary=room('bar','YAS-306');
    const receiver=room('receiver');
    assert.deepEqual(ids(orderRoomCards([standbyA,receiver,primary,standbyB],primary)),
        ['bar','receiver','standbyA','standbyB']);
    assert.deepEqual(ids(orderRoomCards([standbyB,standbyA],standbyA)),
        ['standbyB','standbyA']);
});

test('shared zero group IDs do not create an imaginary group',()=>{
    const leader=room('leader','R-N602','on','server','0000');
    const bar=room('bar','YAS-306','on','none','0000');
    const independent=room('independent','R-N602');
    assert.deepEqual(ids(orderRoomCards([bar,independent,leader],leader)),
        ['leader','independent','bar']);
});
