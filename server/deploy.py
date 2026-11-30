#!/usr/bin/env python3
"""HostVector provisioning. --test stages a disposable installation, never a system install."""
import argparse
import contextlib
import fcntl
import platform
import grp
import json
import os
import pwd
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import agent
import monitor

SRC = Path(__file__).resolve().parent
FILES = ('monitor.py', 'agent.py', 'index.html', 'app.css', 'app.js')
CORE = 'hostvector-core'
AGENT = 'hostvector-agent'
UNIT = Path('/etc/systemd/system/hostvector.service')
CONF = Path('/etc/hostvector')
STATE = Path('/var/lib/hostvector')
APP = Path('/opt/hostvector')
AGENT_APP = Path('/opt/hostvector-agent')
AGENT_STATE = Path('/var/lib/hostvector-agent')


def say(message):
    print(message, flush=True)


def run(args, timeout=30, **kw):
    return subprocess.run([str(x) for x in args], check=True, timeout=timeout, text=True, **kw)


def account_exists(name):
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def group_exists(name):
    try:
        grp.getgrnam(name)
        return True
    except KeyError:
        return False


def exists(path):
    return path.exists() or path.is_symlink()


def require_root():
    if os.geteuid() != 0:
        raise RuntimeError('Run the real installation as root; --test works without root.')


def safe_config(path):
    # Never resolve an arbitrary source symlink in a privileged install.
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError(f'Invalid config file: {path}')
    return path


def preflight(kind, legacy=False):
    problems = []
    say(f'[INFO] Linux {platform.release()} / {platform.machine()} / Python {platform.python_version()}')
    try:
        info = platform.freedesktop_os_release()
        distro = info.get('ID', 'unknown')
        say('[INFO] Distribution: ' + info.get('PRETTY_NAME', distro))
    except (OSError, AttributeError):
        distro = 'unknown'
    if platform.system() != 'Linux': problems.append('Linux is required.')
    if not Path('/proc/stat').is_file(): problems.append('Linux /proc metrics are unavailable.')
    if kind != 'enroll':
        if not Path('/usr/bin/python3').is_file():
            problems.append('Required service interpreter /usr/bin/python3 is missing.')
        else:
            try:
                run(['/usr/bin/python3','-c','import sys,sqlite3; assert sys.version_info >= (3,10)'], timeout=5, capture_output=True)
            except (OSError,subprocess.SubprocessError): problems.append('/usr/bin/python3 must be Python 3.10+ with sqlite3.')
        try:
            if shutil.disk_usage('/var/lib').free < 64*1024*1024: problems.append('Less than 64 MiB free in /var/lib.')
        except OSError as exc: problems.append(f'Cannot inspect /var/lib: {exc}')
    commands = ['python3', 'ip', 'ss', 'systemctl', 'ssh-keygen']
    if kind != 'agent':
        commands += ['ssh', 'ping', 'runuser']
    else:
        commands += ['sshd', 'runuser']
    if kind in ('central', 'agent'):
        commands += ['useradd', 'userdel']
    if kind == 'enroll':
        commands += ['ssh-keyscan']
    for cmd in commands:
        if shutil.which(cmd):
            say(f'[OK] {cmd}')
        else:
            problems.append(f'Missing dependency: {cmd}')
    if any(p.startswith('Missing dependency:') for p in problems):
        if distro in ('debian','ubuntu','linuxmint'):
            say('[HINT] Debian/Ubuntu packages: python3 iproute2 iputils-ping openssh-client openssh-server (agent) passwd util-linux. Install missing packages manually, then repeat --test.')
        elif distro in ('fedora','rhel','centos','rocky','almalinux'):
            say('[HINT] RPM packages: python3 iproute iputils openssh-clients openssh-server (agent) shadow-utils util-linux. Check Python version, then repeat --test.')
        else: say('[HINT] Install missing tools with your distribution package manager; no packages installed automatically.')
    if kind != 'enroll' and not Path('/run/systemd/system').is_dir():
        problems.append('No running systemd detected; actual deployment requires systemd.')
    if kind == 'central':
        for path in (APP, STATE, CONF, UNIT):
            if exists(path): problems.append(f'Existing path: {path}')
        if account_exists(CORE) or group_exists(CORE): problems.append(f'Existing user/group: {CORE}')
        try:
            # Read-only check; never bind the production port during --test.
            if any(line.split()[-2].endswith(':18765') for line in run(['ss','-H','-ltn'], capture_output=True).stdout.splitlines() if len(line.split()) >= 2):
                problems.append('TCP port 18765 is already listening (use update-monitor.sh for existing installations).')
        except (OSError, subprocess.SubprocessError):
            pass
        if exists(Path('/etc/systemd/system/mivvi-monitor.service')):
            problems.append('Legacy Mivvi Monitor detected; use update-monitor.sh --legacy --test.')
    elif kind == 'agent':
        for path in (AGENT_APP, AGENT_STATE):
            if exists(path): problems.append(f'Existing path: {path}')
        if account_exists(AGENT) or group_exists(AGENT): problems.append(f'Existing user/group: {AGENT}')
        if CONF.is_symlink() or (exists(CONF) and not CONF.is_dir()): problems.append(f'Unsafe config directory: {CONF}')
        if shutil.which('sshd'):
            if os.geteuid() == 0:
                try:
                    effective = run(['sshd','-T'], capture_output=True, timeout=8).stdout
                    if 'pubkeyauthentication no' in effective.splitlines(): problems.append('SSH public-key authentication disabled; no SSH settings changed.')
                    if 'usepam no' in effective.splitlines(): say('[WARN] SSH UsePAM=no: locked system accounts may be rejected. Confirm agent login with enroll.sh --test.')
                    if any(line.startswith(('allowusers ', 'denyusers ', 'allowgroups ', 'denygroups ', 'forcecommand ')) for line in effective.splitlines()): say('[WARN] Custom SSH access policy detected; actual remote enrollment must verify access.')
                except (OSError,subprocess.SubprocessError) as exc: say(f'[WARN] Could not inspect effective SSH policy: {exc}')
            else: say('[WARN] Run --test as root to additionally inspect effective SSH policy.')
    return problems


