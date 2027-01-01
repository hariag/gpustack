---
translation_status: translated
---

# Asistan { #assistant }

Sağ alt köşedeki **TokenFlash Asistanı** simgesini seçin. Güncel verileri görmek için **Beceriler** bölümünü açın. Bir sorunu araştırmak veya değişiklik taslağı hazırlamak için model seçip sohbete başlayın. Her değişikliği kendi onay kartında inceleyin.

## Oturum, bellek ve beceriler { #sessions-memory-and-skills }

Asistanın üst kısmındaki **Flash paneli** ile geçerli rolünüzü ve çalışma alanınızı kontrol edin.

- **Beceriler** yalnızca kullanabileceğiniz salt okunur kontrolleri gösterir. Sabit API uçlarına beceri adı, dil ve gerekirse tercih sürümü veya geçici oturum bilgisi gönderilir. Model gerekmez. Mesajlar ve ekler gönderilmez. Sonuçlar daha sonraki model geçmişine eklenmez.
- **Oturum** mesaj ve ek sayısını ve bağlam sınırını gösterir. Mesajlar, taslaklar ve ekler geçerli sekmenin belleğinde kalır. Asistan 30 dakika kullanılmazsa veya sekme kapatılırsa silinir. Yeni sekmeye aktarımda aynı oturum, çalışma alanı ve rol doğrulanır. İçerik bir kez aktarılır ve ilk sekmeden silinir.
- **Geçici oturum** boş başlar, küçültülünce temizlenir, kişisel belleği ve otomatik sayfa bağlamını kullanmaz ve aktarıma izin vermez. Model, gönderdiğiniz mesajları, ekleri ve izin verilen araç sonuçlarını yine de alabilir.
- **Bellek** isteğe bağlıdır. Yanıt biçimi, dil ve en fazla üç sık kullanılan beceri 1, 7 veya 30 gün saklanabilir. Sohbet metni, dosyalar, serbest talimatlar ve kimlik bilgileri kaydedilmez. Tercihleri duraklatabilir, yeniden kullanabilir veya silebilirsiniz. Duraklatma ve sürdürme süreyi uzatmaz. Yanıt tercihleri yerel modeller ve salt okunur kontroller için kullanılır. Harici sağlayıcılara veya kısıtlı isteklere gönderilmez. Cihazdaki model ve mesaj sınırı ayarları ayrıdır.
- **Erişim** geçerli rolü gösterir. Her kişi için ayrı hesap kullanın. Aynı hesap, çalışma alanı ve rolle giriş yapanlar kayıtlı tercihleri paylaşır. Ortak bilgisayarı bırakmadan önce çıkış yapın.

**Sohbeti temizle** taslakları, ekleri, yeniden deneme içeriğini ve kartları da siler. **Sekmeleri temizle** aynı tarayıcı profili, site, oturum ve çalışma alanındaki diğer sekmelere tarayıcı depolama bildirimleriyle temizleme isteği gönderir. Bu işlemler gönderilen işlemleri iptal etmez ve denetim, kullanım veya sağlayıcı kayıtlarını silmez. Sunucu her konuşma için araç seçim ipuçlarını bellekte en fazla 15 dakika tutar. Normal sohbet temizlendiğinde bu ipuçlarının silinmesi de istenir.

### Kayıtlı tercihlerimi nasıl silerim? { #forget-preferences }

**Flash paneli → Bellek** bölümünden tercihlerin silinmesini onaylayın. Bu işlem yalnızca geçerli hesap, çalışma alanı ve role ait tercihleri etkiler. Mevcut konuşmayı da silmek için sohbeti ayrıca temizleyin.

### Geçici sohbeti nasıl başlatırım? { #temporary-chat }

**Oturum** bölümünden **Geçici oturum** seçeneğini açın ve mevcut taslağın ve sohbetin silinmesini onaylayın. İşiniz bittiğinde paneli kapatın. Saklamak istediğiniz çalışmayı önce tamamlayın.

## Asistan Modelini Seçme ve Test Etme { #supported-models }

1. **Asistan ayarları** bölümünden sorularınızı yanıtlayacak modeli seçin. Modeli mesaj kutusunun altından da değiştirebilirsiniz.
2. **Araç çağrısını test et** düğmesine tıklayın. TokenFlash, modelden bir `get_resources` çağrısı ister ve aracı çalıştırmadan yanıtı doğrular. Test başarısız olursa bağlantıyı ve araç çağrısı desteğini kontrol edin veya başka bir model seçin.
3. Ayarları kaydedin ve “Model kataloğunu nerede bulabilirim?” diye sorun.

Liste boşsa aşağıdaki seçeneklerden birine erişebildiğinizi kontrol edin.

