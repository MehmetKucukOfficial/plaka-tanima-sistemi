// "Hesabım" penceresi: sifre degistirme ve kurtarma kodu (yonetici ve gorevli ekraninda ortak)
(() => {
  const kutu = document.createElement("dialog");
  kutu.style.cssText = "border:1px solid #c4c9d3;border-radius:10px;padding:18px;width:min(400px,92vw)";
  kutu.innerHTML = `
    <style>.hs label{display:block;margin:8px 0;font-size:14px;color:#1d2330}.hs input{width:100%;font:inherit;padding:8px;border:1px solid #c4c9d3;border-radius:6px}
    .hs h3{margin:0 0 4px;font-size:16px}.hs p{margin:6px 0;font-size:14px}.hs .kod{font:700 20px Consolas,monospace;letter-spacing:1px;background:#eef0f4;padding:10px;border-radius:6px;text-align:center;user-select:all;overflow-wrap:anywhere}</style>
    <div class="hs">
      <form data-f="sifre"><h3>Şifre değiştir</h3>
        <label>Şu anki şifre<input name="eski" type="password" autocomplete="current-password" required></label>
        <label>Yeni şifre (en az 8 karakter)<input name="yeni" type="password" minlength="8" autocomplete="new-password" required></label>
        <label>Yeni şifre tekrar<input name="yeni2" type="password" minlength="8" autocomplete="new-password" required></label>
        <p>Diğer cihazlardaki oturumlar kapanır, eski kurtarma kodu geçersiz olur.</p>
        <button>Değiştir</button></form>
      <hr style="margin:16px 0;border:0;border-top:1px solid #e3e6ec">
      <form data-f="kod"><h3>Kurtarma kodu</h3>
        <p data-a="durum"></p>
        <p>Şifrenizi unutursanız giriş ekranında bu kodla yenisini belirlersiniz. Kod bir kez kullanılır.</p>
        <label>Şu anki şifre<input name="sifre" type="password" autocomplete="current-password" required></label>
        <button>Yeni kod oluştur</button></form>
      <div data-a="sonuc" hidden><p>Bu kodu kâğıda yazıp güvenli yerde saklayın. <b>Bir daha gösterilmez.</b></p><p class="kod"></p></div>
      <p data-a="hata" role="alert" style="color:#c0392b;min-height:20px"></p>
      <p data-a="tamam" role="status" style="color:#1e8e4e"></p>
      <button type="button" data-a="kapat">Kapat</button>
    </div>`;
  document.body.append(kutu);
  // kodu olmayan, sifresini unutmadan once uyarilir: unuttuktan sonra kod alinamaz
  const serit = document.createElement("div");
  serit.hidden = true;
  serit.style.cssText = "background:#fdf3e1;color:#6b4510;padding:10px 24px;font-size:14px";
  serit.append("Kurtarma kodunuz yok. Şifrenizi unutursanız kendiniz yenileyemezsiniz. ");
  const simdi = document.createElement("button");
  simdi.type = "button"; simdi.textContent = "Şimdi kod oluştur"; simdi.style.marginLeft = "8px";
  simdi.addEventListener("click", () => { hesabimAc(); form("kod").scrollIntoView({ block: "end" }); form("kod").elements.sifre.focus(); });
  serit.append(simdi);
  document.querySelector("header").after(serit);
  const al = (a) => kutu.querySelector(`[data-a="${a}"]`), form = (f) => kutu.querySelector(`[data-f="${f}"]`);
  async function durum() {
    const b = await api("/api/ben");
    serit.hidden = b.kurtarma;
    al("durum").textContent = b.kurtarma ? "Kodunuz var. Yenisini oluşturursanız eskisi geçersiz olur." : "Henüz kodunuz yok.";
    al("durum").style.color = b.kurtarma ? "#1e8e4e" : "#c0392b";
  }
  function temizle() { al("hata").textContent = al("tamam").textContent = ""; }
  function kodSil() { al("sonuc").hidden = true; kutu.querySelector(".kod").textContent = ""; }
  window.hesabimAc = () => { form("sifre").reset(); form("kod").reset(); temizle(); kodSil(); durum().catch(() => {}); kutu.showModal(); };
  addEventListener("DOMContentLoaded", () => durum().catch(() => {}));  // api() sayfanin kendi betiginde
  al("kapat").addEventListener("click", () => kutu.close());
  kutu.addEventListener("close", kodSil);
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
