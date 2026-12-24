# Colophon

**Kuruluşunuzun belgelerine soru sorun. Yanıttaki her cümle kaynağını gösterir ve kaynağın onu destekleyip desteklemediğini söyler.**

**[Arayüzü deneyin](https://yagizbsrn04-cpu.github.io/colophon/tr/)** (örnek içerik, gerçek yanıt yok) · [English](README.md) · [Mimari](docs/ARCHITECTURE.md) · [Tanıtım senaryosu](docs/DEMO.tr.md)

![İngilizce bir PDF'ten yanıtlanan Türkçe soru, yanında alıntısıyla](docs/images/answer.png)

*Yerel modelin gerçek bir yanıtı: soru Türkçe, belge İngilizce. Yeşil çizgi, kaynağın desteklediği cümleyi gösterir.*

Her şey kendi bilgisayarınızda çalışır. Arama, yanıtlar ve denetim açık modellerle yapılır. Ücretli hizmet yoktur, hiçbir metin bilgisayardan çıkmaz.

## Kısaca ne işe yarar?

Bir şirkette yüzlerce sözleşme, kılavuz ve rapor var. Biri, bir sözleşmenin ne zaman iptal edilebileceğini merak ediyor. Dosyaları tek tek açmak yerine soruyu yazıyor. Yanıt, belgenin adını ve sayfasını söylüyor, dayandığı cümleyi de gösteriyor.

Genel bir sohbet robotundan farkı:

- Modelin eskiden öğrendiklerinden değil, sizin belgelerinizden yanıt verir.
- Her cümle kaynağını gösterir. Belgelerde yanıt yoksa bunu söyleyecek şekilde yapılmıştır.
- Belgeler bilgisayarınızda kalır, herkes yalnızca okuma izni olan belgelerden yanıt alır.

Yine de yanılabilir. Önemli bir karardan önce kaynağa bakın.

## Şirketlerin ne işine yarar?

| Ekip | Belgelerinizden yanıtlayabileceği bir soru |
| --- | --- |
| **Hukuk ve satın alma** | Bu tedarik sözleşmesini ne zaman feshedebiliriz, maliyeti ne olur? |
| **İnsan kaynakları** | Yeni başlayan bir çalışanın kaç gün izni var? |
| **Kalite ve üretim** | Prosedür, teslimattan önce hangi kontrolü istiyor? |
| **Destek ve satış** | Garantimiz bu durumu kapsıyor mu? |
| **Yönetim** | Bütün raporlar teslimat gecikmeleri hakkında ne diyor? (araştırma raporu olarak) |

- **Daha az arama:** On dosya açmak yerine tek soru sorulur, ilgili bölüm bir tık uzaktadır.
- **Denetlenebilir yanıtlar:** Her cümle kaynağını gösterir, kimse modele körü körüne güvenmek zorunda kalmaz.
- **Diller arası çalışma:** Türk ekip, Almanca bir sözleşme hakkında Türkçe soru sorabilir.
- **Herkes yalnızca kendi görebileceğini görür:** İzinler arama, yanıt ve raporların hepsinde geçerlidir.
- **Belgeler şirkette kalır:** Bulut hizmeti yoktur, soru başına ücret ödenmez.

Karar verenlere yardımcı olur, hukuki veya mesleki danışmanlığın yerini tutmaz.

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
