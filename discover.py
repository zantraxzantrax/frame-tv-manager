"""Scan the local network for Samsung TVs and print what responds.

Use this if auto-discovery picks the wrong device, or to find your TV's IP to
put in config.json / FRAME_TV_HOST.
"""
import concurrent.futures as cf
import json
import urllib.request

from frame_config import local_subnet


def probe(ip):
    try:
        with urllib.request.urlopen(f"http://{ip}:8001/api/v2/", timeout=1.5) as r:
            dev = json.loads(r.read().decode()).get("device", {})
    except Exception:
        return None
    return ip, dev


def main():
    subnet = local_subnet()
    print(f"Scanning {subnet}.1-254 on port 8001...")
    found = []
    with cf.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(probe, (f"{subnet}.{i}" for i in range(1, 255))):
            if res:
                found.append(res)
    if not found:
        print("No Samsung TVs responded. Make sure the TV is on (Art Mode counts).")
        return
    for ip, dev in found:
        print(f"\n{ip}")
        print(f"    name : {dev.get('name')}")
        print(f"    model: {dev.get('modelName')}")
        print(f"    frame: {dev.get('FrameTVSupport')}")


if __name__ == "__main__":
    main()
