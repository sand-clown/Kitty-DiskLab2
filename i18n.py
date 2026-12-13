import json
from pathlib import Path


class Translator:
    """Wieloplikowy translator z automatycznym fallbackiem na język rezerwowy ('en')."""

    def __init__(
        self,
        lang: str = "pl",
        locales_dir: Path | None = None,
        fallback_lang: str = "en",
    ) -> None:
        self.locales_dir = locales_dir or (Path(__file__).resolve().parent / "locales")
        self.fallback_lang = fallback_lang
        self.lang = lang
        self._fallback_catalog: dict[str, str] = {}
        self._active_catalog: dict[str, str] = {}
        self.reload()

    def _load_language_dir(self, lang_code: str) -> dict[str, str]:
        merged: dict[str, str] = {}
        lang_path = self.locales_dir / lang_code
        if not lang_path.is_dir():
            return merged

        for json_file in sorted(lang_path.glob("*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(k, str) and isinstance(v, str):
                        merged[k] = v
        return merged

    def reload(self) -> None:
        self._fallback_catalog = self._load_language_dir(self.fallback_lang)
        self._active_catalog = self._load_language_dir(self.lang)

    def set_language(self, lang: str) -> None:
        self.lang = lang
        self._active_catalog = self._load_language_dir(lang)

    def available_languages(self) -> list[str]:
        if not self.locales_dir.is_dir():
            return [self.fallback_lang]
        langs = sorted(
            p.name for p in self.locales_dir.iterdir() if p.is_dir() and any(p.glob("*.json"))
        )
        return langs or [self.fallback_lang]

    def t(self, key: str, **kwargs: object) -> str:
        if key in self._active_catalog:
            template = self._active_catalog[key]
        elif key in self._fallback_catalog:
            template = self._fallback_catalog[key]
        else:
            template = key

        if kwargs:
            try:
                return template.format(**kwargs)
            except (KeyError, ValueError):
                return template
        return template
