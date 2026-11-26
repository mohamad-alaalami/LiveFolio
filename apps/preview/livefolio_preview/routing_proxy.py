"""Trusted proxy strips origin credentials before untrusted code receives them."""
PROXY_IMAGE = "nginxinc/nginx-unprivileged@sha256:e2a8fca8aa356d66159aaf8a877a9c126773635adf210503eefaaeaffeed6ad7"


def proxy_port(application_port: int) -> int:
    return 65534 if application_port == 65535 else 65535


def configuration(application_port: int) -> str:
    return f'''pid /tmp/nginx.pid;
events {{ worker_connections 256; }}
http {{
  access_log off;
  error_log /dev/stderr warn;
  client_body_temp_path /tmp/client;
  proxy_temp_path /tmp/proxy;
  map $http_upgrade $connection_upgrade {{ default upgrade; '' close; }}
  server {{
    listen {proxy_port(application_port)};
    client_max_body_size 10m;
    location / {{
      proxy_pass http://127.0.0.1:{application_port};
      proxy_http_version 1.1;
      proxy_set_header X-Livefolio-Route "";
      proxy_set_header Host $host;
      proxy_set_header Upgrade $http_upgrade;
      proxy_set_header Connection $connection_upgrade;
      proxy_read_timeout 300s;
      proxy_buffering off;
    }}
  }}
}}
'''
