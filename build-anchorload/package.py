"""Assemble the relocatable Windows x64 AnchorLoad folder from a frozen uv environment."""

import argparse
import os
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile


HERE = Path(__file__).resolve().parent
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.git', '.gitkeep')
APP_IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.git', '.gitkeep', '*.ts', '*.qrc')
STDLIB_OMIT = {'__pycache__', 'site-packages', 'idlelib', 'test', 'tests', 'ensurepip'}
STDLIB_FOLDERS_ON_DISK = {'tkinter', 'turtledemo', 'venv', 'zoneinfo'}


def copy_tree(source, target, ignore=IGNORE):
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore, copy_function=shutil.copy2)


def copy_qt(source, target):
    """Keep the Qt modules used by Ghost, and the DLL dependencies named in their PE files."""
    target.mkdir(parents=True, exist_ok=True)
    dlls = {file.name.lower(): file for file in source.glob('*.dll')}
    qt_modules = ('Core', 'Gui', 'Widgets', 'Network', 'Svg', 'SvgWidgets', 'Xml')
    files = [source / f'Qt{module}.pyd' for module in qt_modules]
    files += list(source.glob('*.py')) + list(source.glob('*.json'))
    # App media jobs use the FFmpeg tools in components/streaming.
    mediaDll = re.compile(r'^(?:avcodec|avformat|avutil|swresample|swscale)-\d+\.dll$')
    files += [file for name, file in dlls.items() if not name.startswith('qt6') and not mediaDll.fullmatch(name)]
    copy_tree(source / 'support', target / 'support')
    copy_tree(source / 'translations', target / 'translations',
              shutil.ignore_patterns('qtwebengine_locales', 'qtwebengine_*.qm', '__pycache__', '*.pyc'))
    for name in ('platforms', 'imageformats', 'iconengines', 'styles', 'tls', 'networkinformation'):
        files.extend((source / 'plugins' / name).glob('*.dll'))
    seen = set()
    while files:
        path = files.pop()
        if path in seen:
            continue
        seen.add(path)
        to_file = target / path.relative_to(source)
        to_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, to_file)
        if path.suffix.lower() not in ('.pyd', '.dll'):
            continue
        for ref in re.findall(rb'(?i)\bQt6[a-z0-9_]+\.dll\b', path.read_bytes()):
            dependency = dlls.get(ref.decode('ascii').lower())
            if dependency is not None and dependency not in seen:
                files.append(dependency)


def copy_stdlib(source, target):
    """Use CPython's Windows stdlib ZIP for import-heavy pure Python modules."""
    version = f"{sys.version_info.major}{sys.version_info.minor}"
    archived = set()
    with TemporaryDirectory(dir=target) as staging:
        bytecode = Path(staging) / 'module.pyc'
        with ZipFile(target / f'python{version}.zip', 'w', compression=ZIP_STORED) as archive:
            for path in sorted(source.rglob('*.py')):
                relative = path.relative_to(source)
                if STDLIB_OMIT.intersection(relative.parts) or relative.parts[0] in STDLIB_FOLDERS_ON_DISK:
                    continue
                py_compile.compile(str(path), str(bytecode), relative.as_posix(), doraise=True,
                                   invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                archive.write(bytecode, relative.with_suffix('.pyc').as_posix())
                archived.add(relative)

    def omit(folder, names):
        relative = Path(folder).relative_to(source)
        return {name for name in names if name in STDLIB_OMIT or name.endswith('.pyc') or relative / name in archived}

    copy_tree(source, target / 'Lib', omit)


def copy_runtime(python, venv, target):
    target.mkdir(parents=True, exist_ok=True)
    copy_tree(python / 'DLLs', target / 'DLLs')
    copy_stdlib(python / 'Lib', target)
    for pattern in ('*.dll', 'python.exe', 'pythonw.exe', 'LICENSE*'):
        for path in python.glob(pattern):
            shutil.copy2(path, target)
    source = venv / 'Lib' / 'site-packages'
    installed = target / 'Lib' / 'site-packages'
    ignore = shutil.ignore_patterns('PySide6', '_virtualenv*', '__pycache__', '*.pyc', '*.pyo', 'tests', 'test', '*.chm', '*.pyi')
    copy_tree(source, installed, ignore)
    copy_qt(source / 'PySide6', installed / 'PySide6')


def package_app(source, project, icon):
    project.mkdir(parents=True, exist_ok=True)
    for directory in ('app', 'features'):
        # Translations are loaded from resources.rcc. Keep the editable sources in the source release.
        copy_tree(source / directory, project / directory, APP_IGNORE)
    for name in ('Ghost-Downloader-3.py', 'LICENSE', 'versions.json'):
        shutil.copy2(source / name, project)
    for name in ('README.md', 'THIRD_PARTY.md', 'ANCHORLOAD.md'):
        if (source / name).is_file():
            shutil.copy2(source / name, project)
    shutil.copy2(HERE / 'anchorload_start.py', project)
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET' / 'Framework64' / 'v4.0.30319' / 'csc.exe'
    options = ['/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/reference:System.Windows.Forms.dll', f'/out:{project / "AnchorLoad.exe"}']
    if icon:
        options.append(f'/win32icon:{icon}')
    subprocess.run([compiler, *options, str(HERE / 'Launcher.cs')], check=True)
    python = project / 'runtime' / 'python.exe'
    if python.is_file():
        sitePackages = Path('runtime/Lib/site-packages')
        startupFolders = (Path('app'), Path('features'), *(sitePackages / package for package in (
            'qfluentwidgets', 'qframelesswindow', 'loguru',
        )))
        # Hash validation keeps the caches usable after extracting the ZIP with a different timestamp.
        subprocess.run([str(python.resolve()), '-E', '-s', '-m', 'compileall', '-q',
                        '--invalidation-mode', 'checked-hash',
                        *(str(folder) for folder in startupFolders if (project / folder).is_dir())],
                       cwd=project, check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--venv', type=Path)
    parser.add_argument('--dest', type=Path, required=True)
    parser.add_argument('--icon', type=Path)
    opts = parser.parse_args()
    if bool(opts.venv) != bool(opts.python):
        parser.error('--python and --venv must be provided together')
    if opts.python:
        copy_runtime(opts.python, opts.venv, opts.dest / 'runtime')
    package_app(opts.source, opts.dest, opts.icon)
