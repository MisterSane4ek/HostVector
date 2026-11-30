#!/usr/bin/env python3
"""Read-only Linux metrics, emitted as a single JSON document."""
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

VERSION = '1.0.0-beta.1'
DEFAULT_PREFIXES = ('ssh', 'sshd', 'docker', 'containerd', 'xray', 'sing-box', 'hysteria', 'wg-quick@', 'openvpn', 'nginx', 'caddy')
UNIT = re.compile(r'^[A-Za-z0-9_.@:\\-]{1,200}\.service$')


def run(args, timeout=4):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True)
        return result.stdout.strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None


def read(path):
    return Path(path).read_text(encoding='ascii')


def cpu():
    def counters():
        fields = list(map(int, read('/proc/stat').splitlines()[0].split()[1:9]))
        return sum(fields), fields[3] + fields[4]
    try:
        a, b = counters()
        time.sleep(0.25)
        c, d = counters()
        if c <= a or d < b:
            return None
        return round(max(0, min(100, 100 * (1 - (d-b)/(c-a)))), 1)
    except (OSError, ValueError, IndexError):
        return None


def ram():
    try:
        mem = {p[0].rstrip(':'): int(p[1]) for line in read('/proc/meminfo').splitlines()
               if (p := line.split()) and p[0] in ('MemTotal:', 'MemAvailable:')}
        return round(100 * (1 - mem['MemAvailable']/mem['MemTotal']), 1)
    except (OSError, ValueError, ZeroDivisionError, KeyError, IndexError):
        return None


def network(interface=None):
    if not interface:
        routes = run(['ip', '-4', 'route', 'show', 'default']) or run(['ip', '-6', 'route', 'show', 'default']) or ''
        fields = routes.splitlines()[0].split() if routes else []
        try:
            interface = fields[fields.index('dev')+1]
        except (ValueError, IndexError):
            return None, None, None
    if not re.fullmatch(r'[A-Za-z0-9_.:@-]{1,64}', interface) or interface in ('.', '..'):
        return None, None, None
    try:
        p = Path('/sys/class/net') / interface / 'statistics'
        return interface, int(read(p/'rx_bytes')), int(read(p/'tx_bytes'))
    except (OSError, ValueError):
        return interface, None, None


def service_status(active, sub):
    if active == 'failed' or sub == 'failed':
        return 'FAILED'
    if active in ('activating', 'deactivating', 'reloading'):
        return 'RESTARTING'
    if active == 'active':
        return 'RUNNING' if sub == 'running' else 'ACTIVE'
    if active == 'inactive':
        return 'STOPPED'
    return 'UNKNOWN'


def services(prefixes, exact):
    output = run(['systemctl', 'list-units', '--all', '--type=service', '--no-legend', '--plain', '--no-pager'])
    if output is None:
        return {}, {}, False
    states, details = {}, {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        name, _, active, sub = parts[:4]
        if not UNIT.fullmatch(name) or not (name in exact or any(name.startswith(p) for p in prefixes)):
            continue
        states[name] = f'{active}/{sub}'
        details[name] = {'status': service_status(active, sub), 'result': states[name]}
    for name in exact:
        if name in states:
            continue
        output = run(['systemctl', 'show', '--property=LoadState,ActiveState,SubState', '--', name])
        fields = dict(x.split('=', 1) for x in (output or '').splitlines() if '=' in x)
        active, sub = fields.get('ActiveState', 'unknown'), fields.get('SubState', 'unknown')
        states[name] = f'{active}/{sub}'
        details[name] = {'status': 'UNKNOWN' if fields.get('LoadState') != 'loaded' else service_status(active, sub), 'result': states[name]}
    return states, details, True


def connections():
    output = run(['ss', '-Htn', 'state', 'established'])
    if output is None:
        return None
    counts = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 4:
            port = fields[-2].rsplit(':', 1)[-1]
            if port.isdecimal() and 0 < int(port) <= 65535:
                counts[port] = counts.get(port, 0) + 1
    return counts


def config(path=None):
    path = Path(path or os.environ.get('HOSTVECTOR_AGENT_CONFIG', '/etc/mivvi-monitor/agent.json' if Path(__file__).resolve().parent in (Path('/opt/mivvi-monitor'), Path('/opt/mivvi-agent')) else '/etc/hostvector/agent.json'))
    if not path.exists():
        return {}
    if path.stat().st_size > 65536:
        raise ValueError('agent config too large')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('agent config must be an object')
    return data


def collect(settings=None):
    settings = config() if settings is None else settings
    prefixes = settings.get('service_prefixes', DEFAULT_PREFIXES)
    exact = settings.get('services', [])
    if (not isinstance(prefixes, (list, tuple)) or len(prefixes) > 64 or
            any(not isinstance(p, str) or not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}', p) for p in prefixes)):
        raise ValueError('invalid service_prefixes')
    if not isinstance(exact, list) or len(exact) > 32 or any(not isinstance(n, str) or not UNIT.fullmatch(n) for n in exact):
        raise ValueError('invalid services list')
    interface = settings.get('interface')
    if interface is not None and (not isinstance(interface, str) or not re.fullmatch(r'[A-Za-z0-9_.:@-]{1,64}', interface) or interface in ('.', '..')):
        raise ValueError('invalid network interface')
    iface, rx, tx = network(interface)
    try:
        d = shutil.disk_usage('/')
        disk = round(100 * d.used/d.total, 1)
    except (OSError, ZeroDivisionError):
        disk = None
    try:
        uptime = int(float(read('/proc/uptime').split()[0]))
    except (OSError, ValueError, IndexError):
        uptime = None
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = None
    states, details, available = services(prefixes, exact)
    counts = connections()
    return dict(cpu=cpu(), ram=ram(), disk=disk, uptime=uptime, load=load,
                rx=rx, tx=tx, interface=iface, services=states, service_details=details,
                services_available=available, connections=counts if counts is not None else {},
                connections_available=counts is not None, agent_version=VERSION)


if __name__ == '__main__':
    print(json.dumps(collect(), allow_nan=False, separators=(',', ':')))
