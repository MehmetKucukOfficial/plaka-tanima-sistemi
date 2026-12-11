// Yonetim paneli, ikinci parca: daire duzenleme, malik/kiracilar, ziyaretci-kargo sekmesi, raporlar, kapi ayarlari.
// panel.js'ten sonra yuklenir; onun yardimcilarini (sekme, hesapYenile, islemYenile) kullanir.

// --- Daire duzenleme (blok, kat, durum, arac hakki) ---
const daireKutu = new bootstrap.Modal($("#daire-kutu"));
function daireDuzenle(ad, s) {
  const f = $("#daire-duzen-form");
  f.hedef.value = ad; f.blok.value = s.blok || ""; f.kat.value = s.kat || ""; f.durum.value = s.durum || "dolu";
  f.arac_hakki.value = s.arac_hakki || "";
  $("#daire-duzen-baslik").textContent = `Daire ${ad}`; $("#daire-duzen-hata").textContent = "";
  daireKutu.show();
}
$("#daire-duzen-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  try {
    await api("/api/site/daire", { hedef: f.hedef.value, blok: f.blok.value, kat: f.kat.value, durum: f.durum.value,
                                   arac_hakki: f.arac_hakki.value ? Number(f.arac_hakki.value) : null });
    daireKutu.hide(); bildir("Daire kaydedildi"); hesapYenile().catch(() => {}); islemYenile().catch(() => {});
  } catch (e) { $("#daire-duzen-hata").textContent = e.message; }
});

// Daire listesi degisince secim kutulari guncellenir (malik formu, rapor suzgeci)
document.addEventListener("dairelerdegisti", (ev) => {
  for (const s of [$("#kisi-form").elements.daire, $("#rapor-form").elements.daire]) {
    if (document.activeElement === s) continue;
    const secili = s.value;
    s.replaceChildren(s.options[0], ...ev.detail.map((ad) => el("option", { value: ad }, ad)));
    s.value = secili;
  }
});

// --- Malik / kiraci / sakin ---
const KISI_TUR = { malik: "Malik", kiraci: "Kiracı", sakin: "Sakin" };
async function kisiYenile() {
  const l = await api("/api/site/kisiler" + ($("#kisi-eskiler").checked ? "?eskiler=1" : ""));
  const bugun = new Date().toLocaleDateString("sv");
  $("#kisi-sayi").textContent = `(${l.length})`;
  const tb = $("#kisi-tablo");
  if (!l.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: 7, class: "bos-liste" }, "Henüz malik ya da kiracı kaydı yok."))); return; }
  tb.replaceChildren(...l.map((k) => {
    const ayrildi = k.bitis && k.bitis < bugun;
    return el("tr", { class: ayrildi ? "opacity-50" : null },
      el("td", { class: "fw-semibold" }, k.daire), el("td", {}, el("span", { class: "badge text-bg-light border" }, KISI_TUR[k.tur])),
      el("td", {}, k.ad), el("td", { class: "small" }, k.telefon || "-"), el("td", { class: "small" }, k.eposta || "-"),
      el("td", { class: "small text-secondary" }, k.baslangic || k.bitis ? `${tarihGoster(k.baslangic) || "…"} – ${tarihGoster(k.bitis) || "…"}` : "-"),
      el("td", { class: "text-end text-nowrap" },
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary me-1", onclick: () => kisiDuzenle(k) }, ikon("kalem")),
        ayrildi ? null : el("button", { type: "button", class: "btn btn-sm btn-outline-danger", onclick: () => kisiCikar(k) }, "Ayrıldı")));
  }));
}
function kisiTemizle() {
  const f = $("#kisi-form"); f.reset(); f.no.value = "";
  $("#kisi-kaydet").textContent = "Ekle"; $("#kisi-vazgec").hidden = true;
}
function kisiDuzenle(k) {
  const f = $("#kisi-form");
  for (const a of ["daire", "tur", "ad", "telefon", "eposta", "baslangic", "bitis"]) f.elements[a].value = k[a] || "";
  f.no.value = k.id; $("#kisi-kaydet").textContent = "Kaydet"; $("#kisi-vazgec").hidden = false;
  f.scrollIntoView({ behavior: "smooth", block: "center" });
}
async function kisiCikar(k) {
  if (!confirm(`${k.ad} ${k.daire} dairesinden ayrıldı olarak işaretlensin mi? Kayıt silinmez.`)) return;
  try { await api("/api/site/kisi/cikar", { no: k.id }); bildir("Kaydedildi"); kisiYenile(); hesapYenile().catch(() => {}); }
  catch (e) { bildir(e.message, true); }
}
$("#kisi-vazgec").addEventListener("click", kisiTemizle);
$("#kisi-eskiler").addEventListener("change", () => kisiYenile().catch(() => {}));
$("#kisi-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const v = Object.fromEntries(new FormData(ev.target));
  v.no = v.no ? Number(v.no) : undefined;
  try { await api("/api/site/kisi", v); bildir("Kaydedildi"); kisiTemizle(); kisiYenile(); hesapYenile().catch(() => {}); }
  catch (e) { bildir(e.message, true); }
});

// --- Ziyaretci ve kargo sekmesi (gorevli ekraniyla ayni parca) ---
islemleriKur($("#islemler"), { sonra: () => { gecisYenile().catch(() => {}); istatistikYenile(); islemSayaci(); } });
async function islemSayaci() {
  try {
    const n = (await api("/api/kargolar?durum=bekliyor")).length;
    $("#islem-sayac").hidden = !n; $("#islem-sayac").textContent = n; $("#islem-sayac").title = `${n} kargo teslim bekliyor`;
  } catch { /* sonraki turda */ }
}

// --- Raporlar ---
const gunMetni = (d) => d.toLocaleDateString("sv");
document.querySelectorAll("[data-aralik]").forEach((d) => d.addEventListener("click", () => {
  const f = $("#rapor-form"), bugun = new Date(), a = d.dataset.aralik;
  const bas = a === "ay" ? new Date(bugun.getFullYear(), bugun.getMonth(), 1) : new Date(bugun.getTime() - Number(a) * 86400000);
  f.bas.value = gunMetni(bas); f.bit.value = gunMetni(bugun);
  raporGoster();
}));
function raporAdresi(bicim) {
  const v = Object.fromEntries(new FormData($("#rapor-form")));
  const p = new URLSearchParams(Object.entries(v).filter(([, d]) => d));
  if (bicim) p.set("bicim", bicim);
  return "/api/rapor?" + p;
}
const RAPOR_DEGER = {
  tur: { giris: "Giriş", cikis: "Çıkış", izinsiz: "İzinsiz", elle: "Elle", diger: "Diğer" },
  bariyer: BARIYER_YAZI,
  durum: { bekliyor: "Bekliyor", teslim: "Teslim edildi", iade: "İade" },
};
async function raporGoster() {
  const f = $("#rapor-form");
  $("#rapor-baslik").textContent = f.tur.options[f.tur.selectedIndex].text +
    (f.bas.value || f.bit.value ? ` · ${tarihGoster(f.bas.value) || "…"} – ${tarihGoster(f.bit.value) || "…"}` : "");
  let r;
  try { r = await api(raporAdresi(false)); } catch (e) { bildir(e.message, true); return; }
  $("#rapor-sutunlar").replaceChildren(...r.sutunlar.map(([, b]) => el("th", {}, b)));
  $("#rapor-sayi").textContent = r.toplam > r.satirlar.length ? `${r.toplam} kayıt (ilk ${r.satirlar.length} gösteriliyor; tamamı için Excel)` : `${r.toplam} kayıt`;
  const tb = $("#rapor-tablo");
  if (!r.satirlar.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: r.sutunlar.length, class: "bos-liste" }, "Bu aralıkta kayıt yok."))); return; }
  tb.replaceChildren(...r.satirlar.map((s) => el("tr", {}, ...r.sutunlar.map(([a]) => {
    let d = s[a] ?? "";
    if (a === "tarih") d = tarihGoster(d);
    else if (RAPOR_DEGER[a]) d = RAPOR_DEGER[a][d] || d;
    else if (a === "ortalama_guven" && d) d = `%${Math.round(parseFloat(d) * 100)}`;
    return el("td", { class: a === "plaka" ? "fw-semibold text-nowrap" : "small" }, d === "" ? "-" : d);
  }))));
}
$("#rapor-form").addEventListener("submit", (ev) => { ev.preventDefault(); raporGoster(); });
$("#rapor-indir").addEventListener("click", () => { location.href = raporAdresi("xlsx"); });
$("#rapor-yazdir").addEventListener("click", async () => { await raporGoster(); window.print(); });

// --- Kapi ve arac kurallari ---
async function ayarYenile() {
  const a = await api("/api/ayarlar"), f = $("#ayar-form");
  if (f.contains(document.activeElement)) return;
  for (const k of ["kapi_turu", "kepenk_kilit_sn", "darbe_ms", "cikis_girisi", "arac_hakki", "cikis_pencere_sn", "arsiv_gun", "saklama_gun", "kamera_ip", "role_ip"]) f.elements[k].value = a[k];
  f.ikinci_arac.checked = a.ikinci_arac; f.baglanti_epostasi.checked = a.baglanti_epostasi; f.kamera_cikis.checked = a.kamera_cikis;
  f.otomatik_bul.checked = a.otomatik_bul;
  f.querySelector("[data-kepenk]").hidden = a.kapi_turu !== "kepenk";
}

// --- Cihazlari bul: agdaki kamera ve role kartlari listelenir, biri secilince adres + donanim no kaydedilir ---
$("#cihaz-bul").addEventListener("click", async (ev) => {
  const dugme = ev.currentTarget, kutu = $("#cihaz-listesi");
  dugme.disabled = true; dugme.textContent = "Aranıyor… (10 sn kadar)";
  kutu.hidden = true; kutu.replaceChildren();
  try {
    const b = await api("/api/cihaz_bul"), a = await api("/api/ayarlar");
    const satir = (tur, c) => {
      const secili = a[`${tur}_ip`] === c.ip;
      const kullan = el("button", { type: "button", class: "btn btn-sm " + (secili ? "btn-success" : "btn-primary"), disabled: secili },
        secili ? "Kullanılıyor" : "Bunu kullan");
      kullan.addEventListener("click", async () => {
        try {
          await api("/api/cihaz_sec", { tur, ip: c.ip, mac: c.mac || "" });
          bildir(`${tur === "kamera" ? "Kamera" : "Röle kartı"} adresi: ${c.ip}`);
          ayarYenile(); $("#cihaz-bul").click();
        } catch (e) { bildir(e.message, true); }
      });
      return el("tr", {}, el("td", {}, tur === "kamera" ? "Kamera" : "Röle kartı"), el("td", {}, el("code", {}, c.ip)),
        el("td", { class: "small text-secondary" }, c.ad || "—"), el("td", { class: "small text-secondary d-none d-md-table-cell" }, c.mac || "—"),
        el("td", { class: "text-end" }, kullan));
    };
    const satirlar = [...b.kameralar.map((c) => satir("kamera", c)), ...b.roleler.map((c) => satir("role", c))];
    kutu.append(satirlar.length
      ? el("div", { class: "table-responsive" }, el("table", { class: "table table-sm align-middle mb-1" },
          el("thead", {}, el("tr", {}, el("th", {}, "Cihaz"), el("th", {}, "Adres"), el("th", {}, "Marka / model"),
            el("th", { class: "d-none d-md-table-cell" }, "Donanım no"), el("th", {}))),
          el("tbody", {}, satirlar)))
      : el("div", { class: "alert alert-warning mb-1" }, "Ağda kamera ya da röle kartı bulunamadı. Kablosu takılı ve ışığı yanıyor mu?"),
      el("div", { class: "form-text" }, b.simulasyon ? "SİMÜLASYON: gerçek ağ taranmadı." : `Taranan ağlar: ${b.aglar.join(", ") || "—"}`));
    kutu.hidden = false;
  } catch (e) { bildir(e.message, true); }
  finally { dugme.disabled = false; dugme.textContent = "Cihazları bul"; }
});
$("#ayar-form").kapi_turu.addEventListener("change", (ev) => { $("#ayar-form").querySelector("[data-kepenk]").hidden = ev.target.value !== "kepenk"; });
$("#ayar-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, sayi = (ad) => Number(f.elements[ad].value);
  try {
    await api("/api/ayarlar", { kapi_turu: f.kapi_turu.value, kepenk_kilit_sn: sayi("kepenk_kilit_sn"), darbe_ms: sayi("darbe_ms"),
                                cikis_girisi: sayi("cikis_girisi"), arac_hakki: sayi("arac_hakki"), ikinci_arac: f.ikinci_arac.checked,
                                baglanti_epostasi: f.baglanti_epostasi.checked, kamera_cikis: f.kamera_cikis.checked,
                                cikis_pencere_sn: sayi("cikis_pencere_sn"), arsiv_gun: sayi("arsiv_gun"), saklama_gun: sayi("saklama_gun"),
                                kamera_ip: f.kamera_ip.value.trim(), role_ip: f.role_ip.value.trim(), otomatik_bul: f.otomatik_bul.checked });
    bildir("Ayarlar kaydedildi"); document.activeElement.blur(); ayarYenile(); islemYenile().catch(() => {});
  } catch (e) { bildir(e.message, true); }
});

kisiYenile().catch(() => {}); ayarYenile().catch(() => {}); islemSayaci();
setInterval(islemSayaci, 15000);
setInterval(() => { if (sekme === "site") kisiYenile().catch(() => {}); }, 30000);
