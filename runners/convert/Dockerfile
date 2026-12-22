# 文件转换 runner：Pandoc + LibreOffice headless（含中文字体），符合 D5 执行约束。
# 镜像较大（LibreOffice + Noto CJK），单独构建：docker compose --profile runners build runner-convert
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3-minimal \
        pandoc \
        libreoffice-writer \
        libreoffice-calc \
        libreoffice-impress \
        fonts-noto-cjk \
        fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -u 10001 -m -s /bin/sh appuser
COPY convert.py /usr/local/bin/convert-tool
RUN chmod 0555 /usr/local/bin/convert-tool

USER 10001
WORKDIR /work
ENTRYPOINT ["python3", "/usr/local/bin/convert-tool"]
