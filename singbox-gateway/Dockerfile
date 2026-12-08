# Supervisor 2026.04+ не читает build.yaml, поэтому базовый образ и версии
# заданы только здесь. FROM фиксированный: более старый Supervisor без build.yaml
# подставил бы свой BUILD_FROM поверх значения ARG по умолчанию.
ARG APK_MIRRORS="https://mirrors.edge.kernel.org/alpine https://mirror.yandex.ru/mirrors/alpine https://dl-cdn.alpinelinux.org/alpine"

# --- zapret2: nfqws2 собирается из исходников, в образ попадают только программа и Lua ---
FROM ghcr.io/home-assistant/amd64-base:3.23 AS zapret
ARG APK_MIRRORS
ARG ZAPRET2_VERSION=1.0.8
COPY apk-mirror.sh /tmp/apk-mirror.sh
RUN sh /tmp/apk-mirror.sh "$APK_MIRRORS" \
    && apk add build-base pkgconf luajit-dev zlib-dev libnetfilter_queue-dev libnfnetlink-dev libmnl-dev libcap-dev bsd-compat-headers curl \
    && curl -fsSL --retry 3 --connect-timeout 20 --max-time 600 \
        "https://github.com/bol-van/zapret2/archive/refs/tags/v${ZAPRET2_VERSION}.tar.gz" | tar -xz -C /tmp \
    && make -C "/tmp/zapret2-${ZAPRET2_VERSION}/nfq2" \
    && mkdir -p /opt/zapret2/files \
    && install -m 755 "/tmp/zapret2-${ZAPRET2_VERSION}/nfq2/nfqws2" /opt/zapret2/nfqws2 \
    && cp -r "/tmp/zapret2-${ZAPRET2_VERSION}/lua" /opt/zapret2/lua \
    && cp -r "/tmp/zapret2-${ZAPRET2_VERSION}/files/fake" /opt/zapret2/files/fake \
    && /opt/zapret2/nfqws2 --version

# --- шлюз ---------------------------------------------------------------------------------
FROM ghcr.io/home-assistant/amd64-base:3.23
ARG APK_MIRRORS
ARG SING_BOX_VERSION=1.14.8
ARG BYEDPI_VERSION=17.3

# ByeDPI и nfqws2 работают под отдельными UID: sing-box исключает трафик ByeDPI
# из TUN, иначе его соединения снова попадали бы в sing-box и зацикливались.
COPY apk-mirror.sh /tmp/apk-mirror.sh
RUN sh /tmp/apk-mirror.sh "$APK_MIRRORS" \
    && apk add \
        python3 iproute2 iptables iptables-legacy nftables dnsmasq su-exec ca-certificates curl \
        luajit zlib libnetfilter_queue libnfnetlink libmnl libcap \
    && rm -rf /var/cache/apk/* \
    && fetch() { curl -fsSL --retry 3 --connect-timeout 20 --max-time 600 "$1"; } \
    && fetch "https://github.com/SagerNet/sing-box/releases/download/v${SING_BOX_VERSION}/sing-box-${SING_BOX_VERSION}-linux-amd64-musl.tar.gz" \
        | tar -xz -C /tmp \
    && install -m 755 "/tmp/sing-box-${SING_BOX_VERSION}-linux-amd64-musl/sing-box" /usr/local/bin/sing-box \
    && sing-box version \
    && fetch "https://github.com/hufrea/byedpi/releases/download/v0.${BYEDPI_VERSION}/byedpi-${BYEDPI_VERSION}-x86_64.tar.gz" \
        | tar -xz -C /tmp \
    && install -m 755 /tmp/ciadpi-x86_64 /usr/local/bin/ciadpi \
    && adduser -S -D -H -u 1080 byedpi \
    && adduser -S -D -H -u 1081 zapret \
    && rm -rf /tmp/*

COPY --from=zapret /opt/zapret2 /opt/zapret2
RUN /opt/zapret2/nfqws2 --version

COPY app/ /opt/gateway/app/
COPY run.sh /usr/local/bin/run.sh
RUN chmod 755 /usr/local/bin/run.sh \
    && find /opt/gateway -name '__pycache__' -prune -exec rm -rf {} + \
    && python3 -m compileall -q /opt/gateway/app

CMD ["/usr/local/bin/run.sh"]
