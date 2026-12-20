#!/usr/bin/env python3
"""Home Audio: local Yamaha Extended Control controller, Python standard library only."""
import argparse, concurrent.futures, ipaddress, json, os, secrets, socket, threading, time, uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

ROOT = Path(__file__).resolve().parent
ZERO = '0'*32
class Error(Exception): pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
OPENER = build_opener(ProxyHandler({}), NoRedirect())
def local_ip(value):
    try: ip=ipaddress.IPv4Address(value)
    except Exception: raise Error('Gebruik een geldig lokaal IPv4-adres.')
    if not any(ip in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise Error('Alleen particuliere IPv4-adressen zijn toegestaan.')
    return str(ip)

def call(ip, path, params=None, body=None):
    url='http://'+local_ip(ip)+'/YamahaExtendedControl/v1/'+path
    if params: url+='?'+urlencode(params)
    req=Request(url, data=json.dumps(body).encode() if body is not None else None,
                headers={'Content-Type':'application/json','X-AppName':'HomeAudio/1.0'})
    try:
        with OPENER.open(req,timeout=3) as r: data=json.loads(r.read(512000))
    except Exception as e: raise Error(f'{ip}: {path}: {e}') from e
    if not isinstance(data,dict) or data.get('response_code')!=0:
        raise Error(f'{ip}: {path}: Yamaha-code {data.get("response_code") if isinstance(data,dict) else "onbekend"}')
    return data

def discover():
    message=('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n').encode()
    found=set()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.settimeout(.4); s.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,2)
        s.sendto(message,('239.255.255.250',1900)); s.sendto(message,('239.255.255.250',1900))
        end=time.monotonic()+3
        while time.monotonic()<end:
            try: _,addr=s.recvfrom(65535); found.add(local_ip(addr[0]))
            except (socket.timeout,Error): pass
    return sorted(found)

class Demo:
    def __init__(self):
        self.devices={}
        for i,model in enumerate(['R-N602','R-N602','R-N402','YAS-306','YAS-306'],1):
            ip=f'192.168.99.{i}'
            inputs=['net_radio','spotify','bluetooth','server','mc_link']+(['phono','cd','line1','optical1'] if i<=2 else ['cd','line1','optical1'] if i==3 else ['tv','analog','optical'])
            modes=['stereo','music','movie','sports','game','tv_program'] if i>=4 else []
            self.devices[ip]={'model':model,'inputs':inputs,'modes':modes,'status':{'power':'on' if i<4 else 'standby','volume':25 if i<4 else 12,'max_volume':100 if i<4 else 50,'input':'net_radio','mute':False,'sound_program':'stereo'},'dist':{'role':'none','group_id':ZERO,'client_list':[]}}
    def __call__(self,ip,path,params=None,body=None):
        d=self.devices[ip]; p=params or {}; b=body or {}; s=d['status']; dist=d['dist']; out={}
        if path=='system/getDeviceInfo': out={'model_name':d['model'],'device_id':ip,'api_version':1.17,'system_version':'demo'}
        elif path=='system/getFeatures': out={'zone':[{'id':'main','func_list':['power','volume','mute']+(['sound_program'] if d['modes'] else []),'input_list':[{'id':i} for i in d['inputs']],'sound_program_list':d['modes'],'range_step':[{'id':'volume','min':0,'max':100 if not d['modes'] else 50,'step':1}]}],'distribution':{'server_zone_list':['main']}}
        elif path=='system/getNameText': out={'zone_list':[{'id':'main','text':d['model']+' · '+ip.split('.')[-1]}]}
        elif path=='main/getStatus': out=s
        elif path=='main/getSoundProgramList': out={'sound_program_list':d['modes']}
        elif path=='dist/getDistributionInfo': out=dist
        elif path=='main/setPower': s['power']=p['power']
        elif path=='main/setVolume': s['volume']=p['volume']
        elif path=='main/setMute': s['mute']=p['enable']=='true'
        elif path=='main/setInput': s['input']=p['input']
        elif path=='main/setSoundProgram': s['sound_program']=p['program']
        elif path=='dist/setClientInfo':
            dist.update(role='client' if b['group_id'] else 'none',group_id=b['group_id'] or ZERO,client_list=[])
            if b['group_id']: s['input']='mc_link'
        elif path=='dist/setServerInfo':
            dist.update(role='server' if b['group_id'] else 'none',group_id=b['group_id'] or ZERO,client_list=[{'ip_address':x} for x in b.get('client_list',[])] if b['group_id'] else [])
        elif path in ('dist/startDistribution','dist/stopDistribution'): pass
        elif path=='netusb/getPlayInfo': out={'artist':'','track':'Demo internetradio','playback':'play'}
        elif path=='netusb/setPlayback': pass
        else: raise Error('Onbekend demo-eindpunt: '+path)
        return json.loads(json.dumps({'response_code':0,**out}))

