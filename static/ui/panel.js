// Yonetim paneli: sekmeler, durum, canli kamera, ozet ve grafikler, izinli plakalar, site/hesaplar, kayitlar, ayarlar.
// Malik/kiraci, raporlar ve kapi ayarlari panel-site.js'te; ziyaretci/kargo islemler.js'te.
// Ortak yardimcilar (api, el, ikon, bildir, plakaRozet, kararRozeti, pil) ortak.js'te.

// --- Sekmeler ---
const SEKMELER = { ana: "Ana sayfa", araclar: "Araçlar", site: "Daire ve sakinler", islemler: "Ziyaretçi ve kargo",
                   kayitlar: "Kayıtlar", raporlar: "Raporlar", ayarlar: "Ayarlar" };
let sekme = "ana";
function sekmeGoster() {
  const istenen = location.hash.slice(1);
  sekme = istenen in SEKMELER ? istenen : "ana";
  for (const s in SEKMELER) $("#s-" + s).hidden = s !== sekme;
  $("#sayfa-baslik").textContent = SEKMELER[sekme];
  document.querySelectorAll("#sekmeler a").forEach((a) => {
    const secili = a.hash === "#" + sekme;
    a.classList.toggle("secili", secili);
    if (secili) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  window.scrollTo(0, 0);
}
function sekmeAc(ad) { location.hash = ad; sekmeGoster(); }
sekmeGoster();

// --- Durum ---
// Kamera/role 2 dk'dan uzun kopuksa (sunucu alerts.BaglantiIzleyici) ana sayfanin ustunde kirmizi uyari.
// Ust cubuktaki kucuk nokta gozden kacabilir; gorevli kapinin elle acilmasi gerektigini bilmeli.
function kopukGoster(kopuk) {
  const kutu = $("#kopuk-uyari"), cihazlar = Object.entries(kopuk);
  kutu.hidden = !cihazlar.length;
  if (!cihazlar.length) return;
  const sure = (sn) => sn < 3600 ? `${Math.max(1, Math.round(sn / 60))} dakikadır` : `${Math.floor(sn / 3600)} saattir`;
  kutu.replaceChildren(
    el("div", { class: "fw-bold" }, cihazlar.map(([ad, sn]) => `${ad} ${sure(sn)} bağlı değil.`).join(" ")),
    el("div", {}, Object.hasOwn(kopuk, "Röle kartı")
      ? "Kapı otomatik açılmıyor. Gerekirse kapıyı kendi kumandasıyla açın."
      : "Plakalar okunmuyor; kapı otomatik açılmıyor olabilir. Gerekirse “Kapıyı aç” düğmesini kullanın."),
    el("div", { class: "small" }, "Kontrol: cihazın ışığı yanıyor mu, kablosu takılı mı? Adres değiştiyse sistem cihazı kendisi arar (Ayarlar › Cihazları bul)."));
}

async function durumYenile() {
  try {
    const d = await api("/api/durum");
    $("#d-kapi").hidden = d.kapi === undefined; pil("#d-kapi", d.kapi, "Kapı");
    pil("#d-kamera", d.kamera, "Kamera"); pil("#d-role", d.role, "Röle"); pil("#d-okuma", d.okuma_programi, "Plaka okuma");
    $("#okuma-uyari").hidden = d.okuma_programi || d.simulasyon;
    kopukGoster(d.kopuk || {});
    // otomatik bulma bir adresi duzelttiyse (ya da secim gerekiyorsa) bilgi karti
    $("#adres-olayi").hidden = !d.adres_olayi;
    if (d.adres_olayi) $("#adres-olayi").textContent = `${d.adres_olayi.zaman} · ${d.adres_olayi.yazi}`;
    simulasyonBandi(d.simulasyon); $("#sim-kart").hidden = !d.simulasyon;
    performansGoster(d.performans);
    dogrulaCiz($("#dogrula"), d.dogrula, () => { durumYenile(); gecisYenile().catch(() => {}); });
    if (d.okuma_programi && sekme === "ana") canli.baslat(); else if (canli.calisiyor) canliDurdur();
    if (canli.calisiyor) return;
    $("#onizleme").classList.toggle("eski", !d.okuma_programi);
    const yas = d.onizleme_yasi_sn;
    $("#onizleme-not").textContent = d.okuma_programi ? "Canlı görüntüye bağlanılıyor…"
      : yas == null ? "Plaka okuma programı çalışmıyor."
      : `Plaka okuma çalışmıyor · son görüntü ${yas < 120 ? yas + " sn" : yas < 7200 ? Math.round(yas / 60) + " dk" : Math.round(yas / 3600) + " saat"} önce`;
  } catch {
    for (const [id, ad] of [["#d-kamera", "Kamera"], ["#d-role", "Röle"], ["#d-okuma", "Plaka okuma"]]) pil(id, false, ad);
    performansGoster(null);
    if (canli.calisiyor) canliDurdur();
    $("#onizleme").classList.add("eski");
    $("#onizleme-not").textContent = "Panele ulaşılamıyor. Sistem kapalı olabilir.";
  }
}
const KAPI_DURUM = { hareket: "hareket var", sensor: "araç sensörü", takip: "plaka takipte", periyodik: "kontrol taraması",
                     bekleme: "bekleme", surekli: "sürekli" };
const miniKutu = (baslik, deger, uyari = false) => el("div", { class: "mini" + (uyari ? " uyari" : "") }, el("b", {}, deger), el("span", {}, baslik));
function performansGoster(p) {
  const k = $("#performans");
  if (!p) { k.hidden = true; return; }
  k.hidden = false;
  k.replaceChildren(
    miniKutu("işlemci", `%${p.cpu_yuzde}`, p.cpu_yuzde > 50),
    miniKutu("işlenen / kamera kare/sn", `${p.islenen_fps} / ${p.kamera_fps ?? p.gelen_fps}`),
    miniKutu("işlem süresi", `${p.ortalama_islem_ms} ms`, p.ortalama_islem_ms > 400),
    miniKutu("gecikme", p.gecikme_ms != null ? `${p.gecikme_ms} ms` : "–"),
    miniKutu("izleyen", p.izleyici ?? "–"),
    miniKutu("durum", KAPI_DURUM[p.durum] || p.durum));
}

// Canli goruntu: okuma calisirken kare kare (canli.js), degilse 3 sn'de bir son resim
const canli = canliIzleyici($("#onizleme"), (iyi) => {
  $("#onizleme").classList.toggle("eski", !iyi); $("#canli-etiket").hidden = !iyi;
  if (iyi) { $("#onizleme").hidden = false; $("#onizleme-yok").hidden = true; }
  $("#onizleme-not").textContent = iyi ? "" : "Görüntü koptu, yeniden bağlanılıyor…";
});
function canliDurdur() { canli.durdur(); $("#canli-etiket").hidden = true; onizlemeYenile(); }
function onizlemeYenile() {
  if (canli.calisiyor || sekme !== "ana") return;
  const img = $("#onizleme"), yeni = new Image();
  yeni.onload = () => { img.src = yeni.src; img.hidden = false; $("#onizleme-yok").hidden = true; };
  yeni.onerror = () => { img.hidden = true; $("#onizleme-yok").hidden = false; };
  yeni.src = "/onizleme.jpg?t=" + Date.now();
}
window.addEventListener("hashchange", () => { sekmeGoster(); durumYenile(); onizlemeYenile(); });  // kamera yalnizca ana sayfada akar

// --- Grafikler (kutuphanesiz SVG) ---
// Tek eksen; bugun = cubuk (seri 1), dun = cizgi (seri 2). Uzerine gelince ipucu.
function ipucuKur(kutu) {
  let ip = kutu.querySelector(".ipucu");
  if (!ip) { ip = el("div", { class: "ipucu", hidden: true }); kutu.append(ip); }
  return ip;
}
function ustSinir(enCok) {
  // eksende kesirli sayi cikmasin: ust sinir cift sayi (yarisi da tam sayi)
  if (enCok <= 4) return 4;
  const adim = enCok < 10 ? 2 : Math.pow(10, Math.floor(Math.log10(enCok))) / 2;
  return Math.ceil(enCok / adim) * adim;
}
// Ustu yuvarlak, tabani duz cubuk (tabana oturur)
const cubukYolu = (x0, taban, gen, h) => {
  const y0 = taban - h, r = Math.min(4, gen / 2, h);
  return `M${x0},${taban}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + gen - r}Q${x0 + gen},${y0} ${x0 + gen},${y0 + r}V${taban}Z`;
};
function saatlikCiz(kutu, bugun, dun) {
  const G = 460, Y = 190, sol = 28, alt = 22, ust = 8, gen = G - sol, yuk = Y - alt - ust;
  const enCok = ustSinir(Math.max(1, ...bugun, ...dun)), x = (i) => sol + (i + 0.5) * gen / 24, y = (v) => ust + yuk - v / enCok * yuk;
  const s = svgEl("svg", { viewBox: `0 0 ${G} ${Y}`, role: "img", "aria-label": "Saatlik geçiş: bugün ve dün" });
  for (const v of [0, enCok / 2, enCok]) {
    s.append(svgEl("line", { class: "izgara", x1: sol, x2: G, y1: y(v), y2: y(v) }));
    const t = svgEl("text", { class: "eksen", x: sol - 6, y: y(v) + 4, "text-anchor": "end" }); t.textContent = v; s.append(t);
  }
  for (const h of [0, 6, 12, 18, 23]) {
    const t = svgEl("text", { class: "eksen", x: x(h), y: Y - 4, "text-anchor": "middle" }); t.textContent = String(h).padStart(2, "0"); s.append(t);
  }
  const cg = gen / 24 * 0.62;
  bugun.forEach((v, i) => { if (v) s.append(svgEl("path", { class: "cubuk", d: cubukYolu(x(i) - cg / 2, ust + yuk, cg, Math.max(2, v / enCok * yuk)) })); });
  s.append(svgEl("polyline", { class: "cizgi", points: dun.map((v, i) => `${x(i)},${y(v)}`).join(" ") }));
  const imlec = svgEl("line", { class: "imlec", y1: ust, y2: ust + yuk, visibility: "hidden" }); s.append(imlec);
  const nokta = svgEl("circle", { class: "nokta2", r: 4, visibility: "hidden" }); s.append(nokta);
  const vurucu = svgEl("rect", { class: "vurucu", x: sol, y: ust, width: gen, height: yuk }); s.append(vurucu);
  kutu.replaceChildren(s);
  const ip = ipucuKur(kutu);
  vurucu.addEventListener("pointermove", (ev) => {
    const r = s.getBoundingClientRect(), olcek = G / r.width;
    const i = Math.max(0, Math.min(23, Math.floor(((ev.clientX - r.left) * olcek - sol) / (gen / 24))));
    imlec.setAttribute("x1", x(i)); imlec.setAttribute("x2", x(i)); imlec.setAttribute("visibility", "visible");
    nokta.setAttribute("cx", x(i)); nokta.setAttribute("cy", y(dun[i])); nokta.setAttribute("visibility", "visible");
    const ss = String(i).padStart(2, "0");
    ip.hidden = false; ip.replaceChildren(el("b", {}, `${ss}:00–${ss}:59`), el("br"), `Bugün: ${bugun[i]} araç`, el("br"), `Dün: ${dun[i]} araç`);
    ip.style.left = x(i) / olcek + "px"; ip.style.top = y(Math.max(bugun[i], dun[i])) / olcek + "px";
  });
  vurucu.addEventListener("pointerleave", () => { ip.hidden = true; imlec.setAttribute("visibility", "hidden"); nokta.setAttribute("visibility", "hidden"); });
}
const GUN_ADI = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];
function gunlukCiz(kutu, gunler) {
  const G = 460, Y = 120, sol = 28, alt = 22, ust = 16, gen = G - sol, yuk = Y - alt - ust;
  const enCok = ustSinir(Math.max(1, ...gunler.map((g) => g.toplam))), n = gunler.length;
  const x = (i) => sol + (i + 0.5) * gen / n, y = (v) => ust + yuk - v / enCok * yuk, cg = gen / n * 0.5;
  const s = svgEl("svg", { viewBox: `0 0 ${G} ${Y}`, role: "img", "aria-label": "Son 7 günün geçiş sayısı" });
  s.append(svgEl("line", { class: "izgara", x1: sol, x2: G, y1: y(0), y2: y(0) }));
  gunler.forEach((g, i) => {
    if (g.toplam) s.append(svgEl("path", { class: "cubuk", d: cubukYolu(x(i) - cg / 2, ust + yuk, cg, Math.max(2, g.toplam / enCok * yuk)), opacity: i === n - 1 ? 1 : 0.55 }));
    const deger = svgEl("text", { class: "eksen", x: x(i), y: y(g.toplam) - 4, "text-anchor": "middle" }); deger.textContent = g.toplam; s.append(deger);
    const t = svgEl("text", { class: "eksen", x: x(i), y: Y - 4, "text-anchor": "middle" });
    t.textContent = i === n - 1 ? "Bugün" : GUN_ADI[new Date(g.tarih + "T12:00").getDay()]; s.append(t);
    const vurucu = svgEl("rect", { class: "vurucu", x: x(i) - gen / n / 2, y: ust, width: gen / n, height: yuk + alt });
    vurucu.addEventListener("pointerenter", () => {
      const ip = ipucuKur(kutu), olcek = G / s.getBoundingClientRect().width;
      ip.hidden = false; ip.replaceChildren(el("b", {}, tarihGoster(g.tarih)), el("br"), `${g.toplam} geçiş · ${g.izinsiz} izinsiz`);
      ip.style.left = x(i) / olcek + "px"; ip.style.top = y(g.toplam) / olcek + "px";
    });
    vurucu.addEventListener("pointerleave", () => { ipucuKur(kutu).hidden = true; });
    s.append(vurucu);
  });
  kutu.replaceChildren(s);
}
let sonIstatistik = null;
async function istatistikYenile() {
  try { sonIstatistik = await api("/api/istatistik"); } catch { if (!sonIstatistik) return; }
  const o = sonIstatistik, b = o.bugun;
  $("#o-toplam").textContent = b.toplam; $("#o-tekil").textContent = `${b.tekil_plaka} farklı araç · ${b.cikis ?? 0} çıkış · ${icerideYazi(o.iceride)}`;
  $("#o-tekil").title = icerideAyrinti(o.iceride);
  $("#o-acilan").textContent = b.acilan; $("#o-oran").textContent = b.toplam ? `geçişlerin %${Math.round(b.acilan / b.toplam * 100)}'i` : " ";
  $("#o-izinsiz").textContent = b.izinsiz; $("#o-elle").textContent = b.elle;
  $("#o-kalite").textContent = o.kalite.ortalama_guven != null ? `okuma güveni %${Math.round(o.kalite.ortalama_guven * 100)}` : " ";
  saatlikCiz($("#g-saatlik"), o.saatlik.bugun, o.saatlik.dun);
  gunlukCiz($("#g-gunluk"), o.gunluk);
}
document.addEventListener("temadegisti", istatistikYenile);

// --- Gecisler: ana sayfa zaman cizelgesi + Kayitlar tablosu ---
const yuzde = (v) => `%${Math.round(parseFloat(v || 0) * 100)}`;
const kaliteYazi = (g) => g.okuma_sayisi ? `${g.okuma_sayisi} okuma · uyum ${yuzde(g.uyum_orani)} · güven ${yuzde(g.ortalama_guven)}`
  : (g.olay || "").startsWith("cikis (fotosel)") ? "fotosel" : (g.olay || "").includes("elle") ? "görevli yazdı" : "elle açma";
const fotoAdresi = (g) => "/kayit/" + encodeURIComponent(g.dosya);
function listeyeEkle(plaka) {
  formTemizle(); sekmeAc("araclar");
  const f = $("#izinli-form"); f.plaka.value = plaka; f.ad.focus(); f.scrollIntoView({ behavior: "smooth", block: "center" });
}
let araZaman;
$("#ara").addEventListener("input", () => { clearTimeout(araZaman); araZaman = setTimeout(gecisYenile, 250); });
async function gecisYenile() {
  const ara = $("#ara").value.trim();
  const liste = await api("/api/gecisler?adet=150&ara=" + encodeURIComponent(ara));
  $("#gecis-sayi").textContent = `(son ${liste.length})`;
  const tb = $("#gecis-tablo");
  if (!liste.length) tb.replaceChildren(el("tr", {}, el("td", { colspan: 6, class: "bos-liste" }, ara ? "Eşleşen geçiş yok." : "Henüz geçiş kaydı yok.")));
  else tb.replaceChildren(...liste.map((g) => el("tr", {},
    el("td", { class: "text-secondary text-nowrap", "data-etiket": "Zaman" }, `${tarihGoster(g.tarih)} ${g.saat || ""}`),
    el("td", {}, plakaRozet(g.plaka), g.ulke && g.ulke !== "Turkiye" ? el("span", { class: "text-secondary small ms-2" }, g.ulke) : null),
    el("td", {}, g.dosya ? el("img", { class: "kucuk-resim", src: fotoAdresi(g), loading: "lazy", alt: "" }) : el("span", { class: "text-secondary" }, "—")),
    el("td", {}, kararRozeti(g)),
    el("td", { class: "text-secondary small" }, kaliteYazi(g)),
    el("td", { class: "text-end" }, !g.izinli_listede && g.plaka && g.plaka !== "-"
      ? el("button", { type: "button", class: "btn btn-sm btn-outline-primary", onclick: () => listeyeEkle(g.plaka) }, "Listeye ekle")
      : g.izinli_listede ? el("span", { class: "badge text-bg-light border" }, "listede") : null))));
  const son = ara ? await api("/api/gecisler?adet=8") : liste.slice(0, 8);
  const ul = $("#cizelge");
  if (!son.length) { ul.replaceChildren(el("li", { class: "text-secondary small" }, "Henüz geçiş kaydı yok.")); return; }
  ul.replaceChildren(...son.map((g) => el("li", {},
    el("span", { class: "zaman" }, (g.saat || "").slice(0, 5)),
    g.dosya ? el("img", { class: "foto", src: fotoAdresi(g), loading: "lazy", alt: "" }) : el("span", { class: "foto" }),
    el("div", { class: "bilgi" }, plakaRozet(g.plaka), el("div", { class: "kalite mt-1" }, kaliteYazi(g))),
    kararRozeti(g))));
}

// --- Izinli plakalar ---
let izinliListe = [];
async function izinliYenile() {
  izinliListe = await api("/api/izinli");
  $("#izinli-sayi").textContent = `(${izinliListe.length})`;
  izinliCiz();
}
$("#izinli-ara").addEventListener("input", izinliCiz);
function izinliCiz() {
  const ara = $("#izinli-ara").value.trim().toLocaleUpperCase("tr").replace(/\s/g, "");
  const liste = izinliListe.filter((k) => !ara || `${k.plaka}${k.ad}${k.daire}${k.not}`.toLocaleUpperCase("tr").replace(/\s/g, "").includes(ara));
  const tb = $("#izinli-tablo");
  if (!liste.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: 7, class: "bos-liste" }, izinliListe.length ? "Eşleşen plaka yok." : "Henüz izinli plaka yok. Yukarıdan ekleyin."))); return; }
  tb.replaceChildren(...liste.map((k) => {
    let gecerlilik = "Süresiz";
    if (k.baslangic || k.bitis) gecerlilik = `${tarihGoster(k.baslangic) || "…"} – ${tarihGoster(k.bitis) || "…"}`;
    const durum = k.gecerli_mi ? el("span", { class: "text-secondary" }, gecerlilik)
                               : el("span", { class: "badge text-bg-danger", title: k.aciklama }, gecerlilik + " · geçersiz");
    const arac = [k.marka, k.model, k.renk].filter(Boolean).join(" ");
    return el("tr", { "data-plaka": k.plaka, class: k.aktif === false ? "opacity-50" : null },
      el("td", {}, plakaRozet(k.gorunen), k.aktif === false ? el("span", { class: "badge text-bg-secondary ms-2" }, "pasif") : null),
      el("td", {}, k.ad || "-"), el("td", {}, k.daire || "-"), el("td", { class: "small" }, arac || "-"), el("td", {}, durum),
      el("td", { class: "text-secondary small" }, k.not || ""),
      el("td", { class: "text-end text-nowrap" },
        el("button", { type: "button", class: "btn btn-sm me-1 " + (k.aktif === false ? "btn-outline-success" : "btn-outline-warning"), onclick: () => aracDurumDegistir(k) },
          k.aktif === false ? "Aç" : "Pasif"),
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary me-1", onclick: () => duzenle(k), "aria-label": "Düzenle" }, ikon("kalem"), " Düzenle"),
        el("button", { type: "button", class: "btn btn-sm btn-outline-danger", onclick: () => sil(k), "aria-label": "Sil" }, ikon("cop"))));
  }));
}
async function aracDurumDegistir(k) {
  if (k.aktif !== false && !confirm(`${k.gorunen} pasife alınsın mı? Kayıt silinmez ama kapı bu araca açılmaz.`)) return;
  try { await api("/api/arac/durum", { plaka: k.plaka, aktif: k.aktif === false }); bildir("Kaydedildi"); izinliYenile(); }
  catch (e) { bildir(e.message, true); }
}
function formTemizle() {
  const f = $("#izinli-form"); f.reset(); f.eski_plaka.value = "";
  $("#kaydet").textContent = "Ekle"; $("#vazgec").hidden = true; $("#form-baslik").textContent = "İzinli plaka ekle";
  document.querySelectorAll("tr.duzenleniyor").forEach((t) => t.classList.remove("duzenleniyor"));
}
function duzenle(k) {
  sekmeAc("araclar");
  const f = $("#izinli-form");
  f.plaka.value = k.gorunen; f.ad.value = k.ad || ""; f.baslangic.value = k.baslangic || ""; f.bitis.value = k.bitis || "";
  f.not.value = k.not || ""; f.daire.value = k.daire; f.eski_plaka.value = k.plaka;
  f.marka.value = k.marka || ""; f.model.value = k.model || ""; f.renk.value = k.renk || ""; f.tip.value = k.tip || "";
  $("#kaydet").textContent = "Kaydet"; $("#vazgec").hidden = false; $("#form-baslik").textContent = `Düzenle: ${k.gorunen}`;
  document.querySelectorAll("tr.duzenleniyor").forEach((t) => t.classList.remove("duzenleniyor"));
  document.querySelector(`tr[data-plaka="${CSS.escape(k.plaka)}"]`)?.classList.add("duzenleniyor");
  f.plaka.focus(); f.scrollIntoView({ behavior: "smooth", block: "center" });
}
async function sil(k) {
  if (!confirm(`${k.gorunen} izinli listeden silinsin mi? Bu araç için bariyer artık açılmaz.`)) return;
  try { await api("/api/izinli/sil", { plaka: k.plaka }); bildir(`${k.gorunen} silindi`); formTemizle(); izinliYenile(); gecisYenile(); }
  catch (e) { bildir(e.message, true); }
}
$("#vazgec").addEventListener("click", formTemizle);
$("#izinli-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, veri = Object.fromEntries(new FormData(f));
  try {
    const s = await api("/api/izinli", veri);
    bildir(s.uyari ? `Kaydedildi. Not: ${s.uyari}` : `Kaydedildi: ${f.plaka.value.toUpperCase()}`);
    formTemizle(); izinliYenile(); gecisYenile();
  } catch (e) { bildir(e.message, true); }
});

