// "Hesabım" penceresi: sifre degistirme ve kurtarma kodu (yonetici ve gorevli ekraninda ortak)
(() => {
  const kutu = document.createElement("dialog");
  kutu.className = "hesap-kutu";  // gorunum panel.css'te
  kutu.innerHTML = `
    <div class="hs">
      <div class="d-flex align-items-center mb-3"><h2 class="h5 fw-bold m-0">Hesabım</h2>
        <button type="button" class="btn-close ms-auto" data-a="kapat" aria-label="Kapat"></button></div>
      <form data-f="sifre"><h3 class="h6 fw-semibold">Şifre değiştir</h3>
        <label class="form-label w-100 small">Şu anki şifre<input class="form-control mt-1" name="eski" type="password" autocomplete="current-password" required></label>
        <label class="form-label w-100 small">Yeni şifre (en az 8 karakter)<input class="form-control mt-1" name="yeni" type="password" minlength="8" autocomplete="new-password" required></label>
        <label class="form-label w-100 small">Yeni şifre tekrar<input class="form-control mt-1" name="yeni2" type="password" minlength="8" autocomplete="new-password" required></label>
        <p class="form-text mt-0">Diğer cihazlardaki oturumlar kapanır, eski kurtarma kodu geçersiz olur.</p>
        <button class="btn btn-primary w-100">Değiştir</button></form>
      <hr class="my-4">
      <form data-f="kod"><h3 class="h6 fw-semibold">Kurtarma kodu</h3>
        <p class="small fw-semibold mb-1" data-a="durum"></p>
        <p class="form-text mt-0">Şifrenizi unutursanız giriş ekranında bu kodla yenisini belirlersiniz. Kod bir kez kullanılır.</p>
        <label class="form-label w-100 small">Şu anki şifre<input class="form-control mt-1" name="sifre" type="password" autocomplete="current-password" required></label>
        <button class="btn btn-outline-primary w-100">Yeni kod oluştur</button></form>
      <div data-a="sonuc" class="alert alert-warning mt-3" hidden><p class="small mb-2">Bu kodu kâğıda yazıp güvenli yerde saklayın. <b>Bir daha gösterilmez.</b></p><p class="kod mb-0"></p></div>
      <p data-a="hata" role="alert" class="text-danger small mt-3 mb-0"></p>
      <p data-a="tamam" role="status" class="text-success small mt-2 mb-0"></p>
    </div>`;
  document.body.append(kutu);
  // kodu olmayan, sifresini unutmadan once uyarilir: unuttuktan sonra kod alinamaz
  const serit = document.createElement("div");
  serit.hidden = true;
  serit.className = "kod-serit";
  serit.append("Kurtarma kodunuz yok. Şifrenizi unutursanız kendiniz yenileyemezsiniz.");
  const simdi = document.createElement("button");
  simdi.type = "button"; simdi.textContent = "Şimdi kod oluştur"; simdi.className = "btn btn-sm btn-warning";
  simdi.addEventListener("click", () => { hesabimAc(); form("kod").scrollIntoView({ block: "end" }); form("kod").elements.sifre.focus(); });
  serit.append(simdi);
  document.querySelector("header").after(serit);
  const al = (a) => kutu.querySelector(`[data-a="${a}"]`), form = (f) => kutu.querySelector(`[data-f="${f}"]`);
  async function durum() {
    const b = await api("/api/ben");
    serit.hidden = b.kurtarma;
    al("durum").textContent = b.kurtarma ? "Kodunuz var. Yenisini oluşturursanız eskisi geçersiz olur." : "Henüz kodunuz yok.";
    al("durum").className = "small fw-semibold mb-1 " + (b.kurtarma ? "text-success" : "text-danger");
  }
  function temizle() { al("hata").textContent = al("tamam").textContent = ""; }
  function kodSil() { al("sonuc").hidden = true; kutu.querySelector(".kod").textContent = ""; }
  window.hesabimAc = () => { form("sifre").reset(); form("kod").reset(); temizle(); kodSil(); durum().catch(() => {}); kutu.showModal(); };
  addEventListener("DOMContentLoaded", () => durum().catch(() => {}));  // api() sayfanin kendi betiginde
  al("kapat").addEventListener("click", () => kutu.close());
  kutu.addEventListener("close", kodSil);
  kutu.addEventListener("click", (ev) => { if (ev.target === kutu) kutu.close(); });  // disari tiklayinca kapanir
  form("sifre").addEventListener("submit", async (ev) => {
    ev.preventDefault(); temizle();
    const f = ev.target.elements;
    if (f.yeni.value !== f.yeni2.value) { al("hata").textContent = "Yeni şifreler aynı değil"; return; }
    try { await api("/api/sifre", { eski: f.eski.value, yeni: f.yeni.value }); ev.target.reset(); kodSil(); al("tamam").textContent = "Şifre değişti. Yeni kurtarma kodu oluşturun."; await durum(); }
    catch (e) { al("hata").textContent = e.message; }
  });
  form("kod").addEventListener("submit", async (ev) => {
    ev.preventDefault(); temizle();
    try {
      const c = await api("/api/kurtarma", { sifre: ev.target.elements.sifre.value });
      ev.target.reset(); kutu.querySelector(".kod").textContent = c.kod; al("sonuc").hidden = false; await durum();
      al("sonuc").scrollIntoView();
    } catch (e) { al("hata").textContent = e.message; }
  });
})();
