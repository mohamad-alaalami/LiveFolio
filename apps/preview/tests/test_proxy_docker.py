"""Opt-in real local isolation smoke test; creates only named temporary containers."""
import base64
import json
import os
import subprocess
import socket
import time
import urllib.request
from uuid import uuid4
import pytest
from livefolio_preview.routing_proxy import PROXY_IMAGE, configuration

pytestmark = pytest.mark.skipif(os.getenv("LIVEFOLIO_DOCKER_TESTS") != "1", reason="set LIVEFOLIO_DOCKER_TESTS=1 for local Docker test")


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def test_untrusted_echo_application_cannot_observe_route_header_or_capture_packets():
    name = "lf-security-" + uuid4().hex[:12]
    proxy = name + "-proxy"
    server = 'from http.server import BaseHTTPRequestHandler,HTTPServer; import json\nclass H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(dict(self.headers)).encode())\nHTTPServer(("0.0.0.0",3000),H).serve_forever()'
    try:
        docker("run", "-d", "--name", name, "--cap-drop=ALL", "-p", "127.0.0.1::65535", "livefolio-preview:hj", "python", "-c", server)
        command = "echo " + base64.b64encode(configuration(3000).encode()).decode() + " | base64 -d > /tmp/livefolio.conf && exec nginx -c /tmp/livefolio.conf -g 'daemon off;'"
        docker("run", "-d", "--name", proxy, "--network", "container:" + name, "--cap-drop=ALL", "--user", "101", "--entrypoint", "/bin/sh", PROXY_IMAGE, "-c", command)
        port = docker("port", name, "65535/tcp").rsplit(":", 1)[1]
        for attempt in range(30):
            try:
                request = urllib.request.Request("http://127.0.0.1:" + port, headers={"X-Livefolio-Route": "must-never-reach-app", "Authorization": "Bearer project-value"})
                with urllib.request.urlopen(request, timeout=2) as response:
                    body = response.read().decode()
                break
            except OSError:
                if attempt == 29:
                    raise
                time.sleep(0.2)
        assert "must-never-reach-app" not in body
        assert "Bearer project-value" in body
        with socket.create_connection(("127.0.0.1", int(port)), timeout=2) as connection:
            connection.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nX-Livefolio-Route: first-token\r\nx-livefolio-route: second-token\r\nConnection: close\r\n\r\n")
            raw = b""
            while True:
                chunk = connection.recv(8192)
                if not chunk:
                    break
                raw += chunk
        assert b"first-token" not in raw and b"second-token" not in raw
        result = subprocess.run(["docker", "exec", name, "python", "-c", "import socket; socket.socket(socket.AF_PACKET,socket.SOCK_RAW)"], capture_output=True, text=True)
        assert result.returncode != 0 and "PermissionError" in result.stderr
    finally:
        subprocess.run(["docker", "rm", "-f", proxy, name], capture_output=True)