- En az bir hazır replikası olan, çalışan bir LLM. Dağıtım için oluşturulan özel rota size görünür olmalı, tek bir etkin hedef içermeli ve model adını geçersiz kılmamalıdır.
- Claude, Gemini veya OpenAI gibi desteklenen bir [Model Sağlayıcısında](model-provider-management.md) yapılandırılmış bir LLM. Harici bir hizmet kullanmadan önce [sağlayıcıya hangi verilerin gönderildiğini](#permissions-and-multi-tenancy) inceleyin.

!!! note

    - Kuruluş sahipleri ve platform yöneticileri kişisel alan dışında doğrudan sağlayıcı seçebilir. Üyeler ve kişisel alandaki kullanıcılar erişebildikleri dağıtılmış LLM’leri kullanabilir.
    - Model kısıtlamalı bir API anahtarı (`allowed_model_names` ayarlı) bir Model Sağlayıcıyı doğrudan çağıramaz.
    - Sağlayıcı bağlantıları `TOKENFLASH_PROVIDER_TEST_EGRESS_ALLOWLIST` ayarına uyar. Bkz. [Ortam Değişkenleri](../environment-variables.md#authentication-security).

## Dağıtım, Tanılama ve Performans Ölçümü Örnekleri { #capabilities-and-modes }

Aşağıdaki örnekler kuruluş sahipleri ve platform yöneticileri içindir ve kişisel alan dışında kullanılabilir. Kendi izinlerinizi ve kullanımınızı **Beceriler** bölümünde kontrol edin.

Varsayılan `auto` modu mesajınıza ve açık sayfaya göre araçları seçer. Aşağıdaki örneklerde kendi küme ve model adlarınızı kullanın. Asistan tercihlerinizi sorarsa seçeneklerden birini seçebilir veya kendi yanıtınızı yazabilirsiniz.

| Görev | Örnek istem |
| --- | --- |
| Dağıtım (`deploy`) | “[Model Kataloğunda](model-catalog.md) Qwen3-8B'yi bul. lab kümesinde tek bir GPU üzerinde bir replika çalıştırabilir miyim? Arka ucu, tahmini bellek kullanımını ve önerilen yerleşimi göster.” |
| Tanılama (`troubleshoot`) | “Bu örnek yeniden başlatıldıktan sonra çalışmadı. Son iki başlatma günlüğünü karşılaştır. Hataya ne yol açtı? Deneyebileceğim en küçük değişiklik nedir?” |
| Performans ölçümü (`optimize`) | “Bu model için 4 eşzamanlı istek, 512 giriş ve 128 çıkış tokeniyle bir temel ölçüm planla. Bittiğinde ilk tokene kadar geçen sürenin p95 değerini ve saniyedeki çıkış tokeni sayısını aynı yükteki önceki çalıştırmayla karşılaştır.” |

Yanıt sırasında art arda yapılan araç çağrıları tek bir ilerleme satırında gruplanır. Her adımın sonucunu ve araç adını görmek için satırı genişletin. Günlükler okunurken varsa örnek ve başlatma denemesi bilgileri de gösterilir. Çözülmemiş hatalar ilerleme satırında görünür. Yeniden deneme başarılı olduktan sonra da satırı genişleterek yeniden deneme sayısını ve ilk hatayı görebilirsiniz.

## Bağlam, Bahsetmeler ve Ekler { #context-mentions-and-attachments }

Kuruluş sahipleri ve yöneticiler yetkili oldukları dağıtım, örnek, worker, performans testi veya Playground sayfasını açıp soru sorabilir. `/` yazarak her istekte en fazla **3** kaynaktan bahsedebilirsiniz. Üyeler ve kişisel alandaki kullanıcılar yalnızca katalog öğelerine başvurabilir. Kaynak ve günlük sorguları işletim yetkisi gerektirir. Metin dosyaları ve bağlantılar ekleyebilirsiniz.

Görüntü destekli bir modelde her kullanıcı mesajına en fazla **4** görüntü (`png`, `jpeg`, `webp` veya `gif`) eklenebilir. Her base64 veri URI'si en çok **2.800.000 karakter** olabilir. İstekteki tüm görüntü veri URI'lerinin toplam sınırı, etkin bağlam penceresi dışındaki mesajlar da dahil olmak üzere **11.200.000 karakterdir**.

`/v2/assistant/chat` ve `/v2/assistant/chat/stream` isteklerinde en fazla **100 mesaj** gönderilebilir. İstek gövdesinin boyutu **32 MiB** ile sınırlıdır.

## Öneriyi İnceleme ve Uygulama { #confirmation-cards-and-safety }

Dağıtım, güncelleme, ölçekleme, yeniden başlatma, silme, geri alma ve performans ölçümü önerileri bir onay kartında gösterilir. Sohbete “evet” yazmak değişikliği göndermez.

1. **Kartı inceleyin.** Kuruluşu, hedefi, yapılandırma farklarını ve olası kesintileri kontrol edin. Yerleşim önizlemesi bellek kullanımını ve GPU yerleşimini tahmin eder, kaynak ayırmaz. Performans ölçümü gerçek istekler gönderir ve canlı trafiği yavaşlatabilir.
2. **Öneriyi düzenleyin.** Düzenlenebilir kartlarda JSON'u değiştirin ve kaynaklarla uyumluluğu tekrar kontrol etmek için **Uygula ve denetle**'yi seçin. Bu adım yalnızca önizlemeyi günceller. Alan kilitliyse veya model değiştiyse yeni bir öneri isteyin.
3. **Karttan onaylayın.** Son değişiklikleri ve varsa Prefill/Decode (PD) başlatma planını inceleyin. Başlatma ayarlarını kaydettikten sonra mevcut örnekler eski yapılandırmayla çalışmaya devam edebilir. **Kaydet ve yeniden başlat** seçeneğini yalnızca kesintiyi kabul edebiliyorsanız kullanın.
4. **Sonucu doğrulayın.** Başlangıç günlüklerini ve her replikanın veya PD rolünün hazır olduğunu kontrol edin. Ardından Playground'dan küçük bir çıkarım isteği gönderin. Ölçüm bitince eşdeğer yükleri karşılaştırın. Zaman aşımı olursa tekrar denemeden önce kaynağı inceleyin.

## İzinler ve Veri Paylaşımı { #permissions-and-multi-tenancy }

Sunucu çalışma alanını yüklerken, beceri çalıştırırken, araçları seçip çağırırken ve değişiklik gönderirken oturumu, kullanıcıyı, çalışma alanını, rolü ve kaynak izinlerini kontrol eder. Bunlar değiştiğinde eski işaret geçersiz olur. Sunucu bunu bir sonraki istekte denetler. Asistan açıkken yaklaşık 30 saniyede bir ve pencere yeniden odaklandığında doğrulama yapar. Değişiklik algılandığında sohbet ve taslak temizlenir.

| Rol | Asistanın Yapabilecekleri |
| --- | --- |
| **Kuruluş üyesi veya yönetici olmayan kişisel kullanıcı** | 5 kontrol. İzinler, erişilebilir modeller, kişisel kullanım, medya ve fatura. Sohbette belge ve katalog araması yapılabilir. Altyapı, günlükler, doğrudan sağlayıcı seçimi ve değişiklik önerileri kapalıdır. |
| **Kuruluş sahibi** | 19 kontrol. Kuruluşun kullanımını, faturasını, kaynaklarını ve hizmetlerini inceleyebilir. Yetkili kaynaklarda sorun araştırabilir ve dağıtım, model değişikliği, geri alma ve performans testi önerebilir. |
| **Platform yöneticisi, tüm platform** | 20 kontrol. Platform sağlığı dahildir. Sohbette yapılandırılmış sistem günlüklerini ve izin verilen kaynak kodu bölümlerini inceleyebilir. Kişisel belleğe yalnızca sahibi erişebilir. |
| **Platform yöneticisi, belirli kuruluş** | 17 kontrol. İşlemler seçilen kuruluş ve yetkili kaynaklarla sınırlıdır. Platform tanılaması, toplam kullanım ve fatura özetleri kapalıdır. |
| **Platform yöneticisi, kişisel alan** | 4 kontrol. İzinler, erişilebilir modeller, kişisel kullanım ve medya. Fatura, işletim tanılaması ve değişiklik önerileri kapalıdır. |

!!! warning "Seçilen modele gönderilen veriler"

    Harici sağlayıcıya mesajınız, yakın konuşma geçmişiniz, ekleriniz (dosya içerikleri, görüntüler ve günlük alıntıları dahil), sayfa bağlamı, bahsetmeler, araç tanımları ve sonuçları gönderilebilir. İzinlerinize ve göreve bağlı olarak sonuçlar kaynak adları, dağıtım ayarları, günlükler, metrikler, istek izleri veya kaynak kodu parçaları içerebilir. Salt okunur kontroller sırasında da değişiklikleri onaylamadan önce veri gönderilebilir.

    TokenFlash, tanılama çıktılarında ve varsayılan yapılandırma değerlerinde algıladığı bazı gizli bilgileri maskeler. Hassas bilgiler yine de kalabilir. Göndermeden önce kimlik bilgilerini ve özel verileri çıkarın, ilgili verileri işlemesine izin verilen bir model seçin.

### Kullanıcı veya rol değişirse ne olur? { #multiple-users-and-roles }

Her kişi kendi hesabını kullanmalıdır. Açık kalan sayfadaki sohbeti sıradaki kişi de görebilir. Kuruluş sahibinin rolü üyeye düşürüldüğünde eski işaretle gelen istekler reddedilir. Alan yeniden yüklendiğinde yalnızca beş kişisel kontrol kullanılabilir.

### Yönetici kişisel alanda fatura görebilir mi? { #personal-workspace-billing }

Hayır. Fatura özeti başka alanları içerebileceğinden yönetici kişisel alan veya kuruluş seçtiğinde bu sorgu kapatılır. Tüm platform görünümünde platform faturası gösterilir. Kuruluş sahibi kuruluşun, üye ise seçili alandaki kendi faturasını görür.

## Harici Yapay Zekâ Ajanları { #external-ai-agents }

Yerleşik Web Arayüzü Asistanını kullanmadan harici kodlama veya operasyon ajanlarını (örneğin Claude Code, Cursor veya OpenClaw) doğrudan TokenFlash'e bağlamak istiyorsanız şu sayfalara bakın:

- TokenFlash'in salt okunur Streamable HTTP `/mcp` uç noktası için [MCP Sunucusu](../integrations/mcp-server.md).
- [Ajan Becerileri](../integrations/agent-skills.md#one-prompt-bootstrap) ile harici bir ajanı `/llms.txt` üzerinden bağlayıp `tokenflash-model-management` becerisini okuyabilir veya kurabilirsiniz.

## Gelişmiş API Başvurusu { #api-endpoints }

Tarayıcı geçerli oturum ve kuruluş başlığıyla `GET /v2/assistant/workspace` çağrısı yapar. Dönen `scope` değerini sonraki istekler ve değişiklik onaylarında `X-TokenFlash-Assistant-Scope` başlığında gönderin. Her iki sohbet uç noktasında da gövdedeki `workspace_scope` alanına aynı değeri yazın. İşaret tek başına yetki vermez. Çalışma alanı çakışırsa eski sohbeti bırakıp alanı yeniden yükleyin. Tercih sürümü çakışırsa önce güncel ayarları okuyun.

Model uçlarına program aracılığıyla erişim için `management`, dağıtılmış modeller için ayrıca `inference` izni olan anahtar gerekir. Anahtar kişisel belleğe ve tarayıcıya özel becerilere erişim sağlamaz. MCP ayrı bir salt okunur araç listesi kullanır.

| Yöntem | Yol | Açıklama |
| --- | --- | --- |
| `GET` | `/v2/assistant/workspace` | İşareti, rolü, alanı, becerileri ve değişiklik önerme iznini getirir. |
| `GET`, `PUT`, `DELETE` | `/v2/assistant/memory` | Kendi tercihlerinizi yönetin. Güncellemede geçerli sürümü, silmede sürümü sorgu parametresi olarak gönderin. Yeni kayıtta saklama süresini belirtin. |
| `POST` | `/v2/assistant/inspect` | Model, mesaj veya ek kullanmadan izin verilen bir kontrolü çalıştırır. |
| `DELETE` | `/v2/assistant/conversations/{conversation_id}` | Geçerli oturumdaki sohbet için araç seçim ipuçlarını siler. |
| `GET` | `/v2/assistant/models` | Çağıran için kullanılabilir dağıtılmış LLM'leri ve uygun Model Sağlayıcı LLM'lerini listeler. |
| `GET` | `/v2/assistant/mentions` | Bahsedilebilir dağıtımları, worker'ları ve katalog kayıtlarını arar (isteğe bağlı `q` sorgu parametresi). |
| `POST` | `/v2/assistant/test` | Aracı çalıştırmadan bağlantıyı ve araç çağrısının biçimini doğrular. Başarılı olduğunda `204 No Content` döndürür. |
| `POST` | `/v2/assistant/chat` | Akışsız bir konuşma turu gönderir ve mesajı, kaynakları, soruları ve hazırlanan tüm eylem kartlarını alır. |
| `POST` | `/v2/assistant/chat/stream` | Server-Sent Events (`text/event-stream`) üzerinden akışlı bir konuşma turu gönderir; artımlı `text`, araç ilerlemesi, `done` ve `error` olaylarını yayar. |

`/v2/assistant/chat` ve `/v2/assistant/chat/stream` üzerindeki temel istek kontrolleri:

- `selection`: Hedef model (`{"source": "deployment", "model_id": <id>, "model": "<route-name>"}` veya `{"source": "provider", "provider_id": <id>, "model": "<model-name>"}`).
- `mode`: İsteğe bağlı yönlendirme modu (`auto`, `deploy`, `troubleshoot` veya `optimize`).
- `locale`: İsteğe bağlı yanıt dili ipucu (örneğin `en-US`, `zh-CN`, `ja-JP`, `ru-RU`, `tr-TR`).
- `context_messages`: Konuşma penceresinde tutulan son mesaj sayısı (varsayılan `10`, aralık `1`–`100`).
- `max_tool_rounds`: Tur başına maksimum araç çağırma yinelemesi (varsayılan `30`, aralık `1`–`50`).
