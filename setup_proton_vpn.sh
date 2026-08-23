#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
#  Proton VPN CLI installer for Ubuntu/Debian
#  Uses Proton's official repository (verified checksum).
#  Run:  bash setup_proton_vpn.sh
#  You'll be asked for your sudo password once.
# ─────────────────────────────────────────────────────────────
set -euo pipefail

RELEASE_DEB="protonvpn-stable-release_1.0.8_all.deb"
RELEASE_URL="https://repo.protonvpn.com/debian/dists/stable/main/binary-all/${RELEASE_DEB}"
EXPECTED_SHA="0b14e71586b22e498eb20926c48c7b434b751149b1f2af9902ef1cfe6b03e180"

echo "==> Downloading Proton VPN repo package..."
wget -O "${RELEASE_DEB}" "${RELEASE_URL}"

echo "==> Verifying checksum..."
echo "${EXPECTED_SHA}  ${RELEASE_DEB}" | sha256sum --check -

echo "==> Installing Proton repository and updating apt..."
sudo dpkg -i "./${RELEASE_DEB}"
sudo apt update

echo "==> Installing Proton VPN CLI..."
sudo apt install -y proton-vpn-cli

echo ""
echo "✅  Proton VPN CLI installed!"
echo ""
echo "    Next steps (type these yourself, they're short):"
echo "      1. protonvpn login          # your free Proton account"
echo "      2. protonvpn connect -s     # pick a US server"
echo "      3. curl https://api.ipify.org   # should now show a US IP"
echo ""
