"""Decode the CNL2 AES payload in the bundled pyLoad Python runtime."""
import sys

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


if __name__ == "__main__":
    key = bytes.fromhex(sys.stdin.buffer.readline().decode("ascii"))
    decoder = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
    plaintext = decoder.update(sys.stdin.buffer.read()) + decoder.finalize()
    sys.stdout.buffer.write(plaintext)
