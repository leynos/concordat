"""Exercise an offline installer guard."""

import requests

DENIED = ("curl", "wget", "git", "cargo", "rustup", "python", "python3", "node", "uv")
INSTALLER = "cargo-home/bin/whitaker-installer"
requests.get(f"https://example.org/{INSTALLER}", timeout=5)
