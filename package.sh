#!/bin/sh
# Build from an explicit list. Never include a user's recordings, models or credentials.
set -eu
cd "$(dirname "$0")"
python3 -B build.py
stage=$(mktemp -d "$PWD/build/dist.XXXXXXXX")
app="$stage/Aanitalkoot"
mkdir "$app"
touch "$app/.aanitalkoot-package"
# Keep the package marker out of source checkouts. The Unix uninstaller checks it.
cp TIETOSUOJA.md README.md LICENSE THIRD_PARTY.md aanitalkoot.sh \
  browser_login.py dashboard.py resources_local.py contributor.pyw check_gpu.py \
  client.py desktop.py device.py amd_setup.py install.py session.py synthesis.py totals.py \
  launcher.py updates.py update_panel.py uninstall.py worker.py "$app/"
chmod +x "$app/aanitalkoot.sh"
(
  cd "$stage"
  # Snapshot the Linux tree before adding Finder launchers for macOS.
  COPYFILE_DISABLE=1 tar -czf Aanitalkoot-Linux-x86_64.tar.gz Aanitalkoot
  for entry in Asenna:install Testaa:test Kaynnista:start Poista:uninstall; do
    file="Aanitalkoot/${entry%:*}.command"
    printf '%s\n' '#!/bin/sh' 'cd "$(dirname "$0")" || exit 1' "exec sh aanitalkoot.sh ${entry#*:}" > "$file"
    chmod +x "$file"
  done
  zip -qXr Aanitalkoot-macOS-arm64.zip Aanitalkoot
)
src="$stage/rhm-voice-contributor"
mkdir "$src"
# Only the source archive needs developer tools, test modules and platform scripts.
cp "$app"/*.py "$app"/*.pyw "$app"/*.md "$app"/LICENSE \
  CONTRIBUTING.md pyproject.toml aanitalkoot.sh package.sh .gitignore build.py \
  setup.nsi voice.ico voice.svg windows.py tray.py Start.cmd Install.cmd Test.cmd \
  sign_release.py test_batch_model.py test_updates.py test_client.py test_private_retake.py test_device.py test_desktop.py test_resources.py test_uninstall.py "$src/"
(
  cd "$stage"
  zip -qXr rhm-voice-contributor-source.zip rhm-voice-contributor
  cp ../Aanitalkoot-Setup.exe .
  shasum -a 256 Aanitalkoot-Setup.exe Aanitalkoot-macOS-arm64.zip Aanitalkoot-Linux-x86_64.tar.gz rhm-voice-contributor-source.zip > Aanitalkoot-SHA256SUMS.txt
)
mkdir -p downloads
cp "$stage"/*.zip "$stage"/*.tar.gz "$stage"/*.exe "$stage"/*.txt downloads/
