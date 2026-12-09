// Yonetici, gorevli ve sakin ekranlarinin ortak yardimcilari: API cagrisi, bildirim, tema, plaka ve karar rozetleri.
// Gizli bilgi yoktur; veri /api/... adreslerinden oturumla gelir.
const $ = (s) => document.querySelector(s);
const BARIYER_YAZI = { ACILDI: "Açıldı", IZINSIZ: "İzinsiz", HATA: "Hata", IZINLI_TEST: "İzinli (test)", IZINLI_ACILMADI: "İzinli, açılmadı" };
const IKONLAR = "/ui/ikonlar.svg#i-";

function el(etiket, ozellik = {}, ...cocuklar) {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik)) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of cocuklar.flat()) if (c !== null && c !== undefined && c !== false) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return e;
}
const svgEl = (etiket, ozellik = {}) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", etiket);
  for (const [k, v] of Object.entries(ozellik)) e.setAttribute(k, v);
  return e;
};
const ikon = (ad) => { const s = svgEl("svg", { class: "ikon", "aria-hidden": "true" }); s.append(svgEl("use", { href: IKONLAR + ad })); return s; };

// Sag ustte kisa bildirim (Bootstrap toast). Sayfada #bildirim yoksa sessiz kalir.
function bildir(metin, hata = false) {
  const t = $("#bildirim");
  if (!t) return;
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

const tarihGoster = (t) => t ? t.split("-").reverse().join(".") : "";
// TR plaka gorunumlu rozet; elle acmada plaka yok
const plakaRozet = (metin, yok = "Elle") => el("span", { class: "plaka" + (!metin || metin === "-" ? " yok" : "") },
  el("span", {}, metin && metin !== "-" ? metin : yok));
function kararRozeti(g) {
  const b = g.bariyer || "", olay = g.olay || "";
  if (olay.startsWith("cikis")) return el("span", { class: "karar diger" }, ikon("cikis"), olay.includes("elle") ? "Çıkış (elle)" : "Çıkış");
  const tur = b === "ACILDI" || b === "IZINLI_TEST" ? "acildi" : b === "IZINSIZ" || b === "HATA" ? "izinsiz" : "diger";
  return el("span", { class: "karar " + tur }, ikon(tur === "acildi" ? "tamam" : tur === "izinsiz" ? "carpi" : "el"),
    (BARIYER_YAZI[b] && olay.includes("elle") ? BARIYER_YAZI[b] + " (elle)" : BARIYER_YAZI[b]) || (olay.startsWith("manuel") || olay.includes("elle") ? "Elle" : "—"));
}
// Site icindeki arac sayisi; plakasiz fotosel cikisi varsa sayi tahminidir (~)
const icerideYazi = (ic) => ic ? `içeride ${ic.tahmini ? "~" : ""}${ic.sayi}` : "";
const icerideAyrinti = (ic) => !ic ? "" : [ic.tahmini ? "Tahmini: fotosel çıkışlarında plaka okunmuyor." : "",
  ic.cikisi_bilinmiyor ? `${ic.cikisi_bilinmiyor} aracın çıkışı 24 saattir görülmedi.` : ""].filter(Boolean).join(" ");
// Dogrula kartlari: plaka okuma emin olamadi, kapi kendiliginden acilmadi; gorevli fotografa bakip karar verir.
// kutu: kartlarin cizilecegi yer (bos listede gizlenir). sonra: cevaptan sonra cagrilir.
let _dogrulaSon = "";
function dogrulaCiz(kutu, kartlar, sonra = () => {}) {
  if (!kutu) return;
  const o = JSON.stringify(kartlar || []);
  if (o === _dogrulaSon) return;
  _dogrulaSon = o;
  kutu.hidden = !kartlar || !kartlar.length;
  const cevapla = async (k, ac, dugme) => {
    dugme.disabled = true;
    try { await api("/api/dogrula", { no: k.no, ac }); bildir(ac ? "Kapı açıldı, giriş yazıldı" : "Kapı açılmadı"); }
    catch (e) { bildir(e.message, true); }
    _dogrulaSon = ""; sonra();
  };
  kutu.replaceChildren(...(kartlar || []).map((k) => {
    const ac = el("button", { type: "button", class: "btn btn-primary" }, ikon("bariyer"), " Kapıyı aç");
    const hayir = el("button", { type: "button", class: "btn btn-outline-secondary" }, "Açma");
    ac.addEventListener("click", () => cevapla(k, true, ac));
    hayir.addEventListener("click", () => cevapla(k, false, hayir));
    return el("div", { class: "kart dogrula mb-2", role: "alert" },
      el("div", { class: "kart-govde d-flex flex-wrap align-items-center gap-3" },
        k.dosya ? el("img", { class: "foto", src: "/kayit/" + encodeURIComponent(k.dosya), alt: "Okunan plaka" }) : null,
        el("div", { class: "flex-grow-1" },
          el("div", { class: "small text-secondary" }, "Plaka net okunamadı, kontrol edin:"),
          plakaRozet(k.plaka),
          el("div", { class: "small mt-1" }, k.listede ? `Listede: ${k.ad || "izinli"}` : "Listede yok",
            el("span", { class: "text-secondary" }, ` · ${k.okuma} okuma · güven %${Math.round((k.guven || 0) * 100)}`))),
        el("div", { class: "d-flex gap-2" }, ac, hayir)));
  }));
}
// Simulasyon kipinde her ekranin ustunde sabit uyari: deneme verisi gercek sanilmasin
function simulasyonBandi(acik) {
  let b = $("#sim-bant");
  if (!acik) { b?.remove(); return; }
  if (!b) document.body.prepend(el("div", { id: "sim-bant", class: "sim-bant", role: "status" },
    "SİMÜLASYON · gerçek kamera ve kapı kullanılmıyor, buradaki veriler deneme verisidir"));
}
// Durum isigi: renk ve yazi birlikte (yalniz renge guvenilmez)
function pil(id, iyi, ad) {
  const p = $(id); if (!p) return;
  p.classList.toggle("iyi", !!iyi); p.classList.toggle("kotu", !iyi);
  p.title = `${ad}: ${iyi ? "çalışıyor" : "sorun var"}`;
}

// --- Tema (acik/koyu): secim tarayicida hatirlanir ---
function temaSimgesi() {
  const d = $("#tema"); if (!d) return;
  d.replaceChildren(ikon(document.documentElement.dataset.bsTheme === "dark" ? "gunes" : "ay"));
}
$("#tema")?.addEventListener("click", () => {
  const yeni = document.documentElement.dataset.bsTheme === "dark" ? "light" : "dark";
  document.documentElement.dataset.bsTheme = yeni; localStorage.setItem("tema", yeni);
  temaSimgesi(); document.dispatchEvent(new Event("temadegisti"));
});
temaSimgesi();

// Ust menudeki hesap ve cikis dugmeleri (her ekranda ayni)
$("#cikis")?.addEventListener("click", async () => { try { await api("/api/cikis", {}); location.reload(); } catch (e) { bildir(e.message, true); } });
$("#hesabim")?.addEventListener("click", () => hesabimAc());
