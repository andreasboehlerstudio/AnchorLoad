"""Package only pristine runtime resources after the official bootstrap completed."""
from pathlib import Path
import hashlib
import zipfile

root = Path(__file__).parent
source = root / "probe" / "engine"
included = (
    "JDownloader.jar", "Core.jar", "build.json", "license.txt", "license_german.txt",
    "jd", "java", "libs", "licenses", "extensions", "themes", "translations",
    "update/versioninfo",
)
with zipfile.ZipFile(root / "jd-engine.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=5) as bundle:
    for item in included:
        entry = source / item
        files = sorted(entry.rglob("*")) if entry.is_dir() else [entry]
        for path in files:
            if path.is_file():
                bundle.write(path, path.relative_to(source))
print(hashlib.sha256((root / "jd-engine.zip").read_bytes()).hexdigest())
