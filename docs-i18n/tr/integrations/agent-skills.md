---
translation_status: translated
---

# Ajan Becerileri { #agent-skills }

## Tek İstemle Bağlantı { #one-prompt-bootstrap }

Örnekteki URL’yi TokenFlash sunucunuzun adresiyle değiştirin ve aşağıdaki istemi Claude Code, Codex, OpenClaw veya Antigravity’ye yapıştırın.

```text
Read https://tokenflash.example.com/llms.txt and follow its links on this server.
Help me connect to the read-only /mcp endpoint over Streamable HTTP using TOKENFLASH_API_KEY from my environment.
Never ask me to paste a key into chat or print it. Verify access with tools/list.
Ask whether to read the skill online or install all four Markdown files locally, preserving references/.
Confirm the destination before writing files. Show the impact and get my explicit approval before every mutating REST request.
```

## Dahili Beceriler { #bundled-skills }

| Beceri | Dahil Edilen Dosyalar | Özet |
| --- | --- | --- |
| `tokenflash-model-management` | `SKILL.md`, `references/api.md`, `references/gotchas.md`, `references/openclaw.md` | Bir ajana, değişiklik yapan her istekten önce açık kullanıcı onayı alarak TokenFlash modellerini (Prefill/Decode ayrıştırması dahil) inceleme, dağıtma, ölçekleme, yeniden başlatma, yönlendirme, performans ölçümü yapma, geri alma ve sorun giderme konusunda rehberlik eder. |

## Keşif ve İndirme Uç Noktaları { #discovery-and-download-endpoints }

Bu herkese açık uç noktalar yalnızca statik belgeler sunar. API anahtarı gerekmez ve küme veya kiracı verileri paylaşılmaz.

