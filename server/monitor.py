#!/usr/bin/env python3
"""Local-only HTTP monitor. Remote collection uses pinned SSH host keys."""
import argparse
import concurrent.futures
import contextlib
import ipaddress
import json
import math
import os
import re
import selectors
import socket
import sqlite3
import subprocess
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from agent import collect, service_status

VERSION = '1.0.0-beta.1'
INTERVAL = 15
STALE_SECONDS = 90
MAX_AGENT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
MAX_HISTORY_BYTES = 8 * 1024 * 1024
HISTORY_CLEANUP_INTERVAL = 300
BASE = Path(__file__).resolve().parent
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$')
HOST = re.compile(r'^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$')
USER = re.compile(r'^[a-z_][a-z0-9_-]{0,31}$')


def valid_host(host):
    if not isinstance(host, str) or not host:
        return False
    try:
        ipaddress.ip_address(host)
        return '%' not in host
    except ValueError:
        return bool(HOST.fullmatch(host)) and not host.endswith('.') and '..' not in host


def port_value(value, optional=False):
    if value is None and optional:
        return None
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError('port must be an integer from 1 to 65535')
    return value


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    host: str
    port: int | None = None
    local: bool = False
    ssh_user: str = 'hostvector-agent'
    ssh_port: int = 22
    display_host: str | None = None