def stage(root, kind, nodes=None, settings=None):
    app = root/'app'; conf = root/'config'; state = root/'state'
    for p in (app, conf, state): p.mkdir(mode=0o700)
    for name in (FILES if kind != 'agent' else ('agent.py',)):
        shutil.copyfile(SRC/name, app/name)
        if name.endswith('.py'): compile((app/name).read_bytes(), name, 'exec')
    shutil.copyfile(safe_config(settings or SRC/'agent.example.json'), conf/'agent.json')
    config = agent.config(conf/'agent.json')
    # Actual collection is read-only and catches invalid configuration.
    metrics = monitor.validate_metrics(agent.collect(config))
    say('[OK] Agent configuration and read-only local metric collection')
    if not metrics['services_available']: say('[WARN] Service inventory unavailable in this environment')
    if kind != 'agent':
        shutil.copyfile(safe_config(nodes or SRC/'nodes.example.json'), conf/'nodes.json')
        inventory = monitor.load_nodes(conf/'nodes.json')
        say(f'[OK] Inventory schema: {len(inventory)} node(s)')
        shutil.copyfile(SRC/'hostvector.service', root/'hostvector.service')
        import configparser
        unit = configparser.ConfigParser(interpolation=None)
        unit.read(root/'hostvector.service')
        if unit['Service']['User'] != CORE or str(APP/'monitor.py') not in unit['Service']['ExecStart']:
            raise ValueError('Unexpected systemd unit configuration')
        say('[OK] Installation files and systemd unit staged (syntax/expected fields)')
    return app, conf, state