// --- Onay bekleyenler: arac/misafir istekleri + yeni hesaplar ---
const ROL_YAZI = { yonetici: "Yönetici", gorevli: "Görevli", sakin: "Sakin", yerel: "Bu bilgisayar" };
let istekSayisi = 0, hesapSayisi = 0;
function onaySayaci() {
  const n = istekSayisi + hesapSayisi;
  for (const id of ["#ana-sayac", "#onay-sayi"]) { $(id).hidden = !n; $(id).textContent = n; }
  $("#onay-bos").hidden = !!n; $("#onay-not").hidden = !n;
}
async function istekYenile() {
  const l = await api("/api/istekler");
  istekSayisi = l.length; onaySayaci();
  $("#istekler").replaceChildren(...l.map((i) => el("div", { class: "onay-satir" },
    plakaRozet(i.gorunen || i.plaka),
    el("div", { class: "flex-grow-1 small" },
      el("div", {}, `${i.tur === "misafir" ? "Misafir" : "Araç"} · ${i.daire}${i.ad ? " · " + i.ad : ""}`),
      el("div", { class: "text-secondary" }, `${i.kisi}${i.bitis ? ` · ${tarihGoster(i.baslangic)} – ${tarihGoster(i.bitis)}` : ""}`)),
    el("button", { class: "btn btn-sm btn-success", type: "button", onclick: () => istekKarar("onayla", i) }, "Onayla"),
    el("button", { class: "btn btn-sm btn-outline-danger", type: "button", onclick: () => istekKarar("reddet", i) }, "Reddet"))));
}
async function istekKarar(ne, i) {
  const p = i.gorunen || i.plaka;
  if (!confirm(ne === "onayla" ? `${p} onaylansın mı? Kapı bu plakaya açılacak.` : `${p} isteği reddedilsin mi?`)) return;
  try { await api("/api/istekler/" + ne, { no: i.id }); bildir(ne === "onayla" ? "Onaylandı" : "Reddedildi"); }
  catch (e) { bildir(e.message, true); }
  istekYenile().catch(() => {}); izinliYenile().catch(() => {}); islemYenile().catch(() => {});
}
let bekleyenSon = "";
function bekleyenGoster(liste) {
  hesapSayisi = liste.length; onaySayaci();
  const ozet = JSON.stringify(liste);
  if (ozet === bekleyenSon) return;  // secilen rol yenilemede kaybolmasin
  bekleyenSon = ozet;
  $("#bekleyenler").replaceChildren(...liste.map((k) => {
    const rol = el("select", { class: "form-select form-select-sm w-auto", "aria-label": "Rol" },
      ...["sakin", "gorevli", "yonetici"].map((r) => el("option", { value: r }, ROL_YAZI[r])));
    return el("div", { class: "onay-satir" },
      el("span", { class: "simge-kucuk" }, ikon("kullanici")),
      el("div", { class: "flex-grow-1 small" }, el("div", {}, `Yeni hesap · ${k.ad}`),
        el("div", { class: "text-secondary" }, `${k.kullanici} · daire: ${k.daire_notu || "-"}${k.eposta ? " · " + k.eposta : ""}`)),
      rol,
      el("button", { class: "btn btn-sm btn-success", type: "button", onclick: () => hesapOnayla(k, rol.value) }, "Onayla"),
      el("button", { class: "btn btn-sm btn-outline-danger", type: "button", onclick: () => hesapReddet(k) }, "Reddet"));
  }));
}
function hesapOnayla(k, rol) {
  if (rol !== "sakin" && !confirm(`${k.ad} "${ROL_YAZI[rol]}" yetkisi alacak. Emin misiniz?`)) return;
  hesapIslem("/api/hesaplar/onayla", { hedef: k.kullanici, rol }, "Hesap onaylandı");
}
function hesapReddet(k) {
  if (confirm(`${k.ad} (${k.kullanici}) kaydı reddedilip silinsin mi?`)) hesapIslem("/api/hesaplar/reddet", { hedef: k.kullanici }, "Kayıt reddedildi");
}

// --- Site: daireler ve hesaplar ---
let benim = "";
async function hesapYenile() {
  const h = await api("/api/hesaplar");
  const onayli = h.kisiler.filter((k) => k.onay);
  bekleyenGoster(h.kisiler.filter((k) => !k.onay));
  if (document.activeElement?.closest?.("#hesap-tablo select")) return;  // acik secim yenilemede kapanmasin
  daireGoster(h);
  const ds = $("#izinli-form").elements.daire, secili = ds.value;
  if (document.activeElement !== ds) { ds.replaceChildren(el("option", { value: "" }, "-"), ...h.daireler.map((d) => el("option", { value: d.ad }, d.ad))); ds.value = secili; }
  $("#hesap-sayi").textContent = `(${onayli.length})`; $("#hesap-dosya").textContent = h.dosya;
  $("#hesap-tablo").replaceChildren(...onayli.map((k) => el("tr", {},
    el("td", { class: "fw-semibold" }, k.kullanici), el("td", {}, k.ad || "-"),
    el("td", {}, el("span", { class: "badge " + (k.aktif ? "text-bg-light border" : "text-bg-secondary") }, ROL_YAZI[k.rol] + (k.aktif ? "" : " (kapalı)"))),
    daireSecimi(k, h.daireler), el("td", { class: "small" }, k.eposta || "-"),
    el("td", {}, k.kurtarma ? el("span", { class: "text-success small" }, "var") : el("span", { class: "text-danger small" }, "yok")),
    el("td", { class: "text-end text-nowrap" },
      el("button", { type: "button", class: "btn btn-sm btn-outline-secondary me-1", onclick: () => epostaDegistir(k) }, "E-posta"),
      ...(k.kullanici === benim ? [el("span", { class: "text-secondary small" }, "(siz)")] : [
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary me-1", onclick: () => sifirlaAc(k.kullanici) }, "Yeni şifre"),
        el("button", { type: "button", class: "btn btn-sm " + (k.aktif ? "btn-outline-danger" : "btn-outline-success"), onclick: () => hesapDurum(k) }, k.aktif ? "Kapat" : "Aç")])))));
  const e = h.eposta, d = $("#eposta-durum");
  d.textContent = !e.kurulu ? "E-posta bildirimi: kurulu değil." : `E-posta bildirimi: ${e.hata ? "çalışmıyor – " + e.hata : "açık"}. Bekleyen: ${e.bekleyen}`;
  d.className = "mb-2 " + (!e.kurulu || e.hata ? "text-danger" : "text-success");
}
function daireSecimi(k, daireler) {
  const s = el("select", { class: "form-select form-select-sm", "aria-label": k.kullanici + " dairesi",
    onchange: (ev) => { const d = ev.target.value; ev.target.blur(); hesapIslem("/api/hesaplar/daire", { hedef: k.kullanici, daire: d }, "Daire kaydedildi"); } },
    el("option", { value: "" }, "-"), ...daireler.map((d) => el("option", { value: d.ad }, d.ad)));
  s.value = k.daire;
  return el("td", {}, s);
}
let siteDaireleri = [];
async function daireGoster(h) {
  try { siteDaireleri = await api("/api/site/daireler"); } catch { /* eski bilgiyle devam */ }
  const bilgi = Object.fromEntries(siteDaireleri.map((d) => [d.ad, d]));
  $("#daire-sayi").textContent = `(${h.daireler.length})`;
  $("#daire-tablo").replaceChildren(...h.daireler.map((d) => {
    const s = bilgi[d.ad] || {};
    return el("tr", {}, el("td", { class: "fw-semibold" }, d.ad, s.durum === "bos" ? el("span", { class: "badge text-bg-light border ms-2" }, "boş") : null),
      el("td", { class: "small" }, [s.blok && `${s.blok} blok`, s.kat && `${s.kat}. kat`].filter(Boolean).join(" · ") || "-"),
      el("td", { class: "small" }, `${s.arac ?? 0} / ${s.arac_hakki || "vars."}`),
      el("td", { class: "small" }, h.kisiler.filter((k) => k.daire === d.ad).map((k) => k.ad || k.kullanici).join(", ") || "-"),
      el("td", { class: "text-end text-nowrap" },
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary me-1", "aria-label": "Düzenle", onclick: () => daireDuzenle(d.ad, s) }, ikon("kalem")),
        el("button", { type: "button", class: "btn btn-sm btn-outline-danger", "aria-label": "Sil", onclick: () => daireSil(d.ad) }, ikon("cop"))));
  }));
  if (!h.daireler.length) $("#daire-tablo").append(el("tr", {}, el("td", { colspan: 5, class: "bos-liste" }, "Henüz daire yok. Yukarıdan ekleyin.")));
  document.dispatchEvent(new CustomEvent("dairelerdegisti", { detail: h.daireler.map((d) => d.ad) }));
}
function daireSil(ad) { if (confirm(`${ad} dairesi silinsin mi?`)) hesapIslem("/api/daireler/sil", { hedef: ad }, "Daire silindi"); }
$("#daire-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  if (await hesapIslem("/api/daireler", { hedef: f.elements.hedef.value }, "Daire eklendi")) f.reset();
});
async function hesapIslem(yol, govde, mesaj) {
  try { await api(yol, govde); bildir(mesaj); return true; }
  catch (e) { bildir(e.message, true); return false; }
  finally { hesapYenile().catch(() => {}); islemYenile().catch(() => {}); }
}
function hesapDurum(k) {
  if (k.aktif && !confirm(`${k.kullanici} hesabı kapatılsın mı? Bu kişi artık giremez.`)) return;
  hesapIslem("/api/hesaplar/durum", { hedef: k.kullanici, aktif: !k.aktif }, k.aktif ? "Hesap kapatıldı" : "Hesap açıldı");
}
function epostaDegistir(k) {
  const eposta = prompt(`${k.kullanici} için e-posta (silmek için boş bırakın)`, k.eposta);
  if (eposta !== null) hesapIslem("/api/hesaplar/eposta", { hedef: k.kullanici, eposta }, "E-posta kaydedildi");
}
let sifirlanan = "";
const sifirlaKutu = new bootstrap.Modal($("#sifirla-kutu"));
function sifirlaAc(kim) {
  sifirlanan = kim; $("#sifirla-form").reset(); $("#sifirla-hata").textContent = "";
  $("#sifirla-kim").textContent = `${kim} için yeni şifre (en az 8 karakter)`; sifirlaKutu.show();
}
$("#sifirla-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/hesaplar/sifre", { hedef: sifirlanan, sifre: ev.target.elements.sifre.value });
    sifirlaKutu.hide(); bildir("Yeni şifre verildi"); islemYenile().catch(() => {});
  } catch (e) { $("#sifirla-hata").textContent = e.message; }
});
$("#hesap-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, e = f.elements;
  if (await hesapIslem("/api/hesaplar", { hedef: e.hedef.value, ad: e.ad.value, rol: e.rol.value, eposta: e.eposta.value, sifre: e.sifre.value }, "Hesap eklendi")) f.reset();
});

// --- Islem kaydi ---
const ISLEM_YAZI = { giris: "Giriş", cikis: "Çıkış", baglanti: "Bağlantı", dogrula: "Plaka doğrulama", sifre: "Şifresini değiştirdi", ilk_kurulum: "İlk hesap kurulumu",
  sifre_sifirla: "Şifre sıfırlama (kısayol)", izinli: "Plaka ekledi/düzenledi", "izinli/sil": "Plaka sildi",
  "bariyer/ac": "Bariyeri açtı", "okuma/baslat": "Plaka okumayı başlattı", "okuma/durdur": "Plaka okumayı durdurdu",
  "okuma/kimlik_sil": "Kamera şifresini sildi", bakim: "Bakım çalıştırdı", arsiv_indir: "Arşiv indirdi",
  kayit_ol: "Kayıt oldu", "hesaplar/onayla": "Kaydı onayladı", "hesaplar/reddet": "Kaydı reddetti",
  hesaplar: "Hesap ekledi", "hesaplar/sifre": "Başkasına yeni şifre verdi", "hesaplar/durum": "Hesap açtı/kapattı",
  "hesaplar/eposta": "E-posta değiştirdi", sifre_unuttum: "Şifre kodu istedi", sifre_yenile: "Kodla şifre yeniledi",
  sifre_kurtar: "Kurtarma koduyla şifre yeniledi", kurtarma: "Kurtarma kodu oluşturdu", daireler: "Daire ekledi",
  "daireler/sil": "Daire sildi", "hesaplar/daire": "Kişinin dairesini değiştirdi",
  ayarlar: "Ayarları değiştirdi", "site/daire": "Daire bilgisini değiştirdi", "site/kisi": "Malik/kiracı kaydetti",
  "site/kisi/cikar": "Kişiyi daireden çıkardı", "arac/durum": "Aracı pasife aldı/açtı", elle_gecis: "Elle giriş/çıkış yazdı",
  ziyaretci: "Ziyaretçi girişi", "ziyaretci/cikis": "Ziyaretçi çıkışı", kargo: "Kargo kaydı", "kargo/teslim": "Kargo teslim/iade",
  rapor_indir: "Rapor indirdi",
  "sakin/istek": "Sakin istek gönderdi", "sakin/iptal": "Sakin isteğini iptal etti", "istekler/onayla": "İsteği onayladı", "istekler/reddet": "İsteği reddetti" };
