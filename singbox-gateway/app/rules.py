"""Свои списки: строки «домен / IP / full: / keyword: / regexp:» → условия sing-box."""
import ipaddress
import re
from typing import Any, Dict, List, Tuple

Json = Dict[str, Any]

DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9_-]{1,63}\.)*[a-z0-9_-]{1,63}$")
DOMAIN_FIELDS = ("domain", "domain_suffix", "domain_keyword", "domain_regex")
PREFIXES = {"full:": "domain", "keyword:": "domain_keyword", "regexp:": "domain_regex", "domain:": "domain_suffix"}


def _classify_line(line: str) -> Tuple[str, str]:
    lowered = line.lower()
    for prefix, field in PREFIXES.items():
        if lowered.startswith(prefix):
            value = line[len(prefix):].strip()
            if field == "domain_regex":
                re.compile(value)
                return field, value
            return field, value.lower().lstrip("*.")
    try:
        return "ip_cidr", str(ipaddress.ip_network(line, strict=False))
    except ValueError:
        pass
    domain = lowered.lstrip("*.").rstrip(".")
    if "://" in domain:
        domain = domain.split("://", 1)[1].split("/", 1)[0]
    if not DOMAIN_RE.match(domain):
        raise ValueError("не домен и не IP")
    return "domain_suffix", domain


def classify(text: str) -> Tuple[Json, List[str]]:
    """Возвращает ({поле: [значения]}, [ошибки])."""
    fields: Json = {}
    errors: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            field, value = _classify_line(line)
        except (ValueError, re.error) as exc:
            errors.append(f"«{line}»: {exc}")
            continue
        fields.setdefault(field, [])
        if value not in fields[field]:
            fields[field].append(value)
    return fields, errors


def matchers(fields: Json, rule_set_tags: List[str]) -> List[Json]:
    """Условия для правил. Разные категории (списки, домены, IP) — отдельными правилами,
    потому что внутри одного правила sing-box объединяет категории через «И»."""
    result: List[Json] = []
    if rule_set_tags:
        result.append({"rule_set": list(rule_set_tags)})
    domains = {field: fields[field] for field in DOMAIN_FIELDS if fields.get(field)}
    if domains:
        result.append(domains)
    if fields.get("ip_cidr"):
        result.append({"ip_cidr": fields["ip_cidr"]})
    return result


def matches_custom(fields: Json, host: str) -> bool:
    host = host.lower().rstrip(".")
    if host in fields.get("domain", []):
        return True
    if any(host == s or host.endswith("." + s) for s in fields.get("domain_suffix", [])):
        return True
    if any(k in host for k in fields.get("domain_keyword", [])):
        return True
    if any(re.search(r, host) for r in fields.get("domain_regex", [])):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(n) for n in fields.get("ip_cidr", []))