def smoke(app, conf, state):
    # Exercise exact staged sources, synthetic local-only inventory, no remote connections.
    code = '''import contextlib,json,os,sqlite3,threading,urllib.request
from pathlib import Path
import monitor
m=monitor.Monitor([monitor.Node('test','Staged test','127.0.0.1',local=True)],Path(os.environ['TEST_STATE']))
r=m.probe(m.nodes[0]); assert r['agent'], r
with contextlib.closing(m.db()) as c:
    assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert c.execute('PRAGMA journal_mode').fetchone()[0]=='wal'
with monitor.MonitorHTTPServer(('127.0.0.1',0),m) as s:
    t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
    try:
        base='http://127.0.0.1:'+str(s.server_port)
        def read(p):
            with urllib.request.urlopen(base+p,timeout=4) as r: return r.read()
        assert json.loads(read('/api/info'))['monitor_version']==monitor.VERSION
        assert json.loads(read('/api/status'))[0]['agent']
        assert len(json.loads(read('/api/history/test?hours=1')))==1
        assert b'HostVector' in read('/')
        assert read('/app.css') and read('/app.js')
    finally: s.shutdown();t.join(4)
print('[OK] Staged core, temporary WAL database, local probe, HTTP API and web assets')
'''
    env = dict(os.environ, HOSTVECTOR_AGENT_CONFIG=str(conf/'agent.json'), TEST_STATE=str(state), PYTHONDONTWRITEBYTECODE='1')
    run([sys.executable,'-B','-c',code], cwd=app, env=env, timeout=35)


def keycheck(key, root):
    if not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]+(?: [A-Za-z0-9._@-]+)?', key):
        raise ValueError('Provide a single Ed25519 public key (not a private key).')
    path = root/'key.pub'; path.write_text(key+'\n')
    run(['ssh-keygen','-lf',path], capture_output=True)
    say('[OK] Ed25519 public key validated')


def generate_key(state):
    run(['ssh-keygen','-q','-t','ed25519','-N','','-f',state/'id_ed25519','-C','hostvector-core'])
    (state/'known_hosts').touch(mode=0o600)


def own(path, user, mode):
    u = pwd.getpwnam(user); os.chown(path,u.pw_uid,u.pw_gid); path.chmod(mode)


def create_user(name, home, shell):
    run(['useradd','--system','--user-group','--home-dir',home,'--shell',shell,name])


