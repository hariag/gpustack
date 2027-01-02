---
translation_status: translated
---

# Dify ile entegrasyon { #integrate-with-dify }

Dify, yerel olarak dağıtılan LLM'lerden, gömme modellerinden, yeniden sıralamadan, görüntü oluşturmadan, Konuşmadan Metne ve Metinden Konuşmaya yeteneklerinden yararlanmak için TokenFlash ile entegre olabilir.

## Modelleri Dağıtma { #deploying-models }

1. TokenFlash kullanıcı arayüzünde, `Deployments` sayfasına gidin ve ihtiyacınız olan modelleri dağıtmak için `Deploy Model`'e tıklayın. İşte bazı örnek modeller:

- qwen3-8b
- qwen2.5-vl-3b-instruct
- bge-m3
- bge-reranker-v2-m3

2. Modelin İşlemlerinde, bu modele nasıl entegre edileceğini görmek için `API Access Info`'ı açın.

## API Anahtarı Oluşturun { #create-an-api-key }

1. `Access Control` > `API Keys` sayfasına gidin ve ardından `Add API Key`'ye tıklayın.

2. Adı girin ve ardından `Save`'a tıklayın.

3. API anahtarını kopyalayın ve daha sonra kullanmak üzere kaydedin.

## TokenFlash'i Dify'a entegre etme { #integrating-tokenflash-into-dify }

1. Dify kullanıcı arayüzüne erişin, sağ üst köşeye gidin ve `PLUGINS`'e tıklayın, `Install from Marketplace`'i seçin, TokenFlash eklentisini arayın ve yüklemeyi seçin.

2. Kurulduktan sonra `Settings > Model Provider > TokenFlash`'e gidin, ardından `Add Model`'i seçin ve doldurun:

- Model Tipi: Modele göre model tipini seçin.

- Model Adı: Ad, TokenFlash'te dağıtılan model adıyla eşleşmelidir.

- Sunucu URL'si: `http://your-tokenflash-url`, konteynerin dahili ağını ifade ettiği için `localhost` kullanmayın. Özel bir bağlantı noktası kullanıyorsanız onu eklediğinizden emin olun. Ayrıca URL'ye Dify konteynerinin içinden erişilebildiğinden emin olun (bunu `curl` ile test edebilirsiniz).

- API Anahtarı: Önceki adımlardan kopyaladığınız API anahtarını girin.

Modeli eklemek için `Save`'e tıklayın:

Gerektiğinde diğer modelleri ekleyin, ardından `System Model Settings`'da eklenen modelleri seçin ve kaydedin:

Artık `Studio` ve `Knowledge`'deki modelleri kullanabilirsiniz, işte basit bir durum:

1. Bilgi oluşturmak ve belgelerinizi yüklemek için `Knowledge`'a gidin:

2. Parça Ayarlarını ve Alma Ayarlarını yapılandırın. Belge gömmeleri oluşturmak için gömme modelini, alma sıralamasını gerçekleştirmek için ise yeniden sıralama modelini kullanın.

3. Belgeleri başarıyla içe aktardıktan sonra `Studio`'da bir uygulama oluşturun, önceden oluşturulan bilgiyi ekleyin, sohbet modelini seçin ve onunla etkileşim kurun:

4. Modeli `qwen2.5-vl-3b-instruct` olarak değiştirin, önceden eklenen bilgi tabanını kaldırın, `Vision`'i etkinleştirin ve çok modlu girişi etkinleştirmek için sohbete bir resim yükleyin:
