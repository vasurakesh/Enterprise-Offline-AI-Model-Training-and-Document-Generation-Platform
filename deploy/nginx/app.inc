root /usr/share/nginx/html;
server_tokens off;
client_max_body_size 9m;  # one upload chunk is 8 MB

gzip on;
gzip_types text/css application/javascript application/json image/svg+xml;

# The browser may only talk to this server. This also proves that the interface needs no CDN.
add_header Content-Security-Policy "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
add_header X-Content-Type-Options nosniff always;
add_header Referrer-Policy same-origin always;

location /api/ {
    # A name in a variable is looked up again at run time, so a restarted backend is found.
    set $backend http://backend:8000;
    resolver 127.0.0.11 valid=10s;
    proxy_pass $backend;
    include /etc/nginx/proxy.inc;
    proxy_read_timeout 660s;  # loading a large model before the first word can take minutes
}

location /ws/ {
    set $backend http://backend:8000;
    resolver 127.0.0.11 valid=10s;
    proxy_pass $backend;
    include /etc/nginx/proxy.inc;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_read_timeout 1h;
}

location /assets/ {
    expires 1y;  # file names contain a content hash
    try_files $uri =404;
}

location / {
    try_files $uri /index.html;
}
