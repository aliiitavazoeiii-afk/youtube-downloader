# Music Cutter

Private browser-based YouTube audio section downloader for Ubuntu 24.04 or Debian 12+ with systemd. Use only for content you are authorized to download.

## Install on a fresh server

Run as root:

```bash
apt-get update && apt-get install -y git ca-certificates
git clone https://github.com/aliiitavazoeiii-afk/youtube-downloader.git /opt/youtube-downloader
cd /opt/youtube-downloader
bash install.sh
```

The installer prints a generated admin password. The service listens on loopback by default. From your computer, open a terminal and keep the tunnel running:

```bash
ssh -N -L 18787:127.0.0.1:18787 root@SERVER_IP
```

Open http://localhost:18787 in your browser and authenticate as admin.

## Direct HTTPS access with a domain

Point your domain's DNS to the server and allow TCP ports 80 and 443 on the hosting firewall. On a fresh machine, run:

```bash
cd /opt/youtube-downloader
DOMAIN=music.example.com bash install.sh
```

The optional Caddy proxy obtains a TLS certificate when DNS and connectivity are valid. The app itself remains bound to loopback. Existing unmanaged Caddy configuration is never overwritten.

## Maintenance

```bash
systemctl status music-cutter --no-pager
journalctl -u music-cutter -n 80 --no-pager
cat /opt/music-cutter/secret.env
```

Update application and downloader:

```bash
cd /opt/youtube-downloader
git pull --ff-only
bash install.sh
```

Update yt-dlp alone:

```bash
/opt/music-cutter/venv/bin/pip install -U 'yt-dlp[default]'
systemctl restart music-cutter
```

The app accepts a YouTube video URL and HH:MM:SS start/end, queues one download at a time, and converts the selected audio to MP3 at a target bitrate of 320 kbps. Maximum requested segment: 30 minutes. Jobs expire after about 24 hours. YouTube may block datacenter addresses or require sign-in; successful downloads are not guaranteed. MP3 encoding cannot improve the original audio quality.
