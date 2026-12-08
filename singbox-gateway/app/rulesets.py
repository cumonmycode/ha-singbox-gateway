"""Готовые списки доменов itdoginfo/allow-domains: каталог, загрузка, проверка домена."""
import json
import os
import subprocess
import urllib.request
from typing import Dict, Iterable, List

SOURCE_URL = "https://github.com/itdoginfo/allow-domains/releases/latest/download/{name}.srs"
DOWNLOAD_TIMEOUT = 30
MATCH_TIMEOUT = 5
CLI_TIMEOUT = 30
DOMAIN_FIELDS = ("domain", "domain_suffix", "domain_keyword", "domain_regex")

# имя → (название, описание, раздел)
CATALOG: Dict[str, tuple] = {
    "russia_inside": ("Заблокировано в РФ", "Сайты и сервисы, заблокированные в России", "Блокировки"),
    "geoblock": ("Геоблок", "Сервисы, которые сами закрыли доступ из России", "Блокировки"),
    "news": ("Новости", "Заблокированные новостные сайты", "Блокировки"),
    "youtube": ("YouTube", "Видео, превью и приложение YouTube", "Сервисы"),
    "telegram": ("Telegram", "Мессенджер и его серверы", "Сервисы"),
    "discord": ("Discord", "Чаты и голосовые каналы", "Сервисы"),
    "meta": ("Instagram, Facebook, WhatsApp", "Сервисы Meta", "Сервисы"),
    "twitter": ("X (Twitter)", "Соцсеть X", "Сервисы"),
    "tiktok": ("TikTok", "Короткие видео", "Сервисы"),
    "google_ai": ("Google AI", "Gemini и другие ИИ-сервисы Google", "Сервисы"),
    "google_meet": ("Google Meet", "Видеозвонки Google", "Сервисы"),
    "google_play": ("Google Play", "Магазин приложений Google", "Сервисы"),
    "roblox": ("Roblox", "Игровая платформа", "Игры и развлечения"),
    "anime": ("Аниме", "Аниме-сайты", "Игры и развлечения"),
    "hdrezka": ("HDrezka", "Онлайн-кинотеатр", "Игры и развлечения"),
    "porn": ("18+", "Сайты для взрослых", "Игры и развлечения"),
    "cloudflare": ("Cloudflare", "Сайты за Cloudflare", "Хостинги и CDN"),
    "cloudfront": ("Amazon CloudFront", "Сайты на CDN Amazon", "Хостинги и CDN"),
    "digitalocean": ("DigitalOcean", "Сайты на хостинге DigitalOcean", "Хостинги и CDN"),
    "hetzner": ("Hetzner", "Сайты на хостинге Hetzner", "Хостинги и CDN"),
    "ovh": ("OVH", "Сайты на хостинге OVH", "Хостинги и CDN"),
}


class RuleSets:
    """Файлы списков в каталоге data_dir/rulesets."""

    def __init__(self, directory: str, sing_box: str) -> None:
        self.directory = directory
        self.sing_box = sing_box
        os.makedirs(directory, exist_ok=True)

    def path(self, name: str) -> str:
        return os.path.join(self.directory, f"{name}.srs")

    def dns_path(self, name: str) -> str:
        """Копия списка только с доменами — для правил DNS (IP в них sing-box 1.14 не принимает)."""
        return os.path.join(self.directory, f"{name}.dns.srs")

    def available(self, names: Iterable[str]) -> List[str]:
        return [name for name in names if os.path.exists(self.path(name))]

    def with_domains(self, names: Iterable[str]) -> List[str]:
        return [name for name in names if os.path.exists(self.dns_path(name))]

    def _cli(self, *args: str) -> None:
        subprocess.run([self.sing_box, "rule-set", *args], capture_output=True,
                       timeout=CLI_TIMEOUT, check=True)

    def _build_dns_variant(self, name: str) -> None:
        source = self.dns_path(name) + ".src.json"
        try:
            self._cli("decompile", "-o", source, self.path(name))
            with open(source, encoding="utf-8") as handle:
                data = json.load(handle)
            domain_rules = [{k: v for k, v in rule.items() if k in DOMAIN_FIELDS}
                            for rule in data.get("rules", [])]
            domain_rules = [rule for rule in domain_rules if rule]
            if not domain_rules:
                if os.path.exists(self.dns_path(name)):
                    os.remove(self.dns_path(name))
                return
            with open(source, "w", encoding="utf-8") as handle:
                json.dump({"version": data.get("version", 3), "rules": domain_rules}, handle)
            self._cli("compile", "-o", self.dns_path(name), source)
        finally:
            if os.path.exists(source):
                os.remove(source)

    def download(self, name: str) -> None:
        if name not in CATALOG:
            raise ValueError(f"неизвестный список {name}")
        tmp = self.path(name) + ".tmp"
        request = urllib.request.Request(SOURCE_URL.format(name=name), headers={"User-Agent": "sing-box"})
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, open(tmp, "wb") as out:
            out.write(response.read())
        os.replace(tmp, self.path(name))
        self._build_dns_variant(name)

    def ensure(self, names: Iterable[str], force: bool = False) -> List[str]:
        """Скачивает отсутствующие (или все при force) списки. Возвращает ошибки."""
        errors = []
        for name in names:
            try:
                if force or not os.path.exists(self.path(name)):
                    self.download(name)
                elif not os.path.exists(self.dns_path(name)):
                    self._build_dns_variant(name)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                errors.append(f"список {name}: {exc}")
        return errors

    def match(self, target: str, names: Iterable[str]) -> List[str]:
        """Имена списков, в которые попадает домен или IP."""
        matched = []
        for name in self.available(names):
            try:
                result = subprocess.run(
                    [self.sing_box, "rule-set", "match", "-f", "binary", self.path(name), target],
                    capture_output=True, text=True, timeout=MATCH_TIMEOUT, check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            if "match" in result.stdout + result.stderr:
                matched.append(name)
        return matched
