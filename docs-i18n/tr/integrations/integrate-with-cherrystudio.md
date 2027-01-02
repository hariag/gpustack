---
translation_status: translated
---

# Cherry Studio ile entegrasyon { #integrate-with-cherry-studio }

Cherry Studio, yerel olarak barındırılan LLM'lerden, gömme modellerinden ve yeniden sıralama özelliklerinden yararlanmak için TokenFlash ile entegre olur.

## Modelleri Dağıtma { #deploying-models }

1. TokenFlash kullanıcı arayüzünde, `Deployments` sayfasına gidin ve ihtiyacınız olan modelleri dağıtmak için `Deploy Model`'e tıklayın. İşte bazı örnek modeller:

    - qwen3-instruct-2507
    - qwen2.5-vl-7b
    - bge-m3
    - bge-reranker-v2-m3

2. Modelin Operasyonlarında, bu modelle nasıl entegre edileceğini görmek için `API Access Info`'ı açın:

## API Anahtarı Oluşturun { #create-an-api-key }

1. `Access Control` > `API Keys` sayfasına gidin ve ardından `Add API Key`'ye tıklayın.

2. Adı girin ve ardından `Save`'a tıklayın.

3. API anahtarını kopyalayın ve daha sonra kullanmak üzere kaydedin.

## TokenFlash'i Cherry Studio'ya entegre etme { #integrating-tokenflash-into-cherry-studio }

1. Cherry Studio’da `Settings` → `Model Provider` bölümünü açın. OpenAI uyumlu bir sağlayıcı ekleyin, adını `TokenFlash` olarak ayarlayıp etkinleştirin.

    - `API Key`: Önceki adımlardan kopyaladığınız API anahtarını girin.

    - `API Host`: `API Access Info` panelinde `Access URL`.

2. TokenFlash sağlayıcı yapılandırmasında "Yönet"e tıklayın ve ihtiyacınız olan modelleri etkinleştirin:

3. (İsteğe bağlı) API'yi test edin:

Yapılandırma sonrasında Cherry Studio ana sayfasına dönün ve modellerinizi kullanmaya başlayın.

## LLM'leri Kullanmak { #using-llms }

Yeni bir sohbette TokenFlash sağlayıcısının sohbet modelini seçip kısa bir mesaj gönderin. Liste boşsa dağıtımın çalıştığını ve API anahtarının ilgili rotaya erişebildiğini kontrol edin.

## Multimodal Modellerin Kullanımı { #using-multimodal-models }

1. Çok modlu bir model seçin:

2. Çok modlu sorular sorun:

## Bilgi Bankası Soru-Cevaplarını Geliştirmek için Yerleştirmeleri ve Yeniden Sıralamayı Kullanın { #use-embeddings-and-reranking-to-improve-knowledge-base-qa }

1. Bilgi Bankası yapılandırma sayfasını açın:

   ![KB ayarları](../assets/integrations/integration-cherrystudio-06.png)

2. Bilgi tabanı ekleyin:

3. Bilgi tabanına içerik ekleyin (örnek olarak “Notlar”ı kullanarak):

   ![KB içeriği ekle](../assets/integrations/integration-cherrystudio-09.png)

4. Ana sayfaya dönün ve bilgi tabanını kullanın Soru-Cevap:
