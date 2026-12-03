// Canli goruntu: bir kare gosterilince sonraki istenir. Yavas agda kare birikmez, kopunca kendisi yeniden baglanir.
function canliIzleyici(img, durumDegisti) {
  let tur = 0, sonKare = "0", adres = "";
  const bekle = (ms) => new Promise((r) => setTimeout(r, ms));
  async function dongu(benim) {
    let bekleme = 500;
    while (benim === tur) {
      if (document.hidden) { await bekle(300); continue; }
      const kesici = new AbortController(), saat = setTimeout(() => kesici.abort(), 5000);
      try {
        const c = await fetch("/kare.jpg?sonra=" + sonKare, { cache: "no-store", signal: kesici.signal });
        if (c.status === 401) { location.reload(); return; }
        if (!c.ok) throw new Error(c.status);
        const yeni = URL.createObjectURL(await c.blob());
        if (benim !== tur) { URL.revokeObjectURL(yeni); return; }
        sonKare = c.headers.get("X-Kare") || "0";
        img.src = yeni;
        await img.decode().catch(() => {});
        if (adres) URL.revokeObjectURL(adres);
        adres = yeni; bekleme = 500;
        if (benim === tur) durumDegisti(true);
      } catch {
        if (benim !== tur) return;
        durumDegisti(false);
        await bekle(bekleme);
        bekleme = Math.min(5000, bekleme * 2);
      } finally { clearTimeout(saat); }
    }
  }
  return {
    calisiyor: false,
    baslat() { if (!this.calisiyor) { this.calisiyor = true; dongu(++tur); } },
    durdur() { this.calisiyor = false; tur++; },
  };
}
