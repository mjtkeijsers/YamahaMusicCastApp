'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const orderRoomCards=require('./static/room-order.js');

const room=(ip,model='R-N602',power='on',role='none',group_id='',online=true)=>
    ({ip,model,online,status:{power},dist:{role,group_id}});
const ids=rooms=>rooms.map(d=>d.ip);

test('all active, standby and offline players stay in their saved order',()=>{
    const devices=[
        room('standby','R-N602','standby'),
        room('bar','YAS-306','on','client','group'),
        room('offline','YAS-306','on','none','',false),
        room('outside'),room('receiver','R-N402D','on','none','group'),
        room('leader','R-N602','on','server','group')
    ];
    const saved=ids(devices);
    assert.deepEqual(ids(orderRoomCards(devices)),saved);
    assert.notEqual(orderRoomCards(devices),devices);
    assert.deepEqual(ids(devices),saved);
});

test('players do not jump when woken, joined, disconnected or switched off',()=>{
    const devices=[room('a','R-N602','standby'),room('b','YAS-306','standby'),room('c','R-N402D','standby')];
    const saved=ids(devices);
    for(const d of [devices[2],devices[0],devices[1]]) {
        d.status.power='on';
        d.dist={role:d===devices[2]?'server':'client',group_id:'group'};
        assert.deepEqual(ids(orderRoomCards(devices)),saved);
    }
    devices[2].online=false;
    devices[1].status.power='standby';
    devices[0].dist={role:'none',group_id:''};
    assert.deepEqual(ids(orderRoomCards(devices)),saved);
});

test('newly saved devices append without moving existing cards',()=>{
    const devices=[room('a'),room('b')];
    const visible=orderRoomCards(devices);
    devices.push(room('c','YAS-306','standby'));
    assert.deepEqual(ids(visible),['a','b']);
    assert.deepEqual(ids(orderRoomCards(devices)),['a','b','c']);
});
