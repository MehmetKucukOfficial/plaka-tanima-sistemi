"""Surecler arasi dosya kilidi (gecisler.csv'ye ayni anda yazma/arsivleme icin).

Plaka okuma servisi satir eklerken bakim gorevi ayni dosyayi yeniden yazarsa satir kaybolabilir;
iki taraf da bu kilidi alir. Kilit, '<dosya>.lock' yan dosyasinin ilk baytina konur (Windows: msvcrt,
digerleri: fcntl); surec cokerse isletim sistemi kilidi kendiliginden birakir.
"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager

if os.name == "nt":
    import msvcrt

    def _kilitle(f):
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

    def _birak(f):
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:  # pragma: no cover - Windows disi
    import fcntl

    def _kilitle(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _birak(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


@contextmanager
def kilitli(yol: str, zaman_asimi: float = 15.0):
    """with kilitli(csv_yolu): ... -> ayni dosya icin baska surec/is parcacigi beklesin."""
    os.makedirs(os.path.dirname(os.path.abspath(yol)), exist_ok=True)
    f = open(yol + ".lock", "a+b")
    bitis = time.time() + zaman_asimi
    try:
        while True:
            try:
                _kilitle(f)
                break
            except OSError:
                if time.time() > bitis:
                    raise TimeoutError(f"Dosya kilidi alinamadi: {yol}") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            _birak(f)
    finally:
        f.close()
