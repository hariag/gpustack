---
translation_status: translated
---

# Küme Dağıtımını Yükseltme { #upgrade-a-cluster-deployment }

TokenFlash, çalışan düğümlerini [kümeler](../user-guide/cluster-management.md) halinde düzenler. Bu sayfa, TokenFlash sunucusu yükseltildikten sonra bir kümenin çalışan dağıtımının yükseltilmesini kapsar.

!!! note

    1. Önce TokenFlash **server**'i yükseltin (bkz. [Docker](docker.md) aracılığıyla yükseltme veya [Helm](helm.md) aracılığıyla yükseltme), ardından küme dağıtımlarını yükseltin.

    2. Bir çalışanı sunucuyla **aynı sürüm**'e yükseltin. `main`(dev) veya sürüm adayı(rc) çalışan imajını kararlı bir sunucuyla karıştırmayın.

Yükseltme prosedürü, kümenin başlangıçta nasıl dağıtıldığını yansıtır (bkz. [Küme Yönetimi](../user-guide/cluster-management.md)): Docker kümesi için dağıtımı yeniden çalıştırın veya yeni imajı kullanarak bir Kubernetes kümesi için bildirimleri yeniden uygulayın.

## Docker Kümesi { #docker-cluster }

Docker kümesindeki çalışanlar, kümenin `Add Worker` adımındaki `docker run` komutuyla başlatılan kapsayıcılar olarak çalışır. Yeni imajı çekerek, eski kabı kaldırarak ve onu daha önce olduğu gibi **aynı argümanlar ve hacimlerle** yeniden oluşturarak her bir çalışanı yükseltin:

```bash
docker pull tokenflash/tokenflash:vx.y.z   # match the server version

docker stop tokenflash-worker
docker rm tokenflash-worker

docker run -d --name tokenflash-worker \
  ... \
  tokenflash/tokenflash:vx.y.z \
  --server-url http://your_tokenflash_server_url \
  --token your_cluster_registration_token \
  --advertise-address your_worker_ip
```

!!! tip

    TokenFlash kullanıcı arayüzünden hedef sürüm için güncel bir `docker run` komutu alabilirsiniz: `Clusters` sayfasında kümenin `Add Worker` adımını açın ve oluşturulan `Run command`'i kopyalayın.

### Mevcut Docker Worker'larında İzlemeyi Etkinleştirme { #enable-tracing-on-existing-docker-workers }

Sunucuda yerleşik Tempo etkinleştirildiğinde, yükseltilen Docker Worker'ları `4317` portunu açmadan kimlik doğrulamalı Sunucu API'si üzerinden izleri otomatik olarak iletir. Sunucu ile yerleşik Tempo arasındaki bağlantı karşılıklı TLS gerektirir.

Harici bir alıcıya geçmek için önce Sunucu kapsayıcısını `TOKENFLASH_TRACE_OTLP_ENDPOINT=<server-reachable-host>:<port>` ile yeniden oluşturun ve `TOKENFLASH_TRACE_INGEST_URL` değişkenini ayarlamayın. Ardından her Worker kapsayıcısını `-e TOKENFLASH_TRACE_OTLP_ENDPOINT=<worker-reachable-host>:<port>` ile yeniden oluşturun. Worker kimliğini korumak için mevcut Worker adını ve veri birimini kullanın.

Yükseltmeden sonra örneğe özel iz kimlik bilgilerini almak için mevcut model örneklerini yeniden başlatın.

## Kubernetes Kümesi { #kubernetes-cluster }

Kubernetes kümesindeki çalışanlar, küme kaydı sırasında uygulanan bildirimlerden TokenFlash Operatörü tarafından yönetilen DaemonSet'ler olarak dağıtılır. Yükseltmek için yeni sürüm için oluşturulan bildirimleri yeniden uygulayın:

1. `Clusters` sayfasına gidin ve yükseltmek istediğiniz Kubernetes kümesini bulun.
2. İşlemler sütunundaki üç nokta düğmesine tıklayın, ardından `Register Cluster`'ı seçin.
3. `Run command` adımına kadar olan adımları takip edin ve oluşturulan komutu kopyalayın.
4. Komutu, hedef küme için `kubectl`'in kurulu olduğu ve `kubeconfig`'in yapılandırıldığı bir ortamda çalıştırın. Bu, güncellenen bildirimleri yeniden uygular ve Operatör, çalışan DaemonSets'i yeni sürüme aktarır.

Çalışan bölmeleri `Ready`'e ulaştığında küme yeni sürümü çalıştırır.

Yalnızca Worker içeren bir Helm sürümü için oluşturulan kayıt yapılandırmasını yeniden uygulayın veya `tracing.endpoint` değerini Worker'ların ve çıkarım kapsayıcılarının erişebileceği alıcı adresine ayarlayın. Günlük dışa aktarımını `logging.endpoint` üzerinden ayrı olarak yapılandırın. Bkz. [Helm'i Yapılandırma](../user-guide/observability.md#configure-helm).

## Bulut Sağlayıcı Kümesi { #cloud-provider-cluster }

Bulut tarafından sağlanan kümeler için (örneğin, DigitalOcean), her çalışan düğümü, çalışan yapılandırmasını `/var/lib/tokenflash/config.yaml`'e yazan ve `/opt/tokenflash-run-worker.sh` aracılığıyla bir `tokenflash-worker` kapsayıcısını başlatan cloud-init tarafından önyüklenir. Mevcut bir düğümü yükseltmek için SSH'yi kullanın ve aynı yapılandırmayı ve birimleri yeniden kullanarak kapsayıcıyı yeni imajla yeniden oluşturun:

```bash
# SSH into the worker node, then:
NEW_IMAGE=tokenflash/tokenflash:vx.y.z   # match the server version

docker pull "$NEW_IMAGE"

docker rm -f tokenflash-worker

docker run -d --name tokenflash-worker \
  -e "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME=tokenflash-worker" \
  --restart=unless-stopped \
  --privileged \
  --network=host \
  -v /var/lib/tokenflash:/var/lib/tokenflash \
  -v /var/run/docker.sock:/var/run/docker.sock \
  "$NEW_IMAGE" \
  --config-file=/var/lib/tokenflash/config.yaml
```

!!! note

    **yeni sağlanan** düğümlerin (örneğin, bir çalışan havuzunun ölçeğinin büyütülmesinden) yeni sürümde de ortaya çıkması için, ayrıca kullanıcı arayüzündeki kümenin imaj yapılandırmasını da güncelleyin. Bkz. [Küme Yönetimi](../user-guide/cluster-management.md#operating-worker-pools).
