# Habitat: monitoring

Prometheus, Grafana and Telegram alerts for the Proxmox host (`.123`), Oculus (`.100`),
habitat (`.102`) and the main PC (`.105`).

| What | Where |
|---|---|
| Grafana | http://192.168.1.102:3000 |
| Prometheus | http://192.168.1.102:9090 |
| Speedtest Tracker | http://192.168.1.102:8080 |

Secrets are kept in `/etc/habitat` on the VM and never in this repo.

## 1. Proxmox host

Run as root in the Proxmox shell.

```bash
apt update && apt install prometheus-node-exporter smartmontools

cd /tmp
V=0.15.0; F=smartctl_exporter-$V.linux-amd64.tar.gz
wget https://github.com/prometheus-community/smartctl_exporter/releases/download/v$V/$F
wget https://github.com/prometheus-community/smartctl_exporter/releases/download/v$V/sha256sums.txt
sha256sum -c --ignore-missing sha256sums.txt    # must say OK
tar xzf $F
install -m 755 smartctl_exporter-$V.linux-amd64/smartctl_exporter /usr/local/bin/
cat > /etc/systemd/system/smartctl_exporter.service <<'EOF'
[Unit]
Description=SMART metrics exporter
After=network.target

[Service]
ExecStart=/usr/local/bin/smartctl_exporter
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now smartctl_exporter

# Read-only account for VM metrics. The last command prints the token once.
pveum user add prometheus@pve
pveum acl modify / --users prometheus@pve --roles PVEAuditor
pveum user token add prometheus@pve habitat --privsep 0
```

## 2. Secrets on habitat

Create the bot with @BotFather, then send it any message so it is allowed to reply.

```bash
sudo install -d /etc/habitat
sudo install -d -m 700 /etc/habitat/telegram
sudo nano /etc/habitat/telegram/token      # the bot token, nothing else

# Find "chat":{"id":123456789 in the output and put that number in chat_id
sudo sh -c 'wget -qO- "https://api.telegram.org/bot$(cat /etc/habitat/telegram/token)/getUpdates"'
sudo nano /etc/habitat/telegram/chat_id

# Alertmanager runs as uid 65534
sudo chown -R 65534:65534 /etc/habitat/telegram
sudo chmod 400 /etc/habitat/telegram/token /etc/habitat/telegram/chat_id

sudo sh -c 'umask 077; echo "APP_KEY=base64:$(openssl rand -base64 32)" > /etc/habitat/speedtest.env'
sudo install -m 600 /dev/null /etc/habitat/pve.env
sudo nano /etc/habitat/pve.env
```

`pve.env`:

```
PVE_USER=prometheus@pve
PVE_TOKEN_NAME=habitat
PVE_TOKEN_VALUE=the-token-from-step-1
PVE_VERIFY_SSL=false
```

## 3. Start it

```bash
cd /opt/home-iac && sudo git pull
sudo systemctl enable --now /opt/home-iac/service_files/habitat.service
sudo docker ps
```

Then, straight away:

1. Grafana: log in as `ergani` / `admin` and set a new password.
2. Speedtest Tracker: log in as `admin@example.com` / `password` and change both. Enable
   Prometheus in the data integration settings, or its metrics return 404.

Send a test alert:

```bash
sudo docker exec alertmanager amtool --alertmanager.url=http://localhost:9093 \
  alert add TestAlert severity=warning --annotation=summary='Test from habitat'
```

## 4. Main PC

In PowerShell as administrator. Only habitat is allowed through the firewall.

```powershell
$msi = "$env:TEMP\windows_exporter.msi"
Invoke-WebRequest https://github.com/prometheus-community/windows_exporter/releases/download/v0.32.2/windows_exporter-0.32.2-amd64.msi -OutFile $msi
msiexec /i $msi --% ENABLED_COLLECTORS=cpu,gpu,logical_disk,memory,net,os,system ADDLOCAL=FirewallException REMOTE_ADDR=192.168.1.102
```

## 5. Morning report

Sends the date, weather, Başakşehir prayer times, exchange rates and the day's menu to the Telegram
chat at 06:00 every day.

```bash
echo 'REPORT_CITY=Istanbul' | sudo tee /etc/habitat/morning-report.env    # your city in Turkey
sudo systemctl link /opt/home-iac/service_files/morning-report.service
sudo systemctl enable --now /opt/home-iac/service_files/morning-report.timer
sudo systemctl start morning-report    # sends one now
```

If one doesn't arrive: `sudo journalctl -u morning-report`. To print a report without sending it:
`REPORT_CITY=Istanbul python3 habitat/morning_report/morning_report.py --dry-run`

The menu comes from `morning_report/menu.json`, a copy of the Bizim Sofra plan for 2026-12-28 to
2027-12-26. Changes made in the app don't reach it: export the file again, or edit the day by hand.
Days outside the file are sent without a menu.

## Checking changes

```bash
promtool check config prometheus/prometheus.yml
promtool test rules prometheus/rules_test.yml
```
