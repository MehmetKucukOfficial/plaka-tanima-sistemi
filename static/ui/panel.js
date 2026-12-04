// Yonetim paneli (ana sayfa): durum, canli kamera, ozet kartlari, grafikler, zaman cizelgesi, bekleyen istekler.
// Veri yalnizca /api/... adreslerinden ve oturumla gelir; bu dosyada gizli bilgi yoktur.
const $ = (s) => document.querySelector(s);
const BARIYER_YAZI = { ACILDI: "Açıldı", IZINSIZ: "İzinsiz", HATA: "Hata", IZINLI_TEST: "İzinli (test)", IZINLI_ACILMADI: "İzinli, açılmadı" };

function el(etiket, ozellik = {}, ...cocuklar) {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik)) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) e.setAttribute(k, v);
  }
  for (const c of cocuklar.flat()) if (c !== null && c !== undefined) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return e;
}
const svgEl = (etiket, ozellik = {}) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", etiket);
  for (const [k, v] of Object.entries(ozellik)) e.setAttribute(k, v);
  return e;
};
const ikon = (ad) => { const s = svgEl("svg", { class: "ikon" }); s.append(svgEl("use", { href: "#i-" + ad })); return s; };

function bildir(metin, hata = false) {
  const t = $("#bildirim");
  t.className = "toast align-items-center border-0 " + (hata ? "text-bg-danger" : "text-bg-success");
  $("#bildirim-metin").textContent = metin;
  bootstrap.Toast.getOrCreateInstance(t, { delay: hata ? 5000 : 2500 }).show();
}

async function api(yol, govde) {
  const ayar = govde ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) } : {};
  const c = await fetch(yol, ayar);
  const veri = await c.json().catch(() => ({}));
  if (c.status === 401) location.reload();  // oturum bitti: giris sayfasi gelir
  if (!c.ok) throw new Error(veri.hata || `Sunucu hatası (${c.status})`);
  return veri;
}

// TR plaka gorunumlu rozet; elle acmada plaka yok
const plakaRozet = (metin) => el("span", { class: "plaka" + (!metin || metin === "-" ? " yok" : "") }, el("span", {}, metin && metin !== "-" ? metin : "Elle"));

// --- Tema ---
function temaSimgesi() {
  const koyu = document.documentElement.dataset.bsTheme === "dark";
  $("#tema").replaceChildren(ikon(koyu ? "gunes" : "ay"));
}
$("#tema").addEventListener("click", () => {
  const yeni = document.documentElement.dataset.bsTheme === "dark" ? "light" : "dark";
  document.documentElement.dataset.bsTheme = yeni; localStorage.setItem("tema", yeni);
  temaSimgesi(); istatistikYenile();
});
temaSimgesi();

// --- Durum ---
// Renk ve yazi birlikte: yesil nokta = calisiyor, kirmizi = sorun var (yalniz renge guvenilmez, title da yazar)
function pil(id, iyi, ad) {
  const p = $(id); p.classList.toggle("iyi", iyi); p.classList.toggle("kotu", !iyi);
  p.title = `${ad}: ${iyi ? "çalışıyor" : "sorun var"}`;
}
async function durumYenile() {
  try {
    const d = await api("/api/durum");
    pil("#d-kamera", d.kamera, "Kamera"); pil("#d-role", d.role, "Röle"); pil("#d-okuma", d.okuma_programi, "Plaka okuma");
    if (d.okuma_programi) canli.baslat(); else if (canli.calisiyor) canliDurdur();
    if (canli.calisiyor) return;
    $("#onizleme").classList.toggle("eski", !d.okuma_programi);
    const yas = d.onizleme_yasi_sn;
    $("#onizleme-not").textContent = d.okuma_programi ? "Canlı görüntüye bağlanılıyor…"
      : yas == null ? "Plaka okuma programı çalışmıyor."
      : `Plaka okuma çalışmıyor · son görüntü ${yas < 120 ? yas + " sn" : yas < 7200 ? Math.round(yas / 60) + " dk" : Math.round(yas / 3600) + " saat"} önce`;
  } catch {
    for (const [id, ad] of [["#d-kamera", "Kamera"], ["#d-role", "Röle"], ["#d-okuma", "Plaka okuma"]]) pil(id, false, ad);
    if (canli.calisiyor) canliDurdur();
    $("#onizleme-not").textContent = "Panele ulaşılamıyor. Sistem kapalı olabilir.";
  }
}

