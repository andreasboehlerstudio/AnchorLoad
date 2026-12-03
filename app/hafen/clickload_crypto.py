"""Decode the CNL2 AES payload in an isolated worker process."""
import sys
from pathlib import Path


def main():
    component = Path(__file__).resolve().parents[2] / "components" / "dlc"
    if component.is_dir():
        sys.path.insert(0, str(component))
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key = bytes.fromhex(sys.stdin.buffer.readline().decode("ascii"))
    decoder = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
    plaintext = decoder.update(sys.stdin.buffer.read()) + decoder.finalize()
    sys.stdout.buffer.write(plaintext)


if __name__ == "__main__":
    main()
