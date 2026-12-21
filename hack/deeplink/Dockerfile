FROM python:3.12-slim AS source
ADD https://codeload.github.com/DeepLink-org/DLRouter/tar.gz/4f902a862efd9aa02e0d7b284c935082e3861021 /tmp/dlrouter.tar.gz
RUN echo "1efded73fa157b25cb23a8828d18b778d641c8c8ea5d602bdde5da83ed5709f5  /tmp/dlrouter.tar.gz" | sha256sum -c - \
    && mkdir /src \
    && tar --extract --gzip --file /tmp/dlrouter.tar.gz --directory /src --strip-components=1 \
    && pip wheel --no-deps --wheel-dir /wheels /src

FROM python:3.12-slim
WORKDIR /app
COPY --from=source /wheels/ /wheels/
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt /wheels/dlrouter-0.1.0-py3-none-any.whl \
    && pip check
COPY --chmod=0644 router.py kv_residency.py kv_routing.py /usr/local/libexec/deeplink/
COPY --chmod=0755 docker-entrypoint.sh /usr/local/bin/deeplink-router
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/deeplink-router"]
