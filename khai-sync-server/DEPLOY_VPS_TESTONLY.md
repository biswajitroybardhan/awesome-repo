# Deploy Khai sync server v2 (VPS, test-only, no DNS)

This guide is for a **Linux VPS you control** with SSH/sudo, used for **testing only**. It does **not** provide proper public HTTPS trust for end users (self-signed cert) and **must not** be used for real participant data.

**Before production** you must complete: hosted hardening, DPIA, penetration test, and the full checklist in `docs/SECURE_SYNC.md` (in the Android repo). Release context remains **NO-GO** until satisfied.

## Prerequisites
- Ubuntu 22.04/24.04 (or similar) VPS, public IP, inbound firewall allows TCP on your chosen port (example: `8443`).
- You can SSH in and run `sudo`.

## 1) Install system packages
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git
```

## 2) Get the code
Clone your repo on the VPS (or `scp` the `khai-sync-server` folder). Example:
```bash
sudo mkdir -p /opt/khai
sudo chown "$USER":"$USER" /opt/khai
git clone <YOUR_REPO_URL> /opt/khai
cd /opt/khai
```

## 3) Python environment
```bash
cd /opt/khai
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r khai-sync-server/requirements.txt
```

## 4) Secrets and data directory
```bash
mkdir -p khai-sync-server/local
# Generate and SAVE this key securely (do not commit). Example:
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Export it in your shell session for setup, and later put it in a root-only env file for systemd:
```bash
export KHAI_SYNC_DATA_KEY="<paste-key-here>"
```

## 5) Initialize database
```bash
python3 khai-sync-server/server.py init --db khai-sync-server/local/sync.db
```

## 6) Self-signed certificate (test-only)
Use the **VPS public IP** as the host/SAN context the server signs for (adjust to your IP):
```bash
python3 khai-sync-server/server.py self-signed-cert \
  --cert khai-sync-server/local/server.crt \
  --key khai-sync-server/local/server.key \
  --host 203.0.113.10
```
Note the printed `spki_pin` if you ever test pinning (still test-only).

## 7) Run (foreground, test)
```bash
python3 khai-sync-server/server.py run \
  --db khai-sync-server/local/sync.db \
  --cert khai-sync-server/local/server.crt \
  --key khai-sync-server/local/server.key \
  --host 0.0.0.0 --port 8443
```
Test from another machine: `https://203.0.113.10:8443/healthz` (browser/curl will warn about the self-signed cert). Android apps will not trust this cert unless you install it manually — not realistic for normal users.

## 8) Firewall (UFW example)
```bash
sudo ufw allow 22/tcp
sudo ufw allow 8443/tcp
sudo ufw enable
```
Also open the port in your cloud provider’s security group/firewall if applicable.

## 9) systemd (recommended)
Create `/etc/systemd/system/khai-sync.service` (edit paths/user as needed):

```ini
[Unit]
Description=Khai sync server v2 (test-only)
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/khai
EnvironmentFile=/etc/khai-sync/env
ExecStart=/opt/khai/.venv/bin/python /opt/khai/khai-sync-server/server.py run --db /opt/khai/khai-sync-server/local/sync.db --cert /opt/khai/khai-sync-server/local/server.crt --key /opt/khai/khai-sync-server/local/server.key --host 0.0.0.0 --port 8443
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Create env file (root only):
```bash
sudo mkdir -p /etc/khai-sync
sudo tee /etc/khai-sync/env >/dev/null <<'EOF'
KHAI_SYNC_DATA_KEY=PASTE_YOUR_FERNET_KEY_HERE
EOF
sudo chmod 600 /etc/khai-sync/env
```

Ensure the `User` can read the repo and `local/` files (or adjust ownership). Then:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now khai-sync
sudo systemctl status khai-sync
```

## 10) Issue tokens (on the VPS, same env)
```bash
cd /opt/khai
source .venv/bin/activate
export KHAI_SYNC_DATA_KEY="..."
python3 khai-sync-server/server.py issue-token \
  --db khai-sync-server/local/sync.db \
  --code DEMO123 \
  --device-id device-test-0001 \
  --label "test device" \
  --consent-version v1 \
  --consent-record test-receipt-1
```
Copy the printed token once into the Android app Settings (test device) with base URL `https://<VPS_IP>:8443`. Expect certificate trust problems on stock Android without custom CA setup.

## Stopping / logs
- `journalctl -u khai-sync -f`
- `sudo systemctl stop khai-sync`

## What this is NOT
- Not production, not hardened for the public internet beyond basic TLS wrapping by the app code expectations you must review.
- No DNS, no public CA, no monitored operations, no backups configured here.
- Production requires: real domain + TLS (Caddy/Nginx + Let’s Encrypt), reverse proxy, secrets management, firewall hardening, DPIA, pen test, incident response, backups, and passing the full deployment checklist in `SECURE_SYNC.md`.
