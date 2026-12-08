"""Готовые списки: itdoginfo/allow-domains и встроенные (builtin_lists). Каталог, загрузка, проверка домена."""
import json
import os
import subprocess
import urllib.request
from typing import Dict, Iterable, List

from . import builtin_lists

SOURCE_URL = "https://github.com/itdoginfo/allow-domains/releases/latest/download/{name}.srs"
DOWNLOAD_TIMEOUT = 30
MATCH_TIMEOUT = 5
CLI_TIMEOUT = 30
DOMAIN_FIELDS = ("domain", "domain_suffix", "domain_keyword", "domain_regex")

BLOCKS = "Блокировки"
GAMES = "Игры и развлечения"
HOSTING = "Хостинги и CDN"
SECTIONS = (BLOCKS, builtin_lists.SOCIAL, builtin_lists.VIDEO, builtin_lists.AI, builtin_lists.GOOGLE, GAMES, HOSTING)

# Списки itdoginfo/allow-domains: имя → (название, описание, раздел)
REMOTE: Dict[str, tuple] = {
    "russia_inside": ("Заблокировано в РФ", "Сайты и сервисы, заблокированные в России", BLOCKS),
    "geoblock": ("Геоблок", "Сервисы, которые сами закрыли доступ из России", BLOCKS),
    "news": ("Новости", "Заблокированные новостные сайты", BLOCKS),
    "youtube": ("YouTube", "Видео, превью и приложение YouTube", builtin_lists.VIDEO),
    "telegram": ("Telegram", "Мессенджер и его серверы", builtin_lists.SOCIAL),
    "discord": ("Discord", "Чаты и голосовые каналы", builtin_lists.SOCIAL),
    "meta": ("Instagram, Facebook, WhatsApp", "Все сервисы Meta", builtin_lists.SOCIAL),
    "twitter": ("X (Twitter)", "Соцсеть X", builtin_lists.SOCIAL),
    "tiktok": ("TikTok", "Короткие видео", builtin_lists.SOCIAL),
    "google_ai": ("Gemini и Google AI", "Gemini, AI Studio, NotebookLM и другие ИИ-сервисы Google", builtin_lists.AI),
    "google_meet": ("Google Meet", "Видеозвонки Google", builtin_lists.GOOGLE),
    "google_play": ("Google Play", "Магазин приложений Google", builtin_lists.GOOGLE),
    "roblox": ("Roblox", "Игровая платформа", GAMES),
    "anime": ("Аниме", "Аниме-сайты", builtin_lists.VIDEO),
    "hdrezka": ("HDrezka", "Онлайн-кинотеатр", builtin_lists.VIDEO),
    "porn": ("18+", "Сайты для взрослых", GAMES),
    "cloudflare": ("Cloudflare", "Сайты за Cloudflare", HOSTING),
    "cloudfront": ("Amazon CloudFront", "Сайты на CDN Amazon", HOSTING),
    "digitalocean": ("DigitalOcean", "Сайты на хостинге DigitalOcean", HOSTING),
    "hetzner": ("Hetzner", "Сайты на хостинге Hetzner", HOSTING),
    "ovh": ("OVH", "Сайты на хостинге OVH", HOSTING),
}


def _catalog() -> Dict[str, tuple]:
    """Все списки: имя → (название, описание, раздел), по порядку разделов."""
    entries = {**REMOTE, **{name: (item.title, item.description, item.section)
                            for name, item in builtin_lists.BUILTIN.items()}}
    return dict(sorted(entries.items(), key=lambda kv: SECTIONS.index(kv[1][2])))


CATALOG: Dict[str, tuple] = _catalog()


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

    def _source_path(self, name: str) -> str:
        return os.path.join(self.directory, f"{name}.json")

    def _builtin_current(self, name: str) -> bool:
        """Скомпилированный встроенный список совпадает с версией в коде."""
        try:
            with open(self._source_path(name), encoding="utf-8") as handle:
                return json.load(handle) == builtin_lists.source(name) and os.path.exists(self.path(name))
        except (OSError, ValueError):
            return False

    def _compile_builtin(self, name: str) -> None:
        source = self._source_path(name)
        with open(source + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(builtin_lists.source(name), handle)
        self._cli("compile", "-o", self.path(name), source + ".tmp")
        os.replace(source + ".tmp", source)
        self._build_dns_variant(name)

    def download(self, name: str) -> None:
        if name not in CATALOG:
            raise ValueError(f"неизвестный список {name}")
        if name in builtin_lists.BUILTIN:
            self._compile_builtin(name)
            return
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
                if name in builtin_lists.BUILTIN:
                    if not self._builtin_current(name):
                        self._compile_builtin(name)
                elif force or not os.path.exists(self.path(name)):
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
