# vLLM에서 LMCache의 프리필 가속 성능 평가 { #evaluating-lmcache-prefill-acceleration-in-vllm }

LMCache는 대규모 배포 환경의 문제를 해결하기 위해 설계된 확장 가능한 LLM 추론용 KV 캐시 계층입니다. 이 문서에서는 LMCache가 vLLM의 추론 성능에 미치는 영향을 평가합니다. 특히 프리필 단계가 얼마나 빨라지는지, 워크로드 특성에 따라 효과가 어떻게 달라지는지 살펴봅니다.

## 결론 { #conclusions }

1. 캐시 적중률이 높으면 **LMCache로 프리필 속도를 크게 높일 수 있습니다**. 긴 컨텍스트(토큰 2만 개)를 사용하는 멀티턴 대화 실험에서 초당 입력 토큰 수는 최대 355.3% 증가했고 첫 토큰 응답 시간(TTFT)은 최대 58.8% 단축되었습니다.

2. **성능 개선 폭은 워크로드에 따라 크게 달라집니다.**
   - **효과가 큰 경우** 공통 접두사나 반복 패턴이 있는 멀티턴 대화
   - **효과가 작은 경우** 캐시를 재사용할 수 없는 무작위 입력

3. **청크 크기 최적화** 테스트한 구성에서는 기본 청크 크기인 256에서 가장 좋은 결과를 얻었습니다.

4. **캐시 미스가 발생하면 부가 비용이 듭니다.** 캐시를 전혀 재사용하지 못한 경우 성능이 3%~15% 떨어졌습니다. 따라서 접두사 패턴을 예측할 수 있는 워크로드에 LMCache를 사용하는 것이 좋습니다.

## 기술 배경 { #technical-background }

### LMCache 개요 { #lmcache-overview }

LMCache는 다음 기능으로 vLLM의 KV 캐시를 확장합니다.

| 구성 요소 | 설명 |
|-----------|-------------|
| CPU 오프로딩 | GPU 메모리 용량을 초과하는 데이터도 캐시에 보관 |
| 청크 단위 관리 | 청크 크기를 조정해 캐시를 효율적으로 저장하고 조회 |
| 다양한 백엔드 | 로컬 스토리지, Redis 및 Mooncake 같은 사용자 지정 백엔드 지원 |
| 분산 KV 캐시 | 여러 vLLM 인스턴스 간에 캐시 공유 |

### 주요 활용 사례 { #key-use-cases }

1. **접두사 캐시 적중률 개선** GPU 메모리 부족과 캐시 항목 축출로 인한 적중률 저하를 완화합니다.
2. **분산 캐시 공유** 여러 vLLM 인스턴스가 캐시를 공유할 수 있습니다.
3. **프리필과 디코딩 분리(PD 분리)** 두 단계를 별도로 배포하는 구성을 지원합니다.

## 실험 환경 { #experimental-setup }

- **모델** Qwen3-8B
- **하드웨어** NVIDIA RTX 4090 24GB
- **vLLM 버전** v0.10.1.1
- **벤치마크 방법** 멀티턴 대화 벤치마크

??? info "추론 서비스 실행 명령"

    ```bash
    # Standard vLLM serving
    vllm serve Qwen/Qwen3-8B

    # LMCache-enabled serving
    ##### lmcache_config.yaml
    chunk_size: 256
    local_cpu: true
    max_local_cpu_size: 50
    #####
    LMCACHE_CONFIG_FILE=/root/lmcache_config.yaml vllm serve /root/Qwen3-8B \
    --kv-transfer-config '{"kv_connector":"LMCacheConnectorV1", "kv_role":"kv_both"}'
    ```

??? info "벤치마크 스크립트"

    ```bash
    # Multi-turn bench scripts
    # Ref: https://github.com/vllm-project/vllm/tree/main/benchmarks/multi_turn

    ##### generate_multi_turn.json
    {
        "filetype": "generate_conversations",
        "num_conversations": 24,
        "text_files": ["pg1184.txt"],
        "print_stats": false,
        "prompt_input": {
            "num_turns": {
                "distribution": "uniform",
                "min": 12,
                "max": 18
            },
            "common_prefix_num_tokens": {
                "distribution": "constant",
                "value": 500
            },
            "prefix_num_tokens": {
                "distribution": "lognormal",
                "average": 4000,
                "max": 20000
            },
            "num_tokens": {
                "distribution": "uniform",
                "min": 120,
                "max": 160
            }
        },
        "prompt_output": {
            "num_tokens": {
                "distribution": "uniform",
                "min": 80,
                "max": 120
            }
        }
    }
    #####

    python benchmark_serving_multi_turn.py --model $MODEL_PATH --input-file generate_multi_turn.json --num-clients 10 --max-active-conversations 10
    ```

## 실험 결과 { #experimental-results }

### 멀티턴 대화 성능 { #multi-turn-conversation-performance }

