"""Key-free offline planner.

A deliberately pragmatic natural-language parser for the five JarvisHUD
actions. It is used when no API key is configured, and as a fallback whenever
the LLM backend fails or returns unusable JSON. It is deterministic and makes
no network calls.
"""

from __future__ import annotations

import html
import posixpath
import re
import shlex
import shutil
from typing import Any
from urllib.parse import quote_plus

from .actions import Action, ActionValidationError, normalize_url
from .config import DEFAULT_ENV_FILE

WEB_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "github": "https://github.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "google docs": "https://docs.google.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "twitch": "https://www.twitch.tv",
    "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
}

_PLACE_ALIASES: dict[str, str] = {
    "home": "~",
    "home folder": "~",
    "home directory": "~",
    "my home": "~",
    "my home folder": "~",
    "desktop": "~/Desktop",
    "my desktop": "~/Desktop",
    "documents": "~/Documents",
    "documents folder": "~/Documents",
    "my documents": "~/Documents",
    "downloads": "~/Downloads",
    "downloads folder": "~/Downloads",
    "my downloads": "~/Downloads",
    "projects": "~/projects",
    "projects folder": "~/projects",
    "my projects": "~/projects",
    "my projects folder": "~/projects",
}

_KNOWN_FILENAMES = {
    "makefile",
    "dockerfile",
    "license",
    "licence",
    "readme",
    "changelog",
    "procfile",
    "gemfile",
    "rakefile",
    "justfile",
    "vagrantfile",
    "jenkinsfile",
    "caddyfile",
}

_STOPWORDS = {
    "a",
    "an",
    "the",
    "for",
    "to",
    "on",
    "in",
    "into",
    "from",
    "with",
    "using",
    "via",
    "as",
    "and",
    "or",
    "of",
    "my",
    "this",
    "that",
}

# ---------------------------------------------------------------------------
# Generic prompt cleanup
# ---------------------------------------------------------------------------

_FILLER_PREFIX = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|yo|alright)\b[\s,!:.-]*)?"
    r"(?:jarvis\b[\s,!:.-]*)?"
    r"(?:please\b[\s,!:.-]*)?"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|"
    r"i\s+(?:want|need)\s+(?:you\s+)?to\s+|"
    r"i(?:'d| would)\s+like\s+(?:you\s+)?to\s+|"
    r"help\s+me\s+(?:to\s+)?|"
    r"go\s+ahead\s+and\s+)?",
    re.I,
)


def clean_prompt(prompt: str) -> str:
    """Remove greetings and polite wrappers while preserving the request."""

    text = prompt.strip()
    for _ in range(3):
        match = _FILLER_PREFIX.match(text)
        if not match or match.end() == 0:
            break
        text = text[match.end() :].lstrip()
    return text.strip()


def _strip_trailing_filler(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = re.sub(
            r"[\s,]*(?:\bplease|\bfor me|\bthanks|\bthank you)\s*[.!?]*$",
            "",
            text,
            flags=re.I,
        ).rstrip()
    return text


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"', "`"):
        return text[1:-1].strip()
    return text


def _strip_sentence_end(text: str) -> str:
    return re.sub(r"[.!?]+$", "", text.strip()).strip()


def _make_action(data: dict[str, Any]) -> Action:
    return Action.from_raw(data)


# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------


def _parse_youtube(text: str) -> list[Action] | None:
    # A YouTube URL passed to open/play/watch is a plain open_url action.
    m = re.match(r"^(?:open|launch|play|watch|visit|go\s+to|browse)\s+(.+)$", text, re.I)
    if m:
        target = _unquote(_strip_sentence_end(_strip_trailing_filler(m.group(1))))
        if re.match(r"^(?:https?://)?(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/", target, re.I):
            return [_make_action({"action": "open_url", "url": target})]

    if re.match(
        r"^(?:open|launch|go\s+to|goto|visit|browse)\s+(?:the\s+)?(?:youtube|yt)"
        r"(?:\s+(?:website|site|homepage|home\s*page|in\s+(?:the\s+)?browser))?$",
        text,
        re.I,
    ):
        return [_make_action({"action": "open_url", "url": WEB_SHORTCUTS["youtube"]})]

    # "search youtube for lofi", "find on yt lofi"
    m = re.match(
        r"^(?:search|find|look\s+up|lookup|browse)\s+(?:on\s+)?(?:youtube|yt)\s+(?:for\s+)?(.+)$",
        text,
        re.I,
    )
    if m:
        return _youtube_action(m.group(1))

    # "search for lofi on youtube", "find lofi in yt"
    m = re.match(
        r"^(?:search|find|look\s+up|lookup)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(?:youtube|yt)"
        r"(?:\s+(?:in|on)\s+(?:the\s+)?browser)?$",
        text,
        re.I,
    )
    if m:
        return _youtube_action(m.group(1))

    if text.casefold() in ("youtube", "yt"):
        return [_make_action({"action": "open_url", "url": WEB_SHORTCUTS["youtube"]})]

    # "youtube lofi hip hop", "yt: lofi"
    m = re.match(r"^(?:youtube|yt)\s*[:,-]?\s*(?:search\s+(?:for\s+)?|play\s+)?(.+)$", text, re.I)
    if m:
        return _youtube_action(m.group(1))

    # "play lofi", "play lofi on youtube", "watch ..."
    m = re.match(r"^(?:play|watch|stream)\s+(.+)$", text, re.I)
    if m:
        rest = m.group(1).strip()
        if rest.casefold() in ("youtube", "yt"):
            return [_make_action({"action": "open_url", "url": WEB_SHORTCUTS["youtube"]})]
        return _youtube_action(rest)

    return None


def _youtube_action(raw_query: str) -> list[Action] | None:
    query = _strip_trailing_filler(raw_query.strip())
    query = re.sub(
        r"\s+(?:on|in)\s+(?:youtube|yt)(?:\s+(?:in|on)\s+(?:the\s+)?(?:web\s+)?browser)?\s*$",
        "",
        query,
        flags=re.I,
    )
    query = re.sub(r"\s+(?:in|on)\s+(?:the\s+)?(?:web\s+)?browser\s*$", "", query, flags=re.I)
    query = _unquote(_strip_sentence_end(query)).strip()
    query = re.sub(
        r"^(?:the\s+)?(?:youtube\s+video|music\s+video|youtube|song|track)\s+(?:called\s+|named\s+|titled\s+)?",
        "",
        query,
        flags=re.I,
    )
    query = re.sub(
        r"^(?:the\s+)?(?:video|song|track)\s+(?:of|for|by|about|called|named|titled)\s+",
        "",
        query,
        flags=re.I,
    )
    query = _unquote(query).strip()
    if not query:
        return None
    if _looks_like_url(query):
        return [_make_action({"action": "open_url", "url": query})]
    try:
        return [_make_action({"action": "youtube_play", "query": query})]
    except ActionValidationError:
        return None


# ---------------------------------------------------------------------------
# URLs, web search, and desktop apps
# ---------------------------------------------------------------------------

_DOMAIN_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}"
    r"(?::\d{1,5})?(?:[/?#][^\s]*)?$"
)
_IP_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?:[/?#][^\s]*)?$")
_LOCAL_RE = re.compile(r"^(?:localhost|\[::1\])(?::\d{1,5})?(?:[/?#][^\s]*)?$", re.I)
_EXPLICIT_URL_RE = re.compile(r"^(?:https?://|www\.)[^\s]+$", re.I)


def _looks_like_url(text: str) -> bool:
    if not text or any(ch.isspace() for ch in text):
        return False
    return bool(
        _EXPLICIT_URL_RE.match(text)
        or _DOMAIN_RE.match(text)
        or _IP_RE.match(text)
        or _LOCAL_RE.match(text)
    )


def _parse_web_search(text: str) -> list[Action] | None:
    m = re.match(
        r"^(?:search(?:\s+(?:the\s+)?(?:web|google|internet))?(?:\s+for)?|"
        r"google(?:\s+for)?|look\s+up|lookup)\s+(.+)$",
        text,
        re.I,
    )
    if not m:
        return None
    query = _strip_trailing_filler(m.group(1))
    query = re.sub(r"\s+(?:on|in)\s+(?:google|the\s+web|the\s+internet)\s*$", "", query, flags=re.I)
    query = re.sub(r"\s+(?:in|on)\s+(?:the\s+)?(?:web\s+)?browser\s*$", "", query, flags=re.I)
    query = _unquote(_strip_sentence_end(query)).strip()
    if not query:
        return None
    return [
        _make_action(
            {
                "action": "open_url",
                "url": "https://www.google.com/search?q=" + quote_plus(query),
            }
        )
    ]


def _parse_open(text: str) -> list[Action] | None:
    # "open a terminal and run X" is a shell action, handled by _parse_run_command.
    if re.match(
        r"^(?:open|launch|start)\s+(?:a\s+|the\s+)?(?:new\s+)?terminal(?:\s+window)?\s+"
        r"(?:and|then)\s+(?:run|execute)\b",
        text,
        re.I,
    ):
        return None
    m = re.match(r"^(?:open|launch|start|visit|go\s+to|goto|browse|view)\s+(.+)$", text, re.I)
    if not m:
        candidate = _strip_sentence_end(_strip_trailing_filler(_unquote(text)))
        if _looks_like_url(candidate):
            return [_make_action({"action": "open_url", "url": candidate})]
        return None

    target = _strip_trailing_filler(m.group(1).strip())
    target = re.sub(
        r"\s+(?:in|with|using)\s+(?:the\s+|my\s+)?(?:default\s+)?(?:web\s+)?browser\s*$",
        "",
        target,
        flags=re.I,
    )
    target = re.sub(r"^(?:the\s+)?(?:website|site|webpage|web\s*page|url|link)\s+", "", target, flags=re.I)
    target = _unquote(target).strip()
    if not target:
        return None

    shortcut = WEB_SHORTCUTS.get(target.casefold())
    if shortcut:
        return [_make_action({"action": "open_url", "url": shortcut})]

    url_candidate = _strip_sentence_end(target)
    if _looks_like_url(url_candidate):
        try:
            return [_make_action({"action": "open_url", "url": url_candidate})]
        except ActionValidationError:
            return None

    app = _strip_sentence_end(target).lower()
    app = re.sub(r"^(?:a|an|the|my)\s+", "", app, flags=re.I)
    app = re.sub(r"^(?:app|application)\s+", "", app, flags=re.I)
    app = re.sub(r"\s+(?:app|application)$", "", app, flags=re.I)
    if app.casefold() in ("new terminal", "terminal window", "new terminal window", "new terminal tab"):
        app = "terminal"
    app = _unquote(app).strip()
    if not app:
        return None
    try:
        return [_make_action({"action": "open_app", "app": app})]
    except ActionValidationError:
        return None


# ---------------------------------------------------------------------------
# Install / uninstall (natural language -> package-manager command)
# ---------------------------------------------------------------------------


def _detect_package_manager() -> str:
    for manager in ("apt-get", "apt", "dnf", "yum", "pacman", "zypper", "apk", "snap"):
        if shutil.which(manager):
            return manager
    return ""


def _build_install_command(manager: str, verb: str, packages: list[str]) -> str:
    quoted = " ".join(shlex.quote(pkg) for pkg in packages)
    install = verb == "install"
    if manager in ("apt", "apt-get", "aptitude"):
        return f"sudo {manager} {'install -y' if install else 'remove -y'} {quoted}"
    if manager in ("dnf", "yum"):
        return f"sudo {manager} {'install -y' if install else 'remove -y'} {quoted}"
    if manager == "pacman":
        return f"sudo pacman {'-S --noconfirm' if install else '-Rns --noconfirm'} {quoted}"
    if manager == "zypper":
        return f"sudo zypper --non-interactive {'install' if install else 'remove'} {quoted}"
    if manager == "apk":
        return f"sudo apk {'add' if install else 'del'} {quoted}"
    if manager == "snap":
        return f"sudo snap {'install' if install else 'remove'} {quoted}"
    if manager == "flatpak":
        return (
            f"flatpak {'install -y flathub' if install else 'uninstall -y'} {quoted}"
        )
    raise ValueError(f"Unsupported package manager: {manager}")


def _parse_install(text: str) -> list[Action] | None:
    m = re.match(
        r"^(install|uninstall)\s+(?:the\s+)?(?:latest\s+)?(?:package\s+|app\s+|application\s+|software\s+)?(.+)$",
        text,
        re.I,
    )
    verb = ""
    rest = ""
    if m:
        verb = m.group(1).lower()
        rest = m.group(2).strip()
    else:
        m = re.match(
            r"^(?:remove|purge)\s+(?:the\s+)?(?:package|app|application)\s+(.+)$",
            text,
            re.I,
        )
        if not m:
            return None
        verb = "uninstall"
        rest = m.group(1).strip()

    rest = _strip_trailing_filler(rest)
    manager = ""
    m_manager = re.search(
        r"\s+(?:using|with|via)\s+(apt-get|apt|dnf|yum|pacman|zypper|apk|snap|flatpak)\s*$",
        rest,
        re.I,
    )
    if m_manager:
        manager = m_manager.group(1).lower()
        rest = rest[: m_manager.start()].strip()
    if re.search(r"\s+(?:with|using|via)\s+", rest, re.I):
        return None

    package_aliases = {
        "visual studio code": "code",
        "vs code": "code",
        "vscode": "code",
        "google chrome": "google-chrome-stable",
        "python 3": "python3",
        "node js": "nodejs",
    }
    alias = package_aliases.get(rest.casefold().strip())
    if alias:
        rest = alias

    tokens = [t for t in re.split(r"(?:\s+and\s+|,\s*|\s+)", rest.strip()) if t]
    packages: list[str] = []
    for token in tokens:
        token = _unquote(token).strip()
        if not token or token.casefold() in _STOPWORDS:
            return None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+._:@/~-]*", token):
            return None
        packages.append(token)
    if not packages:
        return None

    manager = manager or _detect_package_manager()
    if not manager:
        return None
    try:
        command = _build_install_command(manager, verb, packages)
        description = (
            f"{'Install' if verb == 'install' else 'Uninstall'} "
            f"{', '.join(packages)} with {manager}"
        )
        return [_make_action({"action": "run_command", "command": command, "description": description})]
    except (ValueError, ActionValidationError):
        return None


# ---------------------------------------------------------------------------
# Create folders / files / projects
# ---------------------------------------------------------------------------


def _parse_direct_mkdir(text: str) -> list[Action] | None:
    m = re.match(r"^mkdir\s+(.+)$", text, re.I)
    if not m:
        return None
    try:
        tokens = shlex.split(m.group(1))
    except ValueError:
        return None
    if any(token in ("&&", "||", ";", "|", "&") or ";" in token or "$(" in token or "`" in token for token in tokens):
        return None
    paths = [token for token in tokens if token not in ("-p", "--parents")]
    if not paths or any(token.startswith("-") for token in paths):
        return None
    actions: list[Action] = []
    for raw_path in paths:
        try:
            actions.append(
                _make_action({"action": "create_structure", "path": raw_path, "structure": {}})
            )
        except ActionValidationError:
            return None
    return actions


def _clean_path_spec(spec: str) -> str:
    spec = spec.strip()
    spec = re.sub(r"^(?:the\s+)?(?:path|location|folder|directory|dir)\s+", "", spec, flags=re.I)
    spec = re.sub(r"^(?:in|at|inside|under|to|into)\s+", "", spec, flags=re.I)
    spec = re.sub(r"\s+(?:folder|directory|dir)\s*$", "", spec, flags=re.I)
    spec = _strip_sentence_end(_unquote(_strip_trailing_filler(spec)))
    spec = _unquote(spec).strip()
    if not spec:
        return ""
    alias = _PLACE_ALIASES.get(spec.casefold())
    if alias:
        return alias
    spec = spec.replace("\\ ", " ")
    while "//" in spec and not spec.startswith("//"):
        spec = spec.replace("//", "/")
    return spec.rstrip("/") or ("/" if spec.startswith("/") else "")


def _is_path_like(spec: str) -> bool:
    if not spec:
        return False
    if spec in ("~", ".", ".."):
        return True
    return spec.startswith(("~/", "/", "./", "../", "$HOME", "~")) or "/" in spec


def _join_path(base: str, name: str) -> str:
    name = name.strip().strip("/") if not name.startswith("/") else name.strip()
    if _is_path_like(name):
        return _clean_path_spec(name)
    base = _clean_path_spec(base) or "~"
    if base == "/":
        return "/" + name
    return f"{base.rstrip('/')}/{name}"


def _split_parent(path: str) -> tuple[str, str]:
    """Split a path into (parent, leaf), keeping ``~`` readable."""

    normalized = path.rstrip("/")
    if not normalized:
        return "/", ""
    parent, leaf = posixpath.split(normalized)
    if not parent:
        parent = "~"
    return parent, leaf


def _decode_content(raw: str) -> str:
    content = _unquote(raw.strip())
    content = content.replace("\\n", "\n").replace("\\t", "\t")
    return content


_CONTENT_RE = re.compile(
    r"\s+(?:with\s+(?:the\s+)?content|with\s+(?:the\s+)?text|containing|saying)\s*:?\s*(.+)$",
    re.I,
)


def _parse_create_file(rest: str) -> list[Action] | None:
    content: str | None = None
    m_content = _CONTENT_RE.search(rest)
    if m_content:
        content = _decode_content(m_content.group(1))
        rest = rest[: m_content.start()].strip()

    rest = _strip_sentence_end(_strip_trailing_filler(rest)).strip()
    rest = re.sub(r"^(?:the\s+following\s+)?(?:files?\s+)?", "", rest, count=1, flags=re.I).strip()

    base = ""
    m = re.match(r"^(?:called|named)\s+(.+?)(?:\s+(?:in|at|inside|under|to)\s+(.+))?$", rest, re.I)
    if m:
        target = _unquote(m.group(1).strip())
        base = _clean_path_spec(m.group(2)) if m.group(2) else ""
    else:
        m = re.match(r"^(.+?)\s+(?:in|at|inside|under|to)\s+(.+)$", rest, re.I)
        if m:
            target = _unquote(m.group(1).strip())
            base = _clean_path_spec(m.group(2))
        else:
            target = _unquote(rest)

    target = re.sub(r"^(?:a|an|the|my)\s+", "", target, flags=re.I).strip()
    if not target:
        return None

    if content is None and re.search(r",|\s+and\s+", target):
        names = [part for part in re.split(r"\s*,\s*|\s+and\s+", target) if part.strip()]
    else:
        names = [target]

    actions: list[Action] = []
    for name in names:
        name = _unquote(name.strip())
        if not name:
            return None
        if base and not _is_path_like(name):
            full_path = _join_path(base, name)
        elif _is_path_like(name):
            full_path = _clean_path_spec(name)
        else:
            full_path = _join_path("~", name)
        if full_path.endswith("/"):
            return None
        parent, leaf = _split_parent(full_path)
        if not leaf:
            return None
        file_content = content if content is not None else ""
        try:
            actions.append(
                _make_action(
                    {
                        "action": "create_structure",
                        "path": parent,
                        "structure": {leaf: file_content},
                    }
                )
            )
        except ActionValidationError:
            return None
    return actions or None


_SUBJECT_RE = re.compile(
    r"^(?:(?:a|an|the|new|nested|empty|entire|whole|complete|simple|basic|small|brand\s+new)\s+)*"
    r"(?P<subject>"
    r"(?:python|web(?:site)?|html|node(?:\.?js)?|react|flask|django|cli|static|frontend|portfolio)"
    r"\s+(?:project|app|application|website|site)"
    r"|folder\s+structure|directory\s+structure"
    r"|(?:project|workspace|app|application|website|site|web\s?app|cli\s+app)"
    r"|(?:sub)?(?:folders?|directories|dirs?|dir)"
    r")\b\s*",
    re.I,
)

_FOLDER_SECTION_RE = re.compile(
    r"\b(?:sub)?(?:folders?|directories|dirs?)\s*(?::|called|named)?\s*(.+?)"
    r"(?=(?:\s+(?:and\s+)?(?:a\s+|an\s+|the\s+|some\s+)?(?:sub)?(?:files?|folders?|directories|dirs?)\b)|$)",
    re.I,
)
_FILE_SECTION_RE = re.compile(
    r"\b(?:files?)\s*(?::|called|named)?\s*(.+?)"
    r"(?=(?:\s+(?:and\s+)?(?:a\s+|an\s+|the\s+|some\s+)?(?:sub)?(?:files?|folders?|directories|dirs?)\b)|$)",
    re.I,
)
_POSTFIX_FOLDER_RE = re.compile(
    r"([A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*)\s+(?:folder|directory|dir)\b", re.I
)


def _subject_kind(subject: str) -> tuple[str, str]:
    lowered = subject.casefold()
    if any(word in lowered for word in ("project", "workspace", "app", "application", "website", "site")):
        if "react" in lowered:
            return "project", "react"
        if "node" in lowered:
            return "project", "node"
        if any(word in lowered for word in ("python", "flask", "django", "cli")):
            return "project", "python"
        if any(word in lowered for word in ("web", "html", "static", "frontend", "portfolio", "website", "site")):
            return "project", "web"
        return "project", "generic"
    return "folder", "generic"


def _parse_root(rest: str, mode: str) -> tuple[str, str] | None:
    """Parse the path/name portion of a create-folder/project request."""

    rest = _strip_sentence_end(_strip_trailing_filler(rest)).strip()
    if not rest:
        return None

    # "for a python project in ~/projects/demo" / "for my notes in ~/Documents"
    m = re.match(r"^for\s+.+?\s+(?:in|at|inside|under)\s+(.+)$", rest, re.I)
    if m:
        path = _clean_path_spec(m.group(1))
        return (path, "") if path else None

    # "in ~/projects called demo"
    m = re.match(
        r"^(?:in|at|inside|under)\s+(.+?)\s+(?:called|named)\s+(.+)$", rest, re.I
    )
    if m:
        base = _clean_path_spec(m.group(1))
        name = _unquote(_strip_sentence_end(m.group(2)))
        if not base or not name:
            return None
        if _is_path_like(name):
            return _clean_path_spec(name), ""
        return _join_path(base, name), name

    # "called demo in ~/projects" / "named demo"
    m = re.match(r"^(?:called|named)\s+(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$", rest, re.I)
    if m:
        raw_name = _unquote(m.group(1).strip())
        base = _clean_path_spec(m.group(2)) if m.group(2) else ""
        if not raw_name:
            return None
        if _is_path_like(raw_name):
            return _clean_path_spec(raw_name), posixpath.basename(raw_name.rstrip("/"))
        if base:
            return _join_path(base, raw_name), raw_name
        return _join_path("~", raw_name), raw_name

    # "demo in ~/projects"
    m = re.match(r"^(.+?)\s+(?:in|at|inside|under)\s+(.+)$", rest, re.I)
    if m:
        raw_name = _unquote(m.group(1).strip())
        raw_name = re.sub(r"^(?:project|app|application|folder|directory|dir)\s+", "", raw_name, flags=re.I)
        raw_name = re.sub(r"^(?:a|an|the|my)\s+", "", raw_name, flags=re.I).strip()
        base = _clean_path_spec(m.group(2))
        if not base:
            return None
        if raw_name.casefold() in ("", "project", "app", "application", "folder", "directory"):
            return base, posixpath.basename(base.rstrip("/"))
        if _is_path_like(raw_name):
            return _clean_path_spec(raw_name), posixpath.basename(raw_name.rstrip("/"))
        return _join_path(base, raw_name), raw_name

    path = _clean_path_spec(rest)
    if not path:
        return None
    if _is_path_like(path):
        return path, posixpath.basename(path.rstrip("/"))
    alias = _PLACE_ALIASES.get(path.casefold())
    if alias:
        return alias, posixpath.basename(alias.rstrip("/"))
    return _join_path("~", path), path


def _looks_like_file_name(token: str) -> bool:
    if token.endswith("/"):
        return False
    base = token.rstrip("/").split("/")[-1]
    if not base:
        return False
    if base.casefold() in _KNOWN_FILENAMES:
        return True
    if base.startswith(".") and base not in (".", ".."):
        return True
    return bool(re.search(r"\.[A-Za-z0-9]{1,10}$", base))


def _clean_entry(token: str) -> str:
    token = token.strip().strip("*").strip()
    token = re.sub(r"^(?:and|plus)\s+", "", token, flags=re.I)
    token = re.sub(r"^(?:a|an|the|some|new|empty)\s+", "", token, flags=re.I)
    token = re.sub(r"^(?:file|folder|directory|dir)\s+", "", token, flags=re.I)
    token = re.sub(r"\s+(?:file|folder|directory|dir)\s*$", "", token, flags=re.I)
    token = _unquote(token).strip().strip("`")
    return token.strip("/") if token.endswith("/") else token


def _split_names(text: str) -> list[str]:
    parts = re.split(r"\s*[,;]\s*|\s+and\s+|\n+", text)
    result: list[str] = []
    for part in parts:
        cleaned = _clean_entry(part)
        if cleaned and cleaned.casefold() not in ("and", "plus"):
            result.append(cleaned)
    return result


def _tree_add(tree: dict[str, Any], relative: str, value: Any, *, as_folder: bool = False) -> None:
    cleaned = relative.strip().replace("\\", "/")
    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError(f"Unsafe entry: {relative!r}")
    if parts[0] == "~":
        raise ValueError(f"Unsafe entry: {relative!r}")
    node = tree
    for part in parts[:-1]:
        existing = node.get(part)
        if existing is None:
            existing = {}
            node[part] = existing
        elif not isinstance(existing, dict):
            raise ValueError(f"Conflict at {part!r}")
        node = existing
    leaf = parts[-1]
    existing_leaf = node.get(leaf)
    if as_folder:
        if existing_leaf is None:
            node[leaf] = {}
        elif not isinstance(existing_leaf, dict):
            raise ValueError(f"Conflict at {leaf!r}")
    else:
        if existing_leaf is not None:
            raise ValueError(f"Duplicate entry: {relative!r}")
        node[leaf] = value


def _parse_tail(tail: str | None, ptype: str, project_name: str) -> dict[str, Any] | None:
    if not tail or not tail.strip():
        return _project_template(ptype, project_name) if ptype != "folder" else {}

    text = tail.strip()
    content: str | None = None
    m_content = _CONTENT_RE.search(" " + text)
    if m_content:
        content = _decode_content(m_content.group(1))
        text = (" " + text)[: m_content.start()].strip()
        text = re.sub(r"[,;]\s*$", "", text).strip()

    text = _strip_trailing_filler(text)
    text = re.sub(r"^(?:the\s+following|following|these|this)\s*:?\s*", "", text, flags=re.I).strip()
    text = re.sub(r"^(?:a|an|the|some)\s+", "", text, flags=re.I).strip()

    folders: list[str] = []
    files: list[str] = []

    # Postfix form first ("src folder, tests folder"), otherwise the word
    # "folder" would be mistaken for the start of a labeled folder section.
    def collect_postfix(match: re.Match[str]) -> str:
        folders.append(_clean_entry(match.group(1)))
        return " , "

    text = _POSTFIX_FOLDER_RE.sub(collect_postfix, text)

    def collect_folders(match: re.Match[str]) -> str:
        folders.extend(_split_names(match.group(1)))
        return " , "

    text = _FOLDER_SECTION_RE.sub(collect_folders, text)

    def collect_files(match: re.Match[str]) -> str:
        files.extend(_split_names(match.group(1)))
        return " , "

    text = _FILE_SECTION_RE.sub(collect_files, text)

    for token in _split_names(text):
        if _looks_like_file_name(token):
            files.append(token)
        else:
            folders.append(token)

    folders = [f for f in folders if f]
    files = [f for f in files if f]
    if content is not None and not files:
        return None

    tree: dict[str, Any] = {}
    try:
        for folder in folders:
            _tree_add(tree, folder, {}, as_folder=True)
        for index, file_name in enumerate(files):
            _tree_add(tree, file_name, content if (content is not None and index == 0) else "")
    except ValueError:
        return None

    if not tree:
        return None
    return tree


def _project_template(ptype: str, project_name: str) -> dict[str, Any]:
    name = project_name or "project"
    title = html.escape(name)
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "project"

    if ptype == "python":
        main_py = (
            '"""Entry point for the project."""\n\n\n'
            "def main() -> None:\n"
            f'    print("Hello from {name}!")\n\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
        return {
            "main.py": main_py,
            "README.md": f"# {name}\n\nA Python project created with JarvisHUD.\n\n## Run\n\n```bash\npython3 main.py\n```\n",
            "requirements.txt": "",
            ".gitignore": "__pycache__/\n*.py[cod]\n.venv/\n",
        }

    if ptype == "web":
        index_html = (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n'
            "<head>\n"
            '  <meta charset="UTF-8" />\n'
            '  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
            f"  <title>{title}</title>\n"
            '  <link rel="stylesheet" href="style.css" />\n'
            "</head>\n"
            "<body>\n"
            "  <main class=\"hero\">\n"
            f"    <h1>{title}</h1>\n"
            "    <p>Built with JarvisHUD.</p>\n"
            "  </main>\n"
            '  <script src="script.js"></script>\n'
            "</body>\n"
            "</html>\n"
        )
        style_css = (
            ":root {\n  color-scheme: dark;\n  font-family: system-ui, sans-serif;\n}\n\n"
            "body {\n  margin: 0;\n  min-height: 100vh;\n  display: grid;\n  place-items: center;\n"
            "  background: radial-gradient(circle at top, #1e293b, #070a12 70%);\n  color: #f8fafc;\n}\n\n"
            ".hero {\n  text-align: center;\n  padding: 3rem;\n}\n\n"
            "h1 {\n  font-size: clamp(2rem, 6vw, 4rem);\n  margin: 0 0 0.5rem;\n"
            "  background: linear-gradient(90deg, #67e8f9, #818cf8);\n"
            "  -webkit-background-clip: text;\n  background-clip: text;\n  color: transparent;\n}\n"
        )
        script_js = 'console.log("Hello from ' + name.replace('"', '\\"') + '!");\n'
        return {
            "index.html": index_html,
            "style.css": style_css,
            "script.js": script_js,
            "README.md": f"# {name}\n\nA static website created with JarvisHUD. Open `index.html` in a browser.\n",
        }

    if ptype == "node":
        package_json = (
            "{\n"
            f'  "name": "{slug}",\n'
            '  "version": "1.0.0",\n'
            '  "description": "",\n'
            '  "main": "index.js",\n'
            '  "scripts": {\n    "start": "node index.js"\n  },\n'
            '  "license": "MIT"\n'
            "}\n"
        )
        return {
            "package.json": package_json,
            "index.js": f'console.log("Hello from {name}!");\n',
            "README.md": f"# {name}\n\nA Node.js project created with JarvisHUD.\n\n```bash\nnpm start\n```\n",
            ".gitignore": "node_modules/\n",
        }

    if ptype == "react":
        package_json = (
            "{\n"
            f'  "name": "{slug}",\n'
            '  "private": true,\n'
            '  "version": "0.0.0",\n'
            '  "type": "module",\n'
            '  "scripts": {\n    "dev": "vite",\n    "build": "vite build"\n  },\n'
            '  "dependencies": {\n    "react": "^19.0.0",\n    "react-dom": "^19.0.0"\n  },\n'
            '  "devDependencies": {\n    "@vitejs/plugin-react": "^4.0.0",\n    "vite": "^6.0.0"\n  }\n'
            "}\n"
        )
        index_html = (
            "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  <meta charset=\"UTF-8\" />\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
            f"  <title>{title}</title>\n</head>\n<body>\n  <div id=\"root\"></div>\n"
            "  <script type=\"module\" src=\"/src/main.jsx\"></script>\n</body>\n</html>\n"
        )
        return {
            "package.json": package_json,
            "index.html": index_html,
            "src/main.jsx": (
                'import React from "react";\nimport { createRoot } from "react-dom/client";\n'
                'import App from "./App.jsx";\nimport "./styles.css";\n\n'
                'createRoot(document.getElementById("root")).render(\n  <React.StrictMode>\n'
                "    <App />\n  </React.StrictMode>,\n);\n"
            ),
            "src/App.jsx": (
                "export default function App() {\n  return (\n    <main className=\"hero\">\n"
                f"      <h1>{title}</h1>\n      <p>Built with JarvisHUD.</p>\n    </main>\n  );\n}}\n"
            ),
            "src/styles.css": (
                ":root {\n  color-scheme: dark;\n  font-family: system-ui, sans-serif;\n}\n\n"
                "body {\n  margin: 0;\n  background: #070a12;\n  color: #f8fafc;\n}\n\n"
                ".hero {\n  min-height: 100vh;\n  display: grid;\n  place-content: center;\n  text-align: center;\n}\n"
            ),
            "README.md": f"# {name}\n\nA React + Vite project created with JarvisHUD.\n\n```bash\nnpm install\nnpm run dev\n```\n",
            ".gitignore": "node_modules/\ndist/\n",
        }

    return {
        "README.md": f"# {name}\n\nCreated with JarvisHUD.\n",
        "src": {},
    }


def _parse_create(text: str) -> list[Action] | None:
    direct = _parse_direct_mkdir(text)
    if direct:
        return direct

    # File branch: "create file ~/notes/todo.txt with content ..."
    m_file = re.match(
        r"^(?:create|make|new|write|add)\s+(?:(?:a|an|the|new|empty|text)\s+)*(?:text\s+)?files?\s+(.+)$",
        text,
        re.I,
    )
    if m_file:
        return _parse_create_file(m_file.group(1))

    m = re.match(r"^(?:create|make|build|scaffold|set\s+up|setup|generate)\s+(.+)$", text, re.I)
    if not m:
        return None
    body = m.group(1).strip()

    subject_match = _SUBJECT_RE.match(body)
    mode = "folder"
    ptype = "folder"
    rest = body
    if subject_match:
        subject = subject_match.group("subject")
        rest = body[subject_match.end() :].strip()
        mode, ptype = _subject_kind(subject)
        if mode == "folder" and ptype == "generic":
            ptype = "folder"

    # "folder structure for a python project in ~/projects/demo"
    m_for_project = re.match(
        r"^for\s+(?:a\s+|an\s+|my\s+|the\s+)?(.+?)\s+(?:in|at|inside|under)\s+(.+)$",
        rest,
        re.I,
    )
    forced_project_type = ""
    if m_for_project:
        description = m_for_project.group(1).casefold()
        if any(word in description for word in ("project", "app", "website", "site")):
            mode = "project"
            _, forced_project_type = _subject_kind(description)
            if forced_project_type == "generic" and "website" in description:
                forced_project_type = "web"
            rest = "in " + m_for_project.group(2)

    # Split "... with files ..." from the path/name portion.
    tail: str | None = None
    m_with = re.search(r"\s+(?:with|containing|including|that\s+contains)\s+(.+)$", rest, re.I)
    if m_with:
        tail = m_with.group(1).strip()
        rest = rest[: m_with.start()].strip()

    root_info = _parse_root(rest, mode)
    if root_info is None:
        return None
    root, name = root_info
    if not root:
        return None

    if mode == "project":
        ptype = forced_project_type or ptype
        if ptype == "folder":
            ptype = "generic"
    else:
        ptype = "folder"

    tree = _parse_tail(tail, ptype, name or posixpath.basename(root.rstrip("/")) or "project")
    if tree is None:
        return None
    try:
        return [
            _make_action(
                {"action": "create_structure", "path": root, "structure": tree}
            )
        ]
    except ActionValidationError:
        return None


# ---------------------------------------------------------------------------
# Shell commands
# ---------------------------------------------------------------------------

_KNOWN_COMMAND_START = re.compile(
    r"^(?:git|docker|docker-compose|systemctl|service|make|cmake|ninja|chmod|chown|cp|mv|rm|"
    r"mkdir|touch|echo|printf|cat|less|tail|head|grep|find|sed|awk|curl|wget|tar|zip|unzip|"
    r"ssh|scp|rsync|htop|top|nano|vim|nvim|emacs|python3?|pip3?|pipx|uv|conda|mamba|gem|"
    r"node|npm|yarn|pnpm|cargo|go|java|javac|gcc|g\+\+|pytest|pwd|whoami|uname|df|du|ps|"
    r"kill|killall|ls|cd)\b",
    re.I,
)


def _clean_command_text(command: str) -> str:
    command = command.strip()
    if len(command) >= 2 and command[0] == command[-1] and command[0] in ("`", '"'):
        command = command[1:-1].strip()
    return command


def _parse_run_command(text: str) -> list[Action] | None:
    # Backtick-wrapped command: `echo hi`
    if len(text) >= 2 and text.startswith("`") and text.endswith("`") and text.count("`") == 2:
        command = text[1:-1].strip()
        if command:
            try:
                return [_make_action({"action": "run_command", "command": command})]
            except ActionValidationError:
                return None

    # "open a terminal and run ..."
    m = re.match(
        r"^(?:open|launch|start)\s+(?:a\s+|the\s+)?(?:new\s+)?terminal(?:\s+window)?\s+"
        r"(?:and|then)\s+(?:run|execute)\s+(.+)$",
        text,
        re.I,
    )
    if m:
        command = _clean_command_text(m.group(1))
        if command:
            try:
                return [_make_action({"action": "run_command", "command": command})]
            except ActionValidationError:
                return None

    m = re.match(r"^(?:run|execute|exec)\s+(.+)$", text, re.I | re.S)
    if m:
        command = m.group(1).strip()
        command = re.sub(
            r"^(?:the\s+|this\s+)?(?:shell\s+|terminal\s+|linux\s+)?command\s*[:\-]?\s*",
            "",
            command,
            flags=re.I,
        )
        command = re.sub(
            r"^in\s+(?:a\s+|the\s+)?(?:new\s+)?terminal(?:\s+window)?\s*[:\-]?\s*",
            "",
            command,
            flags=re.I,
        )
        command = re.sub(
            r"\s+(?:in|inside|on)\s+(?:a\s+|the\s+)?(?:new\s+)?terminal(?:\s+window)?\s*$",
            "",
            command,
            flags=re.I,
        )
        command = _clean_command_text(command)
        if command:
            try:
                return [_make_action({"action": "run_command", "command": command})]
            except ActionValidationError:
                return None

    m = re.match(r"^(?:terminal|shell|bash|zsh|console)\s*[:>]\s*(.+)$", text, re.I | re.S)
    if m:
        command = _clean_command_text(m.group(1))
        if command:
            try:
                return [_make_action({"action": "run_command", "command": command})]
            except ActionValidationError:
                return None

    # A command typed directly, without "run".
    if re.match(r"^(?:sudo|doas|pkexec)\b", text) or re.match(
        r"^(?:apt|apt-get|aptitude|dnf|yum|pacman|zypper|apk|snap|flatpak)\s+\S", text
    ) or _KNOWN_COMMAND_START.match(text):
        command = text.strip()
        try:
            return [_make_action({"action": "run_command", "command": command})]
        except ActionValidationError:
            return None
    return None


# ---------------------------------------------------------------------------
# Entry point used by the planner
# ---------------------------------------------------------------------------

_DIRECT_COMMAND_HINT = re.compile(
    r"^(?:run|execute|exec)\b|^(?:sudo|doas|pkexec)\b|^(?:terminal|shell|bash|zsh)\s*[:>]|^`",
    re.I,
)


def _split_compound(text: str) -> list[str]:
    if _DIRECT_COMMAND_HINT.match(text):
        return [text]
    if re.match(
        r"^(?:open|launch|start)\s+(?:a\s+|the\s+)?(?:new\s+)?terminal(?:\s+window)?\s+"
        r"(?:and|then)\s+(?:run|execute)\b",
        text,
        re.I,
    ):
        return [text]
    pattern = re.compile(
        r"\s*(?:;|\bthen\b|\band\s+then\b)\s*|"
        r"\s+\band\s+(?=(?:(?:open|launch|play|watch|run|execute|create|build|install|uninstall|"
        r"visit|go\s+to|browse|search|find|youtube|yt)\b|make\s+(?:a|an|the|new)\b))",
        re.I,
    )
    return [part.strip(" ,") for part in pattern.split(text) if part.strip(" ,")]


def _parse_single(text: str) -> list[Action] | None:
    if not text:
        return None
    try:
        for parser in (
            _parse_youtube,
            _parse_web_search,
            _parse_open,
            _parse_create,
            _parse_install,
            _parse_run_command,
        ):
            actions = parser(text)
            if actions:
                return actions
    except (ActionValidationError, ValueError):
        return None
    return None


def _message_for(actions: list[Action]) -> str:
    if len(actions) > 1:
        return "On it — I'll handle these in order."
    action = actions[0]
    if action.kind == "open_app":
        return f"Opening {action.params['app']}."
    if action.kind == "open_url":
        url = action.params["url"]
        if "google.com/search?q=" in url:
            return "Searching the web for you."
        return "Opening it in your browser."
    if action.kind == "youtube_play":
        return f"Cueing up “{action.params['query']}” on YouTube."
    if action.kind == "create_structure":
        return "Setting up the files now."
    if action.kind == "run_command":
        return "I'll run that in a new terminal window."
    return "On it."


def offline_plan(prompt: str) -> tuple[str, list[Action]] | None:
    """Parse ``prompt`` offline. Returns ``(message, actions)`` or ``None``."""

    text = clean_prompt(prompt)
    if not text:
        return None

    # Try compound requests first so "open firefox and play lofi" is not
    # swallowed as one app name. If any part is not understood, retry whole.
    actions: list[Action] | None = None
    parts = _split_compound(text)
    if len(parts) > 1:
        parsed = [_parse_single(part) for part in parts]
        if all(part is not None for part in parsed):
            actions = [action for part in parsed if part for action in part]
    if actions is None:
        actions = _parse_single(text)
    if not actions:
        return None
    return _message_for(actions), actions


def offline_help_message() -> str:
    """Friendly guidance shown when nothing could be parsed."""

    return (
        "I couldn't map that to an action. Try one of these:\n"
        "  •  open firefox  ·  open github.com  ·  open my browser\n"
        "  •  play lofi hip hop on YouTube  ·  search YouTube for Rust tutorials\n"
        "  •  create folder ~/projects/demo with folders src, docs and files README.md, src/main.py\n"
        "  •  create a python project called todo in ~/projects\n"
        "  •  run sudo apt update  ·  install htop\n"
        f"Add GEMINI_API_KEY or OPENROUTER_API_KEY in {DEFAULT_ENV_FILE} for richer requests."
    )
