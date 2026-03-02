#!/usr/bin/env python3
"""
GeoIP Feed Generator for FortiGate External Feeds
Generates per-country CIDR files organized by continent/subregion
Uploads to GitHub via git push

Requirements:
    pip install requests gitpython

Setup:
    1. Get a free MaxMind license key: https://www.maxmind.com/en/geolite2/signup
    2. Set environment variables:
       export MAXMIND_LICENSE_KEY="your_key_here"
       export MAXMIND_ACCOUNT_ID="your_account_id"
       export GITHUB_REPO_PATH="/opt/geoip-feeds/repo"
    3. Run: python3 generate.py
"""

import csv
import ipaddress
import json
import logging
import os
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

# ──────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────
CONFIG = {
    "maxmind_license_key": os.getenv("MAXMIND_LICENSE_KEY", "YOUR_LICENSE_KEY_HERE"),
    "maxmind_account_id":  os.getenv("MAXMIND_ACCOUNT_ID", "1306884"),
    "work_dir": Path("/opt/geoip-feeds/tmp"),
    "repo_path": Path(os.getenv("GITHUB_REPO_PATH", "/opt/geoip-feeds/repo")),
    "continent_map": Path(os.getenv("GITHUB_REPO_PATH", "/opt/geoip-feeds/repo")) / "meta" / "continent_map.json",
    "max_lines": 95_000,
    "git_commit_message": "chore: update GeoIP feeds [{date}]",
    "git_author_name": "GeoIP Bot",
    "git_author_email": "geoip-bot@localhost",
    "log_file": Path("/opt/geoip-feeds/logs/last_run.log"),
}

MAXMIND_DOWNLOAD_URL = (
    "https://download.maxmind.com/geoip/databases/GeoLite2-Country-CSV/download?suffix=zip"
)

# ──────────────────────────────────────────────
# LOGGING
# ──────────────────────────────────────────────
def setup_logging(log_file: Path):
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler(),
        ],
    )

log = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# STEP 1: DOWNLOAD GEOLITE2
# ──────────────────────────────────────────────
def download_geolite2(license_key: str, work_dir: Path, account_id: str) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    zip_path = work_dir / "GeoLite2-Country-CSV.zip"
    extract_path = work_dir / "extracted"

    log.info("Downloading GeoLite2 Country CSV...")

    try:
        r = requests.get(
            MAXMIND_DOWNLOAD_URL,
            auth=(account_id, license_key),
            stream=True,
            timeout=120,
        )
        r.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
        size_mb = zip_path.stat().st_size / 1024 / 1024
        log.info(f"Downloaded: {zip_path} ({size_mb:.1f} MB)")
    except requests.HTTPError as e:
        raise RuntimeError(f"Failed to download GeoLite2 (HTTP {e.response.status_code}): {e}")
    except Exception as e:
        raise RuntimeError(f"Failed to download GeoLite2: {e}")

    if extract_path.exists():
        shutil.rmtree(extract_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_path)

    csv_dirs = list(extract_path.glob("GeoLite2-Country-CSV_*"))
    if not csv_dirs:
        raise RuntimeError("Could not find extracted CSV directory")

    csv_dir = csv_dirs[0]
    log.info(f"Extracted to: {csv_dir}")
    return csv_dir


