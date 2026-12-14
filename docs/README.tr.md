# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · Türkçe · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**Ne istediğini söyle, bilgisayarın yapsın.**

Akıllı bir model (Claude, GPT, Gemini, Grok, GLM ya da Ollama'daki kendi modelin) işi planlar ve promptları yazar. Donanımına göre seçilmiş küçük, açık Hugging Face modelleri de işi kendi bilgisayarında yapar. Kurulumdan sonra her şey uygulamanın içinden yürür.

![Explore](images/explore.png)

## Neler yapabilirsin?

- **Üret:** görsel, video, müzik, seslendirme, 3B model
- **Anla:** fotoğraf, ses kaydı, belge, tablo
- **Birleştir:** çiz, arka planını sil, 3B yap; hepsi tek cümlede
- **Keşfet:** tek tıkla başlayan 50'den fazla hazır akış

## Örnek çıktı

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

Bu şarkıyı yapay zekâ şu iki cümleden üretti:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## Kurulum

Python 3.11 ile 3.14 arası bir sürüm, Git ve internet bağlantısı gerekir.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

Kurulum betiği `.venv` klasörünü oluşturur ve NVIDIA ekran kartı bulursa PyTorch'un CUDA sürümünü seçer. Apple Silicon, Metal kullanır. Diğer bilgisayarlarda işlemci çalışır, bu da yavaştır.

## İlk adımlar

1. **Ayarlar** sayfasında bir hesap bağla: tarayıcıdan giriş yap (Claude Console, ChatGPT, OpenRouter) ya da API anahtarı gir (Gemini, Grok, Z.ai ve diğerleri). **Başka servis ekle**, OpenCode'un kullandığı [models.dev](https://models.dev) listesindeki uyumlu servisleri gösterir. Kullanım, sağlayıcı tarafında ücretli olabilir. Ollama ve LM Studio hesap istemez; büyük bir model seç, küçükler plan yapmayı çoğu zaman beceremez.
2. **Üret** sayfasına isteğini yaz ya da **Keşfet**'ten bir örnek seç.
3. **Başlat**'a bas. Gereken modeller ilk seferde kendiliğinden iner.
4. **Süreçler** sayfasından canlı izle. **Farklı kaydet**, sonuca uygun biçimleri sunar; şarkı için MP3, FLAC, M4A gibi.

![Processes](images/process.png)

## Sayfalar

- **Üret:** yaz ya da söyle, dosya ekle, akıllı modeli, akışı ve işi yapacak bilgisayarı seç. Biten işler **favori** olur
- **Keşfet:** hazır akışlar ve düz cümleyle yazdığın kendi akışların
- **Süreçler:** her adımın promptu, modeli ve sonucu
- **Personalar:** sesler ve karakterler. Yalnızca iznin olan sesleri klonla
- **Bilgi bankası:** her istekte bilinmesini istediğin bilgiler ve kurallar
- **Modeller:** her işin standart modeli
- **Tokenlar:** kullanım ve yaklaşık tutar
- **Depolama** ve **Sistem:** yer açma ve canlı donanım durumu

## Daha fazlası

### Bütün Hugging Face modelleri

**Hugging Face** sayfasında herkese açık bütün modellerde ara; bilgisayarının kaldırdıkları, tahmini bellek ihtiyacıyla listelenir. **Kendimi şanslı hissediyorum** düğmesi sana uyan rastgele bir model çeker ve onunla bir şey yaptırır.

![Bütün Hugging Face modelleri](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### Birden fazla bilgisayar

**Bilgisayarlar** sayfasında bu bilgisayar düşünür, ağındaki diğerleri işi yapar. Uygulamayı öbür bilgisayara da kur, orada **Bu bilgisayar diğerlerine yardım etsin** seçeneğini aç ve çıkan kodu burada yaz. Haritada kimin ne yaptığını canlı görürsün; bilgisayarlara isim verebilir, iş türlerini paylaştırabilir, çalışan bir adımı kesip başka bilgisayarda yeniden başlatabilirsin.

Yerel ağ ve Tailscale (100 ile başlayan) adresleri kullanılabilir. Başka bilgisayar bağlıyken iş başlamadan önce plan gösterilir: kim ne yapacak, ne kadar sürecek, bir bilgisayar bir adımı neden yapamıyor.

Herkese açık adresi olan bir bilgisayarı **kiraya verebilirsin**: her kullanıcının kendi anahtarı ve kredisi olur; süre, disk işlemi (IOPS), trafik, token ve 1.000 token başına ödenen tutar kullanıcı başına görünür. Kredi yalnızca bir sayıdır, parayı sen tahsil edersin. Anahtarı yalnızca güvendiğin kişilere ver: dosyaları senin bilgisayarında açılır. Ayrıntılar ve komutlar [İngilizce sürümde](../README.md#renting-out-a-computer).

![Birden fazla bilgisayar](images/cluster.png)

### Claude'dan kullanmak

**Ayarlar > Claude'a bağla** bölümü uygulamayı MCP sunucusu olarak Claude Desktop'a ve Claude Code'a ekler. Claude işi planlar, yerel modellerin yapar. Sen açana kadar kapalıdır.

## Modeller nasıl seçiliyor?

Her iş için tek bir standart model vardır; böylece aynı istek hep aynı modellerle çalışır. **Modeller** sayfasından değiştirebilirsin. İstekte başka bir modelin adını yazarsan o da kullanılabilir.

Uygulama bellek ihtiyacını ölçer ve yalnızca bilgisayarına sığan modelleri sunar. Pickle dosyaları ve model depolarındaki özel kodlar hiçbir zaman yüklenmez.

## Deneyim

Aynı istek tekrar gelince işe yarayan plan yeniden kullanılır; akıllı modele sorulmaz, token harcanmaz. Yeni isteklerde akıllı model, bu bilgisayarda neyin hata verdiğini ve neyin işe yaradığını bilerek başlar. Hepsi `experience.json` dosyasında, bilgisayarında kalır. Ayarlardaki **Deneyimini paylaş** modelleri, hataları ve hızı anlatan bir metin hazırlar, sana gösterir ve GitHub'da açar; kendiliğinden hiçbir şey gönderilmez.

## Güncelleme

Yeni bir sürüm çıkınca altta bir düğme görünür. Tıklayınca uygulama kapanır, güncellenir ve yeniden açılır. Kurulum olmazsa önceki sürüme döner. Git ile yapılmış kurulum gerekir.

## Depolama

Modeller uygulama klasöründeki `models/`, sonuçlar `outputs/` altında durur. İkisini taşımak için `HUGGING_FACE_STUDIO_HOME` ortam değişkenini kullan. **Depolama** sayfası uzun süredir kullanılmayan modelleri siler. Otomatik temizlik, sen açana kadar kapalıdır.

## Gizlilik

Bağladığın akıllı modele isteğin, donanım özetin, model listesi, seçtiğin bilgi bankası, eklediğin belgelerin metni, tabloların sütunları ve ilk satırları, bulunan etiketler ve yazıya dökülen kayıtlar gider. Ayarlardan kapatmadıkça fotoğraf ve videoların küçük önizlemeleri de gönderilir. Medya dosyalarının tamamı ve yerel modeller bilgisayarında kalır. Anahtarlar macOS Anahtar Zinciri'nde veya Windows Kimlik Bilgisi Yöneticisi'nde saklanır.

Bağladığın yardımcı bilgisayarlara yalnızca onların yapacağı adımların dosyaları ve promptları şifreli olarak gider. Kiralık bilgisayarın sahibi bunları okuyabilir. Claude bağlantısı açıkken Claude, işlerin sonuçlarını okuyabilir ve adını verdiğin dosyaları kullanabilir.

## Durum

Erken sürüm. 16 GB bellekli Apple M3 üzerinde geliştirildi. Kurulum ve açılış, NVIDIA GTX 1650 Ti (4 GB) kartlı Windows 11'de de çalışıyor; kurulum betiği PyTorch'un CUDA sürümünü seçti. Windows ve NVIDIA kartlarda üretim neredeyse hiç denenmedi. Arayüz Türkçe ve İngilizce. Kiraya verme tek bir Mac üzerinde, ayrı süreçler arasında denendi; internetteki bir sunucuda denenmedi.

## Lisans

Apache-2.0. Her modelin kendi lisansı vardır; sonuçları kullanmadan önce kontrol et. Bu bağımsız bir topluluk projesidir, Hugging Face ile bağı yoktur.

*Bu çeviri yapay zekâ ile hazırlandı. Düzeltmeler memnuniyetle karşılanır. Esas alınan metin [İngilizce sürümdür](../README.md).*
