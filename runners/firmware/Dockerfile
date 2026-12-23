# 固件提取 runner：内置 Python 解包器 + 常用文件系统原生工具。
# 安全边界由 worker 的一次性容器参数提供：只读根、非 root、无网络、cap-drop、超时。
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        squashfs-tools \
        e2fsprogs \
        mtd-utils \
        device-tree-compiler \
        zstd \
        lz4 \
        cpio \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -u 10001 -m -s /bin/sh appuser
COPY extract.py /usr/local/bin/firmware-extract
RUN chmod 0555 /usr/local/bin/firmware-extract

USER 10001
WORKDIR /work
ENTRYPOINT ["python3", "/usr/local/bin/firmware-extract"]
