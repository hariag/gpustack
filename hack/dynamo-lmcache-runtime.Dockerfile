# Only the validated linux/amd64, Python 3.12 stack is built here.
FROM nvcr.io/nvidia/ai-dynamo/vllm-runtime@sha256:d1ab20e548c64e7cb3077eeddf8a216463944b032b7f8b22f51a3cf1c4da1120
USER root
RUN printf '%s\n' 'lmcache==0.5.7.post1 --hash=sha256:8c05eaacdc7b68f84dc7f15d22ab17eb97da7745be8c0ec18a38b42c5766202e' >/tmp/lmcache-requirements.txt \
 && python3 -m pip install --index-url https://pypi.org/simple --only-binary=:all: --no-cache-dir --no-deps --require-hashes -r /tmp/lmcache-requirements.txt \
 && rm /tmp/lmcache-requirements.txt
COPY hack/dynamo-lmcache-vllm-adapter.py /tmp/tokenflash-lmcache-adapter.py
# Keep vLLM's built-in connector type: Dynamo PdConnector checks this type.
RUN p="$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
 && test -d "$p/lmcache/integration/vllm" \
 && test ! -e "$p/lmcache/integration/vllm/vllm_v1_adapter.py" \
 && install -m 0644 /tmp/tokenflash-lmcache-adapter.py "$p/lmcache/integration/vllm/vllm_v1_adapter.py" \
 && rm /tmp/tokenflash-lmcache-adapter.py
USER dynamo
