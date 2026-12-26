from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .json_provider import JsonProvider


def _parse_accept_language(header: str) -> list[str]:
    """Parse an HTTP Accept-Language header into normalized language tags ordered by quality."""
    weighted: list[tuple[str, float]] = []
    for raw_item in header.split(","):
        item = raw_item.strip()
        if not item:
            continue

        parts = [part.strip() for part in item.split(";")]
        tag = parts[0].replace("_", "-").lower()
        if not tag or tag == "*":
            continue

        quality = 1.0
        valid_quality = True
        for param in parts[1:]:
            if "=" not in param:
                continue
            key, value = param.split("=", 1)
            if key.strip().lower() == "q":
                try:
                    quality = float(value.strip())
                except ValueError:
                    valid_quality = False
                break

        if not valid_quality or quality <= 0.0 or quality > 1.0:
            continue

        weighted.append((tag, quality))

    weighted.sort(key=lambda entry: entry[1], reverse=True)
    return [tag for tag, _ in weighted]


@dataclass
class ProviderFactory:
    directory: Path
    fallback_locale: str = "en-US"
    filename_format = "{locale}.{format}"

    _store: dict[str, JsonProvider] = field(default_factory=dict)

    @cached_property
    def supported_locales(self) -> list[str]:
        return [path.stem for path in self.directory.glob(self.filename_format.format(locale="*", format="json"))]

    @cached_property
    def _locales_by_lower(self) -> dict[str, str]:
        return {locale.lower(): locale for locale in self.supported_locales}

    @cached_property
    def _locales_by_language(self) -> dict[str, str]:
        by_language: dict[str, str] = {}
        for locale in sorted(self.supported_locales):
            lang, _, region = locale.lower().partition("-")
            if lang not in by_language:
                by_language[lang] = locale
            elif region == lang:
                # Prefer the canonical region tag (e.g. fr-FR over fr-BE, pt-PT over pt-BR)
                by_language[lang] = locale

        if self.fallback_locale in self.supported_locales:
            fallback_lang = self.fallback_locale.lower().partition("-")[0]
            by_language[fallback_lang] = self.fallback_locale

        return by_language

    def _load(self, locale: str) -> JsonProvider:
        filename = self.filename_format.format(locale=locale, format="json")
        return JsonProvider(self.directory / filename)

    def resolve_locale(self, locale: str | None) -> str:
        """Resolve a locale tag or HTTP Accept-Language header to a bundled locale name."""
        # Callers outside a request, such as `get_locale_provider()`, pass the `Header(None)` default
        # instead of a string, so anything that is not a string falls back to the default locale.
        if not isinstance(locale, str) or not locale:
            return self.fallback_locale

        direct = self._locales_by_lower.get(locale.strip().replace("_", "-").lower())
        if direct is not None:
            return direct

        for tag in _parse_accept_language(locale):
            exact = self._locales_by_lower.get(tag)
            if exact is not None:
                return exact

            base = tag.partition("-")[0]
            if base in self._locales_by_language:
                return self._locales_by_language[base]

        return self.fallback_locale

    def get(self, locale: str | None) -> JsonProvider:
        # locale usually comes straight from the Accept-Language header, so it must never
        # reach the filesystem or the cache key unless it resolves to a bundled translation file
        resolved = self.resolve_locale(locale)

        if resolved not in self._store:
            self._store[resolved] = self._load(resolved)

        return self._store[resolved]
