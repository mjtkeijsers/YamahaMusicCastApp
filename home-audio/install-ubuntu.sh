#!/usr/bin/env bash
# Run as your normal Ubuntu user, not as root.
set -euo pipefail
if [[ "$(id -u)" == 0 ]]; then
  echo "Run this as your normal Ubuntu user (without sudo)." >&2; exit 1
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
host="${1:-192.168.1.63}"
port="${2:-8765}"
python="$(command -v python3)"
"$python" -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required"'
"$python" -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1]); assert 1 <= int(sys.argv[2]) <= 65535' "$host" "$port"
if [[ "$root" == *'"'* || "$root" == *'%'* || "$root" == *$'\n'* ]]; then
  echo "Use a simple installation path, e.g. ~/home-audio." >&2; exit 1
fi
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/home-audio.service" <<EOF
[Unit]
Description=Home Audio - local Yamaha MusicCast controller
After=network-online.target

[Service]
Type=simple
WorkingDirectory="$root"
ExecStart="$python" "$root/server.py" --host $host --port $port --config "$root/config.json"
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now home-audio.service
systemctl --user restart home-audio.service
systemctl --user status home-audio.service --no-pager || true
echo
echo "Home Audio URL: http://$host:$port"
echo "To run on boot even when logged out: sudo loginctl enable-linger $(id -un)"
echo "Logs: journalctl --user -u home-audio -f"
