#!/usr/bin/env python
"""Local web gallery for the Samsung Frame TV art collection.

Run it, then open http://127.0.0.1:5000 in a browser. Shows thumbnails of the
art stored on the TV; click to display, delete, or upload new images.

Thumbnails are cached on disk (cache/) so only the first load is slow.
"""
import io
import os
import threading
import time
import zipfile

from flask import (Flask, Response, abort, redirect, request,
                   send_file, url_for)
from PIL import Image

from frame_config import DATA_DIR, get_art, resolve_host

CACHE_DIR = os.path.join(DATA_DIR, "cache")
USER_PREFIX = "MY_"  # your uploads; Art Store items use other prefixes (SAM- etc.)
PANEL = (3840, 2160)  # Frame 4K panel, 16:9

os.makedirs(CACHE_DIR, exist_ok=True)
HOST = resolve_host()  # find the TV once at startup
app = Flask(__name__)
tv_lock = threading.Lock()  # one websocket conversation at a time


def art():
    return get_art(HOST)


def fit_4k(data):
    """Resize-to-fill 3840x2160 with a center crop; return JPEG bytes."""
    img = Image.open(io.BytesIO(data)).convert("RGB")
    tw, th = PANEL
    sw, sh = img.size
    scale = max(tw / sw, th / sh)
    img = img.resize((round(sw * scale), round(sh * scale)), Image.LANCZOS)
    nw, nh = img.size
    left, top = (nw - tw) // 2, (nh - th) // 2
    img = img.crop((left, top, left + tw, top + th))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Frame TV Gallery</title>