// Canli goruntu: okuma calisirken kare kare (canli.js), degilse 3 sn'de bir son resim
const canli = canliIzleyici($("#onizleme"), (iyi) => {
  $("#onizleme").classList.toggle("eski", !iyi); $("#canli-etiket").hidden = !iyi;
  if (iyi) { $("#onizleme").hidden = false; $("#onizleme-yok").hidden = true; }
  $("#onizleme-not").textContent = iyi ? "" : "Görüntü koptu, yeniden bağlanılıyor…";
});
function canliDurdur() { canli.durdur(); $("#canli-etiket").hidden = true; onizlemeYenile(); }
function onizlemeYenile() {
  if (canli.calisiyor) return;
  const img = $("#onizleme"), yeni = new Image();
  yeni.onload = () => { img.src = yeni.src; img.hidden = false; $("#onizleme-yok").hidden = true; };
  yeni.onerror = () => { img.hidden = true; $("#onizleme-yok").hidden = false; };
  yeni.src = "/onizleme.jpg?t=" + Date.now();
}

// --- Grafikler (kutuphanesiz SVG) ---
// Tek eksen; bugun = cubuk (seri 1), dun = cizgi (seri 2). Uzerine gelince ipucu.
function ipucuKur(kutu) {
  let ip = kutu.querySelector(".ipucu");
  if (!ip) { ip = el("div", { class: "ipucu", hidden: "" }); kutu.append(ip); }
  return ip;
}
function ustSinir(enCok) {
  // eksende kesirli sayi cikmasin: ust sinir cift sayi (yarisi da tam sayi)
  if (enCok <= 4) return 4;
  const adim = enCok < 10 ? 2 : Math.pow(10, Math.floor(Math.log10(enCok))) / 2;
  return Math.ceil(enCok / adim) * adim;
}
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
  bugun.forEach((v, i) => {
    if (!v) return;
    const h = Math.max(2, v / enCok * yuk), r = Math.min(4, cg / 2);
    // ust koseler yuvarlak, taban duz (cubuk tabana oturur)
    const x0 = x(i) - cg / 2, y0 = ust + yuk - h;
    s.append(svgEl("path", { class: "cubuk", d: `M${x0},${ust + yuk}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + cg - r}Q${x0 + cg},${y0} ${x0 + cg},${y0 + r}V${ust + yuk}Z` }));
  });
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
    ip.hidden = false;
    ip.replaceChildren(el("b", {}, `${String(i).padStart(2, "0")}:00–${String(i).padStart(2, "0")}:59`), el("br"),
      `Bugün: ${bugun[i]} araç`, el("br"), `Dün: ${dun[i]} araç`);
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
    const h = g.toplam ? Math.max(2, g.toplam / enCok * yuk) : 0, x0 = x(i) - cg / 2, y0 = ust + yuk - h, r = Math.min(4, h);
    if (h) s.append(svgEl("path", { class: "cubuk", d: `M${x0},${ust + yuk}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + cg - r}Q${x0 + cg},${y0} ${x0 + cg},${y0 + r}V${ust + yuk}Z`, opacity: i === n - 1 ? 1 : 0.55 }));
    const deger = svgEl("text", { class: "eksen", x: x(i), y: y(g.toplam) - 4, "text-anchor": "middle" }); deger.textContent = g.toplam; s.append(deger);
    const t = svgEl("text", { class: "eksen", x: x(i), y: Y - 4, "text-anchor": "middle" });
    t.textContent = i === n - 1 ? "Bugün" : GUN_ADI[new Date(g.tarih + "T12:00").getDay()]; s.append(t);
    const vurucu = svgEl("rect", { class: "vurucu", x: x(i) - gen / n / 2, y: ust, width: gen / n, height: yuk + alt });
    vurucu.addEventListener("pointerenter", () => {
      const ip = ipucuKur(kutu), olcek = G / s.getBoundingClientRect().width;
      ip.hidden = false; ip.replaceChildren(el("b", {}, g.tarih.split("-").reverse().join(".")), el("br"), `${g.toplam} geçiş · ${g.izinsiz} izinsiz`);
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
  $("#o-toplam").textContent = b.toplam; $("#o-tekil").textContent = `${b.tekil_plaka} farklı araç`;
  $("#o-acilan").textContent = b.acilan; $("#o-oran").textContent = b.toplam ? `geçişlerin %${Math.round(b.acilan / b.toplam * 100)}'i` : " ";
  $("#o-izinsiz").textContent = b.izinsiz; $("#o-elle").textContent = b.elle;
  $("#o-kalite").textContent = o.kalite.ortalama_guven != null ? `okuma güveni %${Math.round(o.kalite.ortalama_guven * 100)}` : " ";
  saatlikCiz($("#g-saatlik"), o.saatlik.bugun, o.saatlik.dun);
  gunlukCiz($("#g-gunluk"), o.gunluk);
}

// --- Zaman cizelgesi ---
function kararRozeti(g) {
  const b = g.bariyer || "";
  const tur = b === "ACILDI" || b === "IZINLI_TEST" ? "acildi" : b === "IZINSIZ" || b === "HATA" ? "izinsiz" : "diger";
  return el("span", { class: "karar " + tur }, ikon(tur === "acildi" ? "tamam" : tur === "izinsiz" ? "carpi" : "el"),
    BARIYER_YAZI[b] || (g.olay?.startsWith("manuel") ? "Elle" : "—"));
}
async function gecisYenile() {
  const liste = await api("/api/gecisler?adet=8");
  const ul = $("#cizelge");
  if (!liste.length) { ul.replaceChildren(el("li", { class: "text-secondary small" }, "Henüz geçiş kaydı yok.")); return; }
  ul.replaceChildren(...liste.map((g) => {
    const okuma = g.okuma_sayisi ? `${g.okuma_sayisi} okuma · uyum %${Math.round(parseFloat(g.uyum_orani || 0) * 100)} · güven %${Math.round(parseFloat(g.ortalama_guven || 0) * 100)}` : "elle açma";
    return el("li", {},
      el("span", { class: "zaman" }, (g.saat || "").slice(0, 5)),
      g.dosya ? el("img", { class: "foto", src: "/kayit/" + encodeURIComponent(g.dosya), loading: "lazy", alt: "" }) : el("span", { class: "foto" }),
      el("div", { class: "bilgi" }, plakaRozet(g.plaka), el("div", { class: "kalite mt-1" }, okuma)),
      kararRozeti(g));
  }));
}

// --- Bekleyen istekler ---
async function istekYenile() {
  const l = await api("/api/istekler");
  $("#istek-sayi").hidden = !l.length; $("#istek-sayi").textContent = l.length;
  $("#ana-sayac").hidden = !l.length; $("#ana-sayac").textContent = l.length;
  if (!l.length) { $("#istekler").replaceChildren(el("div", { class: "text-secondary small" }, "Bekleyen istek yok.")); return; }
  $("#istekler").replaceChildren(...l.map((i) => el("div", { class: "d-flex align-items-center gap-2 py-2 border-top" },
    plakaRozet(i.gorunen || i.plaka),
    el("div", { class: "flex-grow-1 small" }, el("div", {}, `${i.tur === "misafir" ? "Misafir" : "Araç"} · ${i.daire}`), el("div", { class: "text-secondary" }, i.kisi)),
    el("button", { class: "btn btn-sm btn-success", type: "button", onclick: () => istekKarar("onayla", i) }, "Onayla"),
    el("button", { class: "btn btn-sm btn-outline-danger", type: "button", onclick: () => istekKarar("reddet", i) }, "Reddet"))));
}
async function istekKarar(ne, i) {
  const p = i.gorunen || i.plaka;
  if (!confirm(ne === "onayla" ? `${p} onaylansın mı? Kapı bu plakaya açılacak.` : `${p} isteği reddedilsin mi?`)) return;
  try { await api("/api/istekler/" + ne, { no: i.id }); bildir(ne === "onayla" ? "Onaylandı" : "Reddedildi"); }
  catch (e) { bildir(e.message, true); }
  istekYenile().catch(() => {});
}

// --- Bariyer, hesap, saat ---
$("#bariyer-ac").addEventListener("click", async (ev) => {
  if (!confirm("Bariyer şimdi açılsın mı?")) return;
  const d = ev.currentTarget; d.disabled = true;
  try { await api("/api/bariyer/ac", {}); bildir("Bariyer açıldı"); gecisYenile(); istatistikYenile(); }
  catch (e) { bildir(e.message, true); }
  finally { setTimeout(() => (d.disabled = false), 1500); }
});
$("#cikis").addEventListener("click", async () => { try { await api("/api/cikis", {}); location.reload(); } catch (e) { bildir(e.message, true); } });
api("/api/ben").then((b) => { $("#ben").textContent = b.ad || b.kullanici; }).catch(() => {});
const saatYaz = () => { $("#saat").textContent = new Date().toLocaleString("tr-TR", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }); };

// --- Baslat ---
saatYaz(); durumYenile(); onizlemeYenile(); istatistikYenile();
gecisYenile().catch((e) => bildir(e.message, true)); istekYenile().catch(() => {});
setInterval(saatYaz, 30000);
setInterval(durumYenile, 5000);
setInterval(onizlemeYenile, 3000);
setInterval(() => { gecisYenile().catch(() => {}); istatistikYenile(); }, 5000);
setInterval(() => istekYenile().catch(() => {}), 10000);
