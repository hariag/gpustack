"""Keep documentation languages on the same page and identify English fallbacks."""

import hashlib
import json
import posixpath
import re
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlsplit

import yaml
from jinja2 import ChoiceLoader, DictLoader, TemplateNotFound
from mkdocs.plugins import event_priority


LANGUAGES = {
    "en": "English",
    "zh": "简体中文",
    "ja": "日本語",
    "ko": "한국어",
}
FALLBACK_NOTICES = {
    "ko": (
        "아직 한국어 번역이 없는 페이지입니다",
        "현재 영어 원문이 표시됩니다. 이 페이지에서 계속 읽거나 ",
        "영어 버전으로 전환하세요",
    ),
    "zh": (
        "此页面暂未提供中文翻译",
        "当前显示英文内容，可继续阅读或",
        "切换到英文版",
    ),
    "ja": (
        "このページの日本語訳はまだありません",
        "英語の内容を表示しています。このまま読むか、",
        "英語版に切り替えてください",
    ),
}

ADMONITION_TITLES = {
    "ko": {
        "note": "참고",
        "tip": "팁",
        "warning": "경고",
        "important": "중요",
        "info": "정보",
        "danger": "위험",
    },
    "zh": {
        "note": "说明",
        "tip": "提示",
        "warning": "警告",
        "important": "重要",
        "info": "信息",
        "danger": "危险",
    },
    "ja": {
        "note": "注記",
        "tip": "ヒント",
        "warning": "警告",
        "important": "重要",
        "info": "情報",
        "danger": "危険",
    },
}
REDIRECT_MESSAGES = {
    "ko": ("이동 중…", "다음 페이지로 이동합니다. ", "새 페이지"),
    "zh": ("正在跳转…", "您将跳转至", "新页面"),
    "ja": ("リダイレクトしています…", "次のページに移動します：", "移動先"),
}


