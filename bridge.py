"""Loopback bridge so the Chrome/Edge extension can hand a URL to the desktop app."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from engine import valid

BRIDGE_HOST='127.0.0.1'
BRIDGE_PORT=17831


class BridgeServer:
    def __init__(self, on_url, host=BRIDGE_HOST, port=BRIDGE_PORT):
        self.on_url=on_url
        self.host=host
        self.port=port
        self.httpd=None
        self.thread=None

    def start(self):
        handler=self._handler()
        try:
            self.httpd=ThreadingHTTPServer((self.host,self.port),handler)
        except OSError:
            # Port busy: try the next few loopback ports rather than failing the app.
            for port in range(self.port+1,self.port+8):
                try:
                    self.httpd=ThreadingHTTPServer((self.host,port),handler)
                    self.port=port
                    break
                except OSError:
                    continue
        if not self.httpd:
            return False
        self.thread=threading.Thread(target=self.httpd.serve_forever,daemon=True)
        self.thread.start()
        return True

    def stop(self):
        if self.httpd:
            try:self.httpd.shutdown()
            except Exception:pass
            try:self.httpd.server_close()
            except Exception:pass
            self.httpd=None

    def _handler(self):
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return
            def _send(self, code, payload):
                body=json.dumps(payload).encode('utf8')
                self.send_response(code)
                self.send_header('Content-Type','application/json; charset=utf-8')
                self.send_header('Access-Control-Allow-Origin','*')
                self.send_header('Access-Control-Allow-Headers','Content-Type')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header('Access-Control-Allow-Origin','*')
                self.send_header('Access-Control-Allow-Headers','Content-Type')
                self.send_header('Access-Control-Allow-Methods','GET,POST,OPTIONS')
                self.end_headers()
            def do_GET(self):
                path=urlsplit(self.path)
                if path.path in ('/','/ping','/health'):
                    return self._send(200,{'ok':True,'app':'Ultra Downloader','port':outer.port})
                if path.path=='/add':
                    url=(parse_qs(path.query).get('url') or [''])[0]
                    return self._accept(url)
                self._send(404,{'ok':False})
            def do_POST(self):
                length=int(self.headers.get('Content-Length') or 0)
                raw=self.rfile.read(min(length,8000)) if length else b''
                url=''
                try:
                    data=json.loads(raw.decode('utf8') or '{}')
                    url=str(data.get('url') or '')
                except Exception:
                    url=raw.decode('utf8','replace').strip()
                self._accept(url)
            def _accept(self, url):
                url=str(url or '').strip()
                if not valid(url):
                    return self._send(400,{'ok':False,'error':'invalid url'})
                try:
                    outer.on_url(url)
                except Exception as e:
                    return self._send(500,{'ok':False,'error':str(e)})
                self._send(200,{'ok':True})
        return Handler


def parse_launch_url(argv):
    """Accept --url URL, a bare http(s) URL, or ultra-downloader:// URL."""
    args=list(argv or [])
    for i,arg in enumerate(args):
        if arg in ('--url','-u') and i+1<len(args) and valid(args[i+1]):
            return args[i+1]
        if arg.startswith('ultra-downloader:'):
            rest=arg.split(':',1)[1].lstrip('/')
            if rest.startswith('http'):
                return rest if valid(rest) else ''
            if 'url=' in rest:
                from urllib.parse import parse_qs, urlsplit
                q=parse_qs(urlsplit('http://x/?'+rest.split('?',1)[-1]).query)
                url=(q.get('url') or [''])[0]
                return url if valid(url) else ''
        if valid(arg):
            return arg
    return ''
