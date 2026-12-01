import argparse
import zipfile
from pathlib import Path


def files(source, members):
    for member in members:
        root = source / member
        if not root.exists():
            raise FileNotFoundError(root)
        if root.is_file():
            yield root
        else:
            for path in sorted(root.rglob('*')):
                if path.is_file() and path.suffix not in {'.pyc', '.pyo'} and '__pycache__' not in path.parts:
                    yield path


parser = argparse.ArgumentParser()
parser.add_argument('stage', choices=['static', 'release'])
parser.add_argument('folder', type=Path)
parser.add_argument('archive', type=Path)
parser.add_argument('--compact', action='store_true', help='Exclude the optional JDownloader and Java archives')
parser.add_argument('--add-hoster', action='store_true', help='Add the optional archives to a copy of a compact static ZIP')
opts = parser.parse_args()
hoster = ['components/jd-engine.zip', 'components/temurin-jre.zip']
members = ['components', 'runtime', 'pyload-runtime'] if opts.stage == 'static' else ['app', 'features', 'Ghost-Downloader-3.py', 'anchorload_start.py', 'AnchorLoad.exe', 'LICENSE', 'versions.json']
if opts.stage == 'release':
    if opts.add_hoster:
        members += hoster
    members += [extra.name for extra in opts.folder.glob('*.txt')]
    members += [extra.name for extra in opts.folder.glob('*.md')]

with zipfile.ZipFile(opts.archive, 'w' if opts.stage == 'static' else 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
    for path in files(opts.folder, members):
        if opts.compact and path.relative_to(opts.folder).as_posix() in hoster:
            continue
        compression = zipfile.ZIP_STORED if path.suffix.lower() in {'.zip', '.jar', '.jpg', '.png', '.webp', '.crx'} else zipfile.ZIP_DEFLATED
        archive.write(path, 'AnchorLoad/' + path.relative_to(opts.folder).as_posix(), compress_type=compression)
    print('Archive entries', len(archive.infolist()), flush=True)
if opts.stage == 'release':
    with zipfile.ZipFile(opts.archive) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        assert archive.testzip() is None
        assert all(('AnchorLoad/' + name in names) == (not opts.compact) for name in hoster)
        assert all('AnchorLoad/' + name in names for name in (
            'AnchorLoad.exe', 'pyload-runtime/python.exe', 'runtime/pythonw.exe', 'app/hafen/jdbridge.py',
            'app/hafen/providers.py', 'app/hafen/AnchorLoadQueue.jar', 'app/hafen/task_tracking.py',
            'app/hafen/package_store.py', 'app/hafen/package_view.py', 'app/hafen/hoster_queue_view.py',
            'features/mirror_pack/manifest.toml',
        ))
        print('ZIP contents, CRC, duplicate names verified')
