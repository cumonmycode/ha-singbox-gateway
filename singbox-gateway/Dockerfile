# Supervisor 2026.04+ не читает build.yaml, поэтому базовый образ и версии
# заданы только здесь. FROM фиксированный: более старый Supervisor без build.yaml
# подставил бы свой BUILD_FROM поверх значения ARG по умолчанию.
FROM ghcr.io/home-assistant/amd64-base:3.23

ARG SING_BOX_VERSION=1.14.8
ARG BYEDPI_VERSION=17.3

# ByeDPI работает под отдельным UID: sing-box исключает его трафик из TUN,
# иначе соединения ByeDPI снова попадали бы в sing-box и зацикливались.
RUN apk add --no-cache \
        python3 iproute2 iptables iptables-legacy nftables dnsmasq su-exec ca-certificates curl \
    && curl -fsSL "https://github.com/SagerNet/sing-box/releases/download/v${SING_BOX_VERSION}/sing-box-${SING_BOX_VERSION}-linux-amd64-musl.tar.gz" \
        | tar -xz -C /tmp \
    && install -m 755 "/tmp/sing-box-${SING_BOX_VERSION}-linux-amd64-musl/sing-box" /usr/local/bin/sing-box \
    && sing-box version \
    && curl -fsSL "https://github.com/hufrea/byedpi/releases/download/v0.${BYEDPI_VERSION}/byedpi-${BYEDPI_VERSION}-x86_64.tar.gz" \
        | tar -xz -C /tmp \
    && install -m 755 /tmp/ciadpi-x86_64 /usr/local/bin/ciadpi \
    && adduser -S -D -H -u 1080 byedpi \
    && rm -rf /tmp/*

COPY app/ /opt/gateway/app/
COPY run.sh /usr/local/bin/run.sh
RUN chmod 755 /usr/local/bin/run.sh \
    && find /opt/gateway -name '__pycache__' -prune -exec rm -rf {} + \
    && python3 -m compileall -q /opt/gateway/app

CMD ["/usr/local/bin/run.sh"]