- `GET /` yanıtı giriş noktasını `Link: </llms.txt>; rel="describedby"` başlığıyla bildirir.
- `GET /llms.txt` bir [llms.txt v2.1](https://llmstxt.org/) kılavuzu döndürür. Göreli bağlantıları dosyanın alındığı URL’ye göre çözümleyin.
- `GET /skills/<name>/<file_path>` bir Markdown dosyası döndürür. Örneğin `/skills/tokenflash-model-management/SKILL.md`.

## Çalışma Modları { #operating-modes }

`tokenflash-model-management` becerisi, her ikisi de TokenFlash'in yerleşik [Asistan](../user-guide/assistant.md) bileşeninden bağımsız olan iki iş akışını destekler:

1. **Yalnızca REST Modu**: `TOKENFLASH_URL` (sonda eğik çizgi olmadan) ve `TOKENFLASH_API_KEY` (`/v2` için `management` veya `*` kapsamlı anahtar) değerlerini ayarlayın. `/v1` sunum uç noktalarını doğrulamak için ayrı bir `inference` kapsamlı anahtar kullanıyorsanız `TOKENFLASH_INFERENCE_KEY` ayarlayın.
2. **MCP + Beceri Modu (Önerilen)**: Aynı yönetim API anahtarını kullanarak ajanınızı `<tokenflash-server-url>/mcp` adresindeki TokenFlash salt okunur [MCP Sunucusu](mcp-server.md) uç noktasına bağlayın ve `tokenflash-model-management` becerisini çevrimiçi okuyun veya yerel olarak kurun. Ajan, küme incelemesi, dağıtım/PD planlaması, fark önizlemeleri, istek izleme, sınırlı günlükler, metrikler ve çevrimdışı belge arama için `/mcp` araçlarını kullanır; REST çağrılarını ise yalnızca kullanıcı onaylı yazma işlemleri ve çıkarım kontrolleri için kullanır.

!!! note

    Modeller, rotalar, değerlendirmeler, revizyonlar ve performans ölçümleri için yönetim işlemleri, `management` (veya `*`) kapsamına sahip bir **Kuruluş Sahibi** veya **Platform Yöneticisi** API anahtarı gerektirir. Sabit bir kuruluşu olmayan Platform Yöneticisi anahtarları, belirli bir kuruluşu hedeflemek için `X-Organization-Id: <org-id>` başlığını gönderebilir.

## Beceri Kurulumu { #install-the-skill }

### TokenFlash Sunucunuzdan Doğrudan İndirme { #direct-download-from-your-tokenflash-server }

Salt okunur işlemler için dosyaları çevrimiçi okuyabilirsiniz. Elle kurulum için `skills_dir` değerini ajanınızın beceri dizinine ayarlayın. Claude Code için `$HOME/.claude/skills`, OpenClaw için `$HOME/.openclaw/workspace/skills` kullanın. Komutlar aynı adlı dört dosyanın üzerine yazar.

```bash
export TOKENFLASH_URL="https://tokenflash.example.com"
skills_dir="./.agents/skills"
name="tokenflash-model-management"
(
  set -e
  mkdir -p "$skills_dir/$name/references"
  for file in SKILL.md references/api.md references/gotchas.md references/openclaw.md; do
    curl -fsS "$TOKENFLASH_URL/skills/$name/$file" -o "$skills_dir/$name/$file"
  done
)
```

### Ortam Değişkenlerini Yapılandırma { #configure-environment-variables }

Ajanınızı başlatmadan önce kabuğunuzda kimlik bilgilerini dışa aktarın:

```bash
export TOKENFLASH_URL="https://tokenflash.example.com"
export TOKENFLASH_API_KEY="tokenflash_your_management_api_key"
# Optional: separate inference-scoped key for /v1 verification requests
export TOKENFLASH_INFERENCE_KEY="tokenflash_your_inference_api_key"
```

OpenClaw için alternatif olarak ortam değişkenlerini OpenClaw yapılandırmanızda `skills.entries` altında tanımlayabilirsiniz:

```json5
{
  skills: {
    entries: {
      "tokenflash-model-management": {
        enabled: true,
        env: {
          TOKENFLASH_URL: "https://tokenflash.example.com",
          TOKENFLASH_API_KEY: "tokenflash_your_management_api_key",
        },
      },
    },
  },
}
```

Ayrıca Claude Code veya OpenClaw için arka plan LLM olarak TokenFlash üzerinde barındırılan bir model kullanmak istiyorsanız [Claude Code ile Entegrasyon](integrate-with-claude-code.md) ve [OpenClaw ile Entegrasyon](integrate-with-openclaw.md) sayfalarına bakın.

## Onay İş Akışı ve Denetim İlişkilendirmesi { #approval-workflow-and-audit-correlation }

Beceri, ajana önceden onay alması talimatını verir. TokenFlash REST izinlerini denetler ancak kullanıcının işlemi sohbette onayladığını doğrulayamaz. En az ayrıcalığa sahip bir API anahtarı kullanın ve ajanda onay denetimlerini yapılandırın.

- **Ek onay gerektirmeyen salt okunur işlemler**: `GET` sorguları, `/mcp` araç çağrıları ve salt okunur yerleşim değerlendirmesi (`POST /v2/model-evaluations`).
- **Her değişiklikten önce açık onay**: Diğer herhangi bir `POST`, `PUT`, `DELETE` veya performans ölçümü durdurma (`PATCH /v2/benchmarks/{id}/state`) isteğini göndermeden önce ajan, hedef kuruluş ve kaynağı, tam parametreleri veya yapılandırma farkını ve beklenen etkiyi (yeniden başlatmalar, kesinti süresi, GPU tahsisi veya performans ölçümü yükü) sunar ve ardından açık onay bekler.
- **Kör yeniden deneme yok**: Zaman aşımı veya belirsiz yanıtlar durumunda ajan, oluşturma, yeniden başlatma, geri alma veya performans ölçümü değişikliklerini tekrarlamak yerine önce canlı kaynak durumunu okur.
- **Denetim başlıkları**: Beceri, harici ajanlara şu başlıkları ekleme talimatı verir:
  - `X-TokenFlash-Source: external-agent`
  - `X-TokenFlash-Correlation-Id: <uuid>` (isteğe bağlı; aynı iş akışına ait birden fazla isteği ilişkilendirmek için)

TokenFlash'in `ManagementAudit` mekanizması, yönetim değişikliklerinde (model oluşturma, güncelleme, yeniden başlatma, silme, revizyon geri alma ve rota değişiklikleri dahil) sunucu tarafından doğrulanan aktör, kuruluş, hedef kaynak ve sonucun yanında bu istemci ilişkilendirme ipuçlarını da kaydeder.

Her iki başlığı da istemci sağlar. İstekleri ilişkilendirmeye yararlar ancak çağıranın kimliğini veya kullanıcı onayını kanıtlamazlar. Aynı kimliği tekrar kullanmak yinelenen yazma işlemlerini önlemez. Aşağıdaki örnekte model güncellemesini onayladığınız ve istek gövdesini `approved-update.json` dosyasına kaydettiğiniz varsayılır. `MODEL_ID` için incelediğiniz modelin kimliğini, `REVIEWED_UPDATED_AT` için inceleme sırasındaki `GET /v2/models/{id}` yanıtının `updated_at` değerini aynen kullanın.

```bash
curl -fsS -X PUT "$TOKENFLASH_URL/v2/models/$MODEL_ID" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -H "X-TokenFlash-Expected-Updated-At: $REVIEWED_UPDATED_AT" \
  -H "Content-Type: application/json" \
  -H "X-TokenFlash-Source: external-agent" \
  -H "X-TokenFlash-Correlation-Id: 550e8400-e29b-41d4-a716-446655440000" \
  --data-binary @approved-update.json
```

## İlgili Belgeler { #related-documentation }

- [MCP Sunucusu](mcp-server.md) — Harici ajanları TokenFlash'in salt okunur `/mcp` Streamable HTTP uç noktasına bağlayın.
- [Asistan](../user-guide/assistant.md) — TokenFlash'in yerleşik Web Arayüzü Asistanını kullanın.
- [API Anahtar Yönetimi](../user-guide/api-key-management.md) — Kapsamlı `management` ve `inference` API anahtarları oluşturun.
