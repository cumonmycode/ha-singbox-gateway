#!/usr/bin/with-contenv bashio
# shellcheck shell=bash
# Запуск шлюза: определяет сеть хоста, открывает транзит в iptables Docker
# и передаёт управление панели (python3 -m app). Панель сама собирает конфиг
# sing-box и запускает sing-box, ByeDPI и DHCP.
set -euo pipefail

readonly TUN_NAME=sbtun0
readonly APP_DIR=/opt/gateway
readonly PANEL_PORT=8099

# --- 1. Сеть хоста -----------------------------------------------------------
IFACE="$(bashio::config 'lan_interface' '')"
if [[ -z "${IFACE}" ]]; then
    IFACE="$(ip -4 route show default | awk 'NR==1 {print $5}')"
fi
if [[ -z "${IFACE}" ]]; then
    bashio::exit.nok "Не найден сетевой интерфейс с маршрутом по умолчанию. Укажите lan_interface в настройках."
fi

LAN_ADDR="$(ip -4 -o addr show dev "${IFACE}" | awk 'NR==1 {print $4}')"
LAN_GATEWAY="$(ip -4 route show default dev "${IFACE}" | awk 'NR==1 {print $3}')"
if [[ -z "${LAN_ADDR}" || -z "${LAN_GATEWAY}" ]]; then
    bashio::exit.nok "У интерфейса ${IFACE} нет IPv4-адреса или шлюза."
fi
bashio::log.info "Интерфейс ${IFACE}, адрес ${LAN_ADDR}, роутер ${LAN_GATEWAY}"

# --- 2. Транзит пакетов -------------------------------------------------------
if [[ "$(cat /proc/sys/net/ipv4/ip_forward)" != "1" ]]; then
    bashio::log.warning "ip_forward выключен, включаю."
    echo 1 > /proc/sys/net/ipv4/ip_forward
fi

# Docker ставит политику FORWARD=DROP. Разрешаем транзит через TUN и
# LAN→LAN (если sing-box упадёт, клиенты пойдут в интернет напрямую через роутер).
allow_forward() {
    local ipt="$1"
    shift
    "${ipt}" -C FORWARD "$@" -j ACCEPT 2>/dev/null \
        || "${ipt}" -I FORWARD 1 "$@" -j ACCEPT
}
FORWARD_DONE=false
for ipt in iptables-legacy iptables-nft; do
    command -v "${ipt}" >/dev/null || continue
    if "${ipt}" -S FORWARD 2>/dev/null | grep -q 'DOCKER'; then
        allow_forward "${ipt}" -i "${TUN_NAME}"
        allow_forward "${ipt}" -o "${TUN_NAME}"
        allow_forward "${ipt}" -i "${IFACE}" -o "${IFACE}"
        bashio::log.info "Транзит разрешён через ${ipt}"
        FORWARD_DONE=true
    fi
done
if [[ "${FORWARD_DONE}" != true ]]; then
    bashio::log.warning "Не нашёл правил Docker в FORWARD: если у клиентов нет интернета, пришлите журнал."
fi

# --- 3. Возможности ядра --------------------------------------------------------
# auto_redirect в sing-box ставит метки соединений (ct mark). В ядре HA OS нет
# CONFIG_NF_CONNTRACK_MARK, и sing-box тогда падает при старте. Проверяем заранее.
supports_ct_mark() {
    local table=sbg_probe ok=0
    nft add table inet "${table}" 2>/dev/null || return 1
    if nft add chain inet "${table}" probe '{ type filter hook prerouting priority mangle; }' 2>/dev/null \
        && nft add rule inet "${table}" probe ct mark set 1 2>/dev/null; then
        ok=1
    fi
    nft delete table inet "${table}" 2>/dev/null || true
    [[ "${ok}" == 1 ]]
}
AUTO_REDIRECT=1
if ! supports_ct_mark; then
    AUTO_REDIRECT=0
    bashio::log.info "Ядро без ct mark в nftables: TUN будет работать через маршруты, без auto_redirect."
fi

# --- 4. Панель и службы ---------------------------------------------------------
bashio::log.info "Шлюз: ${LAN_ADDR%/*}. Панель — в боковом меню Home Assistant."
cd "${APP_DIR}"
export GATEWAY_IFACE="${IFACE}"
export GATEWAY_ADDR="${LAN_ADDR}"
export GATEWAY_ROUTER="${LAN_GATEWAY}"
export GATEWAY_AUTO_REDIRECT="${AUTO_REDIRECT}"
export DATA_DIR=/data
export PORT="${PANEL_PORT}"
export PYTHONUNBUFFERED=1
exec python3 -m app
