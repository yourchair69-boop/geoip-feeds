# GeoIP Feeds for FortiGate

Auto-generated per-country CIDR feeds from MaxMind GeoLite2, organized by continent.
Updated bi-weekly. Use as **External Threat Feed** in FortiGate.

---

## 📁 Structure

```
feeds/
├── africa/africa/           DZ, EG, NG, ZA ...
├── americas/north/          US, CA, MX ...
├── americas/south/          BR, AR, CO ...
├── americas/caribbean/      CU, HT, JM ...
├── asia/east/               CN, JP, KR, TW ...
├── asia/south/              IN, PK, BD ...
├── asia/southeast/          ID, VN, TH ...
├── asia/central/            KZ, UZ, TM ...
├── asia/middle_east/        IR, IQ, SA ...
├── europe/western/          DE, FR, GB ...
├── europe/eastern/          RU, UA, PL ...
├── europe/northern/         SE, NO, FI ...
├── europe/southern/         IT, GR, TR ...
└── oceania/oceania/         AU, NZ, FJ ...
```

Large countries (US, CN, BR, IN, RU) are split into `CC_1.txt`, `CC_2.txt`, etc.

---

## 🔗 Raw URL Format

```
https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/feeds/{continent}/{subregion}/{CC}.txt
```

Examples:
```
.../feeds/asia/east/CN_1.txt
.../feeds/asia/east/CN_2.txt
.../feeds/europe/eastern/RU.txt
.../feeds/americas/north/US_1.txt
```

---

## 🔥 FortiGate Setup

**Security Fabric → External Connectors → Create New**

| Field | Value |
|---|---|
| Type | IP Address |
| Name | `geoip-CN-1` |
| URI | `https://raw.githubusercontent.com/YOU/REPO/main/feeds/asia/east/CN_1.txt` |
| Refresh Rate | 1440 min (daily) |

For split countries, create one connector per file.

**Use in Policy:**
```
Policy & Objects → Addresses → New:
  Type: External Feed (Threat Feed)
  Connector: geoip-CN-1
```

---

## ⚙️ Server Setup (Pod/VPS)

### 1. Install dependencies
```bash
apt-get install python3 python3-pip git -y
pip3 install -r requirements.txt
```

### 2. Clone your GitHub repo
```bash
git clone git@github.com:YOUR_USER/YOUR_REPO.git /opt/geoip-feeds/repo
```

### 3. Set environment variables
```bash
export MAXMIND_LICENSE_KEY="your_key_here"
export GITHUB_REPO_PATH="/opt/geoip-feeds/repo"
```

Or create `/etc/environment` or a `.env` file.

### 4. Copy files into repo
```bash
cp generate.py /opt/geoip-feeds/repo/
cp meta/continent_map.json /opt/geoip-feeds/repo/meta/
```

### 5. Configure git identity on the server
```bash
cd /opt/geoip-feeds/repo
git config user.name "GeoIP Bot"
git config user.email "geoip-bot@localhost"
```

For passwordless push, use an SSH deploy key or a GitHub Personal Access Token:
```bash
git remote set-url origin https://YOUR_TOKEN@github.com/YOUR_USER/YOUR_REPO.git
```

### 6. Run manually first
```bash
cd /opt/geoip-feeds/repo
python3 generate.py
```

### 7. Set up cron (bi-weekly, matches MaxMind update schedule)
```bash
crontab -e
```
Add:
```
0 2 1,15 * * MAXMIND_LICENSE_KEY=your_key GITHUB_REPO_PATH=/opt/geoip-feeds/repo python3 /opt/geoip-feeds/repo/generate.py >> /opt/geoip-feeds/logs/cron.log 2>&1
```

---

## 📊 Manifest

`meta/manifest.json` lists every country, its files, CIDR count, and chunk count.

---

## 📝 Notes

- Source: [MaxMind GeoLite2](https://dev.maxmind.com/geoip/geolite2-free-geolocation-data) (free, requires account)
- CIDRs are aggregated using Python's `ipaddress.collapse_addresses()` to minimize file size
- Max 95,000 lines per file (GitHub viewer limit is 100k)
- IPv4 only (IPv6 support can be added — see generate.py)
