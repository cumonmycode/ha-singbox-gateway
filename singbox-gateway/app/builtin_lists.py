"""Встроенные списки: сервисы, которых нет в itdoginfo/allow-domains.

Шлюз сам компилирует их в .srs (rulesets.py). Домен в списке означает его и все поддомены.
"""
from typing import Dict, NamedTuple, Tuple


class BuiltinList(NamedTuple):
    title: str
    description: str
    section: str
    domains: Tuple[str, ...]
    ip_cidr: Tuple[str, ...] = ()


# Собственные сети Google (AS15169) без Google Cloud: там чужие сайты.
GOOGLE_NETWORKS = (
    "64.233.160.0/19", "66.102.0.0/20", "66.249.64.0/19", "72.14.192.0/18", "74.125.0.0/16",
    "108.177.0.0/17", "142.250.0.0/15", "172.217.0.0/16", "172.253.0.0/16", "173.194.0.0/16",
    "209.85.128.0/17", "216.58.192.0/19", "216.239.32.0/19")

SOCIAL = "Соцсети и мессенджеры"
VIDEO = "Видео и музыка"
AI = "ИИ-сервисы"
GOOGLE = "Google"

BUILTIN: Dict[str, BuiltinList] = {
    # --- соцсети и мессенджеры ---------------------------------------------------------
    "whatsapp": BuiltinList("WhatsApp", "Мессенджер, звонки и медиа WhatsApp", SOCIAL, (
        "whatsapp.com", "whatsapp.net", "wa.me", "whatsapp.biz")),
    "threads": BuiltinList("Threads", "Соцсеть Threads от Meta", SOCIAL, ("threads.net", "threads.com")),
    "reddit": BuiltinList("Reddit", "Форумы Reddit, картинки и видео", SOCIAL, (
        "reddit.com", "redd.it", "redditmedia.com", "redditstatic.com", "reddituploads.com", "redditinc.com")),
    "linkedin": BuiltinList("LinkedIn", "Деловая соцсеть", SOCIAL, ("linkedin.com", "licdn.com", "lnkd.in")),
    "pinterest": BuiltinList("Pinterest", "Подборки картинок и идей", SOCIAL, (
        "pinterest.com", "pinterest.ru", "pinterest.de", "pinterest.co.uk", "pinimg.com", "pin.it")),
    "snapchat": BuiltinList("Snapchat", "Snapchat и его серверы", SOCIAL, (
        "snapchat.com", "snap.com", "snapkit.com", "sc-cdn.net", "sc-static.net", "snapads.com")),
    "bluesky": BuiltinList("Bluesky", "Соцсеть Bluesky", SOCIAL, (
        "bsky.app", "bsky.social", "bsky.network", "blueskyweb.xyz")),
    "tumblr": BuiltinList("Tumblr", "Блоги Tumblr", SOCIAL, ("tumblr.com",)),
    "quora_medium": BuiltinList("Quora и Medium", "Вопросы-ответы и статьи", SOCIAL, (
        "quora.com", "quoracdn.net", "medium.com")),
    "signal": BuiltinList("Signal", "Защищённый мессенджер", SOCIAL, (
        "signal.org", "signal.art", "signal.group", "whispersystems.org")),
    "viber": BuiltinList("Viber", "Мессенджер Viber", SOCIAL, ("viber.com", "viber.io")),
    "vk_ok": BuiltinList("ВКонтакте и Одноклассники", "Российские соцсети — например, чтобы всегда шли напрямую",
                         SOCIAL, ("vk.com", "vk.ru", "vk.me", "vkontakte.ru", "userapi.com", "vk-cdn.net",
                                  "vkuser.net", "vkuseraudio.net", "vkuservideo.net", "ok.ru", "odnoklassniki.ru",
                                  "mycdn.me", "okcdn.ru", "dzen.ru")),
    # --- видео и музыка --------------------------------------------------------------------
    "twitch": BuiltinList("Twitch", "Стримы и чат Twitch", VIDEO, (
        "twitch.tv", "ttvnw.net", "jtvnw.net", "twitchcdn.net", "twitchsvc.net", "ext-twitch.tv", "live-video.net")),
    "spotify": BuiltinList("Spotify", "Музыка и подкасты", VIDEO, (
        "spotify.com", "scdn.co", "spotifycdn.com", "pscdn.co", "spoti.fi", "byspotify.com",
        "audio-ak-spotify-com.akamaized.net", "heads-ak-spotify-com.akamaized.net")),
    "netflix": BuiltinList("Netflix", "Сериалы и фильмы", VIDEO, (
        "netflix.com", "netflix.net", "nflxvideo.net", "nflximg.net", "nflximg.com", "nflxext.com", "nflxso.net")),
    "soundcloud": BuiltinList("SoundCloud", "Музыка SoundCloud", VIDEO, ("soundcloud.com", "sndcdn.com", "soundcloud.cloud")),
    # --- ИИ -------------------------------------------------------------------------------------
    "chatgpt": BuiltinList("ChatGPT и OpenAI", "ChatGPT, Sora, API OpenAI", AI, (
        "openai.com", "chatgpt.com", "chat.com", "oaistatic.com", "oaiusercontent.com", "sora.com",
        "openaiapi-site.azureedge.net")),
    "claude": BuiltinList("Claude", "Claude и API Anthropic", AI, (
        "claude.ai", "claude.com", "anthropic.com", "claudeusercontent.com", "clau.de")),
    "copilot": BuiltinList("Microsoft Copilot", "Copilot в браузере и приложениях", AI, (
        "copilot.microsoft.com", "copilot.cloud.microsoft", "sydney.bing.com", "edgeservices.bing.com")),
    "perplexity": BuiltinList("Perplexity", "Поиск с ИИ", AI, ("perplexity.ai", "pplx.ai")),
    "grok": BuiltinList("Grok", "ИИ от xAI (без самой соцсети X)", AI, ("grok.com", "x.ai")),
    "deepseek": BuiltinList("DeepSeek", "Чат и API DeepSeek", AI, ("deepseek.com",)),
    "mistral": BuiltinList("Mistral", "Le Chat и API Mistral", AI, ("mistral.ai",)),
    "ai_chats": BuiltinList("Другие ИИ-чаты", "Poe, Character.AI, Pi, Meta AI, Qwen, Kimi, Manus и другие", AI, (
        "poe.com", "character.ai", "c.ai", "pi.ai", "inflection.ai", "you.com", "phind.com", "meta.ai",
        "qwen.ai", "kimi.com", "manus.im", "blackbox.ai")),
    "ai_media": BuiltinList("ИИ для картинок и видео", "Midjourney, Leonardo, Runway, Luma, Kling, Krea и другие", AI, (
        "midjourney.com", "leonardo.ai", "ideogram.ai", "runwayml.com", "pika.art", "lumalabs.ai", "stability.ai",
        "dreamstudio.ai", "krea.ai", "higgsfield.ai", "klingai.com", "recraft.ai", "playground.com", "civitai.com",
        "openart.ai", "heygen.com", "synthesia.io", "hailuoai.video")),
    "ai_audio": BuiltinList("ИИ для музыки и голоса", "Suno, Udio, ElevenLabs и другие", AI, (
        "suno.com", "suno.ai", "udio.com", "elevenlabs.io", "play.ht", "murf.ai", "resemble.ai")),
    "ai_dev": BuiltinList("ИИ для разработчиков", "GitHub Copilot, Cursor, Windsurf, JetBrains AI, Hugging Face, "
                          "OpenRouter, Groq, Replicate, v0, Bolt, Lovable", AI, (
        "githubcopilot.com", "cursor.com", "cursor.sh", "cursorapi.com", "codeium.com", "windsurf.com",
        "jetbrains.ai", "replit.com", "huggingface.co", "hf.co", "openrouter.ai", "groq.com", "together.ai",
        "together.xyz", "replicate.com", "replicate.delivery", "v0.dev", "v0.app", "bolt.new", "lovable.dev",
        "tabnine.com")),
    # --- Google -------------------------------------------------------------------------------
    "google": BuiltinList("Google", "Поиск, аккаунт, карты, шрифты, капчи, Firebase и реклама Google. "
                          "Провайдеры блокируют часть адресов Google — из-за этого сайты подвисают", GOOGLE, (
        "google.com", "google.ru", "googleapis.com", "gstatic.com", "googleusercontent.com", "ggpht.com",
        "gvt1.com", "gvt2.com", "gvt3.com", "google-analytics.com", "googletagmanager.com",
        "googlesyndication.com", "googleadservices.com", "doubleclick.net", "recaptcha.net", "gmail.com",
        "googlemail.com", "firebaseio.com", "firebaseapp.com", "app-measurement.com", "crashlytics.com",
        "android.com", "withgoogle.com", "goo.gl", "1e100.net", "app-analytics-services.com"),
        GOOGLE_NETWORKS),
}


def source(name: str) -> dict:
    """Исходник списка для `sing-box rule-set compile`."""
    item = BUILTIN[name]
    rules = [{"domain_suffix": list(item.domains)}]
    if item.ip_cidr:
        rules.append({"ip_cidr": list(item.ip_cidr)})
    return {"version": 3, "rules": rules}
