#!/usr/bin/env python
"""Manage the Samsung Frame TV art collection over the network.

Usage examples:
    python frame.py list                      # list your uploaded art
    python frame.py list --all                # include Samsung Art Store items
    python frame.py current                   # what's on screen now
    python frame.py show MY_F0518             # display a specific piece
    python frame.py upload picture.jpg        # add an image to the TV
    python frame.py upload a.jpg --matte none --show
    python frame.py delete MY_F0518 MY_F0679  # remove pieces
    python frame.py thumbs ./thumbs MY_F0518  # save thumbnail(s) to a folder
    python frame.py mattes                     # list available mattes/filters
    python frame.py artmode on|off
"""
import argparse
import os
import sys

from frame_config import get_art

USER_PREFIX = "MY_"  # your uploads; Art Store items use other prefixes


def cmd_list(art, args):
    items = art.available()
    # the TV lists an item once per group it's in; keep one row per content_id
    seen, uniq = set(), []
    for i in items:
        cid = i.get("content_id")
        if cid not in seen:
            seen.add(cid)
            uniq.append(i)
    items = uniq
    if not args.all:
        items = [i for i in items
                 if (i.get("content_id") or "").startswith(USER_PREFIX)]
    items.sort(key=lambda i: i.get("image_date", ""), reverse=True)
    print(f"{len(items)} item(s):")
    for i in items:
        print(f"  {i.get('content_id'):<12} cat={i.get('category_id'):<10} "
              f"matte={i.get('matte_id', '-'):<18} {i.get('image_date', '')}")


def cmd_current(art, args):
    c = art.get_current()
    print("Currently displayed:")
    print(f"  content_id: {c.get('content_id')}")
    print(f"  matte_id:   {c.get('matte_id')}")
    print(f"  category:   {c.get('category_id')}")


def cmd_show(art, args):
    art.select_image(args.content_id, show=True)
    print(f"Now displaying {args.content_id}")


def cmd_upload(art, args):
    path = args.path
    ext = os.path.splitext(path)[1].lower()
    ftype = "PNG" if ext == ".png" else "JPEG"
    with open(path, "rb") as f:
        data = f.read()
    content_id = art.upload(data, file_type=ftype, matte=args.matte)
    print(f"Uploaded as {content_id}")
    if args.show:
        art.select_image(content_id, show=True)
        print(f"Now displaying {content_id}")


def cmd_delete(art, args):
    if len(args.content_ids) == 1:
        art.delete(args.content_ids[0])
    else:
        art.delete_list(args.content_ids)
    print(f"Deleted: {', '.join(args.content_ids)}")


def cmd_thumbs(art, args):
    os.makedirs(args.outdir, exist_ok=True)
    result = art.get_thumbnail_list(args.content_ids)
    for name, data in result.items():
        out = os.path.join(args.outdir, name)
        with open(out, "wb") as f:
            f.write(data)
        print(f"Saved {out}")


def cmd_mattes(art, args):
    print("Mattes:")
    for m in art.get_matte_list():
        print(f"  {m}")
    print("Photo filters:")
    for fl in art.get_photo_filter_list():
        print(f"  {fl}")


def cmd_artmode(art, args):
    art.set_artmode(args.state)
    print(f"Art Mode set to {args.state}")


def main():
    p = argparse.ArgumentParser(description="Samsung Frame TV art manager")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("list", help="list art (default: your uploads only)")
    s.add_argument("--all", action="store_true", help="include Art Store items")
    s.set_defaults(func=cmd_list)

    sub.add_parser("current", help="show what's displayed").set_defaults(func=cmd_current)

    s = sub.add_parser("show", help="display a piece")
    s.add_argument("content_id")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("upload", help="upload an image file")
    s.add_argument("path")
    s.add_argument("--matte", default="none", help="matte id (default: none)")
    s.add_argument("--show", action="store_true", help="display after upload")
    s.set_defaults(func=cmd_upload)

    s = sub.add_parser("delete", help="delete one or more pieces")
    s.add_argument("content_ids", nargs="+")
    s.set_defaults(func=cmd_delete)

    s = sub.add_parser("thumbs", help="download thumbnail(s) to a folder")
    s.add_argument("outdir")
    s.add_argument("content_ids", nargs="+")
    s.set_defaults(func=cmd_thumbs)

    sub.add_parser("mattes", help="list mattes/filters").set_defaults(func=cmd_mattes)

    s = sub.add_parser("artmode", help="turn Art Mode on/off")
    s.add_argument("state", choices=["on", "off"])
    s.set_defaults(func=cmd_artmode)

    args = p.parse_args()
    try:
        art = get_art()
        args.func(art, args)
    except FileNotFoundError as e:
        print(f"File not found: {e.filename}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
