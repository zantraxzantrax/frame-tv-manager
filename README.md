# Frame TV Manager

Browse, display, upload, and delete the art on your **Samsung Frame TV** from
your PC over the local network — no Samsung mobile app required, no jailbreak.
It talks to the TV's own WebSocket Art API (via
[`samsungtvws`](https://pypi.org/project/samsungtvws/)).

It includes a **visual web gallery** (thumbnails of your whole collection, with
click-to-display, multi-select delete, and upload) and a **command-line tool**
for scripting.

> **Why this exists:** Samsung only lets you manage the Frame's art from the
> SmartThings phone app. This puts the same control on your computer — and works
> around a couple of real quirks in the 2024 firmware (see
> [Notes](#notes--known-quirks)).

<!-- Add a screenshot here once you've taken one, e.g.:
![Gallery](docs/screenshot.png) -->

## Features

- **Visual gallery** in your browser — thumbnail grid of everything on the TV.
- The piece currently on screen is highlighted.
- **Display** any piece with one click.
- **Multi-select**: tick images (or click them) and **delete** in bulk or
  **download** their thumbnails as a zip.
- **Upload** images, with optional **"Fit to 4K"** center-crop to 3840×2160.
- **CLI** for the same actions, for scripts and automation.
- **Auto-discovers** the TV on your network — no IP to hardcode.

## Requirements

- Python 3.9+
- A Samsung Frame TV on the same network, powered on (Art Mode counts).

## Install

```bash
git clone https://github.com/<you>/frame-tv-manager.git
cd frame-tv-manager
python -m venv venv
# Windows:
venv\Scripts\python -m pip install -r requirements.txt
# macOS/Linux:
venv/bin/python -m pip install -r requirements.txt
```

## First run — pair with the TV

Run the pairing check once. **An "Allow / Deny" popup appears on the TV screen**
— accept it with the remote. A token is saved to `token.txt` so it won't ask
again.

```bash
venv\Scripts\python connect.py      # Windows
venv/bin/python connect.py          # macOS/Linux
```

The TV's IP is found automatically and saved to `config.json`. To set it
manually instead, create `config.json` with `{"host": "192.168.1.50"}` or set
the `FRAME_TV_HOST` environment variable.

## Usage

### Visual gallery

```bash
venv\Scripts\python gallery.py      # then open http://127.0.0.1:5000
```

On Windows you can just double-click **`gallery.bat`** (it launches the server
and opens your browser). Thumbnails are cached in `cache/`, so only the first
viewing is slow. Keep the window open while using it; close it to stop.

### Command line

```bash
venv\Scripts\python frame.py <command>
```

(On Windows, **`frame.bat <command>`** is a shortcut.)

| Command | Does |
|---|---|
| `list` (`--all`) | List your uploads (add `--all` for Art Store items) |
| `current` | Show what's on screen now |
| `show <id>` | Display a piece (IDs look like `MY_F0518`) |
| `upload <file>` | Add a JPEG/PNG (`--matte none`, `--show` to display) |
| `delete <id> [id...]` | Remove pieces |
| `thumbs <dir> <id...>` | Save thumbnail(s) to a folder |
| `mattes` | List available mattes / photo filters |
| `artmode on\|off` | Toggle Art Mode |

## Run with Docker (headless server)

Run the gallery on an always-on box (home server, NAS, etc.) and reach it from
any browser on your network.

### Quick start with the prebuilt image (no build)

A multi-arch image (amd64/arm64) is published to GitHub Container Registry.
Create a `docker-compose.yml`:

```yaml
services:
  frame-tv-manager:
    image: ghcr.io/zantraxzantrax/frame-tv-manager:latest
    container_name: frame-tv-manager
    restart: unless-stopped
    ports:
      - "5000:5000"
    environment:
      - FRAME_TV_HOST=192.168.1.50   # your TV's IP
      - GALLERY_BIND=0.0.0.0
    volumes:
      - ./data:/data
```

```bash
docker compose up -d
```

Or as a one-liner:

```bash
docker run -d --name frame-tv-manager -p 5000:5000 \
  -e FRAME_TV_HOST=192.168.1.50 -e GALLERY_BIND=0.0.0.0 \
  -v "$(pwd)/data:/data" --restart unless-stopped \
  ghcr.io/zantraxzantrax/frame-tv-manager:latest
```

### Or build from source

1. Clone on the server and set your TV's IP:
   ```bash
   git clone https://github.com/zantraxzantrax/frame-tv-manager.git
   cd frame-tv-manager
   cp .env.example .env     # then edit .env: FRAME_TV_HOST=<your TV's IP>
   ```
2. Provide the pairing token — either copy an existing `token.txt` into `data/`,
   or let it pair on first run (the TV shows an **Allow** popup the first time
   you open the gallery; accept it with the remote within 30s):
   ```bash
   mkdir -p data
   # optional, skips re-pairing:  cp /path/to/token.txt data/
   ```
3. Build and start:
   ```bash
   docker compose up -d --build
   ```

The gallery is now at **http://&lt;server-ip&gt;:5000**. The token, TV config, and
thumbnail cache persist in `./data` across restarts.

**Networking:** in Docker's default bridge network, auto-discovery can't see
your LAN, so `FRAME_TV_HOST` must be set. On Linux you can instead uncomment
`network_mode: host` in `docker-compose.yml` to enable discovery and drop the
`FRAME_TV_HOST` requirement.

## Add to your dashboard

Point any dashboard tile at `http://<server-ip>:5000`. Example for
[gethomepage.dev](https://gethomepage.dev) (`services.yaml`):

```yaml
- Frame TV:
    icon: samsung-smartthings.png
    href: http://<server-ip>:5000
    description: Manage the Frame TV art collection
```

## Notes & known quirks

- **Thumbnails are 384×216.** That's all the API serves — there is **no
  full-resolution download**. The TV stores your originals but won't hand them
  back over the network. Keep your originals from wherever you made them.
- **2024 firmware (API 5.x)** hangs on the library's singular `get_thumbnail`;
  this project uses `get_thumbnail_list([...])`, which works.
- **Duplicate listings** — the TV lists an image once per group it belongs to,
  so the raw list has duplicates; the tool de-duplicates by content ID.
- **One gallery instance at a time.** Flask's dev server can stack multiple
  copies on the same port on Windows; just run one.

## License

MIT — see [LICENSE](LICENSE).
