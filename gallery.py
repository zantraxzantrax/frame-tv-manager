#!/usr/bin/env python
"""Local web gallery for the Samsung Frame TV art collection.

Run it, then open http://127.0.0.1:5000 in a browser. Shows thumbnails of the
art stored on the TV; click to display, delete, or upload new images.

Thumbnails are cached on disk (cache/) so only the first load is slow.
"""
import io
import json
import os
import socket
import threading
import time
import zipfile

from flask import (Flask, Response, abort, jsonify, redirect, request,
                   send_file, url_for)
from PIL import Image

from frame_config import DATA_DIR, get_art, get_tv, resolve_host

CACHE_DIR = os.path.join(DATA_DIR, "cache")
USER_PREFIX = "MY_"  # your uploads; Art Store items use other prefixes (SAM- etc.)
PANEL = (3840, 2160)  # Frame 4K panel, 16:9
# Your Alexa skill's id, so the /alexa endpoint only answers your own skill.
# Set it once the skill exists (ALEXA_SKILL_ID env / compose). Empty = skip the
# check (request signatures are still verified regardless).
ALEXA_SKILL_ID = os.environ.get("ALEXA_SKILL_ID", "")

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
<meta name="viewport" content="width=device-width, initial-scale=1">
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
 .mt{{font-size:10px;color:#8a8a92;text-transform:capitalize}}
 .up select{{background:#2d2d33;color:#eaeaea;border:1px solid #3a3a42;border-radius:7px;
   padding:7px 9px;font-size:13px;cursor:pointer}}
 .hdrtoggle{{display:none}}
 .hdrctl{{display:contents}}
 @media (max-width:640px){{
   header{{padding:10px 12px;gap:9px}}
   h1{{font-size:16px;width:100%}}
   .muted{{width:100%}}
   .hdrtoggle{{display:inline-block;width:100%;text-align:left;font-weight:600}}
   .hdrctl{{display:flex;flex-wrap:wrap;gap:9px;width:100%}}
   .hdrctl.collapsed{{display:none}}
   form.up,form.rot{{margin-left:0;width:100%}}
   form.up input[type=file]{{max-width:60%}}
   .up select{{flex:1 1 auto}}
   .grid{{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;padding:10px}}
   a.btn,button,input[type=submit],.rot select{{padding:10px 12px;font-size:14px}}
   .sel{{width:26px;height:26px;top:7px;left:7px}}
 }}
</style></head><body>
<header>
 <h1>Frame TV Gallery</h1>
 <span class="muted">{count} items{scopenote} &middot; current: {current}</span>
 <button type="button" id="hdrtoggle" class="hdrtoggle btn" onclick="toggleHdr()">Controls &#9662;</button>
 <div id="hdrctl" class="hdrctl">
 <a class="btn" href="{toggle_url}">{toggle_label}</a>
 <a class="btn" href="{refresh_url}">Refresh</a>
 <button type="button" class="btn" onclick="selectAll()">Select all</button>
 <button type="button" class="btn" onclick="toggleSettings()">&#9881; Display</button>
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
   <input type="file" name="image" accept="image/*" multiple required>
   <select name="matte" id="upmatte" title="Border applied to new uploads (remembered on this device)">
     <option value="none">No border</option>
     <option value="modernthin">Modern thin</option>
     <option value="modern">Modern</option>
     <option value="modernwide">Modern wide</option>
     <option value="flexible">Flexible</option>
     <option value="shadowbox">Shadowbox</option>
     <option value="panoramic">Panoramic</option>
     <option value="triptych">Triptych</option>
     <option value="mix">Mix</option>
     <option value="squares">Squares</option>
   </select>
   <select name="mattecolor" id="upcolor" title="Border colour">
     <option value="polar">Polar</option><option value="black">Black</option>
     <option value="neutral">Neutral</option><option value="antique">Antique</option>
     <option value="warm">Warm</option><option value="sand">Sand</option>
     <option value="seafoam">Seafoam</option><option value="sage">Sage</option>
     <option value="burgandy">Burgundy</option><option value="navy">Navy</option>
     <option value="apricot">Apricot</option><option value="byzantine">Byzantine</option>
     <option value="lavender">Lavender</option><option value="redorange">Red-orange</option>
   </select>
   <select name="filter" id="upfilter" title="Photo filter applied to new uploads (remembered on this device)">
     <option value="None">No filter</option>
     <option value="Aqua">Aqua</option><option value="ArtDeco">Art Deco</option>
     <option value="Ink">Ink</option><option value="Wash">Wash</option>
     <option value="Pastel">Pastel</option><option value="Feuve">Feuve</option>
   </select>
   <label class="chk"><input type="checkbox" name="fit" value="1" checked> Fit to 4K</label>
   <input type="submit" value="Upload to TV">
 </form>
 </div>
</header>
<div class="grid">{cards}</div>
{suffix}
</body></html>"""

CARD = """<div class="card {cur}" data-cid="{cid}">
 <input type="checkbox" class="sel" value="{cid}" onclick="event.stopPropagation()" onchange="updateBar()">
 <button type="button" class="fav" title="Mark as favourite on the TV" onclick="event.stopPropagation();toggleFav(this,'{cid}')">&#9734;</button>
 <img class="thumb" loading="lazy" src="{thumb}" alt="{cid}" onclick="toggleCard(this)">
 <div class="meta"><span class="id">{cid}</span><span class="mt">{matte}</span>{badge}</div>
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
.fav{position:absolute;top:7px;right:9px;z-index:3;background:rgba(20,20,22,.55);color:#d8a24a;
  border:none;border-radius:6px;font-size:16px;line-height:1;padding:3px 7px;cursor:pointer}
.fav:hover{background:rgba(20,20,22,.85)}
.fav.faved{color:#f0c060}
.selbar select{background:#2d2d33;color:#eaeaea;border:1px solid #3a3a42;border-radius:7px;
  padding:6px 8px;font-size:12px;cursor:pointer}
.setpanel{position:fixed;top:0;right:0;bottom:0;width:300px;max-width:85vw;background:#1d1d20;
  border-left:1px solid #3a3a42;box-shadow:-8px 0 24px rgba(0,0,0,.45);z-index:50;
  padding:16px 18px;transform:translateX(100%);transition:transform .2s;overflow-y:auto}
.setpanel.on{transform:translateX(0)}
.sphead{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
.spx{background:none;border:none;color:#eaeaea;font-size:20px;cursor:pointer}
.setpanel .sprow{display:flex;justify-content:space-between;align-items:center;
  margin:14px 0 4px;font-size:13px}
.setpanel input[type=range]{width:100%;accent-color:#4a9fd8}
.setpanel select{width:100%;background:#2d2d33;color:#eaeaea;border:1px solid #3a3a42;
  border-radius:7px;padding:6px 8px;font-size:13px;margin-top:4px}
.spval{color:#d8a24a;font-weight:600}
.sprowchk{margin:14px 0}
#setmsg{margin-top:10px;font-size:12px;min-height:14px}
.selbar-toggle{display:none}
.selbarctl{display:contents}
@media (max-width:640px){
  .selbar{flex-wrap:wrap;gap:8px;max-height:60vh;overflow-y:auto;padding:10px 12px}
  .selbar select,.selbar button{flex:1 1 40%;min-width:120px;padding:10px 8px;font-size:13px}
  #selcount{flex:1 1 auto}
  .selbar .selbar-toggle{display:inline-block;flex:0 0 auto;min-width:0;font-weight:600}
  .selbarctl{display:flex;flex-wrap:wrap;gap:8px;width:100%}
  .selbarctl.collapsed{display:none}
  .selbar form{flex:1 1 100%}
  .selbar .del{width:100%}
  .setpanel{width:92vw}
  body.hassel{padding-bottom:0}
}
</style>
<div id="setpanel" class="setpanel">
 <div class="sphead"><b>Display settings</b><button type="button" class="spx" onclick="toggleSettings()">&times;</button></div>
 <div class="sprow"><label for="brightness">Brightness</label><span id="brv" class="spval"></span></div>
 <input type="range" id="brightness" min="0" max="10" step="1">
 <div class="sprow"><label for="color_temperature">Warmth</label><span id="ctv" class="spval"></span></div>
 <input type="range" id="color_temperature" min="-5" max="5" step="1">
 <div class="sprow"><label for="motion_sensitivity">Motion sensitivity</label><span id="msv" class="spval"></span></div>
 <input type="range" id="motion_sensitivity" min="1" max="3" step="1">
 <div class="sprow"><label for="motion_timer">Sleep after no motion</label></div>
 <select id="motion_timer">
   <option value="off">Off</option><option value="5">5 min</option>
   <option value="15">15 min</option><option value="30">30 min</option>
   <option value="60">1 hour</option><option value="120">2 hours</option>
   <option value="240">4 hours</option>
 </select>
 <label class="chk sprowchk"><input type="checkbox" id="brightness_sensor_setting"> Auto-brightness sensor</label>
 <label class="chk sprowchk"><input type="checkbox" id="artmode"> Art Mode on</label>
 <div id="setmsg" class="muted"></div>
 <div class="muted" style="font-size:11px;margin-top:6px">Close SmartThings first &mdash; it can override these.</div>
</div>
<div id="selbar" class="selbar">
 <span id="selcount">0 selected</span>
 <button type="button" class="selbar-toggle" onclick="toggleSelbar()">Options &#9652;</button>
 <div id="selbarctl" class="selbarctl">
 <button type="button" onclick="selectAll()">Select all</button>
 <button type="button" onclick="clearSel()">Clear</button>
 <select id="mtype" title="Matte border for selected images">
   <option value="">Matte&hellip;</option><option value="none">None</option>
   <option value="modernthin">Modern thin</option><option value="modern">Modern</option>
   <option value="modernwide">Modern wide</option><option value="flexible">Flexible</option>
   <option value="shadowbox">Shadowbox</option><option value="panoramic">Panoramic</option>
   <option value="triptych">Triptych</option><option value="mix">Mix</option>
   <option value="squares">Squares</option>
 </select>
 <select id="mcolor" title="Matte colour">
   <option value="polar">Polar</option><option value="black">Black</option>
   <option value="neutral">Neutral</option><option value="antique">Antique</option>
   <option value="warm">Warm</option><option value="sand">Sand</option>
   <option value="seafoam">Seafoam</option><option value="sage">Sage</option>
   <option value="burgandy">Burgundy</option><option value="navy">Navy</option>
   <option value="apricot">Apricot</option><option value="byzantine">Byzantine</option>
   <option value="lavender">Lavender</option><option value="redorange">Red-orange</option>
 </select>
 <button type="button" onclick="applyMatte()">Set matte</button>
 <select id="fsel" title="Photo filter for selected images">
   <option value="">Filter&hellip;</option><option value="None">None</option>
   <option value="Aqua">Aqua</option><option value="ArtDeco">Art Deco</option>
   <option value="Ink">Ink</option><option value="Wash">Wash</option>
   <option value="Pastel">Pastel</option><option value="Feuve">Feuve</option>
 </select>
 <button type="button" onclick="applyFilter()">Set filter</button>
 <button type="button" onclick="setUploadDefault()" title="Use the matte + filter chosen here as the default for new uploads on this device">Set as upload default</button>
 <button type="button" onclick="downloadSel()" style="margin-left:auto" title="Downloads the TV's 384x216 thumbnails, not full-res originals">Download (thumbs)</button>
 </div>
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
// AJAX upload with a progress bar. Supports multiple files: each is sent
// one at a time (the TV takes them serially) with per-file progress, then
// the page reloads. Real % while a file reaches the server, then a pulsing
// bar while the server pushes it to the TV.
(function(){
  const form = document.getElementById('upform');
  if(!form) return;
  const wrap = document.getElementById('pbwrap');
  const bar = document.getElementById('pbar');
  const fileInput = form.querySelector('input[type=file]');
  const btn = form.querySelector('input[type=submit]');
  form.addEventListener('submit', function(e){
    if(!fileInput.files.length) return;          // nothing picked: let it be
    e.preventDefault();
    const files = [...fileInput.files];
    const fit = form.querySelector('input[name=fit]').checked;
    const orig = btn.value;
    btn.disabled = true;
    wrap.classList.add('on');
    let i = 0;
    function fail(msg){
      wrap.classList.remove('on','tv'); btn.disabled = false; btn.value = orig;
      alert(msg);
    }
    function next(){
      if(i >= files.length){ window.location = '/'; return; }
      const label = files.length > 1 ? ('File ' + (i+1) + '/' + files.length + ' ') : '';
      const fd = new FormData();
      fd.append('image', files[i]);
      if(fit) fd.append('fit', '1');
      fd.append('matte', document.getElementById('upmatte').value);
      fd.append('mattecolor', document.getElementById('upcolor').value);
      fd.append('filter', document.getElementById('upfilter').value);
      fd.append('ajax', '1');
      const xhr = new XMLHttpRequest();
      xhr.open('POST', form.action, true);
      wrap.classList.remove('tv'); bar.style.width = '0';
      xhr.upload.onprogress = function(ev){
        if(ev.lengthComputable){
          const pct = Math.round(ev.loaded / ev.total * 100);
          bar.style.width = pct + '%';
          btn.value = label + pct + '%';
        }
      };
      xhr.upload.onload = function(){ wrap.classList.add('tv'); btn.value = label + 'to TV…'; };
      xhr.onload = function(){
        if(xhr.status >= 200 && xhr.status < 400){ i++; next(); }
        else { fail('Upload failed on file ' + (i+1) + ' (' + xhr.status + ')'); }
      };
      xhr.onerror = function(){ fail('Upload failed on file ' + (i+1)); };
      xhr.send(fd);
    }
    next();
  });
})();
// Remember the upload matte/filter choices on this device (sticky defaults).
function syncUpColor(){
  const mt = document.getElementById('upmatte');
  const mc = document.getElementById('upcolor');
  if(mt && mc) mc.style.display = (mt.value === 'none') ? 'none' : '';
}
(function(){
  const mt = document.getElementById('upmatte');
  const mc = document.getElementById('upcolor');
  const mf = document.getElementById('upfilter');
  if(!mt || !mc || !mf) return;
  mt.value = localStorage.getItem('upmatte') || 'modernthin';
  mc.value = localStorage.getItem('upcolor') || 'polar';
  mf.value = localStorage.getItem('upfilter') || 'None';
  mt.addEventListener('change', function(){ localStorage.setItem('upmatte', mt.value); syncUpColor(); });
  mc.addEventListener('change', function(){ localStorage.setItem('upcolor', mc.value); });
  mf.addEventListener('change', function(){ localStorage.setItem('upfilter', mf.value); });
  syncUpColor();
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
// ---- Display settings drawer ----
function toggleSettings(){
  const p = document.getElementById('setpanel');
  const show = !p.classList.contains('on');
  p.classList.toggle('on', show);
  if(show) loadSettings();
}
function loadSettings(){
  fetch('/settings_data').then(function(r){ return r.json(); }).then(function(s){
    rng('brightness', s.brightness, 'brv');
    rng('color_temperature', s.color_temperature, 'ctv');
    rng('motion_sensitivity', s.motion_sensitivity, 'msv');
    if(s.motion_timer != null) document.getElementById('motion_timer').value = s.motion_timer;
    document.getElementById('brightness_sensor_setting').checked = (s.brightness_sensor_setting === 'on');
    document.getElementById('artmode').checked = (s.artmode === 'on');
  }).catch(function(){});
}
function rng(id, val, lbl){
  if(val == null) return;
  document.getElementById(id).value = val;
  if(lbl) document.getElementById(lbl).textContent = val;
}
function artset(item, value){
  const m = document.getElementById('setmsg'); m.textContent = 'Sending…';
  const fd = new FormData(); fd.append('item', item); fd.append('value', value);
  fetch('/artset', {method:'POST', body:fd})
    .then(function(r){ m.textContent = r.ok ? 'Updated ✓' : 'Failed'; })
    .catch(function(){ m.textContent = 'Failed'; })
    .finally(function(){ setTimeout(function(){ m.textContent = ''; }, 4000); });
}
['brightness','color_temperature','motion_sensitivity'].forEach(function(id){
  const lbl = {brightness:'brv', color_temperature:'ctv', motion_sensitivity:'msv'}[id];
  const el = document.getElementById(id);
  el.addEventListener('input', function(){ document.getElementById(lbl).textContent = this.value; });
  el.addEventListener('change', function(){ artset(id, this.value); });
});
document.getElementById('motion_timer').addEventListener('change', function(){ artset('motion_timer', this.value); });
document.getElementById('brightness_sensor_setting').addEventListener('change', function(){ artset('brightness_sensor_setting', this.checked?'on':'off'); });
document.getElementById('artmode').addEventListener('change', function(){ artset('artmode', this.checked?'on':'off'); });
// ---- Favourite star ----
function toggleFav(btn, cid){
  const on = btn.classList.toggle('faved');
  btn.innerHTML = on ? '★' : '☆';
  const fd = new FormData(); fd.append('id', cid); fd.append('status', on?'on':'off');
  fetch('/favorite', {method:'POST', body:fd}).catch(function(){});
}
// ---- Matte / filter on the current selection ----
function picked(){ return [...document.querySelectorAll('.sel:checked')].map(function(c){ return c.value; }); }
function applyMatte(){
  const ids = picked(); if(!ids.length){ alert('Select images first'); return; }
  const t = document.getElementById('mtype').value; if(!t) return;
  const c = document.getElementById('mcolor').value;
  const matte_id = (t === 'none') ? 'none' : (c ? t + '_' + c : t);
  postIds('/matte', ids, {matte_id: matte_id}, 'Matte set on ');
}
function applyFilter(){
  const ids = picked(); if(!ids.length){ alert('Select images first'); return; }
  const f = document.getElementById('fsel').value; if(!f) return;
  postIds('/filter', ids, {filter_id: f}, 'Filter set on ');
}
// Copy the matte + filter chosen in the selection bar up to the upload
// defaults (top bar), and remember them on this device.
function setUploadDefault(){
  const mt = document.getElementById('mtype').value;
  const mc = document.getElementById('mcolor').value;
  const f  = document.getElementById('fsel').value;
  const changed = [];
  if(mt){
    document.getElementById('upmatte').value = mt;
    localStorage.setItem('upmatte', mt);
    if(mt !== 'none'){
      document.getElementById('upcolor').value = mc;
      localStorage.setItem('upcolor', mc);
    }
    changed.push('matte');
  }
  if(f){
    document.getElementById('upfilter').value = f;
    localStorage.setItem('upfilter', f);
    changed.push('filter');
  }
  syncUpColor();
  const c = document.getElementById('selcount');
  c.textContent = changed.length
    ? ('Upload default set: ' + changed.join(' + '))
    : 'Pick a matte or filter above first';
  setTimeout(updateBar, 2500);
}
function postIds(url, ids, extra, okmsg){
  const fd = new FormData(); fd.append('ids', ids.join(','));
  for(const k in extra) fd.append(k, extra[k]);
  const c = document.getElementById('selcount');
  fetch(url, {method:'POST', body:fd}).then(function(r){
    c.textContent = (r.ok ? okmsg : 'Failed on ') + ids.length;
    setTimeout(updateBar, 2500);
  }).catch(function(){ c.textContent = 'Failed'; setTimeout(updateBar, 2500); });
}
// ---- Collapsible control bars (mobile) ----
function setToggle(btn, label, hidden){
  if(btn) btn.innerHTML = label + ' ' + (hidden ? '&#9662;' : '&#9652;');
}
function toggleHdr(){
  const c = document.getElementById('hdrctl'); if(!c) return;
  const hidden = c.classList.toggle('collapsed');
  setToggle(document.getElementById('hdrtoggle'), 'Controls', hidden);
  localStorage.setItem('hdrcollapsed', hidden ? '1' : '0');
}
function toggleSelbar(){
  const c = document.getElementById('selbarctl'); if(!c) return;
  const hidden = c.classList.toggle('collapsed');
  setToggle(document.querySelector('.selbar-toggle'), 'Options', hidden);
  localStorage.setItem('selbarcollapsed', hidden ? '1' : '0');
}
(function(){
  const hc = document.getElementById('hdrctl');
  if(hc){
    if(localStorage.getItem('hdrcollapsed') === '1') hc.classList.add('collapsed');
    setToggle(document.getElementById('hdrtoggle'), 'Controls', hc.classList.contains('collapsed'));
  }
  const sc = document.getElementById('selbarctl');
  if(sc){
    if(localStorage.getItem('selbarcollapsed') === '1') sc.classList.add('collapsed');
    setToggle(document.querySelector('.selbar-toggle'), 'Options', sc.classList.contains('collapsed'));
  }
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
        matte = (i.get("matte_id") or "").replace("_", " ") or "no border"
        cards.append(CARD.format(
            cur="cur" if is_cur else "",
            thumb=url_for("thumb", cid=cid),
            cid=cid,
            matte=matte,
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
    # Default matte for new uploads (the UI remembers the last choice).
    mtype = request.form.get("matte", "none")
    mcolor = request.form.get("mattecolor", "")
    if mtype in MATTE_TYPES and mtype != "none":
        matte_id = f"{mtype}_{mcolor}" if mcolor in MATTE_COLORS else mtype
    else:
        matte_id = "none"
    # Default photo filter (the UI remembers the last choice). upload() can't
    # take a filter, so apply it to the new image right after.
    filt = request.form.get("filter", "None")
    with tv_lock:
        a = art()
        new_cid = a.upload(data, file_type=ftype, matte=matte_id,
                           portrait_matte=matte_id)
        if new_cid and filt in PHOTO_FILTERS and filt != "None":
            try:
                a._send_art_request(
                    {"request": "set_photo_filter", "content_id": new_cid,
                     "filter_id": filt}, wait_for_event=None)
            except Exception as e:
                print(f"[upload] filter {filt} failed for {new_cid}: {e}",
                      flush=True)
    # Warm the new thumbnail into the cache now, so when the page reloads it
    # loads instantly instead of being fetched from the TV one-at-a-time.
    if new_cid:
        try:
            thumb_bytes(new_cid)
        except Exception as e:
            print(f"[upload] thumb warm failed for {new_cid}: {e}", flush=True)
    if request.form.get("ajax") == "1":
        return ("", 204)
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


# --- Art Mode display settings -------------------------------------------
# request name for each setting item; most are "set_<item>" but art mode differs
ART_SET_REQUEST = {
    "brightness": "set_brightness",
    "color_temperature": "set_color_temperature",
    "motion_sensitivity": "set_motion_sensitivity",
    "motion_timer": "set_motion_timer",
    "brightness_sensor_setting": "set_brightness_sensor_setting",
    "artmode": "set_artmode_status",
}
MATTE_TYPES = ["none", "modernthin", "modern", "modernwide", "flexible",
               "shadowbox", "panoramic", "triptych", "mix", "squares"]
MATTE_COLORS = ["black", "neutral", "antique", "warm", "polar", "sand",
                "seafoam", "sage", "burgandy", "navy", "apricot", "byzantine",
                "lavender", "redorange"]
PHOTO_FILTERS = ["None", "Aqua", "ArtDeco", "Ink", "Wash", "Pastel", "Feuve"]


def _fire(req, **params):
    """Send one art request fire-and-forget (no ack on this firmware)."""
    with tv_lock:
        art()._send_art_request({"request": req, **params}, wait_for_event=None)


def _fire_each(req, ids, **params):
    """Send the same request for each content_id over one connection."""
    with tv_lock:
        a = art()
        for cid in ids:
            a._send_art_request({"request": req, "content_id": cid, **params},
                                wait_for_event=None)


def read_artmode_settings():
    """Current Art Mode settings as {item: {value,min,max,...}} (reads work)."""
    with tv_lock:
        raw = art().get_artmode_settings()
    items = raw.get("data") if isinstance(raw, dict) else raw
    if isinstance(items, str):
        items = json.loads(items)
    return {it.get("item"): it for it in (items or [])}


@app.route("/settings_data")
def settings_data():
    out = {}
    try:
        s = read_artmode_settings()
        for k in ("brightness", "color_temperature", "motion_sensitivity",
                  "motion_timer", "brightness_sensor_setting"):
            out[k] = (s.get(k) or {}).get("value")
    except Exception as e:
        print(f"[settings] read failed: {e}", flush=True)
    try:
        with tv_lock:
            out["artmode"] = art().get_artmode()
    except Exception:
        out["artmode"] = None
    return out


@app.route("/artset", methods=["POST"])
def artset():
    item = request.form.get("item", "")
    value = request.form.get("value", "")
    req = ART_SET_REQUEST.get(item)
    if not req:
        abort(400)
    try:
        _fire(req, value=str(value))
    except Exception as e:
        print(f"[artset] {item} failed: {e}", flush=True)
    return ("", 204)


def _valid_matte(matte_id):
    """Accept 'none', a bare type, or 'type_color'."""
    if matte_id == "none" or matte_id in MATTE_TYPES:
        return True
    parts = matte_id.rsplit("_", 1)
    return (len(parts) == 2 and parts[0] in MATTE_TYPES
            and parts[1] in MATTE_COLORS)


@app.route("/matte", methods=["POST"])
def matte():
    ids = [x for x in request.form.get("ids", "").split(",") if x]
    matte_id = request.form.get("matte_id", "none")
    if not _valid_matte(matte_id):
        abort(400)
    if ids:
        try:
            _fire_each("change_matte", ids, matte_id=matte_id)
        except Exception as e:
            print(f"[matte] failed: {e}", flush=True)
    return ("", 204)


@app.route("/filter", methods=["POST"])
def photo_filter():
    ids = [x for x in request.form.get("ids", "").split(",") if x]
    filter_id = request.form.get("filter_id", "None")
    if filter_id not in PHOTO_FILTERS:
        abort(400)
    if ids:
        try:
            _fire_each("set_photo_filter", ids, filter_id=filter_id)
        except Exception as e:
            print(f"[filter] failed: {e}", flush=True)
    return ("", 204)


@app.route("/favorite", methods=["POST"])
def favorite():
    cid = request.form.get("id", "")
    status = "on" if request.form.get("status", "on") == "on" else "off"
    if cid:
        try:
            _fire("change_favorite", content_id=cid, status=status)
        except Exception as e:
            print(f"[favorite] failed: {e}", flush=True)
    return ("", 204)


# ============================================================================
# JSON control API  — simple, stable endpoints for Homepage buttons, Home
# Assistant REST commands, and (later) a voice assistant. Every endpoint takes
# GET or POST (so a Homepage link and an HA rest_command both work) and returns
# JSON {"ok": true, ...}. These wrap the same TV calls the web UI uses.
# ============================================================================

def _ok(**kw):
    kw.setdefault("ok", True)
    return kw


def _err(msg, code=400):
    return ({"ok": False, "error": msg}, code)


def user_images():
    """(ordered list of the user's image ids, current content_id) — newest first."""
    with tv_lock:
        a = art()
        items = a.available()
        current = a.get_current().get("content_id", "")
    seen, ids = set(), []
    for i in items:
        cid = i.get("content_id")
        if cid and cid not in seen and cid.startswith(USER_PREFIX):
            seen.add(cid)
            ids.append((cid, i.get("image_date", "")))
    # Sort by date, then content_id, so the order is STABLE across calls
    # (many images share a date, and available() returns them in a varying
    # order) — otherwise next/previous wouldn't be reversible.
    ids.sort(key=lambda t: (t[1], t[0]), reverse=True)
    return [c for c, _ in ids], current


def _select(cid):
    with tv_lock:
        art().select_image(cid, show=True)


# ---- navigation ----------------------------------------------------------
@app.route("/api")
def api_index():
    """List the available control endpoints (handy for setup)."""
    eps = sorted({str(r) for r in app.url_map.iter_rules()
                  if str(r).startswith("/api")})
    return _ok(endpoints=eps)


@app.route("/api/current")
def api_current():
    _, current = user_images()
    return _ok(content_id=current)


@app.route("/api/list")
def api_list():
    ids, current = user_images()
    return _ok(current=current, count=len(ids), ids=ids)


def _step(delta):
    ids, current = user_images()
    if not ids:
        return None
    idx = (ids.index(current) + delta) % len(ids) if current in ids else 0
    _select(ids[idx])
    return ids[idx]


@app.route("/api/next", methods=["GET", "POST"])
def api_next():
    cid = _step(1)
    return _ok(content_id=cid) if cid else _err("no images", 404)


@app.route("/api/previous", methods=["GET", "POST"])
def api_previous():
    cid = _step(-1)
    return _ok(content_id=cid) if cid else _err("no images", 404)


@app.route("/api/show/<cid>", methods=["GET", "POST"])
def api_show(cid):
    try:
        _select(cid)
    except Exception as e:
        return _err(str(e), 500)
    return _ok(content_id=cid)


# ---- power / art mode ----------------------------------------------------
_TV_MAC = None


def tv_mac():
    """The TV's MAC for Wake-on-LAN. Read once while the TV is reachable, or
    set FRAME_TV_MAC to make power-on work even after a server restart."""
    global _TV_MAC
    if _TV_MAC is None:
        mac = os.environ.get("FRAME_TV_MAC", "")
        if not mac:
            try:
                info = get_tv(HOST, timeout=5).rest_device_info()
                dev = info.get("device", {}) if isinstance(info, dict) else {}
                mac = dev.get("wifiMac") or dev.get("mac") or ""
            except Exception as e:
                print(f"[power] could not read MAC: {e}", flush=True)
        _TV_MAC = mac or ""
    return _TV_MAC


def _wol(mac):
    """Send a Wake-on-LAN magic packet to mac, e.g. 'AA:BB:CC:DD:EE:FF'."""
    clean = mac.replace(":", "").replace("-", "").strip()
    if len(clean) != 12:
        return False
    packet = b"\xff" * 6 + bytes.fromhex(clean) * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(packet, ("255.255.255.255", 9))
    finally:
        s.close()
    return True


@app.route("/api/power/on", methods=["GET", "POST"])
def api_power_on():
    mac = tv_mac()
    woke = _wol(mac) if mac else False
    # best-effort, short timeout so a still-booting TV can't hang the app
    artmode = False
    try:
        time.sleep(2)
        with tv_lock:
            get_tv(HOST, timeout=5).art()._send_art_request(
                {"request": "set_artmode_status", "value": "on"},
                wait_for_event=None)
        artmode = True
    except Exception as e:
        print(f"[power] art-mode request failed (TV may still be waking): {e}",
              flush=True)
    return _ok(wol_sent=woke, mac=mac or None, artmode_requested=artmode)


@app.route("/api/artmode", methods=["GET", "POST"])
def api_artmode():
    on = request.values.get("on", "1") != "0"
    try:
        _fire("set_artmode_status", value="on" if on else "off")
    except Exception as e:
        return _err(str(e), 500)
    return _ok(artmode=on)


# ---- rotation / play random ---------------------------------------------
@app.route("/api/rotation", methods=["GET", "POST"])
def api_rotation():
    interval = request.values.get("interval",
                                  request.values.get("duration", "off"))
    if interval not in ROTATION_MINUTES:
        return _err("interval must be one of " + ", ".join(ROTATION_MINUTES))
    shuffle = request.values.get("shuffle", "1") != "0"
    send_rotation(ROTATION_MINUTES[interval], shuffle)
    return _ok(interval=interval, shuffle=shuffle)


@app.route("/api/random", methods=["GET", "POST"])
def api_random():
    on = request.values.get("on", "1") != "0"
    if not on:
        send_rotation(0, False)
        return _ok(random=False)
    interval = request.values.get("interval", "3m")
    send_rotation(ROTATION_MINUTES.get(interval) or 3, True)
    return _ok(random=True, interval=interval)


# ---- display settings ----------------------------------------------------
def _api_set(item, value):
    req = ART_SET_REQUEST.get(item)
    if not req or value is None:
        return _err("bad item or value")
    try:
        _fire(req, value=str(value))
    except Exception as e:
        return _err(str(e), 500)
    return _ok(item=item, value=value)


@app.route("/api/brightness", methods=["GET", "POST"])
def api_brightness():
    return _api_set("brightness", request.values.get("value"))


@app.route("/api/warmth", methods=["GET", "POST"])
def api_warmth():
    return _api_set("color_temperature", request.values.get("value"))


@app.route("/api/setting", methods=["GET", "POST"])
def api_setting():
    return _api_set(request.values.get("item", ""), request.values.get("value"))


@app.route("/api/settings")
def api_settings():
    return settings_data()


# ---- matte / filter (default to the image currently on screen) -----------
def _target_id():
    cid = request.values.get("id")
    if cid:
        return cid
    _, current = user_images()
    return current


@app.route("/api/matte", methods=["GET", "POST"])
def api_matte():
    mtype = request.values.get("type", "")
    mcolor = request.values.get("color", "")
    if mtype == "none":
        matte_id = "none"
    elif mtype in MATTE_TYPES:
        matte_id = f"{mtype}_{mcolor}" if mcolor in MATTE_COLORS else mtype
    else:
        return _err("type must be one of " + ", ".join(MATTE_TYPES))
    cid = _target_id()
    if not cid:
        return _err("no image on screen", 404)
    try:
        _fire_each("change_matte", [cid], matte_id=matte_id)
    except Exception as e:
        return _err(str(e), 500)
    return _ok(id=cid, matte=matte_id)


@app.route("/api/filter", methods=["GET", "POST"])
def api_filter():
    filt = request.values.get("filter", "")
    if filt not in PHOTO_FILTERS:
        return _err("filter must be one of " + ", ".join(PHOTO_FILTERS))
    cid = _target_id()
    if not cid:
        return _err("no image on screen", 404)
    try:
        _fire_each("set_photo_filter", [cid], filter_id=filt)
    except Exception as e:
        return _err(str(e), 500)
    return _ok(id=cid, filter=filt)


# ============================================================================
# Alexa voice endpoint — a single /alexa webhook for a custom Alexa skill.
# Amazon POSTs a signed JSON request here; we verify it really came from Alexa,
# map the intent to the same TV calls the web UI and /api use, and reply with
# spoken text. Reached from Amazon's cloud over a public HTTPS tunnel.
# ============================================================================

def _speak(text, end=True):
    return {"version": "1.0",
            "response": {"outputSpeech": {"type": "PlainText", "text": text},
                         "shouldEndSession": end}}


def _slot(intent, name):
    """The resolved (canonical) value of a slot, or its raw spoken value.

    The interaction model's custom slot types map spoken synonyms onto canonical
    names that match our internal keys (e.g. "modern thin" -> "modernthin"), so
    we prefer the resolution when Alexa matched one."""
    slot = (intent.get("slots") or {}).get(name) or {}
    for auth in (slot.get("resolutions", {})
                 .get("resolutionsPerAuthority", []) or []):
        if auth.get("status", {}).get("code") == "ER_SUCCESS_MATCH":
            vals = auth.get("values") or []
            if vals:
                return vals[0]["value"]["name"]
    return slot.get("value")


_SPOKEN_INTERVAL = {"3m": "3 minutes", "15m": "15 minutes", "1h": "hour",
                    "12h": "12 hours", "1d": "day", "7d": "week"}


def _i_next(intent):
    return _speak("Showing the next piece." if _step(1) else "No art to show.")


def _i_previous(intent):
    return _speak("Showing the previous piece." if _step(-1)
                  else "No art to show.")


def _i_power_on(intent):
    mac = tv_mac()
    if mac:
        _wol(mac)
    try:
        time.sleep(2)
        _fire("set_artmode_status", value="on")
    except Exception as e:  # noqa: BLE001  (TV may still be waking)
        print(f"[alexa] power-on art mode: {e}", flush=True)
    return _speak("Turning on the frame and switching to art mode.")


def _i_artmode_off(intent):
    _fire("set_artmode_status", value="off")
    return _speak("Turning art mode off.")


def _i_play_random(intent):
    interval = _slot(intent, "Duration")
    if interval not in ROTATION_MINUTES or interval == "off":
        interval = "3m"
    send_rotation(ROTATION_MINUTES[interval], True)
    return _speak(f"Shuffling your art every {_SPOKEN_INTERVAL[interval]}.")


def _i_stop_rotation(intent):
    send_rotation(0, False)
    return _speak("Stopped rotating. Holding on the current piece.")


def _i_set_rotation(intent):
    interval = _slot(intent, "Duration")
    if interval not in ROTATION_MINUTES or interval == "off":
        return _speak("Say a time like 15 minutes, 1 hour, or 1 day.")
    send_rotation(ROTATION_MINUTES[interval], False)
    return _speak(f"Changing your art every {_SPOKEN_INTERVAL[interval]}.")


def _i_level(intent, item, label):
    raw = _slot(intent, "Level")
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        return _speak(f"Say a number for the {label}.")
    value = max(0, min(10, value))  # the Frame's scale for these is 0 to 10
    res = _api_set(item, value)
    ok = isinstance(res, dict) and res.get("ok")
    return _speak(f"{label.capitalize()} set to {value}." if ok
                  else f"Sorry, I couldn't set the {label}.")


def _i_brightness(intent):
    return _i_level(intent, "brightness", "brightness")


def _i_warmth(intent):
    return _i_level(intent, "color_temperature", "warmth")


def _i_matte(intent):
    mtype = _slot(intent, "MatteType")
    mcolor = _slot(intent, "MatteColor")
    if not mtype or mtype == "none":
        matte_id = "none"
    elif mtype in MATTE_TYPES:
        matte_id = f"{mtype}_{mcolor}" if mcolor in MATTE_COLORS else mtype
    else:
        return _speak("I didn't catch the matte style.")
    _, current = user_images()
    if not current:
        return _speak("There's no image on screen to change.")
    _fire_each("change_matte", [current], matte_id=matte_id)
    return _speak("Removed the matte." if matte_id == "none"
                  else "Updated the matte.")


def _i_filter(intent):
    filt = _slot(intent, "Filter") or "None"
    if filt not in PHOTO_FILTERS:
        return _speak("I didn't catch the filter.")
    _, current = user_images()
    if not current:
        return _speak("There's no image on screen to change.")
    _fire_each("set_photo_filter", [current], filter_id=filt)
    return _speak("Removed the filter." if filt == "None"
                  else "Updated the filter.")


_HELP = ("You can say: next, or previous; turn on the frame; play random every "
         "fifteen minutes, or stop shuffling; set brightness to five; set the "
         "matte to modern thin; or set the filter to ink.")


def _i_help(intent):
    return _speak(_HELP, end=False)


def _i_stop(intent):
    return _speak("Okay.")


def _i_unknown(intent):
    return _speak("I can show the next or previous piece, turn on the frame, "
                  "shuffle your art, or change brightness, warmth, matte, and "
                  "filter. Say help for examples.")


_ALEXA_INTENTS = {
    "NextArtIntent": _i_next,
    "AMAZON.NextIntent": _i_next,
    "PreviousArtIntent": _i_previous,
    "AMAZON.PreviousIntent": _i_previous,
    "PowerOnIntent": _i_power_on,
    "ArtModeOffIntent": _i_artmode_off,
    "PlayRandomIntent": _i_play_random,
    "StopRotationIntent": _i_stop_rotation,
    "SetRotationIntent": _i_set_rotation,
    "SetBrightnessIntent": _i_brightness,
    "SetWarmthIntent": _i_warmth,
    "SetMatteIntent": _i_matte,
    "SetFilterIntent": _i_filter,
    "AMAZON.HelpIntent": _i_help,
    "AMAZON.StopIntent": _i_stop,
    "AMAZON.CancelIntent": _i_stop,
    "AMAZON.NavigateHomeIntent": _i_stop,
    "AMAZON.FallbackIntent": _i_unknown,
}


def alexa_dispatch(event):
    """Turn a parsed Alexa request into a response dict (no verification here)."""
    req = event.get("request") or {}
    rtype = req.get("type")
    if rtype == "LaunchRequest":
        return _speak("Frame art is ready. " + _HELP, end=False)
    if rtype == "SessionEndedRequest":
        return _speak("", end=True)
    if rtype != "IntentRequest":
        return _i_unknown({})
    intent = req.get("intent") or {}
    handler = _ALEXA_INTENTS.get(intent.get("name"), _i_unknown)
    try:
        return handler(intent)
    except Exception as e:  # noqa: BLE001
        print(f"[alexa] intent {intent.get('name')} failed: {e}", flush=True)
        return _speak("Sorry, something went wrong talking to the frame.")


def _alexa_app_id(event):
    sess = (event.get("session") or {}).get("application") or {}
    ctx = ((event.get("context") or {}).get("System") or {}).get("application") \
        or {}
    return sess.get("applicationId") or ctx.get("applicationId")


@app.route("/alexa", methods=["POST"])
def alexa():
    import alexa_verify  # lazy: only the voice endpoint needs `cryptography`
    raw = request.get_data()
    print(f"[alexa] POST received ({len(raw)} bytes)", flush=True)
    try:
        alexa_verify.verify(request.headers, raw)
        event = request.get_json(force=True, silent=True) or {}
        alexa_verify.check_timestamp((event.get("request") or {}).get("timestamp"))
    except alexa_verify.AlexaVerifyError as e:
        print(f"[alexa] rejected: {e}", flush=True)
        abort(400)
    if ALEXA_SKILL_ID and _alexa_app_id(event) != ALEXA_SKILL_ID:
        print("[alexa] rejected: wrong applicationId", flush=True)
        abort(400)
    req = event.get("request") or {}
    label = (req.get("intent") or {}).get("name") or req.get("type")
    print(f"[alexa] verified; handling {label}", flush=True)
    return jsonify(alexa_dispatch(event))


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
    # Prefer waitress (a real WSGI server) over Flask's dev server, since the
    # /alexa endpoint is reached from the public internet. Set GALLERY_DEV=1 to
    # force the dev server (e.g. for local debugging).
    serve = None
    if os.environ.get("GALLERY_DEV", "0") != "1":
        try:
            from waitress import serve
        except ImportError:
            print("[server] waitress not installed; using Flask dev server",
                  flush=True)
    if serve:
        serve(app, host=bind, port=port, threads=8)
    else:
        app.run(host=bind, port=port, threaded=True)