#### 입력 토큰 5천 개 { #5k-input-tokens }
| 구성 | 입력 TPS | 총 TPS | 평균 TTFT(ms) | 평균 TPOT(ms) |
|---------------|-----------|-----------|----------------|----------------|
| LMCache 미사용 | 5849 | 5957 | 4350.48 | 48.47 |
| LMCache 사용 | 9426 (+61.2%) | 9592 | 2646.09 (-39.2%) | 30.60 (-36.9%) |

#### 입력 토큰 2만 개 { #20k-input-tokens }
| 구성 | 입력 TPS | 총 TPS | 평균 TTFT(ms) | 평균 TPOT(ms) |
|---------------|-----------|-----------|----------------|----------------|
| LMCache 미사용 | 4312.17 | 4335.71 | 5070.52 | 33.91 |
| LMCache 사용 | 7750.60 (+79.7%) | 7792.92 | 2091.00 (-58.8%) | 25.83 (-23.8%) |

#### 입력 토큰 2만 개 + 출력 토큰 1개 { #20k-input-tokens-1-output-token }
| 구성 | 입력 TPS | 총 TPS | 평균 TTFT(ms) |
|---------------|-----------|-----------|----------------|
| LMCache 미사용 | 7443.2 | 7443.6 | 4658.66 |
| LMCache 사용 | 33887.9 (+355.3%) | 33889.8 | 980.87 |

### 청크 크기 조정 { #tuning-chunk-size }

| 청크 크기 | 입력 TPS | 성능 향상률 | 평균 TTFT(ms) |
|------------|-----------|------------------|----------------|
| 64 | 33820.3 | +354.4% | 985.28 |
| 256 | 33887.9 | +355.3% | 980.87 |
| 1024 | 31634.0 | +325.0% | 1055.69 |

### 캐시 미스 발생 시 성능(무작위 데이터 세트) { #cache-miss-scenarios-random-dataset }

??? info "벤치마크 스크립트"

    ```
    vllm bench serve --model Qwen/Qwen3-8B --endpoint-type openai-chat --endpoint /v1/chat/completions --dataset-name random --random-input-len 1024 --random-output-len 128 --num-prompts 100 --seed 40
    ```

#### 입력 토큰 1천 개 { #1k-input-tokens }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 579.86 | 561.44 | -3.2% |
| 총 TPS | 5212.32 | 5046.72 | -3.2% |
| 평균 TTFT(ms) | 8886.36 | 9242.72 | +4.0% |
| 평균 TPOT(ms) | 42.08 | 43.47 | +3.3% |

#### 입력 토큰 8천 개 { #8k-input-tokens }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 77.87 | 66.77 | -14.3% |
| 총 TPS | 5060.79 | 4338.96 | -14.3% |
| 평균 TTFT(ms) | 80610.70 | 92682.22 | +15.0% |
| 평균 TPOT(ms) | 43.33 | 42.27 | -2.4% |

#### 입력 토큰 2만 개 { #20k-input-tokens_1 }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 22.97 | 21.77 | -5.2% |
| 총 TPS | 3698.09 | 3504.41 | -5.2% |
| 평균 TTFT(ms) | 277456.13 | 292811.62 | +5.5% |
| 평균 TPOT(ms) | 31.68 | 32.80 | +3.5% |



### 모든 요청이 GPU 메모리의 KV 캐시에 적중하는 경우 { #all-vram-kv-cache-hit-scenarios }

#### 입력 토큰 1천 개 { #1k-input-tokens_1 }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 5954.33 | 5752.71 | -3.3% |
| 총 TPS | 53589.01 | 51802.45 | -3.3% |
| 평균 TTFT(ms) | 3052.08 | 3247.10 | +6.4% |
| 평균 TPOT(ms) | 38.40 | 39.04 | +1.7% |

#### 입력 토큰 8천 개 { #8k-input-tokens_1 }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 3676.71 | 3656.30 | -0.6% |
| 총 TPS | 238986.41 | 237659.44 | -0.6% |
| 평균 TTFT(ms) | 5060.41 | 5326.37 | +5.3% |
| 평균 TPOT(ms) | 54.37 | 53.86 | -1.0% |

#### 입력 토큰 2만 개 { #20k-input-tokens_2 }
| 메트릭 | LMCache 미사용 | LMCache 사용 | 변화율 |
|--------|-----------------|---------------|---------|
| 출력 TPS | 2213.12 | 1972.32 | -10.9% |
| 총 TPS | 356312.70 | 317543.74 | -10.9% |
| 평균 TTFT(ms) | 9649.76 | 10109.51 | +4.8% |
| 평균 TPOT(ms) | 87.10 | 94.26 | +8.2% |

### 원격 스토리지 백엔드 성능(입력 토큰 2만 개 기준 TTFT) { #remote-storage-backend-performance-20k-tokens-ttft }

| 백엔드 | 캐시 미스(초) | 캐시 적중(초) | 속도 향상 배율 |
|---------|----------------|---------------|-------------------|
| lmcache_server | 0.739 | 0.324 | 2.28배 |
| Redis | 0.746 | 0.388 | 1.92배 |
| Mooncake (TCP) | 0.759 | 0.362 | 2.10배 |