<style>
 body{{background:#141416;color:#eaeaea;font-family:Segoe UI,system-ui,sans-serif;margin:0}}
 header{{position:sticky;top:0;background:#1d1d20;padding:14px 20px;border-bottom:1px solid #2c2c31;
   display:flex;align-items:center;gap:18px;flex-wrap:wrap;z-index:10}}
 h1{{font-size:17px;margin:0;font-weight:600}}
 .muted{{color:#8a8a92;font-size:13px}}
 a.btn,button,input[type=submit]{{background:#2d2d33;color:#eaeaea;border:1px solid #3a3a42;
   border-radius:7px;padding:7px 12px;font-size:13px;cursor:pointer;text-decoration:none}}
 a.btn:hover,button:hover{{background:#3a3a42}}
 form.up{{display:flex;align-items:center;gap:10px;margin-left:auto;flex-wrap:wrap}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px;padding:20px}}
 .card{{position:relative;background:#1d1d20;border:1px solid #2c2c31;border-radius:10px;overflow:hidden}}
 .card.cur{{border-color:#d8a24a;box-shadow:0 0 0 1px #d8a24a}}
 .card.picked{{outline:3px solid #4a9fd8;outline-offset:-3px}}
 .sel{{position:absolute;top:9px;left:9px;width:22px;height:22px;cursor:pointer;z-index:3;accent-color:#4a9fd8}}
 .thumb{{width:100%;aspect-ratio:16/9;object-fit:cover;background:#000;display:block;cursor:pointer}}
 .meta{{padding:9px 11px;display:flex;align-items:center;justify-content:space-between;gap:8px}}
 .id{{font-family:Consolas,monospace;font-size:12px}}
 .badge{{color:#d8a24a;font-size:11px;font-weight:600}}
 .acts{{display:flex;gap:6px;padding:0 11px 11px}}
 .acts form{{margin:0;flex:1}}
 .acts button{{width:100%}}
 .del{{background:#3a2626;border-color:#5a3030}} .del:hover{{background:#4a2c2c}}
 label.chk{{font-size:13px;color:#cfcfd4;display:flex;align-items:center;gap:6px}}
 .selbar{{position:fixed;bottom:0;left:0;right:0;background:#1d1d20;border-top:1px solid #3a3a42;
   padding:12px 20px;display:none;align-items:center;gap:12px;z-index:30}}
 #selcount{{font-size:14px;font-weight:600}}
 .selbar .del{{font-weight:600}}
 body.hassel{{padding-bottom:64px}}
</style></head><body>
<header>
 <h1>Frame TV Gallery</h1>
 <span class="muted">{count} items{scopenote} &middot; current: {current}</span>
 <a class="btn" href="{toggle_url}">{toggle_label}</a>
 <a class="btn" href="{refresh_url}">Refresh</a>
 <form id="rotform" class="rot">
   <span class="rotclock" title="Slideshow rotation. Sent to the TV; this firmware won't report it back, so confirm in SmartThings. Close the SmartThings app first, or it can override this.">&#128336;</span>
   <select name="duration" aria-label="Rotation interval">
     <option value="off">Rotation: Off</option>
     <option value="3m">Every 3 min</option>
     <option value="15m">Every 15 min</option>
     <option value="1h">Every hour</option>
     <option value="12h">Every 12 hours</option>
     <option value="1d">Every day</option>
     <option value="7d">Every 7 days</option>
   </select>
   <label class="chk"><input type="checkbox" name="shuffle" value="1" checked> Shuffle</label>
   <button type="submit">Apply</button>
   <span id="rotmsg" class="muted"></span>
 </form>
 <form id="upform" class="up" method="post" action="{upload_url}" enctype="multipart/form-data">
   <input type="file" name="image" accept="image/*" required>
   <label class="chk"><input type="checkbox" name="fit" value="1" checked> Fit to 4K</label>
   <input type="submit" value="Upload to TV">
 </form>
</header>
<div class="grid">{cards}</div>
{suffix}
</body></html>"""

CARD = """<div class="card {cur}" data-cid="{cid}">
 <input type="checkbox" class="sel" value="{cid}" onclick="event.stopPropagation()" onchange="updateBar()">
 <img class="thumb" loading="lazy" src="{thumb}" alt="{cid}" onclick="toggleCard(this)">
 <div class="meta"><span class="id">{cid}</span>{badge}</div>
 <div class="acts">
   <form method="post" action="{show}"><button>Display</button></form>
 </div>
</div>"""

SUFFIX = """
<div id="pbwrap"><div id="pbar"></div></div>
<style>
#pbwrap{position:fixed;top:0;left:0;right:0;height:4px;background:transparent;z-index:40;
  opacity:0;transition:opacity .2s}
#pbwrap.on{opacity:1;background:#2c2c31}
#pbar{height:100%;width:0;background:#4a9fd8;transition:width .15s ease}
#pbwrap.tv #pbar{width:100%;animation:pbpulse 1.1s ease-in-out infinite}
@keyframes pbpulse{0%,100%{opacity:.35}50%{opacity:1}}
.rot{display:flex;align-items:center;gap:8px}
.rot select{background:#2d2d33;color:#eaeaea;border:1px solid #3a3a42;border-radius:7px;
  padding:7px 9px;font-size:13px;cursor:pointer}
.rotclock{font-size:16px}
#rotmsg{font-size:12px}
</style>
<div id="selbar" class="selbar">
 <span id="selcount">0 selected</span>
 <button type="button" onclick="selectAll()">Select all</button>
 <button type="button" onclick="clearSel()">Clear</button>
 <button type="button" onclick="downloadSel()" style="margin-left:auto" title="Downloads the TV's 384x216 thumbnails, not full-res originals">Download (thumbs)</button>
 <form method="post" action="/delete_bulk" onsubmit="return submitBulk()" style="margin:0">
   <input type="hidden" name="ids" id="bulkids">
   <button class="del">Delete selected</button>
 </form>
</div>
<script>
function toggleCard(img){
  const cb = img.closest('.card').querySelector('.sel');
  cb.checked = !cb.checked; updateBar();
}
function updateBar(){
  const sel = document.querySelectorAll('.sel:checked');
  document.querySelectorAll('.card').forEach(c =>
    c.classList.toggle('picked', c.querySelector('.sel').checked));
  document.getElementById('selcount').textContent = sel.length + ' selected';
  const show = sel.length > 0;
  document.getElementById('selbar').style.display = show ? 'flex' : 'none';
  document.body.classList.toggle('hassel', show);
}
function selectAll(){
  document.querySelectorAll('.sel').forEach(c => c.checked = true); updateBar();
}
function clearSel(){
  document.querySelectorAll('.sel:checked').forEach(c => c.checked = false); updateBar();
}
function downloadSel(){
  const ids = [...document.querySelectorAll('.sel:checked')].map(c => c.value);
  if(!ids.length) return;
  window.location = '/download_bulk?ids=' + ids.join(',');
}
function submitBulk(){
  const ids = [...document.querySelectorAll('.sel:checked')].map(c => c.value);
  if(!ids.length) return false;
  if(!confirm('Delete ' + ids.length + ' image(s) from the TV? This cannot be undone.')) return false;
  document.getElementById('bulkids').value = ids.join(',');
  return true;
}
// AJAX upload with a progress bar: real % while the file reaches the server,
// then a pulsing bar while the server pushes it to the TV.
(function(){
  const form = document.getElementById('upform');
  if(!form) return;
  const wrap = document.getElementById('pbwrap');
  const bar = document.getElementById('pbar');
  form.addEventListener('submit', function(e){
    const file = form.querySelector('input[type=file]');
    if(!file || !file.files.length) return;      // nothing picked: let it be
    e.preventDefault();
    const btn = form.querySelector('input[type=submit]');
    const orig = btn.value;
    btn.disabled = true;
    wrap.classList.add('on'); wrap.classList.remove('tv'); bar.style.width = '0';
    const xhr = new XMLHttpRequest();
    xhr.open('POST', form.action, true);
    xhr.upload.onprogress = function(ev){
      if(ev.lengthComputable){
        const pct = Math.round(ev.loaded / ev.total * 100);
        bar.style.width = pct + '%';
        btn.value = 'Uploading ' + pct + '%';
      }
    };
    xhr.upload.onload = function(){            // bytes delivered; TV push begins
      wrap.classList.add('tv');
      btn.value = 'Sending to TV…';
    };
    xhr.onload = function(){
      if(xhr.status >= 200 && xhr.status < 400){ window.location = '/'; }
      else { fail('Upload failed (' + xhr.status + ')'); }
    };
    xhr.onerror = function(){ fail('Upload failed (network error)'); };
    function fail(msg){
      wrap.classList.remove('on','tv'); btn.disabled = false; btn.value = orig;
      alert(msg);
    }
    xhr.send(new FormData(form));
  });
})();
// Slideshow rotation: fire-and-forget to the TV, then a brief confirmation.
(function(){
  const form = document.getElementById('rotform');
  if(!form) return;
  form.addEventListener('submit', function(e){
    e.preventDefault();
    const msg = document.getElementById('rotmsg');
    const btn = form.querySelector('button');
    btn.disabled = true; msg.textContent = 'Sending…';
    fetch('/rotation', {method:'POST', body:new FormData(form)})
      .then(function(r){ msg.textContent = r.ok ? 'Sent ✓ — verify in SmartThings' : 'Failed'; })
      .catch(function(){ msg.textContent = 'Failed'; })
      .finally(function(){ btn.disabled = false;
        setTimeout(function(){ msg.textContent = ''; }, 7000); });
  });
})();
</script>"""


@app.route("/")
def index():
    show_all = request.args.get("all") == "1"
    with tv_lock:
        a = art()
        items = a.available()
        current = a.get_current().get("content_id", "")
    # the TV lists an item once per group it's in; keep one row per content_id
    seen, uniq = set(), []
    for i in items:
        cid = i.get("content_id")
        if cid in seen:
            continue
        seen.add(cid)
        uniq.append(i)
    items = uniq
    if not show_all:
        items = [i for i in items
                 if (i.get("content_id") or "").startswith(USER_PREFIX)]
    items.sort(key=lambda i: i.get("image_date", ""), reverse=True)

    cards = []
    for i in items:
        cid = i.get("content_id")
        is_cur = cid == current
        cards.append(CARD.format(
            cur="cur" if is_cur else "",
            thumb=url_for("thumb", cid=cid),
            cid=cid,
            badge='<span class="badge">ON SCREEN</span>' if is_cur else "",
            show=url_for("show", cid=cid),
        ))
    return PAGE.format(
        suffix=SUFFIX,
        count=len(items),
        scopenote="" if show_all else " (your uploads)",
        current=current or "-",
        toggle_url=url_for("index", all=None if show_all else 1),
        toggle_label="Show only my uploads" if show_all else "Show all (incl. Art Store)",
        refresh_url=url_for("index", all=1 if show_all else None),
        upload_url=url_for("upload"),
        cards="".join(cards) or '<p class="muted" style="padding:20px">No items.</p>',
    )


def thumb_bytes(cid):
    """Return the TV's 384x216 thumbnail for cid, caching it on disk."""
    path = os.path.join(CACHE_DIR, f"{cid}.jpg")
    if not os.path.exists(path):
        with tv_lock:
            result = art().get_thumbnail_list([cid])
        with open(path, "wb") as f:
            f.write(next(iter(result.values())))
    with open(path, "rb") as f:
        return f.read()


@app.route("/thumb/<cid>")
def thumb(cid):
    try:
        data = thumb_bytes(cid)
    except Exception:
        abort(404)
    return Response(data, mimetype="image/jpeg")


@app.route("/download_bulk")
def download_bulk():
    ids = [x for x in request.args.get("ids", "").split(",") if x]
    if not ids:
        return redirect(url_for("index"))
    if len(ids) == 1:
        try:
            data = thumb_bytes(ids[0])
        except Exception:
            abort(404)
        return send_file(io.BytesIO(data), mimetype="image/jpeg",
                         as_attachment=True, download_name=f"{ids[0]}.jpg")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for cid in ids:
            try:
                z.writestr(f"{cid}.jpg", thumb_bytes(cid))
            except Exception:
                pass
    buf.seek(0)
    return send_file(buf, mimetype="application/zip",
                     as_attachment=True, download_name="frame-thumbs.zip")


@app.route("/show/<cid>", methods=["POST"])
def show(cid):
    with tv_lock:
        art().select_image(cid, show=True)
    return redirect(request.referrer or url_for("index"))


@app.route("/delete/<cid>", methods=["POST"])
def delete(cid):
    with tv_lock:
        art().delete(cid)
    cached = os.path.join(CACHE_DIR, f"{cid}.jpg")
    if os.path.exists(cached):
        os.remove(cached)
    return redirect(request.referrer or url_for("index"))


@app.route("/delete_bulk", methods=["POST"])
def delete_bulk():
    ids = [x for x in request.form.get("ids", "").split(",") if x]
    if ids:
        with tv_lock:
            art().delete_list(ids)
        for cid in ids:
            cached = os.path.join(CACHE_DIR, f"{cid}.jpg")
            if os.path.exists(cached):
                os.remove(cached)
    return redirect(request.referrer or url_for("index"))


@app.route("/upload", methods=["POST"])
def upload():
    f = request.files.get("image")
    if not f:
        return redirect(url_for("index"))
    data = f.read()
    fit = request.form.get("fit") == "1"
    if fit:
        data = fit_4k(data)
        ftype = "JPEG"
    else:
        ftype = "PNG" if f.filename.lower().endswith(".png") else "JPEG"
    with tv_lock:
        art().upload(data, file_type=ftype, matte="none")
    return redirect(url_for("index"))


ROTATION_MINUTES = {"off": 0, "3m": 3, "15m": 15, "1h": 60,
                    "12h": 720, "1d": 1440, "7d": 10080}
ROTATION_CATEGORY = "MY-C0002"  # "My Pictures" — what SmartThings' clock icon drives


def send_rotation(minutes, shuffle):
    """Fire-and-forget the slideshow rotation setting. This 2024 firmware
    sends no acknowledgement and won't report it back, so we send without
    waiting for a reply (otherwise the call hangs forever)."""
    value = "off" if minutes <= 0 else str(minutes)
    stype = "shuffleslideshow" if shuffle else "slideshow"
    with tv_lock:
        a = art()
        for req in ("set_auto_rotation_status", "set_slideshow_status"):
            try:
                a._send_art_request(
                    {"request": req, "value": value,
                     "category_id": ROTATION_CATEGORY, "type": stype},
                    wait_for_event=None)
            except Exception as e:
                print(f"[rotation] {req} send failed: {e}", flush=True)


@app.route("/rotation", methods=["POST"])
def rotation():
    minutes = ROTATION_MINUTES.get(request.form.get("duration", "off"), 0)
    shuffle = request.form.get("shuffle") == "1"
    send_rotation(minutes, shuffle)
    return ("", 204)


def prewarm_cache():
    """Background: pull every thumbnail into the disk cache so the first
    browse is instant instead of fetching from the TV as you scroll."""
    try:
        with tv_lock:
            items = art().available()
    except Exception as e:
        print(f"[prewarm] skipped (can't reach TV yet): {e}", flush=True)
        return
    seen, ids = set(), []
    for i in items:
        cid = i.get("content_id")
        if cid and cid not in seen:
            seen.add(cid)
            ids.append(cid)
    todo = [c for c in ids
            if not os.path.exists(os.path.join(CACHE_DIR, f"{c}.jpg"))]
    print(f"[prewarm] {len(todo)} thumbnails to fetch, "
          f"{len(ids) - len(todo)} already cached", flush=True)
    batch, done = 25, 0
    for start in range(0, len(todo), batch):
        chunk = todo[start:start + batch]
        try:
            with tv_lock:
                result = art().get_thumbnail_list(chunk)
            for name, data in result.items():
                with open(os.path.join(CACHE_DIR, name), "wb") as fh:
                    fh.write(data)
            done += len(result)
            print(f"[prewarm] {done}/{len(todo)}", flush=True)
        except Exception as e:
            print(f"[prewarm] batch failed, continuing: {e}", flush=True)
        time.sleep(0.3)  # breathe between batches
    print(f"[prewarm] complete ({done} newly cached)", flush=True)


if __name__ == "__main__":
    bind = os.environ.get("GALLERY_BIND", "127.0.0.1")  # 0.0.0.0 in Docker
    port = int(os.environ.get("PORT", "5000"))
    if os.environ.get("PREWARM", "1") != "0":
        threading.Thread(target=prewarm_cache, daemon=True).start()
    print(f"Frame TV Gallery -> http://{bind}:{port}")
    app.run(host=bind, port=port, threaded=True)
