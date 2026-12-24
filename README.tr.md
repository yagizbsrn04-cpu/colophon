# Colophon

**Kuruluşunuzun belgelerine soru sorun. Yanıttaki her cümle kaynağını gösterir ve kaynağın onu destekleyip desteklemediğini söyler.**

**[Arayüzü deneyin](https://yagizbsrn04-cpu.github.io/colophon/tr/)** (örnek içerik, gerçek yanıt yok) · [English](README.md) · [Mimari](docs/ARCHITECTURE.md) · [Tanıtım senaryosu](docs/DEMO.tr.md)

![İngilizce bir PDF'ten yanıtlanan Türkçe soru, yanında alıntısıyla](docs/images/answer.png)

*Yerel modelin gerçek bir yanıtı: soru Türkçe, belge İngilizce. Yeşil çizgi, kaynağın desteklediği cümleyi gösterir.*

Her şey kendi bilgisayarınızda çalışır. Arama, yanıtlar ve denetim açık modellerle yapılır. Ücretli hizmet yoktur, hiçbir metin bilgisayardan çıkmaz.

## Neler yapar?

- **Çalışma alanı:** Belgelerinize soru sorarsınız. Yanıt yoksa uydurmaz, bunu söyler.
- **Kanıtlar:** Her cümle kaynağıyla karşılaştırılır: destekleniyor, kısmen destekleniyor veya desteklenmiyor.
- **Araştırma:** Bir konuyu sorulara böler, belgelerde tek tek arar ve kaynaklı bir rapor yazar.
- **Arama:** 13 dilde, hem sözcüklere hem anlama göre. Türkçe soru, Almanca sözleşmeyi bulur.
- **Bilgi:** PDF, Word, Excel, PowerPoint, metin ve CSV. Klasör, etiket, sürüm ve belge bazında erişim.
- **Google Drive:** Bir klasörü, kimin neyi görebileceğiyle birlikte güncel tutar.
- **Değerlendirme:** Yanıtların doğruluğunu, yanıtı bilinen sorularla ölçer.
- **Yönetim:** Roller, takımlar, davetler, API anahtarları, denetim kaydı ve sistem durumu.

![Cümleleri denetlenmiş bir araştırma raporu](docs/images/research.png)

## Kurulum (Windows)

1. [Docker Desktop](https://www.docker.com/products/docker-desktop/) kurun ve açın.
2. Bu projeyi indirin: yeşil **Code** düğmesi, sonra **Download ZIP**. Zip dosyasını bir klasöre çıkarın.
3. **BASLAT-TAM.bat** dosyasına çift tıklayın.
4. Site açılınca bir hesap oluşturun ve **Bilgi** sayfasından bir belge yükleyin.

İlk açılışta yaklaşık 3,3 GB model iner. 16 GB bellek önerilir. NVIDIA ekran kartı varsa yanıtlar saniyeler, yoksa dakikalar sürer.

## Ölçülen sonuçlar

| Ne | Sonuç |
| --- | --- |
| Otomatik testler | 338 arka uç, 64 birim, 170 tarayıcı testi, hepsi geçti ([kayıtlar](docs/evidence)) |
| Doğru pasaj ilk sırada (13 dilin her birinde 250 soru) | Aynı dilde %91,5, farklı dilde %85,2 |
| 40 kişi aynı anda, 2.000 belge, iki işlemci çekirdeği | Saniyede 81 istek, arama 0,6 sn |
| Gerçek modelin ilk yanıtları (5 soru, RTX 4050'li dizüstü) | 5'te 5 doğru, 10 cümleden 8'i destekleniyor, ortanca 6,3 sn |

Beş soru yalnızca bir ilk bakıştır, kalitenin kanıtı değildir.

## Sınırlar

- Küçük bir modelin denetimi yanılabilir. Okumaya yardım eder, kanıt sayılmaz.
- Google Drive bağlantısı bir taklitle test edildi, henüz gerçek hesapla denenmedi.
- E-posta gönderilmez: davet bağlantıları elle kopyalanır, unutulan parola sıfırlanamaz.
- Taranmış sayfalar okunmaz, yalnızca bildirilir.

## Lisans

[MIT](LICENSE), © 2026 Hasan Yağız Başaran. Modeller ve kütüphaneler kendi lisanslarına tabidir.

Claude (Anthropic) yardımıyla geliştirildi.