const SONUC_YAZI = { tamam: "Tamam", basladi: "Yarım kaldı", "hata 403": "İzin verilmedi", "hata 401": "Yanlış giriş", "hata 429": "Çok deneme" };
async function islemYenile() {
  const l = await api("/api/islemler");
  $("#islem-tablo").replaceChildren(...l.map((i) => el("tr", {}, el("td", { class: "text-secondary text-nowrap small" }, i.zaman), el("td", {}, i.kullanici),
    el("td", {}, ISLEM_YAZI[i.islem] || i.islem), el("td", { class: "small" }, i.ayrinti || "-"), el("td", { class: "text-secondary small" }, i.ip),
    el("td", {}, el("span", { class: "badge " + (i.sonuc === "tamam" ? "text-bg-success" : "text-bg-danger") }, SONUC_YAZI[i.sonuc] || i.sonuc)))));
}

// --- Plaka okuma programi (baslat / durdur) ---
const OKUMA_DURUM = {
  calisiyor: ["Çalışıyor", "text-bg-success"], baslatiliyor: ["Başlatılıyor…", "text-bg-warning"], yeniden_baslatiliyor: ["Yeniden başlatılıyor…", "text-bg-warning"],
  baglanamadi: ["Kameraya bağlanamadı", "text-bg-danger"], durduruldu: ["Durduruldu", "text-bg-danger"],
};
let okumaFormDolduruldu = false;
async function okumaYenile() {
  let o;
  try { o = await api("/api/okuma"); } catch { $("#okuma-rozet").textContent = "Çalışmıyor"; $("#okuma-rozet").className = "badge sag text-bg-danger"; return; }
  let [yazi, sinif] = OKUMA_DURUM[o.durum] || [o.durum, "text-bg-secondary"];
  if (o.durum === "baglanamadi" && o.sebep) yazi = o.sebep;
  // program acik ama kameradan kare gelmiyor: plaka okunmuyor, "Çalışıyor" demek yanlis olur
  if (o.goruntu_yok) [yazi, sinif] = ["Kameradan görüntü gelmiyor", "text-bg-danger"];
  $("#okuma-rozet").textContent = yazi; $("#okuma-rozet").className = "badge sag " + sinif;
  $("#okuma-uyari").replaceChildren(ikon("kamera"), `Plaka okuma çalışmıyor (${yazi}). Açmak için dokunun.`);
  const aktif = ["calisiyor", "baslatiliyor", "yeniden_baslatiliyor"].includes(o.durum);
  $("#okuma-form").hidden = aktif; $("#okuma-calisiyor").hidden = !aktif;
  $("#kimlik-satiri").hidden = !o.kayitli_kimlik;
  const f = $("#okuma-form");
  if (!okumaFormDolduruldu && o.kullanici) { f.kullanici.value = o.kullanici; okumaFormDolduruldu = true; }
  f.sifre.placeholder = o.kayitli_kimlik ? "Boş bırakın: kayıtlı şifre kullanılır" : "";
  $("#okuma-bilgi").textContent = aktif
    ? `Kullanıcı: ${o.kullanici || "-"} · başlama: ${o.baslama || "-"}${o.bariyer_kapali ? " · TEST MODU (bariyer açılmaz)" : ""}${o.yeniden_baslatma ? ` · ${o.yeniden_baslatma} kez yeniden başlatıldı` : ""}`
    : "";
  const g = $("#okuma-gunluk"), altta = g.scrollTop + g.clientHeight >= g.scrollHeight - 5;
  g.textContent = o.son_satirlar.join("\n") || "(henüz mesaj yok)";
  if (altta) g.scrollTop = g.scrollHeight;
  if (o.durum === "baglanamadi") g.parentElement.open = true;
}
$("#okuma-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, d = $("#okuma-baslat"); d.disabled = true;
  try {
    await api("/api/okuma/baslat", { kullanici: f.kullanici.value, sifre: f.sifre.value, hatirla: f.hatirla.checked, bariyer_kapali: f.bariyer_kapali.checked });
    f.sifre.value = ""; bildir("Plaka okuma başlatılıyor…"); okumaYenile();
  } catch (e) { bildir(e.message, true); }
  finally { d.disabled = false; }
});
$("#okuma-durdur").addEventListener("click", async (ev) => {
  if (!confirm("Plaka okuma durdurulsun mu? Durunca plakalar okunmaz ve bariyer kendiliğinden açılmaz.")) return;
  const d = ev.currentTarget; d.disabled = true;
  try { await api("/api/okuma/durdur", {}); bildir("Plaka okuma durduruldu"); }
  catch (e) { bildir(e.message, true); }
  finally { d.disabled = false; okumaYenile(); }
});
$("#kimlik-sil").addEventListener("click", async () => {
  if (!confirm("Kayıtlı kamera şifresi silinsin mi? Bir dahaki başlatmada şifre sorulur.")) return;
  try { await api("/api/okuma/kimlik_sil", {}); bildir("Kayıtlı şifre silindi"); okumaYenile(); }
  catch (e) { bildir(e.message, true); }
});

