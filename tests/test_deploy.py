import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_server import monitor
import deploy

class DeployTests(unittest.TestCase):
    def test_stage_and_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            app,conf,state=deploy.stage(root,'central')
            deploy.smoke(app,conf,state)
            self.assertTrue((state/'metrics.db').exists())
            self.assertEqual(len(monitor.load_nodes(conf/'nodes.json')),1)
    def test_test_never_calls_install(self):
        args=argparse.Namespace(action='central',test=True,config=None,agent_config=None)
        with patch.object(deploy,'preflight',return_value=[]), patch.object(deploy,'create_user',side_effect=AssertionError('user creation')), patch.object(deploy,'require_root',side_effect=AssertionError('root requirement')), patch.object(deploy,'generate_key'), patch.object(deploy.shutil,'which',return_value='/fake/ssh-keygen'):
            self.assertEqual(deploy.install(args),0)
    def test_blocker_exit(self):
        args=argparse.Namespace(action='agent',test=True,key=None,agent_config=None)
        with patch.object(deploy,'preflight',return_value=['test conflict']), patch.object(deploy,'create_user',side_effect=AssertionError('user creation')), patch.object(deploy,'CONF',Path('/nonexistent-hostvector-test')):
            self.assertEqual(deploy.install(args),1)
    def test_display_host(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'nodes.json';p.write_text(json.dumps({'nodes':[dict(id='local',name='Central',local=True,host='127.0.0.1',display_host='192.0.2.10')]}))
            n=monitor.load_nodes(p)[0]
            self.assertEqual(n.host,'127.0.0.1'); self.assertEqual(n.display_host,'192.0.2.10')
            m=monitor.Monitor([n],Path(tmp)/'state');self.assertEqual(m.status()[0]['ip'],'192.0.2.10')
    def test_bad_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p=root/'bad.json';p.write_text('{"nodes":[]}')
            with self.assertRaises(ValueError):deploy.stage(root,'central',p)

if __name__=='__main__':unittest.main()
