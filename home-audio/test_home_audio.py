import unittest, tempfile, threading, json, urllib.request, urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
from server import Controller, Error, make_handler, local_ip, ZERO
class Tests(unittest.TestCase):
    def setUp(self):
        self.c=Controller(True); self.a,self.b,self.r,self.y,self.z=list(self.c.api.devices)
    def test_features(self):
        st=self.c.state(); self.assertEqual(len(st['devices']),5)
        self.assertIn('phono',st['devices'][0]['inputs'])
        self.assertNotIn('phono',st['devices'][2]['inputs'])
        self.assertIn('stereo',st['devices'][3]['modes'])
    def test_volume_and_mode(self):
        self.c.setting(self.y,'volume',1000)
        self.assertEqual(self.c.ready(self.y)['status']['volume'],50)
        self.c.setting(self.y,'mode','movie')
        self.assertEqual(self.c.ready(self.y)['status']['sound_program'],'movie')
        with self.assertRaises(Error): self.c.setting(self.r,'source','phono')
    def test_group_then_vinyl(self):
        self.c.group(self.a,[self.b,self.r,self.y,self.z])
        self.assertEqual(self.c.ready(self.a)['dist']['role'],'server')
        self.assertEqual(self.c.ready(self.z)['dist']['role'],'client')
        self.c.vinyl()
        for d in self.c.state()['devices']: self.assertEqual(d['dist']['role'],'none')
        self.assertEqual(self.c.ready(self.a)['status']['input'],'phono')
        self.assertEqual(self.c.ready(self.b)['status']['input'],'cd')
    def test_unknown_member(self):
        self.c.api.devices[self.a]['dist'].update(role='server',group_id='A'*32,client_list=[{'ip_address':'192.168.99.97'}])
        with self.assertRaises(Error): self.c.vinyl()
        self.assertEqual(self.c.ready(self.a)['dist']['role'],'server')
    def test_invalid_group(self):
        with self.assertRaises(Error): self.c.group(self.a,[self.a])
    def test_local_ip(self):
        for addr in ('8.8.8.8','127.0.0.1','169.254.169.254','192.168.1.1:80','example.com'):
            with self.assertRaises(Error): local_ip(addr)
    def test_rollback(self):
        orig=self.c.api
        def fail(ip,path,params=None,body=None):
            if path=='dist/startDistribution': raise Error('test failure')
            return orig(ip,path,params,body)
        self.c.api=fail
        with self.assertRaises(Error): self.c.group(self.a,[self.b])
        self.assertEqual(self.c.ready(self.a)['dist']['group_id'],ZERO)
        self.assertEqual(self.c.ready(self.b)['dist']['group_id'],ZERO)
    def test_http(self):
        srv=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.c))
        t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        base=f'http://127.0.0.1:{srv.server_port}'
        try:
            self.assertIn(b'Home Audio',urllib.request.urlopen(base).read())
            state=json.load(urllib.request.urlopen(base+'/api/state'))
            data=json.dumps({'action':'device','ip':self.a,'kind':'source','value':'cd'}).encode()
            req=urllib.request.Request(base+'/api/action',data=data,headers={'Content-Type':'application/json','X-Home-Token':state['token']})
            self.assertIn('message',json.load(urllib.request.urlopen(req)))
            self.assertEqual(self.c.ready(self.a)['status']['input'],'cd')
            with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(urllib.request.Request(base+'/api/action',data=data))
            self.assertEqual(err.exception.code,403)
        finally: srv.shutdown();srv.server_close();t.join()
if __name__=='__main__': unittest.main()