// --- Veri ve arsiv ---
const boyut = (b) => b >= 1073741824 ? `${(b / 1073741824).toFixed(1)} GB` : b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.round(b / 1024)} KB`;
const AY_ADI = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
async function depolamaYenile() {
  let d; try { d = await api("/api/depolama"); } catch { return; }
  $("#depolama-ozet").replaceChildren(
    miniKutu(`aktif kayıt (${d.foto_sayisi} foto)`, boyut(d.aktif_bayt)),
    miniKutu("servis günlüğü", boyut(d.gunluk_bayt)),
    miniKutu(`arşiv (${d.arsivler.length} dosya)`, boyut(d.arsiv_bayt)),
    miniKutu(d.disk_uyari ? "disk boş — AZ!" : "disk boş", boyut(d.disk_bos_bayt), d.disk_uyari));
  $("#depolama-kural").textContent = `Son ${d.arsiv_gun} gün tam kalite tutulur; daha eskisi aylık arşive (küçültülmüş fotoğraf, sıkıştırılmış kayıt) taşınır; ${d.saklama_gun} günden eski arşiv silinir.`;
  const s = d.son_bakim;
  $("#depolama-son").textContent = !s ? "Bakım panel açıldıktan 1 dk sonra ve 6 saatte bir kendiliğinden çalışır."
    : s.hata ? `Son bakım (${s.zaman}) HATA: ${s.hata}`
    : `Son bakım ${s.zaman}: ${s.satir} geçiş, ${s.foto} fotoğraf, ${s.gunluk} günlük arşivlendi` +
      (s.foto_once ? ` (fotoğraflar %${Math.round(100 * (1 - s.foto_sonra / s.foto_once))} küçüldü)` : "") +
      (s.silinen_arsiv?.length ? `; ${s.silinen_arsiv.length} eski arşiv silindi` : "") + ".";
  const tb = $("#arsiv-tablo");
  if (!d.arsivler.length) { tb.replaceChildren(el("tr", {}, el("td", { colspan: 4, class: "bos-liste" }, `Henüz arşiv yok (${d.arsiv_gun} günden eski kayıt oluşunca oluşur).`))); return; }
  tb.replaceChildren(...d.arsivler.map((a) => {
    const [y, m] = a.ay.split("-");
    return el("tr", {}, el("td", {}, `${AY_ADI[+m - 1]} ${y}`),
      el("td", { class: "text-secondary small" }, a.tur === "gecisler" ? "geçişler + fotoğraflar" : "servis günlükleri"),
      el("td", { class: "text-secondary small" }, boyut(a.boyut)),
      el("td", { class: "text-end" }, el("a", { class: "btn btn-sm btn-outline-secondary", href: "/arsiv/" + encodeURIComponent(a.ad), download: a.ad }, ikon("indir"), " İndir")));
  }));
}
$("#bakim-calistir").addEventListener("click", async (ev) => {
  const d = ev.currentTarget; d.disabled = true;
  try { const r = await api("/api/bakim", {}); bildir(r.hata ? `Bakım hatası: ${r.hata}` : `Bakım tamamlandı: ${r.satir} geçiş, ${r.foto} fotoğraf arşivlendi`, !!r.hata); depolamaYenile(); gecisYenile(); }
  catch (e) { bildir(e.message, true); }
  finally { d.disabled = false; }
});

// --- Bariyer ---
$("#bariyer-ac").addEventListener("click", async (ev) => {
  const d = ev.currentTarget; d.disabled = true;
  await kapiyiAc(() => { gecisYenile(); istatistikYenile(); });
  setTimeout(() => (d.disabled = false), 1500);
});

// --- Simulasyon: kameranin okumasi yerine elle plaka gonderilir (yalnizca --simulasyon ile acilan panelde) ---
$("#sim-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  if (!f.plaka.value.trim()) { $("#sim-sonuc").textContent = "Önce plakayı yazın."; f.plaka.focus(); return; }
  try {
    const c = await api("/api/simulasyon/arac", { plaka: f.plaka.value, yon: f.yon.value, net: !f.bulanik.checked });
    $("#sim-sonuc").textContent = `${(BARIYER_YAZI[c.sonuc] || "")} ${c.yazi || ""}`.trim();
    durumYenile(); istatistikYenile(); gecisYenile().catch(() => {});
  } catch (e) { $("#sim-sonuc").textContent = e.message; }
});
$("#sim-form").plaka.addEventListener("input", () => { $("#sim-sonuc").textContent = ""; });

// --- Baslat ---
const saatYaz = () => { $("#saat").textContent = new Date().toLocaleString("tr-TR", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }); };
api("/api/ben").then((b) => { benim = b.kullanici; $("#ben").textContent = b.ad || b.kullanici; return hesapYenile(); }).catch(() => {});
saatYaz(); durumYenile(); onizlemeYenile(); istatistikYenile(); okumaYenile(); depolamaYenile();
izinliYenile().catch((e) => bildir(e.message, true)); gecisYenile().catch((e) => bildir(e.message, true));
istekYenile().catch(() => {}); islemYenile().catch(() => {});
setInterval(saatYaz, 30000);
setInterval(durumYenile, 5000);
setInterval(onizlemeYenile, 3000);
setInterval(okumaYenile, 2000);
setInterval(depolamaYenile, 60000);
setInterval(() => { if (document.activeElement?.id !== "ara") gecisYenile().catch(() => {}); istatistikYenile(); }, 5000);
setInterval(() => istekYenile().catch(() => {}), 10000);
setInterval(() => { islemYenile().catch(() => {}); hesapYenile().catch(() => {}); }, 15000);
