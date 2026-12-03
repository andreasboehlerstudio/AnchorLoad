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
                if path.is_file() and path.suffix != '.pyo':
                    yield path


def zipCompression(relative):
    if relative == Path('runtime/python313.zip'):
        # The stdlib ZIP is stored so Python can read it before zlib loads.
        return zipfile.ZIP_DEFLATED
    return zipfile.ZIP_STORED if relative.suffix.lower() in {'.zip', '.jar', '.jpg', '.png', '.webp', '.crx'} else zipfile.ZIP_DEFLATED


parser = argparse.ArgumentParser()
parser.add_argument('stage', choices=['static', 'release'])
parser.add_argument('folder', type=Path)
parser.add_argument('archive', type=Path)
parser.add_argument('--compact', action='store_true', help='Exclude the full edition components')
parser.add_argument('--add-full-components', action='store_true', help='Add the full edition components to a copy of a compact static ZIP')
opts = parser.parse_args()
fullComponents = ['components/jd-engine.zip', 'components/temurin-jre.zip', 'components/streaming']
streaming = [f'components/streaming/{name}' for name in (
    'ffmpeg/ffmpeg.exe', 'ffmpeg/ffprobe.exe', 'ffmpeg/VERSION', 'ffmpeg/LICENSE.txt',
    'ffmpeg/GPL-3.0.txt',
    'm3u8/N_m3u8DL-RE.exe', 'm3u8/LICENSE.txt',
)]
staticMembers = ['components', 'runtime']
decoder = 'components/dlc/anchorload_dlc_decoder.py'
if not (opts.folder / decoder).is_file():
    staticMembers.append('pyload-runtime')
    decoder = 'pyload-runtime/python.exe'
members = staticMembers if opts.stage == 'static' else ['app', 'features', 'Ghost-Downloader-3.py', 'anchorload_start.py', 'AnchorLoad.exe', 'LICENSE', 'versions.json']
if opts.stage == 'release':
    if opts.add_full_components:
        members += fullComponents
    members += [extra.name for extra in opts.folder.glob('*.txt')]
    members += [extra.name for extra in opts.folder.glob('*.md')]

with zipfile.ZipFile(opts.archive, 'w' if opts.stage == 'static' else 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
    for path in files(opts.folder, members):
        relative = path.relative_to(opts.folder)
        if opts.compact and any(relative.is_relative_to(component) for component in fullComponents):
            continue
        archive.write(path, 'AnchorLoad/' + relative.as_posix(), compress_type=zipCompression(relative))
    print('Archive entries', len(archive.infolist()), flush=True)
if opts.stage == 'release':
    with zipfile.ZipFile(opts.archive) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        assert archive.testzip() is None
        assert all(('AnchorLoad/' + name in names) == (not opts.compact) for name in (*fullComponents[:2], *streaming))
        assert all('AnchorLoad/' + name in names for name in (
            'AnchorLoad.exe', decoder, 'runtime/pythonw.exe', 'app/hafen/jdbridge.py',
            'app/hafen/providers.py', 'app/hafen/AnchorLoadQueue.jar', 'app/hafen/task_tracking.py',
            'app/hafen/package_store.py', 'app/hafen/package_view.py', 'app/hafen/hoster_queue_view.py',
            'features/mirror_pack/manifest.toml',
        ))
        print('ZIP contents, CRC, duplicate names verified')
