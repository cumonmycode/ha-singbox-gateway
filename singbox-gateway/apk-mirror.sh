#!/bin/sh
# Выбирает первое зеркало Alpine, с которого индекс скачивается за APK_TIMEOUT секунд.
# dl-cdn.alpinelinux.org у части провайдеров недоступен, и apk висит на нём по 15 минут.
# Использование: apk-mirror.sh "<зеркало> <зеркало> ..."
set -eu

mirrors="$1"
timeout_s="${APK_TIMEOUT:-60}"

for mirror in $mirrors; do
    sed -i -E "s#^https?://.+/(v[0-9.]+/[a-z]+)\$#${mirror}/\1#" /etc/apk/repositories
    if timeout "$timeout_s" apk update; then
        exit 0
    fi
    echo "Зеркало ${mirror} недоступно, пробую следующее" >&2
done

echo "Ни одно зеркало Alpine не ответило" >&2
exit 1
