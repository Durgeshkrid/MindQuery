"""Package the static browser extension."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json

root=Path(__file__).resolve().parent
manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
files=["manifest.json","popup.html","popup.js","options.html","options.js","extension.css"]
files+=list(manifest["icons"].values())
for name in files:
    if not (root/name).is_file(): raise FileNotFoundError(name)
dist=root/"dist"
dist.mkdir(exist_ok=True)
output=dist/"querymind-extension.zip"
with ZipFile(output,"w",ZIP_DEFLATED) as archive:
    for name in files: archive.write(root/name,name)
print(output)
