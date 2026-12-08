// Gorevli islemleri: kapiyi nedeniyle acma, elle giris/cikis, ziyaretci ve kargo kaydi, (gorevliye) arac ekleme.
// Yonetici paneli ve gorevli ekrani ayni parcayi kullanir: islemleriKur(kutu, { aracEkle }).
// Sayfa yalnizca sabit iskelet yazar; kullanici verisi her zaman el() ile metin olarak eklenir.

const KARGO_TUR = { kargo: "Kargo", kurye: "Kurye", yemek: "Yemek", diger: "Diğer" };
const saatKisa = (z) => (z || "").slice(11, 16);
const gunSaat = (z) => z ? `${tarihGoster(z.slice(0, 10))} ${saatKisa(z)}` : "";

// Kapiyi elle acmak: neden zorunlu (islem kaydina yazilir). Kepenkte zaten aciliyorsa sunucu uyari dondurur.
async function kapiyiAc(sonra) {
  const neden = prompt("Kapıyı neden açıyorsunuz? (örnek: kurye, plaka okunmadı, misafir)");
  if (neden === null) return;
  if (!neden.trim()) { bildir("Açıklama yazmadan kapı açılmaz", true); return; }
  try {
    const c = await api("/api/bariyer/ac", { aciklama: neden.trim() });
    bildir(c.uyari || "Kapı açıldı");
    sonra?.();
  } catch (e) { bildir(e.message, true); }
}

