# Shared by the HTTP and HTTPS servers.
# Names are looked up while running, so a container that was recreated is found again.
resolver 127.0.0.11 valid=10s;
set $backend backend:8000;
set $frontend frontend:3000;
set $mcp mcp:8100;

server_tokens off;
access_log /var/log/nginx/access.log noquery;
client_max_body_size 6m;
gzip on;
gzip_types text/css application/javascript application/json image/svg+xml;

proxy_http_version 1.1;
proxy_set_header Host $host;
# Overwritten on purpose: what a visitor sends here is never trusted.
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto $scheme;

location = /nginx-health {
    access_log off;
    return 200 "ok";
}

location /api/ {
    limit_req zone=api burst=60 nodelay;
    # Discovering jobs and writing with Gemini can take minutes.
    proxy_read_timeout 200s;
    proxy_pass http://$backend;
}

# For users' own MCP clients. Every request needs a bearer token made in the app.
location ~ ^/mcp/([a-z-]+)/mcp$ {
    limit_req zone=api burst=30 nodelay;
    proxy_http_version 1.1;
    proxy_set_header Host mcp:8100;
    proxy_set_header Origin "";
    proxy_read_timeout 200s;
    proxy_buffering off;
    proxy_pass http://$mcp/$1/mcp$is_args$args;
}

location / {
    proxy_pass http://$frontend;
}
