import contextlib
import json
import math
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import agent
import monitor


def sample(node, ts=None, healthy=True):
    ts = time.time() if ts is None else ts
    metrics = dict(cpu=18.5, ram=43.0, disk=29.4, uptime=86400*3+3600*2, load=0.42,
                   rx=1000000, tx=200000, interface='eth0',
                   services={'ssh.service':'active/running','xray.service':'active/running','docker.service':'active/running'},
                   connections={'22':2,'443':8}, agent_version=monitor.VERSION)
    if not healthy:
        metrics['services']['xray.service']='failed/failed'
    data = dict(id=node.id,name=node.name,ip=node.host,port=node.port,ts=ts,agent=True,metrics=monitor.validate_metrics(metrics),
                ping=5.1,tcp=7.6 if node.port else None,rx_mbps=1.25,tx_mbps=0.42,probe_error=None)
    return monitor.classify(data)


def seed(m, rows):
    with m.lock, contextlib.closing(m.db()) as connection, connection:
        for row in rows:
            m.latest[row['id']]=row
            connection.execute('INSERT INTO samples VALUES (?,?,?)',(row['id'],row['ts'],json.dumps(row)))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.node=monitor.Node('local','Local server','127.0.0.1',local=True)

    def tearDown(self): self.tmp.cleanup()

    def write_config(self, rows):
        path=self.root/'nodes.json';path.write_text(json.dumps({'nodes':rows}));return path

    def test_config(self):
        row=dict(id='local',name='Local server',host='127.0.0.1',local=True,port=None)
        self.assertEqual(monitor.load_nodes(self.write_config([row]))[0],self.node)
        remote=dict(id='remote',name='Remote server',host='example.net',ssh_port=2222,port=443)
        self.assertEqual(monitor.load_nodes(self.write_config([row,remote]))[1].ssh_port,2222)
        for bad in [dict(row,id='../../x'),dict(row,host='--option'),dict(row,host='example.net'),dict(row,port=True),dict(row,ssh_port=65536),dict(row,local='true')]:
            with self.assertRaises(ValueError): monitor.load_nodes(self.write_config([bad]))
        with self.assertRaises(ValueError): monitor.load_nodes(self.write_config([row,row]))

    def test_real_agent(self):
        values=agent.collect({'service_prefixes':[],'services':[]})
        for key in ('cpu','ram','disk'):
            self.assertTrue(values[key] is None or 0<=values[key]<=100)
        self.assertEqual(values['agent_version'],monitor.VERSION)
        json.dumps(values,allow_nan=False)

    def test_real_local_probe(self):
        m=monitor.Monitor([self.node],self.root/'real-state')
        row=m.probe(self.node)
        self.assertTrue(row['agent'])
        self.assertIsNotNone(row['metrics'])
        self.assertEqual(row['vpn_status'],'NOT_TESTED')
        self.assertEqual(len(m.history('local',1)),1)
        self.assertEqual(m.status()[0]['id'],'local')

    def test_legacy_and_invalid_metrics(self):
        m=monitor.validate_metrics(dict(cpu=math.nan,ram=50,disk=101,services={'test.service':'failed/failed'},connections={'443':2,'bad':1,'22':-1}))
        self.assertIsNone(m['cpu']);self.assertEqual(m['ram'],50);self.assertIsNone(m['disk'])
        self.assertEqual(m['service_details']['test.service']['status'],'FAILED')
        self.assertEqual(m['connections'],{'443':2})
        self.assertIsNone(m['rx']);self.assertIsNone(m['uptime'])
        with self.assertRaises(ValueError): monitor.validate_metrics({'cpu':1})

    def test_speed(self):
        old={'rx':100,'interface':'eth0'};new={'rx':1000100,'interface':'eth0'}
        self.assertEqual(monitor.speed(new,old,10,'rx'),0.8)
        self.assertIsNone(monitor.speed(old,new,10,'rx'))
        self.assertIsNone(monitor.speed(new,old,91,'rx'))
        self.assertIsNone(monitor.speed(dict(new,interface='eth1'),old,10,'rx'))
        self.assertIsNone(monitor.speed({},old,10,'rx'))

    def test_classification(self):
        row=sample(self.node,healthy=False)
        self.assertEqual(row['status'],'degraded');self.assertEqual(row['vpn_status'],'NOT_TESTED')
        self.assertEqual(row['issue_count'],1)
        missing=dict(id='local',name='Local',ip='127.0.0.1',port=443,ts=time.time(),agent=False,metrics=None,ping=None,tcp=None)
        self.assertEqual(monitor.classify(missing)['status'],'unknown')
        self.assertEqual(missing['port_status'],'UNREACHABLE')
        self.assertEqual(missing['host_status'],'UNKNOWN')

    def test_probe_failure(self):
        m=monitor.Monitor([self.node],self.root/'state')
        with patch.object(monitor,'collect',side_effect=OSError('unavailable')),patch.object(monitor.subprocess,'run',return_value=subprocess.CompletedProcess([],1,stdout='',stderr='')):
            row=m.probe(self.node)
        self.assertFalse(row['agent']);self.assertIsNone(row['metrics']);self.assertIsNone(row['rx_mbps'])
        self.assertEqual(row['status'],'unknown');self.assertEqual(len(m.history('local',1)),1)

    def test_ssh_arguments_and_bound(self):
        node=monitor.Node('remote','Remote','example.net',ssh_port=2222)
        real=subprocess.Popen
        def spawn(args,**kw):
            self.assertIn('StrictHostKeyChecking=yes',args);self.assertIn('IdentitiesOnly=yes',args)
            self.assertIn('hostvector-agent@example.net',args);self.assertIn('2222',args)
            return real([sys.executable,'-c','print(\'{"ok":true}\')'],**kw)
        with patch.object(monitor.subprocess,'Popen',side_effect=spawn):
            self.assertEqual(monitor.remote_collect(node,self.root),{'ok':True})
        def large(args,**kw):
            return real([sys.executable,'-c',f'import sys;sys.stdout.buffer.write(b"x"*{monitor.MAX_AGENT_BYTES+1})'],**kw)
        with patch.object(monitor.subprocess,'Popen',side_effect=large):
            with self.assertRaises(ValueError):monitor.remote_collect(node,self.root)

    def test_history_and_stale(self):
        m=monitor.Monitor([self.node],self.root/'state')
        rows=[sample(self.node,time.time()-7200),sample(self.node,time.time()-120)]
        seed(m,rows)
        self.assertTrue(m.status()[0]['stale'])
        self.assertEqual(len(m.history('local',1)),1)
        self.assertEqual(len(m.history('local',24)),2)
        with patch.object(monitor,'MAX_HISTORY_BYTES',100):self.assertEqual(m.history('local',24),[])

    def test_http_and_read_only(self):
        m=monitor.Monitor([self.node],self.root/'state');seed(m,[sample(self.node)])
        with monitor.MonitorHTTPServer(('127.0.0.1',0),m) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{server.server_port}'
            try:
                with urllib.request.urlopen(base+'/api/status',timeout=3) as r:
                    self.assertEqual(json.load(r)[0]['id'],'local');self.assertEqual(r.headers['Cache-Control'],'no-store')
                with urllib.request.urlopen(base+'/api/history/local?hours=1',timeout=3) as r:self.assertEqual(len(json.load(r)),1)
                with urllib.request.urlopen(base+'/',timeout=3) as r:
                    self.assertIn(b'HostVector',r.read());self.assertIn("frame-ancestors 'none'",r.headers['Content-Security-Policy'])
                for path,headers,code in [('/api/status',{'Host':'evil.example'},403),('/api/status',{'Sec-Fetch-Site':'cross-site'},403),('/api/history/local?hours=9',{},400),('/api/history/unknown',{},404),('/../../etc/passwd',{},404)]:
                    with self.assertRaises(urllib.error.HTTPError) as cm:urllib.request.urlopen(urllib.request.Request(base+path,headers=headers),timeout=3)
                    self.assertEqual(cm.exception.code,code)
                with self.assertRaises(urllib.error.HTTPError) as cm:urllib.request.urlopen(urllib.request.Request(base+'/api/status',data=b'{}',method='POST'),timeout=3)
                self.assertEqual(cm.exception.code,501)
            finally:server.shutdown();thread.join(3)

if __name__=='__main__':unittest.main()
