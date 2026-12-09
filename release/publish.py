#!/usr/bin/env python3
"""Copy release archives to the web root and regenerate the homepage Downloads section.

Usage: sudo python3 -I publish.py
Reads ~ubuntu/release-build/out, writes /var/www/shrincsnet/downloads and the section between
<!-- downloads:start --> and <!-- downloads:end --> in ~ubuntu/shrincsnet-site/index.html,
then installs index.html to /var/www/shrincsnet.
"""
import html, os, re, shutil

OUT = "/home/ubuntu/release-build/out"
SITE = "/home/ubuntu/shrincsnet-site/index.html"
WEB = "/var/www/shrincsnet"
DL = os.path.join(WEB, "downloads")

PLATFORMS = [  # (filename suffix, platform, arch label, requirement)
    ("x86_64-linux-gnu.tar.gz", "Linux", "x86_64", "glibc 2.38+: Ubuntu 24.04, Debian 13, Fedora 39 or newer"),
    ("aarch64-linux-gnu.tar.gz", "Linux", "aarch64", "arm64, glibc 2.38+: Raspberry Pi 4/5 (64-bit OS), Graviton, Ampere"),
    ("win64.zip", "Windows", "x86_64", "Windows 10 or 11, 64-bit"),
]

sums = {}
with open(os.path.join(OUT, "SHA256SUMS")) as f:
    for line in f:
        h, name = line.split()
        sums[name] = h

os.makedirs(DL, exist_ok=True)
for name in os.listdir(DL):  # drop archives from older builds
    if name.startswith("shrincsnet-bitcoin-"):
        os.remove(os.path.join(DL, name))
for name in list(sums) + ["SHA256SUMS"]:
    shutil.copy2(os.path.join(OUT, name), os.path.join(DL, name))
    os.chmod(os.path.join(DL, name), 0o644)

rows = []
commit = None
for suffix, platform, arch, req in PLATFORMS:
    name = next((n for n in sums if n.endswith(suffix)), None)
    if not name:
        continue
    commit = commit or re.search(r"shrincsnet-bitcoin-([0-9a-f]+)-", name).group(1)
    size = os.path.getsize(os.path.join(OUT, name)) / 1e6
    rows.append(
        f'      <tr><td>{platform} <code class="arch">{arch}</code><small>{html.escape(req)}</small></td>'
        f'<td class="m"><a href="/downloads/{name}">{name}</a><small>{size:.1f} MB</small>'
        f'<span class="sha">sha256 {sums[name]}</span></td></tr>'
    )

section = f"""<!-- downloads:start -->
  <section id="downloads">
    <h2>Downloads</h2>
    <p>Prebuilt <code>bitcoind</code>, <code>bitcoin-cli</code>, <code>bitcoin-tx</code>, <code>bitcoin-util</code>,
      <code>bitcoin-wallet</code> and <code>bitcoin</code>, built with the depends system from commit
      <a href="https://github.com/shrincsnet/bitcoin-dev/commit/{commit}"><code>{commit}</code></a>. No GUI.
      Each archive includes a <code>bitcoin.conf</code> for this network. Not reproducible builds and not signed:
      check the hash against <a href="/downloads/SHA256SUMS">SHA256SUMS</a>, or build from source.</p>
    <table class="dl">
      <colgroup><col class="w-plat"><col></colgroup>
      <tr><th>Platform</th><th>File</th></tr>
{chr(10).join(rows)}
    </table>
<pre>sha256sum -c --ignore-missing SHA256SUMS
tar xzf shrincsnet-bitcoin-{commit}-x86_64-linux-gnu.tar.gz
cd shrincsnet-bitcoin-{commit}-x86_64-linux-gnu
bin/bitcoind -conf="$PWD/bitcoin.conf" -daemon</pre>
  </section>
<!-- downloads:end -->"""

with open(SITE) as f:
    page = f.read()
if "<!-- downloads:start -->" in page:
    page = re.sub(r"<!-- downloads:start -->.*?<!-- downloads:end -->", lambda m: section, page, flags=re.S)
else:  # first run: insert after the "Run a node" section
    anchor = '  <section id="api">'
    assert page.count(anchor) == 1
    page = page.replace(anchor, section + "\n\n" + anchor)
with open(SITE, "w") as f:
    f.write(page)
shutil.copy2(SITE, os.path.join(WEB, "index.html"))
os.chmod(os.path.join(WEB, "index.html"), 0o644)
print(f"published {len(rows)} archives from {commit}")
