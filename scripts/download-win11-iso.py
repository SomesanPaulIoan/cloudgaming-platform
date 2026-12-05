#!/usr/bin/env python3
"""Download a multi-edition Windows 11 ISO from Microsoft's public API."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re
import time
from uuid import uuid4

import requests


PROFILE = "606624d44113"
ORG = "y6jn8c31"
INSTANCE = "560dc9f3-1aa5-4a2f-b63c-9e18f8d0e175"


def session(challenge):
    client = requests.Session()
    client.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131 Safari/537.36")
    session_id = str(uuid4())
    client.get("https://vlscppe.microsoft.com/tags", params={
        "org_id": ORG, "session_id": session_id}, timeout=30)
    response = client.get("https://ov-df.microsoft.com/mdt.js", params={
        "instanceId": INSTANCE, "PageId": "si", "session_id": session_id}, timeout=30)
    token = re.search(r"[?&]w=([A-Fa-f0-9]+)", response.text)
    ticks = re.search(r"rticks\s*=\s*[\"']?\+?(\d+)", response.text)
    if not token or not ticks:
        raise RuntimeError("Microsoft anti-automation challenge was invalid")
    client.get("https://ov-df.microsoft.com/", params={
        "session_id": session_id, "CustomerId": INSTANCE, "PageId": "si",
        "w": token.group(1), "mdt": int(time.time() * 1000),
        "rticks": ticks.group(1)}, timeout=30)
    return client, session_id


def official_link(page, locale, language):
    html = requests.get(page, timeout=30).text
    edition = re.search(r'<option value="(\d+)">Windows 11 \(', html)
    if not edition:
        raise RuntimeError("Microsoft product edition was not present")
    client, session_id = session(locale)
    referer = {"Referer": page}
    sku_info = client.get(
        "https://www.microsoft.com/software-download-connector/api/"
        "getskuinformationbyproductedition",
        params={
            "profile": PROFILE, "productEditionId": edition.group(1),
            "SKU": "undefined", "friendlyFileName": "undefined",
            "Locale": locale, "sessionID": session_id,
        }, headers=referer, timeout=30)
    sku_info.raise_for_status()
    sku = next((row for row in sku_info.json().get("Skus", [])
                if row.get("Language") == language), None)
    if not sku:
        raise RuntimeError(f"Microsoft did not offer {language}")
    links = client.get(
        "https://www.microsoft.com/software-download-connector/api/"
        "GetProductDownloadLinksBySku",
        params={
            "profile": PROFILE, "productEditionId": "undefined",
            "SKU": sku["Id"], "friendlyFileName": "undefined",
            "Locale": locale, "sessionID": session_id,
        }, headers=referer, timeout=30)
    links.raise_for_status()
    options = links.json().get("ProductDownloadOptions", [])
    option = next((row for row in options if row.get("DownloadType") == 1
                   and "x64" in (row.get("Uri") or "")), None)
    if not option:
        option = next((row for row in options if row.get("DownloadType") == 1), None)
    if not option or not option.get("Uri", "").startswith(
            "https://software.download.prss.microsoft.com/"):
        raise RuntimeError("Microsoft did not return an official ISO link")
    return option["Uri"]


def download(url, destination):
    destination = Path(destination)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    offset = partial.stat().st_size if partial.is_file() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with requests.get(url, headers=headers, stream=True, timeout=60) as response:
        if offset and response.status_code == 416:
            partial.replace(destination)
            return destination
        response.raise_for_status()
        mode = "ab" if offset and response.status_code == 206 else "wb"
        with partial.open(mode) as target:
            for block in response.iter_content(8 * 1024 * 1024):
                if block:
                    target.write(block)
    partial.replace(destination)
    return destination


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--language", default="Romanian")
    parser.add_argument("--locale", default="ro-RO")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9A-Fa-f]{64}", args.sha256):
        parser.error("A publisher SHA-256 is required")
    page = f"https://www.microsoft.com/{args.locale}/software-download/windows11"
    download(official_link(page, args.locale, args.language), args.destination)
    digest = sha256()
    with args.destination.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    digest = digest.hexdigest()
    if digest.lower() != args.sha256.lower():
        raise SystemExit(f"SHA-256 mismatch: {digest}")
    print(f"{digest}  {args.destination}")


if __name__ == "__main__":
    main()