def ids(items): return [x if isinstance(x,str) else x.get('id') for x in items if isinstance(x,(str,dict))]
def clients(d): return [x if isinstance(x,str) else x.get('ip_address') for x in d.get('client_list',[])]

class Controller:
    def __init__(self,demo=False,config=None):
        self.demo=demo; self.api=Demo() if demo else call
        self.config=Path(config or ROOT/'config.json'); self.lock=threading.RLock()
        self.cfg={'devices':{},'main':'','satellite':''}
        if demo:
            self.cfg['devices']={ip:{'name':name} for ip,name in zip(self.api.devices,['Main','Satellite','R-N402','Soundbar 1','Soundbar 2'])}
            self.cfg.update(main='192.168.99.1',satellite='192.168.99.2')
        elif self.config.exists(): self.cfg.update(json.loads(self.config.read_text()))
        self.meta={}
    def save(self):
        if not self.demo:
            tmp=self.config.with_suffix('.tmp'); tmp.write_text(json.dumps(self.cfg,indent=2)); tmp.replace(self.config)
    def probe(self,ip):
        info=self.api(ip,'system/getDeviceInfo')
        f=self.api(ip,'system/getFeatures')
        z=next((x for x in f.get('zone',[]) if x.get('id')=='main'),None)
        if not z or not info.get('model_name'): raise Error(f'{ip}: geen ondersteunde Yamaha hoofdzone.')
        try: names=self.api(ip,'system/getNameText')
        except Error: names={}
        labels={x['id']:x.get('text',x['id']) for x in names.get('input_list',[]) if 'id' in x}
        room=next((x.get('text') for x in names.get('zone_list',[]) if x.get('id')=='main'),None)
        modes=ids(z.get('sound_program_list',[]))
        try:
            actual=ids(self.api(ip,'main/getSoundProgramList').get('sound_program_list',[]))
            if actual: modes=actual
        except Error: pass
        rng=next((x for x in z.get('range_step',[]) if x.get('id')=='volume'),{})
        meta={'model':info['model_name'],'device_id':info.get('device_id'),'firmware':info.get('system_version'),'api_version':info.get('api_version'),'room':room or info['model_name'],'inputs':ids(z.get('input_list',[])),'labels':labels,'modes':modes,'functions':z.get('func_list',[]),'volume_range':rng,'link_server':'main' in f.get('distribution',{}).get('server_zone_list',['main'])}
        return meta
    def add(self,ip):
        ip=local_ip(ip); m=self.probe(ip)
        old_id=m.get('device_id')
        if old_id:
            for prev,record in list(self.cfg['devices'].items()):
                if prev!=ip and record.get('device_id')==old_id:
                    self.cfg['devices'][ip]=self.cfg['devices'].pop(prev); self.meta.pop(prev,None)
                    for key in ('main','satellite'):
                        if self.cfg[key]==prev: self.cfg[key]=ip
        self.cfg['devices'].setdefault(ip,{'name':m['room']})
        self.cfg['devices'][ip]['device_id']=old_id
        self.meta[ip]=m; self.save()
        return ip
    def status(self,ip):
        out={'ip':ip,'name':self.cfg['devices'][ip].get('name',ip),'online':False}
        try:
            if ip not in self.meta: self.meta[ip]=self.probe(ip)
            out.update(self.meta[ip])
            s=self.api(ip,'main/getStatus'); out.update(status=s,online=True)
            try:
                d=self.api(ip,'dist/getDistributionInfo')
                if d.get('group_id') in ('',ZERO,None):
                    d['role']='none'
                elif d.get('role')=='none' and any(x != ip for x in clients(d)):
                    d['role']='server'
                out['dist']=d
            except Error as e: out['link_error']=str(e)
        except Error as e: out['error']=str(e)
        return out
    def state(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            devices=list(pool.map(self.status,list(self.cfg['devices'])))
        return {'devices':devices,'main':self.cfg['main'],'satellite':self.cfg['satellite'],'demo':self.demo}
    def known(self,ip):
        if ip not in self.cfg['devices']: raise Error('Selecteer eerst een bekend apparaat.')
        return ip
    def ready(self,ip):
        d=self.status(self.known(ip))
        if not d['online']: raise Error(f'{d["name"]} is niet bereikbaar.')
        return d
    def setting(self,ip,kind,value):
        if kind == 'volume':
            self.known(ip)
            if ip not in self.meta:
                self.meta[ip] = self.probe(ip)
            d = self.meta[ip]
            s = self.api(ip, 'main/getStatus')
        else:
            d=self.ready(ip); s=d['status']
        if kind=='power':
            if value not in ('on','standby'): raise Error('Ongeldige stroomstatus.')
            self.api(ip,'main/setPower',{'power':value})
        elif kind=='volume':
            r=d['volume_range']; lo=r.get('min'); hi=r.get('max'); step=r.get('step',1)
            if not isinstance(lo,(int,float)) or not isinstance(hi,(int,float)) or not isinstance(value,(int,float)) or not step>0: raise Error('Volumebereik onbekend.')
            hi=min(hi,s.get('max_volume',hi)); val=lo+round((max(lo,min(hi,value))-lo)/step)*step
            if val>hi: val-=step
            self.api(ip,'main/setVolume',{'volume':val})
        elif kind=='mute':
            if not isinstance(value,bool): raise Error('Ongeldige mute-waarde.')
            self.api(ip,'main/setMute',{'enable':str(value).lower()})
        elif kind=='source':
            if value not in d['inputs'] or value=='mc_link': raise Error('Bron niet beschikbaar.')
            if s['power']!='on': self.api(ip,'main/setPower',{'power':'on'}); time.sleep(.8)
            self.api(ip,'main/setInput',{'input':value})
        elif kind=='mode':
            if value not in d['modes']: raise Error('Sound Field niet beschikbaar.')
            self.api(ip,'main/setSoundProgram',{'program':value})
        else: raise Error('Onbekende bediening.')
    def topology(self):
        result={}
        for ip in self.cfg['devices']:
            d=self.ready(ip)
            if 'dist' not in d: raise Error(f'{ip}: Link-status niet beschikbaar.')
            result[ip]=d['dist']
        return result
    def detach(self,targets,top):
        """Remove whole affected groups, refuse if topology is incomplete."""
        groups={top[ip].get('group_id') for ip in targets if top[ip].get('role')!='none'}
        groups-={None,'',ZERO}
        plans=[]
        for gid in groups:
            servers=[ip for ip,d in top.items() if d.get('group_id')==gid and d.get('role')=='server']
            if len(servers)!=1: raise Error('Groepsleider onbekend. Ontkoppel eerst in MusicCast.')
            server=servers[0]; peers=set(clients(top[server]))|{ip for ip,d in top.items() if d.get('group_id')==gid and d.get('role')=='client'}
            if not peers<=top.keys(): raise Error('Groep bevat onbekende apparaten. Ontkoppel eerst in MusicCast.')
            plans.append((server,peers))
        for server,peers in plans:
            for ip in peers:
                if top[ip].get('role') == 'client' and top[ip].get('group_id') == top[server].get('group_id'):
                    self.api(ip,'dist/setClientInfo',body={'group_id':'','zone':['main']})
            self.api(server,'dist/setServerInfo',body={'group_id':''})
        return len(plans)
    def group(self,leader,peers):
        self.known(leader); peers=list(dict.fromkeys(peers))
        if not peers or leader in peers or len(peers)>9: raise Error('Kies minstens één andere ruimte.')
        for ip in peers: self.known(ip)
        if not self.ready(leader)['link_server']: raise Error('Dit apparaat kan geen groepsleider zijn.')
        top=self.topology(); self.detach([leader,*peers],top)
        remaining=self.topology()
        count=sum(1+len(clients(d)) for d in remaining.values() if d.get('role')=='server')
        for ip in [leader,*peers]:
            if self.ready(ip)['status']['power']!='on': self.setting(ip,'power','on')
        time.sleep(.6)
        gid=uuid.uuid4().hex.upper(); touched=[]
        try:
            for ip in peers:
                touched.append(ip)
                self.api(ip,'dist/setClientInfo',body={'group_id':gid,'zone':['main'],'server_ip_address':leader})
            self.api(leader,'dist/setServerInfo',body={'group_id':gid,'zone':'main','type':'add','client_list':peers})
            self.api(leader,'dist/startDistribution',{'num':count})
        except Exception as e:
            for ip in touched:
                try: self.api(ip,'dist/setClientInfo',body={'group_id':'','zone':['main']})
                except Error: pass
            try: self.api(leader,'dist/setServerInfo',body={'group_id':''})
            except Error: pass
            raise Error(f'Groeperen mislukt; opruimen geprobeerd: {e}')
        return 'Groepsopdracht verzonden. Controleer de Link-status en luister of alles gelijk loopt.'
    def vinyl(self):
        a,b=self.cfg['main'],self.cfg['satellite']
        if not a or not b or a==b: raise Error('Wijs eerst Main en Satellite toe bij Instellingen.')
        sat_inputs = self.ready(b)['inputs']
        cd_input = 'line_cd' if 'line_cd' in sat_inputs else 'cd'
        for ip,src in [(a,'phono'),(b,cd_input)]:
            if src not in self.ready(ip)['inputs']: raise Error(f'{ip}: {src.upper()} ontbreekt.')
        self.detach([a,b],self.topology())
        self.setting(a,'source','phono'); self.setting(b,'source',cd_input)
        return 'Vinyl: Main PHONO, Satellite CD. Geen MusicCast Link tussen deze apparaten.'

    def quick_link(self,leader,peer,remove=False):
        self.known(leader)
        self.known(peer)

        if leader==peer:
            raise Error('Kies een andere ruimte.')

        top=self.topology()
        master=top[leader]
        gid=master.get('group_id')
        existing=set(clients(master))-{leader}

        if master.get('role') not in ('server','none'):
            raise Error('Groepsleider is zelf gekoppeld.')

        if master.get('status') in ('building','deleting'):
            raise Error('Wacht tot de groep gereed is.')

        if not existing <= top.keys():
            raise Error('Groep bevat onbekende apparaten.')

        count=sum(
            len(set(clients(d))-{ip})
            for ip,d in top.items()
            if d.get('role')=='server'
        )

        if remove:
            if master.get('role')!='server' or peer not in existing:
                raise Error('Deze ruimte is niet gekoppeld.')

            if top[peer].get('role')=='client':
                if top[peer].get('group_id')!=gid:
                    raise Error('Ruimte zit in een andere groep.')
                self.api(peer,'dist/setClientInfo',
                         body={'group_id':'','zone':['main']})

            remaining=existing-{peer}

            if remaining:
                self.api(leader,'dist/setServerInfo',body={
                    'group_id':gid,
                    'zone':'main',
                    'type':'remove',
                    'client_list':[peer]
                })
                self.api(leader,'dist/startDistribution',
                         {'num':count})
            else:
                self.api(leader,'dist/setServerInfo',
                         body={'group_id':''})

            return 'Ruimte ontkoppeld.'

        if peer in existing:
            return 'Ruimte is al gekoppeld.'

        owners=[
            ip for ip,d in top.items()
            if d.get('role')=='server'
            and peer in clients(d)
        ]

        if owners or top[peer].get('role')!='none':
            raise Error('Ontkoppel eerst de andere groep.')

        if not self.ready(leader)['link_server']:
            raise Error('Apparaat kan geen groepsleider zijn.')

        for ip in [leader,peer]:
            if self.ready(ip)['status']['power']!='on':
                self.setting(ip,'power','on')
                time.sleep(.8)

        if master.get('role')!='server':
            gid=uuid.uuid4().hex.upper()

        try:
            self.api(peer,'dist/setClientInfo',body={
                'group_id':gid,
                'zone':['main'],
                'server_ip_address':leader
            })
            self.api(leader,'dist/setServerInfo',body={
                'group_id':gid,
                'zone':'main',
                'type':'add',
                'client_list':[peer]
            })
            self.api(leader,'dist/startDistribution',
                     {'num':count})

        except Error as e:
            try:
                self.api(peer,'dist/setClientInfo',
                         body={'group_id':'','zone':['main']})

                current=self.api(
                    leader,'dist/getDistributionInfo'
                )
                if peer in clients(current):
                    if existing:
                        self.api(leader,'dist/setServerInfo',
                                 body={
                            'group_id':gid,
                            'zone':'main',
                            'type':'remove',
                            'client_list':[peer]
                        })
                        self.api(leader,'dist/startDistribution',
                                 {'num':count})
                    else:
                        self.api(leader,'dist/setServerInfo',
                                 body={'group_id':''})
            except Error:
                pass

            raise Error(
                'Link mislukt; herstel geprobeerd: '+str(e)
            )

        return 'Ruimte toegevoegd aan de groep.'


    def listening_preset(self,preset):
        def room(name):
            matches=[
                ip for ip,d in self.cfg['devices'].items()
                if d.get('name','').strip().casefold()
                ==name.casefold()
            ]
            if len(matches)!=1:
                raise Error('Ruimte niet uniek gevonden: '+name)
            return matches[0]

        if preset=='morning':
            ip=room('De Zwarte')

            if 'spotify' not in self.ready(ip)['inputs']:
                raise Error('Spotify niet beschikbaar op De Zwarte.')

            top=self.topology()
            self.detach(list(top),top)

            d=self.ready(ip)
            if (d['status']['input']!='spotify' or
                d['status']['power']!='on'):
                self.setting(ip,'source','spotify')

            for other in self.cfg['devices']:
                if other!=ip:
                    if self.ready(other)['status']['power']=='on':
                        self.setting(other,'power','standby')

            return 'Morning Mood: Spotify op De Zwarte.'

        if preset not in ('daily_spots','daily_net'):
            raise Error('Onbekende luisterpreset.')

        leader=room('LP hoek')
        peers=[room('Eethoek'),room('De Grieze')]
        src='spotify' if preset=='daily_spots' else 'net_radio'

        if src not in self.ready(leader)['inputs']:
            raise Error('Gewenste bron is niet beschikbaar.')

        top=self.topology()
        master=top[leader]

        already_linked=(
            master.get('role')=='server'
            and set(clients(master))==set(peers)
            and all(
                top[x].get('role')=='client'
                and top[x].get('group_id')==master.get('group_id')
                and self.ready(x)['status']['power']=='on'
                for x in peers
            )
        )

        if not already_linked:
            self.detach([leader,*peers],top)

        current=self.ready(leader)['status']

        if current['input']!=src or current['power']!='on':
            self.setting(leader,'source',src)

        if not already_linked:
            self.group(leader,peers)

        label='Daily Spots' if preset=='daily_spots' else 'Daily Net'
        return label+': LP hoek, Eethoek en De Grieze.'

    def dispatch(self,b):
        action=b.get('action')
        if action=='discover':
            ips=list(self.api.devices) if self.demo else discover()
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                results=list(pool.map(self._try_probe,ips))
            for ip,m in results:
                if m:
                    self.add(ip)
            return f'{sum(m is not None for _,m in results)} Yamaha-apparaten gevonden.'
        if action=='add': self.add(b['ip']); return 'Apparaat toegevoegd.'
        if action=='settings':
            main=b.get('main',''); sat=b.get('satellite','')
            for ip in (main,sat):
                if ip: self.known(ip)
            if main and main==sat: raise Error('Main en Satellite moeten verschillen.')
            for ip,name in b.get('names',{}).items():
                self.known(ip); self.cfg['devices'][ip]['name']=str(name).strip()[:60] or ip
            self.cfg.update(main=main,satellite=sat); self.save(); return 'Instellingen opgeslagen.'
        if action=='forget':
            ip=self.known(b['ip']); self.cfg['devices'].pop(ip); self.meta.pop(ip,None)
            for k in ('main','satellite'):
                if self.cfg[k]==ip: self.cfg[k]=''
            self.save(); return 'Apparaat uit overzicht verwijderd (niet uit MusicCast).'

        if action=='playback':
            ip=self.known(b['ip'])
            command=b['command']
            bits={'play':1,'pause':4,'previous':8,'next':16}

            if command not in bits:
                raise Error('Ongeldige afspeelopdracht.')

            status=self.api(ip,'main/getStatus')
            info=self.api(ip,'netusb/getPlayInfo')

            if (status.get('power')!='on' or
                status.get('input')!=info.get('input') or
                status.get('input') not in
                ('spotify','net_radio','server',
                 'usb','airplay','bluetooth')):
                raise Error('Geen geschikte afspeelbron.')

            if not (info.get('attribute',0) & bits[command]):
                raise Error('Deze afspeelopdracht wordt niet ondersteund.')

            self.api(ip,'netusb/setPlayback',{'playback':command})
            return 'Afspeelopdracht verzonden.'
        if action=='quicklink':
            return self.quick_link(
                b['leader'],b['peer'],b.get('remove',False)
            )
        if action=='listening_preset':
            return self.listening_preset(b['preset'])

        if action in ('radio_select','radio_save'):
            ip=self.known(b['ip'])
            status=self.api(ip,'main/getStatus')

            if (status.get('power')!='on' or
                status.get('input')!='net_radio'):
                raise Error('Selecteer eerst Net Radio.')

            if action=='radio_select':
                kind=b.get('kind')
                name=b.get('name')

                if kind=='recent':
                    items=self.api(
                        ip,'netusb/getRecentInfo'
                    ).get('recent_info',[])
                    command='netusb/recallRecentItem'
                elif kind=='preset':
                    items=self.api(
                        ip,'netusb/getPresetInfo'
                    ).get('preset_info',[])
                    command='netusb/recallPreset'
                else:
                    raise Error('Onbekend stationstype.')

                matches=[
                    i+1 for i,x in enumerate(items)
                    if x.get('input')=='net_radio'
                    and x.get('text')==name
                ]

                if len(matches)!=1:
                    raise Error('Station niet uniek gevonden. Vernieuw de lijst.')

                self.api(ip,command,{
                    'zone':'main',
                    'num':matches[0]
                })

                return 'Station geselecteerd.'

            info=self.api(ip,'netusb/getPlayInfo')
            if (info.get('input')!='net_radio' or
                info.get('playback')!='play' or
                not info.get('artist')):
                raise Error('Start eerst een radiostation.')

            presets=self.api(
                ip,'netusb/getPresetInfo'
            ).get('preset_info',[])

            name=info['artist'].strip()

            def station_key(text):
                return text.split(' (')[0].strip().casefold()

            if any(
                x.get('input')=='net_radio'
                and station_key(x.get('text',''))
                    ==station_key(name)
                for x in presets
            ):
                return 'Dit station is al opgeslagen.'

            free=next((
                i+1 for i,x in enumerate(presets)
                if x.get('input')=='unknown'
                and not x.get('text')
            ),None)

            if free is None:
                raise Error('Geen vrije Yamaha-preset beschikbaar.')

            self.api(ip,'netusb/storePreset',{'num':free})
            return 'Opslaan aangevraagd in preset '+str(free)+'.'

        if action=='device': self.setting(b['ip'],b['kind'],b['value']); return 'Opdracht verzonden.'
        if action=='group': return self.group(b['leader'],b['peers'])
        if action=='unlink': self.detach([self.known(x) for x in b['ips']],self.topology()); return 'Betrokken groepen ontkoppeld.'
        if action=='vinyl': return self.vinyl()
        if action=='alloff':
            errors=[]
            for ip in self.cfg['devices']:
                try: self.setting(ip,'power','standby')
                except Error as e: errors.append(str(e))
            if errors: raise Error('Niet alle apparaten uitgeschakeld: '+'; '.join(errors))
            return 'Alle apparaten in standby.'
        if action=='groupvol':
            for ip in dict.fromkeys(b['ips']):
                d=self.ready(ip); r=d['volume_range']; s=d['status']
                if s['power']=='on' and 'min' in r and 'max' in r:
                    self.setting(ip,'volume',s['volume']+(r['max']-r['min'])*max(-.05,min(.05,float(b['delta']))))
            return 'Relatief groepsvolume aangepast.'
        raise Error('Onbekende actie.')
    def _try_probe(self,ip):
        try: return ip,self.probe(ip)
        except Exception: return ip,None

def make_handler(controller):
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def send(self,data,status=200,ctype='application/json'):
            if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('X-Frame-Options','DENY'); self.end_headers(); self.wfile.write(data)
        def allowed_host(self):
            host=self.headers.get('Host','').split(':')[0]
            if host=='localhost' or host=='127.0.0.1': return True
            try: local_ip(host); return True
            except Error: return False
        def do_GET(self):
            if not self.allowed_host(): return self.send({'error':'Open via het lokale IP-adres.'},403)
            path=urlsplit(self.path).path

            if path=='/api/now-playing':
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    ip = controller.known(query.get('ip',[''])[0])
                    return self.send(
                        controller.api(ip,'netusb/getPlayInfo')
                    )
                except Exception as e:
                    return self.send({'error':str(e)},400)

            if path=='/api/radio-list':
                try:
                    query=parse_qs(urlsplit(self.path).query)
                    ip=controller.known(query.get('ip',[''])[0])
                    recent=controller.api(
                        ip,'netusb/getRecentInfo'
                    ).get('recent_info',[])
                    presets=controller.api(
                        ip,'netusb/getPresetInfo'
                    ).get('preset_info',[])
                    return self.send({
                        'recent':recent,
                        'presets':presets
                    })
                except Exception as e:
                    return self.send({'error':str(e)},400)
            if path=='/api/state':
                with controller.lock: return self.send({**controller.state(),'token':token})
            files={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','application/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/icon.svg':('icon.svg','image/svg+xml'),'/classic-silver.png':('classic-silver.png','image/png')}
            if path in files:
                name,ctype=files[path]; return self.send((ROOT/'static'/name).read_bytes(),ctype=ctype)
            return self.send({'error':'Niet gevonden'},404)
        def do_POST(self):
            if not self.allowed_host() or self.path!='/api/action' or self.headers.get('X-Home-Token')!=token: return self.send({'error':'Niet toegestaan'},403)
            origin=self.headers.get('Origin')
            if origin and origin!='http://'+self.headers['Host']: return self.send({'error':'Onjuiste origin'},403)
            try:
                n=int(self.headers.get('Content-Length',0))
                if not 0<n<32000: raise Error('Ongeldige aanvraag.')
                b=json.loads(self.rfile.read(n))
                with controller.lock:
                    msg=controller.dispatch(b)
                self.send({'message':msg})
            except Exception as e: self.send({'error':str(e)},400)
    return Handler

def main():
    p=argparse.ArgumentParser(); p.add_argument('--demo',action='store_true'); p.add_argument('--host',default='0.0.0.0'); p.add_argument('--port',type=int,default=8765); p.add_argument('--config',default=str(ROOT/'config.json')); args=p.parse_args()
    c=Controller(args.demo,args.config)
    print(f'Home Audio: http://127.0.0.1:{args.port} | '+('DEMO' if args.demo else 'LIVE'),flush=True)
    print('Op iPhone: gebruik het LAN IPv4-adres van deze computer. Alleen vertrouwd thuisnetwerk.',flush=True)
    ThreadingHTTPServer((args.host,args.port),make_handler(c)).serve_forever()
if __name__=='__main__': main()