# ──────────────────────────────────────────────
# STEP 2: PARSE GEOLITE2 CSVs
# ──────────────────────────────────────────────
def parse_geolite2(csv_dir: Path) -> dict:
    locations_file = csv_dir / "GeoLite2-Country-Locations-en.csv"
    blocks_ipv4_file = csv_dir / "GeoLite2-Country-Blocks-IPv4.csv"

    log.info("Parsing location data...")
    geoname_to_iso = {}
    with open(locations_file, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            geoname_id = row.get("geoname_id", "").strip()
            iso = row.get("country_iso_code", "").strip()
            if geoname_id and iso:
                geoname_to_iso[geoname_id] = iso

    log.info(f"  -> {len(geoname_to_iso)} geoname -> ISO mappings loaded")

    log.info("Parsing IPv4 blocks...")
    country_cidrs = {}
    skipped = 0

    with open(blocks_ipv4_file, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            network = row.get("network", "").strip()
            geoname_id = (
                row.get("registered_country_geoname_id", "").strip()
                or row.get("geoname_id", "").strip()
            )
            iso = geoname_to_iso.get(geoname_id)
            if not iso:
                skipped += 1
                continue
            if iso not in country_cidrs:
                country_cidrs[iso] = []
            country_cidrs[iso].append(network)

    total = sum(len(v) for v in country_cidrs.values())
    log.info(f"  -> {total} CIDRs across {len(country_cidrs)} countries ({skipped} skipped)")
    return country_cidrs


# ──────────────────────────────────────────────
# STEP 3: AGGREGATE CIDRs
# ──────────────────────────────────────────────
def aggregate_cidrs(raw_cidrs: list) -> list:
    networks = []
    for cidr in raw_cidrs:
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            pass
    return [str(n) for n in ipaddress.collapse_addresses(networks)]


# ──────────────────────────────────────────────
# STEP 4: SPLIT FILES > max_lines
# ──────────────────────────────────────────────
def split_into_chunks(cidrs: list, max_lines: int) -> list:
    return [cidrs[i:i + max_lines] for i in range(0, len(cidrs), max_lines)]


# ──────────────────────────────────────────────
# STEP 5: WRITE FEED FILES
# ──────────────────────────────────────────────
def write_feeds(country_cidrs: dict, continent_map: dict, repo_path: Path, max_lines: int):
    feeds_root = repo_path / "feeds"
    manifest_countries = {}
    total_files = 0

    for iso, raw_cidrs in sorted(country_cidrs.items()):
        meta = continent_map.get(iso)
        if not meta:
            log.warning(f"  No continent mapping for ISO: {iso} — skipping")
            continue

        continent = meta["continent"]
        subregion = meta["subregion"]
        country_name = meta["name"]

        cidrs = aggregate_cidrs(raw_cidrs)
        raw_count = len(raw_cidrs)
        agg_count = len(cidrs)

        chunks = split_into_chunks(cidrs, max_lines)
        num_chunks = len(chunks)

        out_dir = feeds_root / continent / subregion
        out_dir.mkdir(parents=True, exist_ok=True)

        file_paths = []
        for i, chunk in enumerate(chunks, start=1):
            filename = f"{iso}.txt" if num_chunks == 1 else f"{iso}_{i}.txt"
            out_file = out_dir / filename
            header = (
                f"# GeoIP Feed: {country_name} ({iso})\n"
                f"# Part {i}/{num_chunks} | {len(chunk)} CIDRs | "
                f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
                f"# Source: MaxMind GeoLite2 | "
                f"Aggregated from {raw_count} -> {agg_count} CIDRs\n"
            )
            with open(out_file, "w") as f:
                f.write(header)
                f.write("\n".join(chunk))
                f.write("\n")
            file_paths.append(str(out_file.relative_to(repo_path)))
            total_files += 1

        chunk_label = f"-> {num_chunks} files" if num_chunks > 1 else "-> 1 file"
        log.info(f"  [{iso}] {country_name}: {raw_count} raw -> {agg_count} aggregated {chunk_label}")

        manifest_countries[iso] = {
            "name": country_name,
            "continent": continent,
            "subregion": subregion,
            "files": file_paths,
            "raw_cidrs": raw_count,
            "total_cidrs": agg_count,
            "chunks": num_chunks,
        }

    log.info(f"  Total: {len(manifest_countries)} countries, {total_files} files written")
    return manifest_countries, total_files


# ──────────────────────────────────────────────
# STEP 6: WRITE MANIFEST
# ──────────────────────────────────────────────
def write_manifest(manifest_countries: dict, total_files: int, repo_path: Path):
    meta_dir = repo_path / "meta"
    meta_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "MaxMind GeoLite2",
        "total_countries": len(manifest_countries),
        "total_files": total_files,
        "raw_url_base": "https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/",
        "countries": manifest_countries,
    }
    out = meta_dir / "manifest.json"
    with open(out, "w") as f:
        json.dump(manifest, f, indent=2)
    log.info(f"  Manifest written: {out}")


# ──────────────────────────────────────────────
# STEP 7: GIT COMMIT & PUSH
# ──────────────────────────────────────────────
def git_push(repo_path: Path, commit_message: str, author_name: str, author_email: str):
    try:
        import git
    except ImportError:
        log.error("gitpython not installed. Run: pip install gitpython")
        return False

    try:
        repo = git.Repo(repo_path)
        repo.git.add(A=True)
        if not repo.is_dirty(untracked_files=True):
            log.info("  No changes to commit")
            return True
        author = git.Actor(author_name, author_email)
        repo.index.commit(commit_message, author=author, committer=author)
        origin = repo.remote(name="origin")
        origin.push()
        log.info(f"  Pushed to GitHub: {commit_message}")
        return True
    except Exception as e:
        log.error(f"  Git push failed: {e}")
        return False


# ──────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────
def main():
    setup_logging(CONFIG["log_file"])
    start = datetime.now()
    log.info("=" * 60)
    log.info("GeoIP Feed Generator - Starting")
    log.info("=" * 60)

    if CONFIG["maxmind_license_key"] == "YOUR_LICENSE_KEY_HERE":
        log.error("MaxMind license key not set. Set MAXMIND_LICENSE_KEY env var.")
        return

    continent_map_path = CONFIG["continent_map"]
    if not continent_map_path.exists():
        log.error(f"continent_map.json not found at: {continent_map_path}")
        return

    with open(continent_map_path) as f:
        continent_map = json.load(f)
    log.info(f"Loaded continent map: {len(continent_map)} countries")

    log.info("\n[1/5] Downloading GeoLite2...")
    csv_dir = download_geolite2(
        CONFIG["maxmind_license_key"],
        CONFIG["work_dir"],
        CONFIG["maxmind_account_id"],
    )

    log.info("\n[2/5] Parsing GeoLite2 CSVs...")
    country_cidrs = parse_geolite2(csv_dir)

    log.info("\n[3/5] Aggregating, splitting, and writing feed files...")
    manifest_countries, total_files = write_feeds(
        country_cidrs,
        continent_map,
        CONFIG["repo_path"],
        CONFIG["max_lines"],
    )

    log.info("\n[4/5] Writing manifest.json...")
    write_manifest(manifest_countries, total_files, CONFIG["repo_path"])

    log.info("\n[5/5] Committing and pushing to GitHub...")
    commit_msg = CONFIG["git_commit_message"].format(
        date=datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    git_push(
        CONFIG["repo_path"],
        commit_msg,
        CONFIG["git_author_name"],
        CONFIG["git_author_email"],
    )

    elapsed = (datetime.now() - start).seconds
    log.info(f"\nDone. {len(manifest_countries)} countries, {total_files} files in {elapsed}s")
    log.info("=" * 60)


if __name__ == "__main__":
    main()