# HelloJenkins EC2 Monitoring Dashboard

This project keeps the existing Jalil homepage, Docker Compose deployment, Jenkins route, and port 8181 unchanged. It adds a public `/dashboard/` UI and a localhost-only FastAPI monitoring API on port 9000.

**Security warning:** Dashboard login has been removed by request. Anyone who can reach `/dashboard/` can view infrastructure metrics and read-only service details. Restrict access at the network or Nginx layer if this endpoint should not be public.

## Architecture

- Nginx serves the existing public homepage and `/jenkins/`.
- Docker/Nginx on port 8181 serves the homepage and `/dashboard/` static frontend.
- A restricted `hellojenkins-monitor` systemd user runs FastAPI on `127.0.0.1:9000`.
- FastAPI reads host `psutil`, systemd, Jenkins API, SSL metadata, and allowlisted Docker read commands.
- SQLite stores only bounded CPU, memory, and disk history.

## Production Installation (Tanglish)

1. Repository directory-kku vanga:

```bash
cd /home/ubuntu/HelloJenkins
```

2. Python virtual environment create panni dependencies install pannunga:

```bash
sudo mkdir -p /opt/hellojenkins-dashboard
sudo cp -a . /opt/hellojenkins-dashboard/
sudo useradd --system --home /nonexistent --shell /usr/sbin/nologin hellojenkins-monitor
sudo mkdir -p /var/lib/hellojenkins-dashboard
sudo chown hellojenkins-monitor:hellojenkins-monitor /var/lib/hellojenkins-dashboard
sudo python3 -m venv /opt/hellojenkins-dashboard/venv
sudo /opt/hellojenkins-dashboard/venv/bin/pip install -r /opt/hellojenkins-dashboard/backend/requirements.txt
```

3. Optional configuration-kku environment file create pannunga:

```bash
sudo cp /opt/hellojenkins-dashboard/.env.example /opt/hellojenkins-dashboard/.env
sudo chmod 600 /opt/hellojenkins-dashboard/.env
sudoedit /opt/hellojenkins-dashboard/.env
```

Dashboard user/password settings thevai illai. Jenkins integration-ku read-only Jenkins user/API token and correct SSL certificate path configure pannunga. Keep backend-only tokens inside `.env`; frontend-la add panna vendam.

4. Systemd unit install panni start pannunga:

```bash
sudo cp /opt/hellojenkins-dashboard/deploy/hellojenkins-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now hellojenkins-dashboard
sudo systemctl status hellojenkins-dashboard --no-pager
```

Backend root-a run pannala; strictly `127.0.0.1:9000`-la mattum bind aagum.

5. Nginx HTTPS server block-lay `/dashboard/` location add pannunga:

```bash
sudo cp /opt/hellojenkins-dashboard/deploy/nginx-dashboard.conf /tmp/hellojenkins-dashboard.conf
sudo cat /tmp/hellojenkins-dashboard.conf
sudo nginx -t
sudo systemctl reload nginx
```

Add the printed location entries inside the existing port 443 server block before existing generic locations. Do not replace `/jenkins/` or `/` routes. A complete Nginx server example should retain TLS certificate directives and proxies.

## Docker Deployment

```bash
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 web
curl -fsS http://127.0.0.1:8181/ >/dev/null
curl -fsS http://127.0.0.1:8181/dashboard/ >/dev/null
```

The existing Dockerfile and port 8181 remain unchanged.

## Jenkins Read-Only API

Create a Jenkins local read-only account or use a project-scoped API token. Configure:

```text
JENKINS_USER=<read-only-user>
JENKINS_API_TOKEN=<read-only-token>
JENKINS_URL=http://127.0.0.1:8080/jenkins/
```

The backend never exposes this token. Jenkins pipeline plugin data may appear as unavailable if Pipeline REST data or required plugins are missing.

## Docker Statistics

Use an account in the docker group only if Docker statistics are required. The backend allows only read-oriented `docker version`, `ps`, `images`, `volume`, `stats`, and `system df` commands. It cannot execute browser-supplied commands or destructive Docker operations.

```bash
sudo usermod -aG docker hellojenkins-monitor
sudo systemctl restart hellojenkins-dashboard
```

This group is powerful; if Docker metrics are not required, leave the user outside the Docker group and the UI will show clear unavailable states.

## SSL Monitoring

Set `SSL_CERT_PATH` to the active fullchain certificate. Let's Encrypt IP certificates are handled as normal X.509 certificates.

```bash
openssl x509 -in "$SSL_CERT_PATH" -noout -issuer -subject -dates
sudo systemctl status certbot.timer --no-pager
```

Private keys are never read or returned.

## Verification

```bash
sudo systemctl is-active hellojenkins-dashboard nginx docker jenkins
curl -fsS http://127.0.0.1:9000/api/monitoring/overview
curl -fsS http://127.0.0.1:8181/
curl -fsS http://127.0.0.1:8181/dashboard/
curl -I http://127.0.0.1:8080/jenkins/
sudo journalctl -u hellojenkins-dashboard -n 100 --no-pager
sudo nginx -t
docker compose ps
```

Public verification:

```bash
curl -I https://52.62.136.42/dashboard/
curl -I https://52.62.136.42/jenkins/
curl -I https://52.62.136.42/
```

## Troubleshooting

- **Dashboard data unavailable:** Verify `/dashboard/api/` is proxied to port 9000 and the backend service is active.
- **Jenkins unavailable:** Test `curl http://127.0.0.1:8080/jenkins/api/json`; verify the read-only user and token.
- **Docker unavailable:** Review docker group membership and `sudo -u hellojenkins-monitor docker ps`.
- **EC2 metadata unavailable:** Verify IMDSv1/IMDSv2 access from the instance. Metadata failures are shown as unavailable rather than guessed.
- **503 dashboard:** Check backend status, Nginx status, and port 9000 listener:

```bash
sudo ss -ltnp | grep -E ':9000|:8181|:8080|:443'
sudo journalctl -u nginx -n 100 --no-pager
```

- **Certificate unavailable:** Confirm `SSL_CERT_PATH` exists and is readable by the monitoring user.

## Rollback

Existing homepage and Jenkins routes can remain untouched. To rollback only the dashboard:

```bash
sudo systemctl disable --stop hellojenkins-dashboard
sudo rm -f /etc/systemd/system/hellojenkins-dashboard.service
sudo systemctl daemon-reload
sudo rm -f /tmp/hellojenkins-dashboard.conf
docker compose up -d --build
sudo nginx -t && sudo systemctl reload nginx
```