def install(args):
    kind = args.action
    problems = preflight(kind)
    if not args.test: require_root()
    with tempfile.TemporaryDirectory(prefix='hostvector-stage-') as tmp:
        root = Path(tmp)
        if kind == 'agent' and args.agent_config and exists(CONF/'agent.json'):
            raise RuntimeError('Existing agent config would be retained; omit --agent-config or manage it separately.')
        settings = args.agent_config or (CONF/'agent.json' if kind=='agent' and exists(CONF/'agent.json') else None)
        app, conf, state = stage(root,kind,getattr(args,'config',None),settings)
        if kind == 'central':
            smoke(app,conf,state)
            if shutil.which('ssh-keygen'): generate_key(state); say('[OK] Disposable SSH identity generated')
        else:
            if args.key:
                if shutil.which('ssh-keygen'): keycheck(args.key,root)
            elif args.test:
                say('[INFO] No central public key supplied; key validation skipped.')
            else: raise ValueError('Agent installation requires the central public key.')
            if args.key and shutil.which('ssh-keygen'):
                (root/'authorized_keys').write_text(f'restrict,command="/usr/bin/python3 /opt/hostvector-agent/agent.py" {args.key}\n')
                say('[OK] Restricted authorized_keys staged')
        for problem in problems: say('[BLOCKER] '+problem)
        if args.test:
            say('[TEST] No service, user, real key, configuration, or package installed. Temporary files removed on exit.')
            return 1 if problems else 0
        if problems: raise RuntimeError('Preflight failed; nothing installed.')
        created=[]; user=None; service_created=False
        try:
            if kind=='central':
                create_user(CORE,STATE,'/usr/sbin/nologin'); user=CORE
                for target, source in ((APP,app),(CONF,conf),(STATE,state)):
                    target.mkdir(mode=0o700); created.append(target)
                    for p in source.iterdir():
                        # Fresh production DB; never copy smoke-test database.
                        if target==STATE and p.name not in ('id_ed25519','id_ed25519.pub','known_hosts'): continue
                        shutil.copyfile(p,target/p.name)
                APP.chmod(0o755); CONF.chmod(0o755)
                for p in APP.iterdir(): p.chmod(0o644)
                own(STATE,CORE,0o700)
                for p in STATE.iterdir(): own(p,CORE,0o644 if p.name.endswith('.pub') else 0o600)
                os.chown(CONF/'nodes.json',0,pwd.getpwnam(CORE).pw_gid); (CONF/'nodes.json').chmod(0o640)
                (CONF/'agent.json').chmod(0o644)
                with UNIT.open('x') as out: out.write((root/'hostvector.service').read_text())
                service_created=True
                run(['systemctl','daemon-reload']); run(['systemctl','enable','--now','hostvector.service'])
                wait_api()
                say('[OK] HostVector Core running at 127.0.0.1:18765')
                say('Central PUBLIC key:\n'+(STATE/'id_ed25519.pub').read_text().strip())
            else:
                create_user(AGENT,AGENT_STATE,'/bin/sh'); user=AGENT
                for target in (AGENT_APP,AGENT_STATE): target.mkdir(mode=0o755); created.append(target)
                shutil.copyfile(app/'agent.py',AGENT_APP/'agent.py'); (AGENT_APP/'agent.py').chmod(0o644)
                if not exists(CONF): CONF.mkdir(mode=0o755); created.append(CONF)
                if not exists(CONF/'agent.json'):
                    with (CONF/'agent.json').open('x') as out: out.write((conf/'agent.json').read_text())
                    (CONF/'agent.json').chmod(0o644)
                    if CONF not in created: created.append(CONF/'agent.json')
                sshdir=AGENT_STATE/'.ssh'; sshdir.mkdir(mode=0o755)
                shutil.copyfile(root/'authorized_keys',sshdir/'authorized_keys'); (sshdir/'authorized_keys').chmod(0o644)
                run(['runuser','-u',AGENT,'--',sys.executable,'-B',AGENT_APP/'agent.py'],capture_output=True,timeout=25)
                say('[OK] Restricted agent installed; no inbound agent port or sshd policy changed.')
                fp=Path('/etc/ssh/ssh_host_ed25519_key.pub')
                if fp.is_file(): run(['ssh-keygen','-lf',fp])
                else: say('[WARN] Ed25519 host public key not found; inspect SSH server configuration.')
        except Exception:
            say('[ERROR] Installation failed; removing only objects created by this invocation.')
            if service_created:
                subprocess.run(['systemctl','disable','--now','hostvector.service'],check=False)
                UNIT.unlink(missing_ok=True); subprocess.run(['systemctl','daemon-reload'],check=False)
            for path in reversed(created):
                if path.is_dir(): shutil.rmtree(path)
                else: path.unlink(missing_ok=True)
            if user: subprocess.run(['userdel',user],check=False)
            raise
    return 0


def wait_api():
    for _ in range(20):
        try:
            with urllib.request.urlopen('http://127.0.0.1:18765/api/info', timeout=2) as r:
                if json.load(r)['monitor_version']==monitor.VERSION: return
        except (OSError,ValueError,KeyError): pass
        time.sleep(0.5)
    raise RuntimeError('Core API did not report the expected version.')


def layout(legacy):
    if legacy:
        return Path('/opt/mivvi-monitor'), Path('/etc/mivvi-monitor'), Path('/var/lib/mivvi-monitor'), 'mivvi-monitor.service', 'mivvi-mon', 'mivvi-monitor'
    return APP,CONF,STATE,'hostvector.service',CORE,AGENT


