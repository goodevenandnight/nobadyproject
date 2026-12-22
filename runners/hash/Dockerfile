# 示例工具镜像：只读根 + 非 root + 无网络，符合 D5 执行约束
FROM python:3.12-alpine

RUN adduser -D -u 10001 appuser
COPY hash.py /usr/local/bin/hash-tool
RUN chmod 0555 /usr/local/bin/hash-tool

USER 10001
WORKDIR /work
ENTRYPOINT ["python3", "/usr/local/bin/hash-tool"]
