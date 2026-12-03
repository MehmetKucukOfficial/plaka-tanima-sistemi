"""Plaka okuma ekranindaki goruntuyu (plaka kutulariyla) canli MJPEG yayini olarak sunar.

  http://127.0.0.1:8081/canli.mjpg  -> surekli akan goruntu (<img src=...> ile izlenir)
  http://127.0.0.1:8081/anlik.jpg   -> o anki tek kare

Sadece bu bilgisayardan erisilir (127.0.0.1). Agdan izlemek icin yonetim paneli bu yayini kendi
uzerinden (sifre ve guvenlik kurallariyla) aktarir.
"""
from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SINIR = b"--kare"


class TekSunucu(ThreadingHTTPServer):
    """Portu baska bir program kullaniyorsa ACILMAYAN sunucu.

    HTTPServer varsayilan olarak SO_REUSEADDR acar; Windows'ta bu, ayni portu iki programin birden
    dinlemesine izin verir (ornegin eski kopya kapanmadan yenisi acilirsa istekler ikiye bolunur).
    """
    allow_reuse_address = False
    daemon_threads = True


class CanliYayin:
    def __init__(self, port: int = 8081, fps: float = 10.0):
        self.port, self.aralik = port, 1.0 / fps
        self._jpg: bytes | None = None
        self._zaman = 0.0
        self._kosul = threading.Condition()
        self._sunucu = None
        self._izleyici = 0
        self._son_anlik_istegi = 0.0

    # --- uretici taraf (plaka okuma dongusu) ---
    def izleyici_sayisi(self) -> int:
        return self._izleyici

    def gerekli_mi(self) -> bool:
        """Kare uretilmeli mi: yalnizca izleyen varsa (ya da yakin zamanda tek kare istendiyse) ve
        son kareden bu yana yeterli zaman gectiyse. Kimse izlemiyorken cizim/JPEG maliyeti sifir."""
        izleniyor = self._izleyici > 0 or time.time() - self._son_anlik_istegi < 5.0
        # pay birakilir: kamera karesi araliktan az once gelirse atlanip hiz yariya dusmesin
        return izleniyor and time.time() - self._zaman >= self.aralik * 0.6

    def guncelle(self, jpg: bytes):
        with self._kosul:
            self._jpg, self._zaman = jpg, time.time()
            self._kosul.notify_all()

    # --- sunucu ---
    def baslat(self) -> bool:
        yayin = self

        class Isleyici(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/anlik.jpg"):
                    yayin._son_anlik_istegi = time.time()
                    try:  # sonra=: istemcinin elindeki kare; ondan yenisi beklenir
                        sonra = float(parse_qs(urlparse(self.path).query).get("sonra", ["0"])[0])
                    except ValueError:
                        sonra = 0.0

                    def taze():
                        return time.time() - yayin._zaman <= 1.0 and yayin._zaman != sonra

                    with yayin._kosul:
                        yayin._kosul.wait_for(taze, timeout=1.5)
                        jpg, zaman, tamam = yayin._jpg, yayin._zaman, taze()
                    if jpg is None or not tamam:  # kamera durduysa eski kare 'canli' diye verilmez
                        self.send_error(503, "taze goruntu yok")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Kare", repr(zaman))
                    self.send_header("Content-Length", str(len(jpg)))
                    self.end_headers()
                    self.wfile.write(jpg)
                    return
                if not self.path.startswith("/canli.mjpg"):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=kare")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                son = 0.0
                with yayin._kosul:
                    yayin._izleyici += 1
                try:
                    while True:
                        with yayin._kosul:
                            yayin._kosul.wait_for(lambda: yayin._zaman > son, timeout=5)
                            jpg, son = yayin._jpg, yayin._zaman
                        if jpg is None:
                            continue
                        self.wfile.write(SINIR + b"\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                        self.wfile.flush()
                except (ConnectionError, OSError):
                    pass  # izleyici ayrildi
                finally:
                    with yayin._kosul:
                        yayin._izleyici -= 1

        try:
            self._sunucu = TekSunucu(("127.0.0.1", self.port), Isleyici)
        except OSError as e:
            print(f"UYARI: canli yayin baslatilamadi (port {self.port}: {e}); panelde 3 sn'lik onizleme kullanilir.")
            return False
        threading.Thread(target=self._sunucu.serve_forever, daemon=True, name="canli-yayin").start()
        return True

    def durdur(self):
        if self._sunucu:
            self._sunucu.shutdown()
            self._sunucu.server_close()


class YayinUretici:
    """Yayin karelerini ayri is parcaciginda uretir: uzun suren plaka okuma goruntuyu bekletmez.

    al() -> (kare, zaman); hazirla(kare, zaman) -> JPEG ya da None. Izleyen yoksa hicbir sey cizilmez.
    """

    def __init__(self, yayin: CanliYayin, al, hazirla):
        self.yayin, self.al, self.hazirla = yayin, al, hazirla
        self._dur = threading.Event()
        self._son_uyari = 0.0
        self.is_parcacigi = threading.Thread(target=self._dongu, daemon=True, name="yayin-uretici")
        self.is_parcacigi.start()

    def _dongu(self):
        son = None
        while not self._dur.wait(0.01):
            if not self.yayin.gerekli_mi():
                continue
            try:
                kare, zaman = self.al()
                if kare is None or zaman == son:
                    continue
                son = zaman
                jpg = self.hazirla(kare, zaman)
                if jpg:
                    self.yayin.guncelle(jpg)
            except Exception as e:  # goruntu hatasi plaka okumayi ve sonraki kareleri durdurmasin
                if time.time() - self._son_uyari > 60:
                    self._son_uyari = time.time()
                    print(f"UYARI: canli goruntu hazirlanamadi: {type(e).__name__}: {e}")

    def durdur(self):
        self._dur.set()
        self.is_parcacigi.join(timeout=2)