function islemleriKur(kutu, ayar = {}) {
  kutu.innerHTML = `
  <div class="row g-3">
    <div class="col-xl-6"><div class="kart h-100">
      <div class="kart-baslik"><svg class="ikon"><use href="/ui/ikonlar.svg#i-el"/></svg><h2>Elle giriş / çıkış</h2></div>
      <div class="kart-govde">
        <form class="row g-2" data-form="elle" autocomplete="off">
          <div class="col-sm-5"><label class="form-label small">Plaka</label><input class="form-control plaka-girdi" name="plaka" placeholder="34 ABC 123" required></div>
          <div class="col-sm-3"><label class="form-label small">Yön</label><select class="form-select" name="yon"><option value="giris">Giriş</option><option value="cikis">Çıkış</option></select></div>
          <div class="col-sm-4 d-flex align-items-end"><div class="form-check mb-2"><input class="form-check-input" type="checkbox" name="ac" id="elle-ac" checked><label class="form-check-label" for="elle-ac">Kapıyı aç</label></div></div>
          <div class="col-12"><input class="form-control" name="aciklama" placeholder="Neden? (zorunlu: plaka okunmadı, kamera arızalı…)" required maxlength="200"></div>
          <div class="col-12"><button class="btn btn-primary w-100">Kaydet</button></div>
        </form>
        <div class="form-text">Kamera plakayı okuyamadığında kullanın. Kim, ne zaman, neden yaptı işlem kaydında görünür.</div>
      </div></div></div>
    <div class="col-xl-6"><div class="kart h-100">
      <div class="kart-baslik"><svg class="ikon"><use href="/ui/ikonlar.svg#i-misafir"/></svg><h2>Ziyaretçi</h2>
        <span class="badge rounded-pill text-bg-primary sag" data-sayi="ziyaretci" hidden></span></div>
      <div class="kart-govde">
        <form class="row g-2 mb-3" data-form="ziyaretci" autocomplete="off">
          <div class="col-sm-6"><input class="form-control" name="ad" placeholder="Ad soyad" required maxlength="80"></div>
          <div class="col-sm-6"><select class="form-select" name="daire" data-daireler><option value="">Daire (isteğe bağlı)</option></select></div>
          <div class="col-sm-4"><input class="form-control plaka-girdi" name="plaka" placeholder="Plaka" maxlength="12"></div>
          <div class="col-sm-4"><input class="form-control" name="telefon" placeholder="Telefon" maxlength="20" inputmode="tel"></div>
          <div class="col-sm-4"><input class="form-control" name="neden" placeholder="Neden" maxlength="120"></div>
          <div class="col-12"><button class="btn btn-outline-primary w-100">Girişini kaydet</button></div>
        </form>
        <div class="small text-secondary mb-1">İçerideki ziyaretçiler</div>
        <ul class="cizelge" data-liste="ziyaretci"></ul>
      </div></div></div>
    <div class="col-xl-6"><div class="kart h-100">
      <div class="kart-baslik"><svg class="ikon"><use href="/ui/ikonlar.svg#i-disk"/></svg><h2>Kargo / kurye</h2>
        <span class="badge rounded-pill text-bg-warning sag" data-sayi="kargo" hidden></span></div>
      <div class="kart-govde">
        <form class="row g-2 mb-3" data-form="kargo" autocomplete="off">
          <div class="col-sm-6"><select class="form-select" name="daire" data-daireler required><option value="">Daire seçin</option></select></div>
          <div class="col-sm-6"><input class="form-control" name="alici" placeholder="Alıcı adı" maxlength="80"></div>
          <div class="col-sm-4"><input class="form-control" name="firma" placeholder="Firma" maxlength="40"></div>
          <div class="col-sm-4"><select class="form-select" name="tur"><option value="kargo">Kargo</option><option value="kurye">Kurye</option><option value="yemek">Yemek</option><option value="diger">Diğer</option></select></div>
          <div class="col-sm-4"><input class="form-control" name="aciklama" placeholder="Not" maxlength="200"></div>
          <div class="col-12"><button class="btn btn-outline-primary w-100">Kargoyu kaydet</button></div>
        </form>
        <div class="small text-secondary mb-1">Teslim bekleyenler</div>
        <ul class="cizelge" data-liste="kargo"></ul>
      </div></div></div>
    <div class="col-xl-6" data-arac-kutu hidden><div class="kart h-100">
      <div class="kart-baslik"><svg class="ikon"><use href="/ui/ikonlar.svg#i-arac"/></svg><h2>Araç ekle / pasife al</h2></div>
      <div class="kart-govde">
        <form class="row g-2 mb-3" data-form="arac" autocomplete="off">
          <div class="col-sm-4"><input class="form-control plaka-girdi" name="plaka" placeholder="34 ABC 123" required></div>
          <div class="col-sm-4"><input class="form-control" name="ad" placeholder="Sahibi" maxlength="80"></div>
          <div class="col-sm-4"><select class="form-select" name="daire" data-daireler><option value="">Daire</option></select></div>
          <div class="col-sm-4"><input class="form-control" name="marka" placeholder="Marka" maxlength="30"></div>
          <div class="col-sm-4"><input class="form-control" name="model" placeholder="Model" maxlength="30"></div>
          <div class="col-sm-4"><input class="form-control" name="renk" placeholder="Renk" maxlength="20"></div>
          <div class="col-12"><button class="btn btn-outline-primary w-100">Aracı kaydet</button></div>
        </form>
        <input class="form-control form-control-sm mb-2" data-arac-ara placeholder="Plaka ara (pasife almak için)…">
        <ul class="cizelge" data-liste="arac"></ul>
      </div></div></div>
  </div>`;
  const q = (s) => kutu.querySelector(s);
  if (ayar.aracEkle) q("[data-arac-kutu]").hidden = false;

  async function gonder(form, yol, veri, mesaj) {
    const d = form.querySelector("button"); d.disabled = true;
    try { const c = await api(yol, veri); bildir(c.uyari || mesaj); form.reset(); yenile(); ayar.sonra?.(); return true; }
    catch (e) { bildir(e.message, true); return false; }
    finally { d.disabled = false; }
  }
  const formVeri = (f) => Object.fromEntries(new FormData(f));
  q('[data-form="elle"]').addEventListener("submit", (ev) => {
    ev.preventDefault(); const f = ev.target, v = formVeri(f);
    gonder(f, "/api/elle_gecis", { ...v, ac: f.ac.checked }, v.yon === "giris" ? "Giriş kaydedildi" : "Çıkış kaydedildi");
  });
  q('[data-form="ziyaretci"]').addEventListener("submit", (ev) => { ev.preventDefault(); gonder(ev.target, "/api/ziyaretci", formVeri(ev.target), "Ziyaretçi girişi kaydedildi"); });
  q('[data-form="kargo"]').addEventListener("submit", (ev) => { ev.preventDefault(); gonder(ev.target, "/api/kargo", formVeri(ev.target), "Kargo kaydedildi"); });
  q('[data-form="arac"]').addEventListener("submit", (ev) => { ev.preventDefault(); gonder(ev.target, "/api/izinli", formVeri(ev.target), "Araç kaydedildi"); });

  async function ziyaretciCikis(z) {
    if (!confirm(`${z.ad} çıktı olarak işaretlensin mi?`)) return;
    try { await api("/api/ziyaretci/cikis", { no: z.id }); bildir("Çıkış kaydedildi"); yenile(); } catch (e) { bildir(e.message, true); }
  }
  async function kargoTeslim(k, iade) {
    const alan = iade ? "" : prompt(`${k.daire} için kargoyu kim teslim aldı?`, k.alici || "");
    if (alan === null || (!iade && !alan.trim())) return;
    if (iade && !confirm("Kargo iade edildi olarak işaretlensin mi?")) return;
    try { await api("/api/kargo/teslim", { no: k.id, teslim_alan: alan, iade }); bildir(iade ? "İade kaydedildi" : "Teslim kaydedildi"); yenile(); }
    catch (e) { bildir(e.message, true); }
  }
  async function aracDurum(a) {
    const ne = a.aktif ? "pasife alınsın" : "yeniden açılsın";
    if (!confirm(`${a.gorunen} ${ne} mı?${a.aktif ? " Pasif araç için kapı açılmaz." : ""}`)) return;
    try { await api("/api/arac/durum", { plaka: a.plaka, aktif: !a.aktif }); bildir("Kaydedildi"); aracYenile(); } catch (e) { bildir(e.message, true); }
  }
  const bos = (yazi) => el("li", { class: "text-secondary small" }, yazi);
  function sayac(ad, n) { const b = q(`[data-sayi="${ad}"]`); b.hidden = !n; b.textContent = n; }

  let araclar = [];
  async function aracYenile() {
    if (!ayar.aracEkle) return;
    araclar = await api("/api/izinli"); aracCiz();
  }
  function aracCiz() {
    const ara = q("[data-arac-ara]").value.toUpperCase().replace(/\s/g, "");
    const l = ara ? araclar.filter((a) => a.plaka.includes(ara)).slice(0, 8) : [];
    q('[data-liste="arac"]').replaceChildren(...(l.length ? l.map((a) => el("li", {}, plakaRozet(a.gorunen),
      el("div", { class: "bilgi small" }, el("div", {}, [a.ad, a.daire].filter(Boolean).join(" · ") || "-"),
        el("div", { class: "text-secondary" }, [a.marka, a.model, a.renk].filter(Boolean).join(" ") || "")),
      el("button", { type: "button", class: "btn btn-sm " + (a.aktif ? "btn-outline-danger" : "btn-outline-success"), onclick: () => aracDurum(a) },
        a.aktif ? "Pasife al" : "Aç"))) : [bos(ara ? "Eşleşen araç yok." : "Aramak için plaka yazın.")]));
  }
  q("[data-arac-ara]").addEventListener("input", aracCiz);

  async function yenile() {
    try {
      const [z, k, d] = await Promise.all([api("/api/ziyaretciler?iceride=1"), api("/api/kargolar?durum=bekliyor"), api("/api/site/daireler")]);
      sayac("ziyaretci", z.length); sayac("kargo", k.length);
      q('[data-liste="ziyaretci"]').replaceChildren(...(z.length ? z.map((x) => el("li", {},
        el("span", { class: "zaman" }, saatKisa(x.giris)),
        el("div", { class: "bilgi small" }, el("div", { class: "fw-semibold" }, x.ad),
          el("div", { class: "text-secondary" }, [x.daire && "Daire " + x.daire, x.plaka, x.neden].filter(Boolean).join(" · "))),
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary", onclick: () => ziyaretciCikis(x) }, "Çıktı"))) : [bos("İçeride ziyaretçi yok.")]));
      q('[data-liste="kargo"]').replaceChildren(...(k.length ? k.map((x) => el("li", {},
        el("span", { class: "zaman" }, x.gelis.startsWith(new Date().toLocaleDateString("sv")) ? saatKisa(x.gelis) : gunSaat(x.gelis)),
        el("div", { class: "bilgi small" }, el("div", { class: "fw-semibold" }, `Daire ${x.daire}`),
          el("div", { class: "text-secondary" }, [KARGO_TUR[x.tur], x.firma, x.alici].filter(Boolean).join(" · "))),
        el("button", { type: "button", class: "btn btn-sm btn-success me-1", onclick: () => kargoTeslim(x, false) }, "Teslim"),
        el("button", { type: "button", class: "btn btn-sm btn-outline-secondary", onclick: () => kargoTeslim(x, true) }, "İade"))) : [bos("Bekleyen kargo yok.")]));
      for (const s of kutu.querySelectorAll("[data-daireler]")) {
        if (document.activeElement === s) continue;  // acik secim yenilemede kapanmasin
        const secili = s.value, ilk = s.options[0];
        s.replaceChildren(ilk, ...d.map((x) => el("option", { value: x.ad }, x.blok ? `${x.ad} (${x.blok} blok)` : x.ad)));
        s.value = secili;
      }
    } catch { /* sunucuya ulasilamadi: sonraki turda yeniden denenir */ }
    aracYenile().catch(() => {});
  }
  yenile();
  setInterval(yenile, 15000);
  return { yenile };
}