def update(args):
    app,conf,state,unit,user,_=layout(args.legacy)
    problems=preflight('update')
    for path in (app,conf,state,conf/'nodes.json',conf/'agent.json'):
        if not exists(path) or path.is_symlink(): problems.append(f'Missing or unsafe existing path: {path}')
    if not account_exists(user): problems.append(f'Missing service account: {user}')
    if account_exists(user) and os.geteuid()==0 and shutil.which('runuser'):
        for p in (conf/'nodes.json', conf/'agent.json', state/'metrics.db', state/'id_ed25519', state/'known_hosts'):
            if p.exists() and subprocess.run(['runuser','-u',user,'--','test','-r',str(p)]).returncode:
                problems.append(f'Service user cannot read {p}')
    if (state/'metrics.db').is_file(): say(f'[INFO] Existing database size: {(state/"metrics.db").stat().st_size} bytes (not opened in test)')
    if not args.test: require_root()
    for problem in problems: say('[BLOCKER] '+problem)
    if not (conf/'nodes.json').is_file(): return 1
    with tempfile.TemporaryDirectory(prefix='hostvector-update-') as tmp:
        staged, stagedconf, stagedstate=stage(Path(tmp),'central',conf/'nodes.json',conf/'agent.json')
        smoke(staged,stagedconf,stagedstate)
        if args.test:
            say('[TEST] Would replace only application files; preserve real config, SSH identity, history and service name. No production files or services changed.')
            say('[INFO] Live database deliberately not opened; test used a new temporary database.')
            return 1 if problems else 0
        if problems: raise RuntimeError('Preflight failed; no changes made.')
        # Stop just this service, take consistent protected backup, then replace code.
        require_root()
        backup=Path(tempfile.mkdtemp(prefix='hostvector-backup-',dir='/root'))
        was_active=subprocess.run(['systemctl','is-active','--quiet',unit]).returncode==0
        run(['systemctl','stop',unit])
        replaced=[]
        try:
            shutil.copytree(app,backup/'app',symlinks=True)
            shutil.copytree(conf,backup/'config',symlinks=True)
            shutil.copytree(state,backup/'state',symlinks=True)
            say(f'[OK] Protected backup: {backup}')
            for name in FILES:
                dest=app/name
                if dest.is_symlink(): raise RuntimeError(f'Refusing symlink: {dest}')
                temp=app/('.'+name+'.new')
                with temp.open('xb') as f:
                    try:
                        f.write((staged/name).read_bytes()); f.flush(); os.fsync(f.fileno())
                        temp.chmod(0o644); os.replace(temp,dest); replaced.append(name)
                    finally:
                        temp.unlink(missing_ok=True)
            run(['systemctl','start',unit]); wait_api()
        except Exception:
            say('[ERROR] Update failed; restoring previous application files.')
            subprocess.run(['systemctl','stop',unit],check=False)
            for name in replaced:
                if (backup/'app'/name).is_file(): shutil.copy2(backup/'app'/name,app/name)
                else: (app/name).unlink(missing_ok=True)
            if was_active: subprocess.run(['systemctl','start',unit],check=False)
            say(f'Backup retained at {backup}; database not overwritten automatically.')
            raise
        say('[OK] Update verified via API. Existing unit and configuration retained.')
    return 0


