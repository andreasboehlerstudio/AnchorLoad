"""Package only the upstream DLC decoder and its license."""

import argparse
import ast
from hashlib import sha256
from pathlib import Path
from tarfile import open as openTar


VERSION = "pyload_ng-0.5.0b3.dev102"
SHA256 = "023cc58c31bf1a69db36c3777aafe04c340b5e554968b51ea82a829dfd481055"
HEADER = """# Derived from pyLoad-ng 0.5.0b3.dev102 (see SOURCE-DLC.py and PYLOAD-LICENSE.md).
# The upstream decrypter classes are copied unchanged. The service adapter is
# provided by AnchorLoad's isolated helper rather than pyLoad's plugin manager.
import base64
import re
import defusedxml.minidom
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def to_str(value):
    return value.decode("utf-8")


"""


def build(archive, target):
    if sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"{archive.name} does not match the pinned pyLoad release")

    with openTar(archive, "r:gz") as source:
        with source.extractfile(f"{VERSION}/src/pyload/plugins/containers/DLC.py") as file:
            original = file.read().decode("utf-8")
        with source.extractfile(f"{VERSION}/LICENSE.md") as file:
            licenseText = file.read()
    classes = [ast.get_source_segment(original, node) for node in ast.parse(original).body
               if isinstance(node, ast.ClassDef) and node.name in {"BadDLC", "DLCDecrypter"}]
    if len(classes) != 2:
        raise ValueError("The pinned pyLoad archive does not contain its DLC classes")
    target.mkdir(parents=True, exist_ok=True)
    (target / "anchorload_dlc_decoder.py").write_text(HEADER + "\n\n\n".join(classes) + "\n", encoding="utf-8")
    (target / "SOURCE-DLC.py").write_text(original, encoding="utf-8")
    (target / "PYLOAD-LICENSE.md").write_bytes(licenseText)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    build(args.archive, args.target)
