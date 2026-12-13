"""Pair with the Frame TV and confirm the Art Mode API works.

First run pops an Allow/Deny dialog on the TV screen. Accept it with the
remote within ~30s; a token is saved to token.txt so it won't ask again.
"""
import os

from frame_config import TOKEN_FILE, get_art, resolve_host

host = resolve_host()
art = get_art(host)

print("Art Mode supported:", art.supported())
print("Art Mode currently on:", art.get_artmode())
print("API version:", art.get_api_version())

if os.path.exists(TOKEN_FILE):
    print(f"\nConnected. Pairing token saved to {TOKEN_FILE}.")
else:
    print("\nConnected. Your TV authorized this client without issuing a token,"
          " so no token file was written. This is normal on firmwares that"
          " trust clients on the local network; the app will keep working.")