def enroll(args):
    app,conf,state,unit,user,default_agent=layout(args.legacy)
    if not monitor.valid_host(args.host) or not re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}',args.fingerprint):
        raise ValueError('Invalid host or independently verified SHA256 Ed25519 fingerprint.')
    monitor.port_value(args.ssh_port); monitor.port_value(args.probe_port,True)
    if not args.test: require_root()
    problems=preflight('enroll')
    for p in (state/'id_ed25519',state/'known_hosts',conf/'nodes.json'):
        if not p.is_file() or p.is_symlink(): problems.append(f'Missing or unsafe file: {p}')
    for problem in problems: say('[BLOCKER] '+problem)
    if problems: return 1
    with tempfile.TemporaryDirectory(prefix='hostvector-enroll-') as tmp:
        root=Path(tmp); scan=root/'scan'; known=root/'known_hosts'; candidate=root/'nodes.json'
        data=json.loads((conf/'nodes.json').read_text())
        row=dict(id=args.id,name=args.name or args.id,host=args.host,port=args.probe_port,ssh_user=args.ssh_user or default_agent,ssh_port=args.ssh_port)
        data['nodes'].append(row); candidate.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        nodes=monitor.load_nodes(candidate); node=nodes[-1]
        result=run(['ssh-keyscan','-T','5','-p',str(args.ssh_port),'-t','ed25519','--',args.host],capture_output=True,timeout=12)
        scan.write_text(result.stdout)
        actual={line.split()[1] for line in run(['ssh-keygen','-lf',scan],capture_output=True).stdout.splitlines() if len(line.split())>1}
        if actual!={args.fingerprint}: raise RuntimeError('Host fingerprint mismatch; no change.')
        shutil.copyfile(state/'known_hosts',known)
        lookup=args.host if args.ssh_port==22 else f'[{args.host}]:{args.ssh_port}'
        existing=subprocess.run(['ssh-keygen','-F',lookup,'-f',known],capture_output=True,text=True)
        if existing.returncode==0:
            old=root/'existing'; old.write_text(existing.stdout)
            fingerprints={line.split()[1] for line in run(['ssh-keygen','-lf',old],capture_output=True).stdout.splitlines() if len(line.split())>1}
            if fingerprints!={args.fingerprint}: raise RuntimeError('Existing host key differs; refusing replacement.')
        elif existing.returncode==1:
            with known.open('a') as f: f.write('\n'+scan.read_text())
        else: raise RuntimeError('Could not inspect known_hosts')
        # Use the real existing key by reference, not copy; staged known_hosts only.
        (root/'id_ed25519').symlink_to(state/'id_ed25519')
        metrics=monitor.validate_metrics(monitor.remote_collect(node,root))
        say('[OK] Pinned SSH host fingerprint and remote agent JSON verified: '+metrics['agent_version'])
        if args.test:
            say('[TEST] Inventory and known_hosts validated in temporary files only. No nodes added, no service restarted.')
            return 0
        # Preserve mode and owner; restore first file if second fails.
        targets=[(state/'known_hosts',known),(conf/'nodes.json',candidate)]
        originals=[(p,p.read_bytes(),p.stat()) for p,_ in targets]
        completed=[]
        try:
            for dest,source in targets:
                atomic_write(dest,source.read_bytes(),dest.stat());completed.append(dest)
        except Exception:
            for dest,body,st in originals:
                if dest in completed: atomic_write(dest,body,st)
            raise
        say(f'[OK] Node enrolled. Apply inventory with: systemctl restart {unit}')
    return 0


def atomic_write(dest, body, st):
    fd,name=tempfile.mkstemp(prefix='.'+dest.name+'.',dir=dest.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(body);f.flush();os.fsync(f.fileno());os.fchmod(f.fileno(),st.st_mode&0o777);os.fchown(f.fileno(),st.st_uid,st.st_gid)
        os.replace(name,dest)
    finally:
        if os.path.exists(name): os.unlink(name)


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    for name in ('central','agent','update','enroll'):
        s=sub.add_parser(name);s.add_argument('--test',action='store_true',help='Stage and verify without installing or modifying production configuration')
        if name in ('central','agent'): s.add_argument('--agent-config',type=Path)
        if name=='central': s.add_argument('--config',type=Path)
        if name=='agent': s.add_argument('key',nargs='?')
        if name in ('update','enroll'): s.add_argument('--legacy',action='store_true',help='Use existing legacy Mivvi Monitor deployment')
        if name=='enroll':
            s.add_argument('host');s.add_argument('fingerprint');s.add_argument('ssh_port',nargs='?',type=int,default=22)
            s.add_argument('--id',required=True);s.add_argument('--name');s.add_argument('--probe-port',type=int);s.add_argument('--ssh-user')
    args=p.parse_args()
    try:
        action = {'central':install,'agent':install,'update':update,'enroll':enroll}[args.action]
        if args.test: return action(args)
        require_root()
        # Shared lock prevents simultaneous provisioning operations on this host.
        fd = os.open('/run/lock/hostvector-deploy.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as lock:
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise RuntimeError('Another HostVector deployment is running; retry after it finishes.')
            return action(args)
    except KeyboardInterrupt:
        say('[FAIL] Interrupted by user.'); return 130
    except (OSError,ValueError,TypeError,RuntimeError,subprocess.SubprocessError,sqlite3.Error,AssertionError,KeyError) as exc:
        say(f'[FAIL] {type(exc).__name__}: {exc}');return 1

if __name__=='__main__': sys.exit(main())
