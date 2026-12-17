# Hi, I’m Jalil! I’m learning Jenkins.

Docker Engine and Docker Compose plugin install aagirukkanum. ZIP extract pannitu Jalil-Jenkins folder-la terminal open pannunga.

```bash
docker compose up -d --build
docker compose ps
curl -I http://localhost:8181/
```

Browser-la http://localhost:8181/ open pannunga. EC2-la run pannina security group inbound TCP 8181 My IP allow pannitu http://PUBLIC_IP:8181/ open pannunga. Default port 8181 all interfaces-la publish aagum.

8181 already use-la irundha project folder-la .env file create panni WEB_PORT=8282 set pannunga. Same compose command run pannitu browser-la 8282 use pannunga.

Existing host Nginx moolama serve panna .env file-la WEB_PORT=127.0.0.1:8181 set pannunga. Host Nginx server block-la existing location / mattum replace pannunga. /jenkins/ config apdiye irukkattum.

```nginx
location / {
    proxy_pass http://127.0.0.1:8181;
    proxy_set_header Host $host;
}
```

sudo nginx -t && sudo systemctl reload nginx run pannunga. Ippo http://PUBLIC_IP/ open pannunga. Indha setup-ku 8181 inbound rule thevai illa.

Text change panna site/index.html edit pannitu docker compose up -d --build run pannunga. Stop panna docker compose down use pannunga.
# HelloJenkins
