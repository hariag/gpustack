---
translation_status: translated
---

# TokenFlash ağ geçidi araçları { #tokenflash-gateway-tools }

## Kurulum ve yükseltme { #install-and-upgrade }

Önce veritabanını yedekleyin. Uyumlu web arayüzünü dağıtın ve sunucunun standart geçiş komutuyla `a32d619be702` ve sonraki geçişleri uygulayın. Bu sürüm yetkiler, MCP istemcileri, olaylar ve sürümlü ağ geçidi ilkeleri için tablolar ekler. Geri dönüşte sunucuyu ve veritabanını birlikte geri yükleyin.

Konsolu ve yayımlanan uç noktayı HTTPS üzerinden sunun. Ters vekil, iletilen başlıkların üzerine yazmalı ve özgün ana makine ile şemayı korumalıdır. Yalnızca bu vekile güvenin. Yetkilendirme başlıklarını, istek gövdelerini ve istemci oluşturma yanıtlarını kaydetmeyin. `TOKENFLASH_MCP_ORIGIN` değerini yol içermeyen dış HTTPS adresi olarak ayarlayın. URL içinde belirteç kullanmayın. Özel sertifika yetkilisinin sertifikalarını ilgili istemcilerin güven depolarına dağıtın.

`TOKENFLASH_MCP_RESTRICTED` değişkenine engellenecek hizmet tanımlayıcılarını virgülle ayırarak yazın. Her iki değişken için de değişiklikten sonra hizmeti yeniden başlatın. Sistem herhangi bir URL veya üçüncü taraf vekile kendiliğinden geçmez.

## Çalışma alanını bağlama { #enroll-a-workspace }

1. Konsolda oturum açıp çalışma alanını seçin. Kuruluş seçmeyen yöneticiler kişisel alanlarını kullanır. Yetki vermeden önce kullanıcıyı ve çalışma alanını doğrulayın.
2. **MCP → Bağlantılar** altında incelenmiş bir aracı etkinleştirin ve üyeleri tek tek seçin. Dış erişim ayrı izin gerektirir. Yalnızca katalogda bulunan öğelerde belge ve kurulum yönergeleri yer alır.
3. Salt okunur stok aracına `1200 80` girin. Sonuç 15 gündür. Altı yerel bağdaştırıcı internete çıkmadan sunucuda çalışır. Sonraki sohbetin modeli dışarıda çalışabilir. Göndermeden önce sonucu ve modeli kontrol edin.
4. Kişisel istemciler için dış erişime izin verin ve her kuruluma 1–30 gün geçerli ayrı bir belirteç verin. Sadece gerekli araçları seçin. Bir kez gösterilen belirteci istemcinin gizli bilgi deposuna veya ortam değişkenine kaydedin ve oluşturulan yapılandırmayı kullanın. Model API erişimi ayrı yapılandırılır.
5. Araç keşfini, örnek çağrıyı ve işlem kaydını kontrol edip istemciyi iptal edin. Bağlantılar araç sürümlerine sabitlenir. Yetki değişikliği sonrasında araç yeniden etkinleştirilirse yeni istemci kimlik bilgileri gerekir.

Sunucunun verdiği `POST /v2/gateway/published/{profile_id}/mcp` yolu Streamable HTTP ve JSON yanıtları kullanır. Sadece özel Bearer belirteci kabul edilir. Tarayıcı çerezi, API anahtarı, kuruluş değişikliği veya sorgu dizesi göndermeyin. İstemci yapılandırma örnekleri için [Codex](https://developers.openai.com/codex/mcp/), [Claude Code](https://code.claude.com/docs/en/mcp), [Hermes Agent](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp/), [WorkBuddy](https://open.workbuddy.cn/docs/connector) belgelerine bakın.

## Kapsam ve işletim { #scope-and-operations }

- Katalog statik üst verilerden oluşur. Uzak arama sabit belge hizmetleriyle sınırlıdır. Ağda çıkış trafiğini de kısıtlayın. Yerel hesaplamalar sınırlı ondalık girdilerle çalışır. NVIDIA kitaplığında kılavuzlar ve bağlantılar bulunur. Bağlantı açma, imaj çekme, eğitim ve çıkarım için ayrı ağ ve yetki koşulları geçerlidir.
- Konsolda, asistanda ve sohbet ekranında oturum açan kullanıcı aracı seçer, girdiyi inceler ve işlemi onaylar. Sonuçlar modele kendiliğinden gönderilmez. Asistana kaynak gönderildiğinde ilgili kısıtlı konuşmadaki yerleşik araçlar kapatılır. Sohbette modelin önerdiği araç da onay gerektirir.
- Ağ geçidi belirteç özetlerini ve işlem üst verilerini saklar. İşlem kayıtlarında çağrı metni ve sonuç bulunmaz. Modele gönderilen veya sohbette saklanan mesajlar geçerli veri ilkelerine tabidir.
- Eklenti ayarları tüm platformda geçerlidir. Yayımlamadan önce önizleyin. Geri dönüş için eski ayarları yeni sürüm olarak yayımlayın. Çalışma alanı izinlerini ayrı yönetin. Temel yetki, üyelik ve bağdaştırıcı denetimleri her zaman geçerlidir.
- Çıkarım ilkeleri sunucudaki sohbet tamamlama, metin tamamlama, Responses ve Messages yollarını kapsar. Ekler, görüntü içerikleri, doğrudan çalışan düğüm trafiği ve bağımsız harici istemciler kapsam dışındadır.

## Doğrulama { #verification }

Aşağıdaki komutu sınama bağımlılıklarının kurulu olduğu yalıtılmış ortamda çalıştırın. Gerçek sağlayıcı bilgisi gerekmez.

```sh
python -m pytest tests/gateway/test_mcp_transport.py tests/gateway/test_public_search.py tests/gateway/test_tf_permissions.py tests/gateway/test_tf_offline.py tests/gateway/test_tf_inference.py tests/routes/test_published_mcp.py -q
```

Yayımlamadan önce oturum açmamış kullanıcıların, üye olmayanların, eski izinlerin ve iptal edilmiş belirteçlerin reddedildiğini doğrulayın. Yerel örnekleri internet çıkışı kapalıyken tekrarlayın. Uzak belge hizmetlerini herkese açık teknik terimlerle ayrı sınayın.
