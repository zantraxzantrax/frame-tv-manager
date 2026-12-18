"""Shared configuration: locate the Frame TV and open its Art API.

Host resolution order:
  1. FRAME_TV_HOST environment variable
  2. host in config.json  ({"host": "192.168.1.50"})
  3. auto-discovery: scan the local /24 for a Samsung Frame TV
If found by discovery, the IP is saved to config.json for next time.
"""
import concurrent.futures as cf
import json
import os
import socket
import sys
import warnings

warnings.filterwarnings("ignore")  # silence the TV's self-signed cert warning

from samsungtvws import SamsungTVWS

HERE = os.path.dirname(os.path.abspath(__file__))
# Where the pairing token, config, and cache live. Override with FRAME_DATA_DIR
# (e.g. a mounted volume in Docker); defaults to the app folder for local use.
DATA_DIR = os.environ.get("FRAME_DATA_DIR", HERE)
os.makedirs(DATA_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
TOKEN_FILE = os.path.join(DATA_DIR, "token.txt")
APP_NAME = "PC Frame Manager"


def local_subnet():
    """Return the first three octets of this machine's LAN IP, e.g. '192.168.1'."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    finally:
        s.close()
    return ".".join(ip.split(".")[:3])


def _probe(ip):
    """Return (ip, name, is_frame) if a Samsung TV answers at ip, else None."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://{ip}:8001/api/v2/", timeout=1.5) as r:
            dev = json.loads(r.read().decode()).get("device", {})
    except Exception:
        return None
    name = dev.get("name", "")
    is_frame = str(dev.get("FrameTVSupport")).lower() == "true" or "frame" in name.lower()
    return ip, name, is_frame


def discover():
    """Scan the local /24 for Samsung TVs; return (ip, name) preferring a Frame."""
    subnet = local_subnet()
    hits = []
    with cf.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(_probe, (f"{subnet}.{i}" for i in range(1, 255))):
            if res:
                hits.append(res)
    if not hits:
        return None
    for ip, name, is_frame in hits:
        if is_frame:
            return ip, name
    ip, name, _ = hits[0]
    return ip, name


def resolve_host(save=True):
    """Return the TV host, from env / config.json / discovery (see module docs)."""
    host = os.environ.get("FRAME_TV_HOST")
    if host:
        return host
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE) as f:
                host = json.load(f).get("host")
            if host:
                return host
        except Exception:
            pass
    print("Looking for your Frame TV on the network...")
    found = discover()
    if found:
        ip, name = found
        print(f"Found {name or 'a Samsung TV'} at {ip}")
        if save:
            try:
                with open(CONFIG_FILE, "w") as f:
                    json.dump({"host": ip}, f)
            except Exception:
                pass
        return ip
    sys.exit('Could not find a Frame TV. Make sure it is on (Art Mode counts), '
             'then set FRAME_TV_HOST=<ip> or create config.json with '
             '{"host": "<ip>"}.')


def get_tv(host=None, timeout=30):
    """Open the base TV API (for device info, MAC, power, shortcuts)."""
    host = host or resolve_host()
    return SamsungTVWS(host=host, port=8002, token_file=TOKEN_FILE,
                       name=APP_NAME, timeout=timeout)


def get_art(host=None, timeout=30):
    """Open the Art API on the TV (resolving the host if not given)."""
    return get_tv(host, timeout).art()
