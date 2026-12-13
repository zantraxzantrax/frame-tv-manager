"""Pair with the Frame TV and confirm the Art Mode API works.

First run pops an Allow/Deny dialog on the TV screen. Accept it with the
remote within ~30s; a token is saved to token.txt so it won't ask again.
"""
from frame_config import get_art, resolve_host

host = resolve_host()
art = get_art(host)

print("Art Mode supported:", art.supported())
print("Art Mode currently on:", art.get_artmode())
print("API version:", art.get_api_version())
print("\nPaired OK. Token saved to token.txt.")