def localize_admonitions(markdown: str, language: str) -> str:
    """Translate implicit callout titles without changing executable examples."""
    titles = ADMONITION_TITLES.get(language, {})
    fence = None
    lines = []
    for line in markdown.splitlines(keepends=True):
        marker = re.match(r"^[ \t]*(`{3,}|~{3,})([^\r\n]*)", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif (
                token[0] == fence[0]
                and len(token) >= len(fence)
                and not marker[2].strip()
            ):
                fence = None
        if fence is None and not marker:
            match = re.fullmatch(
                r"([ \t]*(?:!!!|\?\?\?\+?)[ \t]+)(\w+)([ \t]*)(\r?\n)?", line
            )
            if match and match[2].lower() in titles:
                title = titles[match[2].lower()]
                line = f'{match[1]}{match[2]} "{title}"{match[3]}{match[4] or ""}'
        lines.append(line)
    return "".join(lines)


def localize_redirects(site: Path, language: str) -> None:
    """Translate generated legacy redirects while preserving every destination."""
    messages = REDIRECT_MESSAGES.get(language)
    if messages is None:
        return
    title, description, label = messages
    for page in site.rglob("*.html"):
        content = page.read_text(encoding="utf-8")
        if "<title>Redirecting...</title>" not in content:
            continue
        content = content.replace('<html lang="en">', f'<html lang="{language}">')
        content = content.replace(
            "<title>Redirecting...</title>", f"<title>{title}</title>"
        )
        content = content.replace("You're being redirected to a ", description)
        content = content.replace(">new destination</a>", f">{label}</a>")
        page.write_text(content, encoding="utf-8")


# Material indexes Han text with jieba and Japanese with TinySegmenter. Keep
# the typed query for ordering and use the index's own boundaries for lookups.
# The worker emits one result per query. Never rewrite explicit Lunr syntax.
LOCAL_SEARCH_QUERIES = r"""
(() => {
  const listen = self.addEventListener;
  const post = self.postMessage;
  const fields = new Map(), phrases = new Map(), queries = [];
  let segmenter;
  const normalize = value => (value || "").replace(/<[^>]*>|\u200b/g, "")
    .trim().replace(/\s+/g, " ").toLowerCase();
  function priority(group, query) {
    let best = 0;
    for (const hit of group) {
      const entry = fields.get(hit.location);
      if (!entry) continue;
      const page = !hit.location.includes("#");
      if (entry.title === query) best = Math.max(best, page ? 6 : 5);
      else if (entry.title.startsWith(query)) best = Math.max(best, page ? 4 : 3);
      else if (entry.title.includes(query)) best = Math.max(best, 2);
      else if (entry.text.includes(query)) best = Math.max(best, 1);
    }
    return best;
  }
  self.postMessage = function(message, ...args) {
    if (message && message.type === 3) {
      const query = queries.shift();
      const items = message.data && message.data.items;
      if (query && Array.isArray(items)) {
        const ranks = new Map(items.map(group => [group, priority(group, query)]));
        items.sort((a, b) => ranks.get(b) - ranks.get(a));
      }
    }
    return post.call(this, message, ...args);
  };
  self.addEventListener = function(type, handler, options) {
    if (type !== "message") return listen.call(this, type, handler, options);
    return listen.call(this, type, event => {
      const message = event.data;
      if (message && message.type === 0) {
        fields.clear();
        phrases.clear();
        for (const doc of message.data.docs) {
          fields.set(doc.location, { title: normalize(doc.title), text: normalize(doc.text) });
          if (doc.title && doc.title.includes("\u200b")) {
            phrases.set(normalize(doc.title), doc.title.replace(/\u200b/g, " "));
          }
        }
      }
      if (message && message.type === 2 && typeof message.data === "string") {
        const raw = message.data.trim();
        const simple = !/[":*~^+\\]|(^|\s)-/.test(raw);
        queries.push(simple ? normalize(raw) : "");
        if (simple && self.lunr && self.lunr.TinySegmenter) {
          segmenter = segmenter || new self.lunr.TinySegmenter();
          message.data = raw.split(/\s+/).map(term =>
            /[\p{sc=Han}\p{sc=Hiragana}\p{sc=Katakana}]/u.test(term)
              ? segmenter.segment(term).join(" ") : term
          ).join(" ");
        } else if (simple && /^[\p{sc=Han}]+$/u.test(raw)) {
          message.data = phrases.get(raw) || raw;
        } else if (simple && /^[a-z0-9_]+(?:-[a-z0-9_]+)+$/i.test(raw)) {
          message.data = raw.split("-").join(" ");
        }
      }
      return handler(event);
    }, options);
  };
})();
"""


def language_prefix(language: str) -> str:
    """Return a language's directory inside the shared version root."""
    if language not in LANGUAGES:
        raise ValueError(f"unsupported documentation language: {language}")
    return "" if language == "en" else f"{language}/"


def on_config(config):
    """Initialize English navigation for ordinary MkDocs and versioned builds."""
    extra = config["extra"]
    if "docs_i18n" not in extra and not extra.get("docs_i18n_prepared"):
        extra["docs_i18n"] = {
            "language": "en",
            "offline": bool(extra.get("offline")),
            "translated_sources": [],
            "prepared": False,
        }
    return config


def is_translated_source(source: Path) -> bool:
    """Whether a translation exists and is ready to replace the English page."""
    if not source.is_file():
        return False
    lines = source.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        return True
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() in ("---", "..."):
            metadata = yaml.safe_load("\n".join(lines[1:index])) or {}
            return (
                not isinstance(metadata, dict)
                or metadata.get("translation_status") != "pending"
            )
    return True


def language_links(page_url: str, language: str) -> List[Dict[str, str]]:
    """Return relative links within the combined site, retaining version prefixes."""
    current = language_prefix(language) + page_url
    directory = current if current.endswith("/") else posixpath.dirname(current)
    links = []
    for target_language, name in LANGUAGES.items():
        target = language_prefix(target_language) + page_url
        relative = posixpath.relpath(target or ".", directory or ".")
        if not page_url or page_url.endswith("/"):
            relative = "./" if relative == "." else relative.rstrip("/") + "/"
        links.append({"name": name, "link": relative, "lang": target_language})
    return links


def on_env(env, *, config, files):
    """Render already page-relative language links without normalizing them twice."""
    if "docs_i18n" not in config["extra"]:
        return env
    templates = {}
    for template_name in ("partials/alternate.html", "base.html"):
        try:
            template, _, _ = env.loader.get_source(env, template_name)
        except TemplateNotFound:
            continue
        templates[template_name] = re.sub(
            r"\balt\.link\s*\|\s*url\b", "alt.link", template
        )
    env.loader = ChoiceLoader([DictLoader(templates), env.loader])
    return env


def on_page_context(context, *, page, config, nav):
    """Keep language navigation and source actions on the displayed page."""
    settings = config["extra"].get("docs_i18n")
    if not settings:
        return context
    config["extra"]["alternate"] = language_links(page.url, settings["language"])
    if (
        settings["language"] != "en"
        and getattr(page, "edit_url", None)
        and is_translated_page(page, settings)
    ):
        page.edit_url = page.edit_url.replace(
            "/docs/", f"/docs-i18n/{settings['language']}/", 1
        )
    return context


def on_template_context(context, *, template_name, config):
    """Offer both documentation homepages on generated error pages."""
    if template_name == "404.html":
        settings = config["extra"].get("docs_i18n")
        if not settings:
            return context
        root = (
            "/help/"
            if settings["offline"]
            else urlsplit(config["site_url"] or "/").path
        )
        root = "/" + root.strip("/") + "/" if root.strip("/") else "/"
        if (
            not settings["offline"]
            and settings["language"] != "en"
            and root.endswith("/" + language_prefix(settings["language"]))
        ):
            root = root[: -len(language_prefix(settings["language"]))]
        config["extra"]["alternate"] = [
            {"name": name, "link": root + language_prefix(language), "lang": language}
            for language, name in LANGUAGES.items()
        ]
    return context


def is_translated_page(page, settings: dict) -> bool:
    """Whether the page displays a completed translated source file."""
    return (
        page.file.src_uri in settings["translated_sources"]
        and (getattr(page, "meta", None) or {}).get("translation_status") != "pending"
    )


def on_page_markdown(markdown, *, page, config, files):
    """Explain English fallback pages in the selected language."""
    settings = config["extra"].get("docs_i18n")
    if settings:
        markdown = localize_admonitions(markdown, settings["language"])
    if (
        not settings
        or settings["language"] == "en"
        or is_translated_page(page, settings)
    ):
        return markdown
    title, description, label = FALLBACK_NOTICES[settings["language"]]
    english = language_links(page.url, settings["language"])[0]["link"]
    return (
        f'!!! info "{title}"\n\n'
        f"    {description}[{label}]({english})\n\n" + markdown
    )


@event_priority(-100)
def on_post_build(config):
    """Prepare language-aware search and public version navigation."""
    settings = config["extra"].get("docs_i18n") or {}
    language = settings.get("language", "en")
    site = Path(config["site_dir"])
    localize_redirects(site, language)
    if language == "ja":
        prepare_japanese_search(site)
    else:
        prepare_search_worker(site, language)
    version = config["extra"].get("version") or {}
    if (
        language != "en"
        and not settings.get("offline")
        and version.get("provider") == "mike"
    ):
        prepare_version_navigation(site, language)
    else:
        prepare_page_navigation(site)


def replace_html_references(site: Path, replacements: Dict[str, str]) -> None:
    """Point generated pages at content-addressed localized JavaScript assets."""
    if replacements:
        for page in site.rglob("*.html"):
            content = page.read_text(encoding="utf-8")
            for original, replacement in replacements.items():
                content = content.replace(original, replacement)
            page.write_text(content, encoding="utf-8")


HELP_ASSETS = {
    "mermaid": "mermaid.min.js",
    "resize-observer-polyfill": "ResizeObserver.js",
    "tablesort": "tablesort.min.js",
}


def verify_help_assets(directory: Path) -> None:
    """Fail locally if the vendored release or its notice is incomplete."""
    manifest = directory / "manifest.json"
    if not manifest.is_file() or manifest.is_symlink() or directory.is_symlink():
        raise ValueError("Missing or invalid local help manifest")
    records = json.loads(manifest.read_text(encoding="utf-8"))
    if (
        not isinstance(records, list)
        or len(records) != len(HELP_ASSETS)
        or any(
            not isinstance(r, dict) or not isinstance(r.get("name"), str)
            for r in records
        )
        or {r["name"] for r in records} != set(HELP_ASSETS)
    ):
        raise ValueError("Incomplete local help manifest")
    for record in records:
        name = record["name"]
        for file_key, digest_key, filename in (
            ("file", "sha256", HELP_ASSETS[name]),
            ("notice", "license_sha256", f"{name}.LICENSE.txt"),
        ):
            path = directory / filename
            if (
                record.get(file_key) != filename
                or not path.is_file()
                or path.is_symlink()
                or hashlib.sha256(path.read_bytes()).hexdigest()
                != record.get(digest_key)
            ):
                raise ValueError(f"Missing or changed local help asset: {filename}")


def page_navigation(content: str, site: Path) -> str:
    """Keep page links native and resolve optional scripts next to the bundle."""
    # Material expects alternate *roots* with child sitemaps. These links
    # already point to the translated pages, including the version prefix.
    content = re.sub(
        r"link\[rel=alternate\](?!:not\(\[hreflang\]\))",
        "link[rel=alternate]:not([hreflang])",
        content,
    )
    vendor = site / "assets/vendor"
    if not vendor.exists():
        return content
    verify_help_assets(vendor)
    # These two lazy imports use absolute CDN URLs in the upstream bundle.
    # Capture the executing script's base once, before asynchronous rendering.
    replacements = {
        "https://unpkg.com/mermaid@11/dist/mermaid.min.js": "mermaid.min.js",
        "https://unpkg.com/resize-observer-polyfill": "ResizeObserver.js",
    }
    if "__tfDocsVendorRoot" in content:
        return content
    for url, name in replacements.items():
        literal = json.dumps(url)
        if content.count(literal) != 1 or not (vendor / name).is_file():
            raise ValueError(f"Missing or unsupported local help asset: {name}")
        content = content.replace(
            literal, f'new URL("{name}", __tfDocsVendorRoot).href'
        )
    return (
        "(() => {'use strict';"
        'const __tfDocsVendorRoot=new URL("../vendor/",document.currentScript.src);'
        + content
        + "\n})();"
    )


def prepare_page_navigation(site: Path) -> None:
    """Keep native, already localized links when the version helper is absent."""
    replacements = {}
    for bundle in (site / "assets/javascripts").glob("bundle.*.min.js"):
        if bundle.name.startswith(("bundle.pages-", "bundle.docs-")):
            continue
        original = bundle.read_text(encoding="utf-8")
        content = page_navigation(original, site)
        if content == original:
            continue
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
        name = f"bundle.pages-{digest}.min.js"
        (bundle.parent / name).write_text(content, encoding="utf-8")
        replacements[bundle.name] = name
    replace_html_references(site, replacements)


def prepare_version_navigation(site: Path, language: str) -> None:
    """Prefer the same language across versions, falling back to English."""
    prefix = language_prefix(language)
    if not prefix:
        return
    replacements = {}
    bundles = [
        path
        for path in (site / "assets/javascripts").glob("bundle.*.min.js")
        if not path.name.startswith("bundle.docs-")
    ]
    if not bundles:
        raise ValueError(
            "cannot find Material's JavaScript bundle for version navigation"
        )
    # Resolve menu URLs before rendering so modified clicks and copied links use
    # the same available language as Material's ordinary sitemap navigation.
    # Bound probes and ordinary clicks alike; an unresponsive historical version
    # must not hide the menu or leave a prevented click waiting indefinitely.
    helpers = (
        "const __docsVersionLanguagesCache=new Map();"
        "function __docsVersionRoot(config){return new URL('../',config.base).href;}"
        "function __docsVersionLocalized(config,version){return new URL('../'+version+"
        f"'/{prefix}',__docsVersionRoot(config));}}"
        "function __docsVersionTarget(config,version){"
        "const target=__docsVersionLocalized(config,version);"
        "const entry=__docsVersionLanguagesCache.get(target.href);"
        "return entry&&!entry.available?new URL('../',target):target;}"
        "function __docsVersionSitemap(target,load){return new Promise(resolve=>{"
        "let settled=false,subscription;"
        "const finish=sitemap=>{if(settled)return;settled=true;clearTimeout(timer);"
        "if(subscription)subscription.unsubscribe();resolve(sitemap||new Map());};"
        "const timer=setTimeout(()=>finish(),3000);"
        "try{subscription=load(target).subscribe({next:finish,error:()=>finish(),"
        "complete:()=>finish()});if(settled)subscription.unsubscribe();}"
        "catch(error){finish();}});}"
        "function __docsVersionLanguages(config,versions,load){"
        "return Promise.all(versions.map(version=>{"
        "const target=__docsVersionLocalized(config,version.version);"
        "let entry=__docsVersionLanguagesCache.get(target.href);"
        "if(!entry){entry={available:false};"
        "__docsVersionLanguagesCache.set(target.href,entry);"
        "entry.ready=__docsVersionSitemap(target,load).then(sitemap=>{"
        "entry.available=sitemap.size>0;});}"
        "return entry.ready;})).then(()=>versions);}"
    )
    for bundle in bundles:
        content = bundle.read_text(encoding="utf-8")
        sitemap_pattern = (
            r"(?P<switch>[\w$]+)\((?P<target>[\w$]+)=>"
            r"(?P<load>[\w$]+)\((?P=target)\)\.pipe\("
            r"[\w$]+\((?P<sitemap>[\w$]+)=>(?P<callback>"
            r"\{[^{}]*\{[^{}]*selectedVersionSitemap:[^{}]*\}[^{}]*\})\)\)\)"
        )
        sitemap_matches = list(re.finditer(sitemap_pattern, content))
        if len(sitemap_matches) != 1:
            raise ValueError("unsupported Material mike version-navigation JavaScript")
        sitemap = sitemap_matches[0]
        content = (
            content[: sitemap.start()]
            + f"{sitemap['switch']}({sitemap['target']}=>"
            + f"__docsVersionSitemap({sitemap['target']},{sitemap['load']}).then("
            + f"{sitemap['sitemap']}=>{sitemap['callback']}))"
            + content[sitemap.end() :]
        )
        # Material's replayed XML request must release its XHR when the bounded
        # sitemap subscriber times out, while retaining completed cached results.
        xml_pattern = (
            rf"function {re.escape(sitemap['load'])}\((?P<target>[\w$]+)\)"
            r'\{return (?P<xml>[\w$]+)\(new URL\("sitemap.xml",(?P=target)\)\)'
            r"\.pipe\("
        )
        xml_matches = list(re.finditer(xml_pattern, content))
        if len(xml_matches) != 1:
            raise ValueError("unsupported Material mike version-navigation JavaScript")
        replay_pattern = (
            rf"(function {re.escape(xml_matches[0]['xml'])}\([\w$]+,[\w$]+\)"
            r'\{[^{}]*"text/xml"\)\),)([\w$]+)\(1\)(\)\})'
        )
        content, replay_count = re.subn(
            replay_pattern,
            lambda entry: (
                f"{entry[1]}{entry[2]}({{bufferSize:1,refCount:true}}){entry[3]}"
            ),
            content,
        )
        if replay_count != 1:
            raise ValueError("unsupported Material mike version-navigation JavaScript")
        versions_pattern = (
            r'([\w$]+)\(new URL\("\.\./versions\.json",([\w$]+)\.base\)\)\.pipe\('
        )
        content, versions_count = re.subn(
            versions_pattern,
            lambda entry, sitemap=sitemap: (
                f'{entry[1]}(new URL("../versions.json",{entry[2]}.base)).pipe('
                f"{sitemap['switch']}(versions=>"
                f"__docsVersionLanguages({entry[2]},versions,{sitemap['load']})),"
            ),
            content,
        )
        fetch_pattern = r'new URL\("\.\./versions\.json",([\w$]+)\.base\)'
        match = re.search(fetch_pattern, content)
        if not match:
            raise ValueError("unsupported Material mike version-navigation JavaScript")
        variable = match[1]
        content, fetch_count = re.subn(
            fetch_pattern,
            lambda entry: f'new URL("../versions.json",__docsVersionRoot({entry[1]}))',
            content,
        )
        target_pattern = r'new URL\(`\.\./\$\{([\w$]+\.version)\}/`,([\w$]+)\.base\)'
        content, target_count = re.subn(
            target_pattern,
            lambda entry: f"__docsVersionTarget({entry[2]},{entry[1]})",
            content,
        )
        current = f"{variable}.base.match(/([^/]+)\\/?$/)"
        current_count = content.count(current)
        content = content.replace(
            current, f"__docsVersionRoot({variable}).match(/([^/]+)\\/?$/)"
        )
        if (versions_count, fetch_count, target_count, current_count) != (1, 1, 2, 1):
            raise ValueError("unsupported Material mike version-navigation JavaScript")
        content = (
            "(() => {'use strict';" + helpers + page_navigation(content, site) + "})();"
        )
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
        name = f"bundle.docs-{language}.{digest}.min.js"
        (bundle.parent / name).write_text(content, encoding="utf-8")
        replacements[bundle.name] = name
    replace_html_references(site, replacements)


def prepare_japanese_search(site: Path) -> None:
    """Normalize a built Japanese index and its local browser search worker."""
    index = site / "search/search_index.json"
    if index.is_file():
        # Material applies installed jieba to every Han run, including Japanese.
        # Its zero-width boundaries disagree with TinySegmenter's query tokens.
        data = json.loads(index.read_text(encoding="utf-8"))
        for entry in data.get("docs", []):
            for field in ("title", "text"):
                if isinstance(entry.get(field), str):
                    entry[field] = entry[field].replace("\u200b", "")
        index.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    prepare_search_worker(site, "ja")


def prepare_search_worker(site: Path, language: str) -> None:
    """Ship localized search with a content-addressed filename."""
    replacements = {}
    for worker in (site / "assets/javascripts/workers").glob("search.*.min.js"):
        if worker.name.startswith(f"search.{language}."):
            continue
        content = LOCAL_SEARCH_QUERIES + worker.read_text(encoding="utf-8")
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
        name = f"search.{language}.{digest}.min.js"
        (worker.parent / name).write_text(content, encoding="utf-8")
        replacements[worker.name] = name
    replace_html_references(site, replacements)