def load_nodes(path):
    path = Path(path)
    if path.stat().st_size > 65536:
        raise ValueError('nodes config too large')
    raw = json.loads(path.read_text(encoding='utf-8'))
    entries = raw.get('nodes') if isinstance(raw, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        raise ValueError('configure 1–32 nodes')
    nodes = []
    seen = set()
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError('node must be an object')
        ident, name, host = row.get('id'), row.get('name'), row.get('host')
        local, user = row.get('local', False), row.get('ssh_user', 'mivvi-monitor' if path.parent == Path('/etc/mivvi-monitor') else 'hostvector-agent')
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in seen:
            raise ValueError('invalid or duplicate node id')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or any(ord(x) < 32 for x in name):
            raise ValueError('invalid node name')
        if not valid_host(host) or type(local) is not bool or not isinstance(user, str) or not USER.fullmatch(user):
            raise ValueError('invalid host, local flag, or SSH user')
        if local and host not in ('127.0.0.1', '::1', 'localhost'):
            raise ValueError('local node must use a loopback host')
        display = row.get('display_host')
        if display is not None and not valid_host(display):
            raise ValueError('invalid display_host')
        nodes.append(Node(ident, name.strip(), host, port_value(row.get('port'), True), local, user, port_value(row.get('ssh_port', 22)), display))
        seen.add(ident)
    return nodes


def number(value, lower=0, upper=1e20):
    if type(value) not in (int, float):
        return None
    try:
        return value if math.isfinite(value) and lower <= value <= upper else None
    except OverflowError:
        return None


def short_text(value, default='UNKNOWN', limit=200):
    return value[:limit] if isinstance(value, str) and value else default


def validate_metrics(raw):
    if not isinstance(raw, dict) or not all(k in raw for k in ('cpu', 'ram', 'disk', 'services', 'connections')):
        raise ValueError('invalid agent response')
    if not isinstance(raw['services'], dict) or not isinstance(raw['connections'], dict):
        raise ValueError('invalid agent collections')
    result = {k: number(raw.get(k), 0, 100) for k in ('cpu', 'ram', 'disk')}
    result.update({k: number(raw.get(k)) for k in ('load', 'uptime', 'rx', 'tx')})
    result['interface'] = short_text(raw.get('interface'), None, 64)
    result['agent_version'] = short_text(raw.get('agent_version'), 'legacy', 40)
    result['services_available'] = raw.get('services_available', True) is True
    result['connections_available'] = raw.get('connections_available', True) is True
    result['services'] = {}
    result['service_details'] = {}
    details = raw.get('service_details') if isinstance(raw.get('service_details'), dict) else {}
    for name, state in list(raw['services'].items())[:256]:
        if not isinstance(name, str) or not name or len(name) > 200 or not isinstance(state, str):
            continue
        result['services'][name] = state[:100]
        detail = details.get(name)
        if isinstance(detail, dict):
            status = short_text(detail.get('status'))
            result['service_details'][name] = {'status': status, 'result': short_text(detail.get('result'), state, 200)}
        else:
            active, _, sub = state.partition('/')
            result['service_details'][name] = {'status': service_status(active, sub), 'result': state[:100]}
    result['connections'] = {k: v for k, v in list(raw['connections'].items())[:4096]
                             if isinstance(k, str) and k.isascii() and k.isdecimal() and len(k) <= 5 and
                             1 <= int(k) <= 65535 and type(v) is int and 0 <= v <= 10**9}
    return result


def speed(current, previous, elapsed, key):
    a, b = current.get(key), previous.get(key)
    if (a is None or b is None or a < b or not 0 < elapsed <= STALE_SECONDS or
            current.get('interface') != previous.get('interface')):
        return None
    return round((a-b)*8/elapsed/1e6, 2)


def remote_collect(node, state):
    args = ['ssh', '-F', '/dev/null', '-T', '-i', str(state/'id_ed25519'), '-p', str(node.ssh_port),
            '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'UserKnownHostsFile='+str(state/'known_hosts'), '-o', 'GlobalKnownHostsFile=/dev/null',
            '-o', 'ConnectTimeout=4', '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
            '-o', 'LogLevel=ERROR', '--', f'{node.ssh_user}@{node.host}']
    deadline = time.monotonic() + 10
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            data = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    left = deadline-time.monotonic()
                    if left <= 0 or not selector.select(left):
                        raise TimeoutError('agent timeout')
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > MAX_AGENT_BYTES:
                        raise ValueError('agent response too large')
            if process.wait(timeout=max(0.01, deadline-time.monotonic())) != 0:
                raise ConnectionError('SSH agent unavailable')
            return json.loads(data)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def classify(result):
    metrics = result.get('metrics') or {}
    details = metrics.get('service_details', {})
    issues = []
    failed = [n for n, d in details.items() if d['status'] in ('FAILED', 'RESTARTING')]
    if not result['agent']:
        issues.append('Agent not available')
    elif not metrics.get('services_available'):
        issues.append('Service inventory unavailable')
    for name in failed:
        issues.append(f'{name}: {details[name]["status"]}')
    if result['port'] and result['tcp'] is None:
        issues.append('Configured TCP probe did not connect')
    host = 'REACHABLE' if result['agent'] or result['tcp'] is not None or result['ping'] is not None else 'UNKNOWN'
    service = ('DEGRADED' if failed else 'OK') if result['agent'] and metrics.get('services_available') and details else 'UNKNOWN'
    port = 'NOT_CONFIGURED' if not result['port'] else 'REACHABLE' if result['tcp'] is not None else 'UNREACHABLE'
    status = 'unknown' if host == 'UNKNOWN' else 'degraded' if issues else 'reachable'
    result.update(status=status, host_status=host, service_status=service, port_status=port,
                  vpn_status='NOT_TESTED', issues=issues, issue_count=len(issues), monitor_version=VERSION)
    return result


class Monitor:
    def __init__(self, nodes, state):
        self.nodes = nodes
        self.by_id = {n.id: n for n in nodes}
        self.state = Path(state)
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db_path = self.state/'metrics.db'
        self.latest = {}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.write_lock = threading.Lock()
        with contextlib.closing(self.db()) as connection, connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE IF NOT EXISTS samples(node text,ts real,payload text)')
            connection.execute('CREATE INDEX IF NOT EXISTS samples_node_ts ON samples(node,ts)')
            connection.execute('CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts)')

    def db(self):
        return sqlite3.connect(self.db_path, timeout=10)

    def probe(self, node):
        result = dict(id=node.id, name=node.name, ip=node.display_host or node.host, port=node.port, ts=time.time(),
                      ping=None, tcp=None, agent=False, metrics=None, probe_error=None)
        try:
            p = subprocess.run(['ping', '-n', '-c', '1', '-W', '2', '--', node.host], capture_output=True, text=True, timeout=3)
            match = re.search(r'time[=<]([\d.]+)', p.stdout)
            result['ping'] = float(match[1]) if match else None
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        if node.port:
            try:
                start = time.monotonic()
                with socket.create_connection((node.host, node.port), timeout=2):
                    result['tcp'] = round((time.monotonic()-start)*1000, 1)
            except OSError:
                pass
        try:
            data = collect() if node.local else remote_collect(node, self.state)
            result.update(agent=True, metrics=validate_metrics(data))
        except (OSError, ValueError, TypeError, subprocess.SubprocessError, TimeoutError, ConnectionError) as exc:
            result['probe_error'] = type(exc).__name__
        result['ts'] = time.time()
        with self.lock:
            old = self.latest.get(node.id, {})
            previous, current = old.get('metrics') or {}, result.get('metrics') or {}
            for key in ('rx', 'tx'):
                result[key+'_mbps'] = speed(current, previous, result['ts']-old.get('ts', result['ts']), key)
            classify(result)
            self.latest[node.id] = result
        with self.write_lock, contextlib.closing(self.db()) as connection, connection:
            connection.execute('INSERT INTO samples VALUES (?,?,?)', (node.id, result['ts'], json.dumps(result, allow_nan=False)))
        return result

    def loop(self):
        next_cleanup = 0.0
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(self.nodes))) as pool:
            while not self.stop.is_set():
                start = time.monotonic()
                for future in [pool.submit(self.probe, node) for node in self.nodes]:
                    try:
                        future.result()
                    except Exception as exc:
                        print('Probe failed:', type(exc).__name__, str(exc)[:240], flush=True)
                if time.monotonic() >= next_cleanup:
                    next_cleanup = time.monotonic() + HISTORY_CLEANUP_INTERVAL
                    try:
                        with self.write_lock, contextlib.closing(self.db()) as connection, connection:
                            connection.execute('DELETE FROM samples WHERE ts<?', (time.time()-7*86400,))
                    except sqlite3.Error as exc:
                        print('History cleanup failed:', type(exc).__name__, str(exc)[:240], flush=True)
                self.stop.wait(max(1, INTERVAL-(time.monotonic()-start)))

    def status(self):
        now = time.time()
        with self.lock:
            rows = []
            for n in self.nodes:
                row = self.latest.get(n.id)
                if row is None:
                    rows.append(dict(id=n.id, name=n.name, ip=n.display_host or n.host, port=n.port, status='unknown', agent=False,
                                     metrics=None, ts=None, stale=False, monitor_version=VERSION, vpn_status='NOT_TESTED'))
                else:
                    rows.append(dict(row, stale=now-row['ts'] > STALE_SECONDS))
            return rows

    def history(self, node_id, hours):
        rows = []
        size = 0
        with contextlib.closing(self.db()) as connection:
            cursor = connection.execute('SELECT payload FROM samples WHERE node=? AND ts>? ORDER BY ts DESC LIMIT 6000',
                                        (node_id, time.time()-hours*3600))
            for (payload,) in cursor:
                size += len(payload.encode('utf-8')) + 1
                if size > MAX_HISTORY_BYTES:
                    break
                rows.append(json.loads(payload))
        return list(reversed(rows))


class MonitorHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32
    def __init__(self, address, monitor):
        self.monitor = monitor
        self.slots = threading.BoundedSemaphore(8)
        self.history_slots = threading.BoundedSemaphore(2)
        super().__init__(address, Handler)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(8)
        return request, address

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = 'HostVector'
    sys_version = ''
    ASSETS = {'/': ('index.html', 'text/html; charset=utf-8'),
              '/app.css': ('app.css', 'text/css; charset=utf-8'),
              '/app.js': ('app.js', 'text/javascript; charset=utf-8')}

    def do_GET(self):
        # Only loopback listeners and loopback Host names are accepted, including SSH forwarded ports.
        host = self.headers.get('Host', '').lower()
        if not re.fullmatch(r'(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?', host) or self.headers.get('Sec-Fetch-Site') == 'cross-site':
            self.send_error(403)
            return
        history_slot = False
        try:
            url = urlsplit(self.path)
            if url.path in self.ASSETS:
                file, content_type = self.ASSETS[url.path]
                self.respond((BASE/file).read_bytes(), content_type)
                return
            if url.path == '/api/status':
                data = self.server.monitor.status()
            elif url.path.startswith('/api/history/') and url.path.removeprefix('/api/history/') in self.server.monitor.by_id:
                hours = parse_qs(url.query).get('hours', ['24'])[0]
                if hours not in ('1', '6', '24'):
                    self.send_error(400)
                    return
                history_slot = self.server.history_slots.acquire(blocking=False)
                if not history_slot:
                    self.send_error(503, 'History busy; retry shortly')
                    return
                data = self.server.monitor.history(url.path.removeprefix('/api/history/'), int(hours))
            elif url.path == '/api/info':
                data = {'monitor_version': VERSION, 'interval_seconds': INTERVAL, 'history_days': 7, 'read_only': True}
            else:
                self.send_error(404)
                return
            self.respond(json.dumps(data, allow_nan=False, separators=(',', ':')).encode(), 'application/json; charset=utf-8')
        except (OSError, ValueError, sqlite3.Error) as exc:
            if isinstance(exc, (BrokenPipeError, ConnectionResetError, TimeoutError)):
                return
            print('HTTP request failed:', type(exc).__name__, flush=True)
            self.send_error(500)
        finally:
            if history_slot:
                self.server.history_slots.release()

    def respond(self, body, content_type):
        if len(body) > MAX_RESPONSE_BYTES:
            self.send_error(503, 'Response too large')
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main():
    legacy = BASE == Path('/opt/mivvi-monitor')
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', default=os.environ.get('HOSTVECTOR_CONFIG', '/etc/mivvi-monitor/nodes.json' if legacy else '/etc/hostvector/nodes.json'))
    p.add_argument('--state-dir', default=os.environ.get('HOSTVECTOR_STATE', '/var/lib/mivvi-monitor' if legacy else '/var/lib/hostvector'))
    p.add_argument('--port', type=int, default=18765)
    args = p.parse_args()
    monitor = Monitor(load_nodes(args.config), args.state_dir)
    with MonitorHTTPServer(('127.0.0.1', port_value(args.port)), monitor) as server:
        worker = threading.Thread(target=monitor.loop, daemon=True)
        worker.start()
        print(f'HostVector {VERSION} · http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            monitor.stop.set()
            worker.join(timeout=15)


if __name__ == '__main__':
    main()
