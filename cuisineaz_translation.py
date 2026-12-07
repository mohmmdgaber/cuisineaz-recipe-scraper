from __future__ import annotations

import csv
import json
import unicodedata
from pathlib import Path
from queue import Full, Queue
from threading import Thread
from typing import Any, Callable, Iterator

from cuisineaz_config import (
    FIELDS,
    JSON_TEXT_FIELDS,
    TRANSLATABLE_TEXT_FIELDS,
    TRANSLATION_FIELDS,
)


def translate_record(
    record: dict[str, str],
    translate: Callable[[str], str],
) -> dict[str, str]:
    translated = dict(record)
    for field in TRANSLATABLE_TEXT_FIELDS:
        value = translated.get(field, "")
        if not value:
            continue
        if field in JSON_TEXT_FIELDS:
            try:
                parsed_value = json.loads(value)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Cannot translate malformed JSON in metadata field {field!r}"
                ) from error
            translated[field] = json.dumps(
                _translate_json_value(parsed_value, translate),
                ensure_ascii=False,
            )
        else:
            translated[field] = translate(value)
    return translated


def _translate_json_value(value: Any, translate: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return translate(value)
    if isinstance(value, list):
        return [_translate_json_value(item, translate) for item in value]
    if isinstance(value, dict):
        return {
            key: _translate_json_value(item, translate)
            for key, item in value.items()
        }
    return value


def install_translation_model(from_code: str = "fr", to_code: str = "en") -> None:
    try:
        import argostranslate.package
    except ImportError as error:
        raise RuntimeError(
            "Argos Translate is not installed. Run "
            "`python -m pip install -r requirements.txt` first."
        ) from error

    package_to_install = next(
        (
            package
            for package in argostranslate.package.get_available_packages()
            if package.from_code == from_code and package.to_code == to_code
        ),
        None,
    )
    if package_to_install is None:
        raise RuntimeError(
            f"No Argos Translate {from_code}-to-{to_code} model is available."
        )
    argostranslate.package.install_from_path(package_to_install.download())
    print(f"Installed the local Argos Translate {from_code}-to-{to_code} model.")


class LocalTranslator:
    def __init__(self, from_code: str = "fr", to_code: str = "en") -> None:
        try:
            import argostranslate.translate
        except ImportError as error:
            raise RuntimeError(
                "Argos Translate is not installed. Run "
                "`python -m pip install -r requirements.txt`."
            ) from error

        languages = argostranslate.translate.get_installed_languages()
        source = next(
            (language for language in languages if language.code == from_code),
            None,
        )
        target = next(
            (language for language in languages if language.code == to_code),
            None,
        )
        language_pair = f"{from_code}-to-{to_code}"
        if source is None or target is None:
            raise RuntimeError(
                f"The local {language_pair} model is missing. Run this script "
                "with --install-translation-model once before scraping."
            )
        self._translation = source.get_translation(target)
        if self._translation is None:
            raise RuntimeError(
                f"The local {language_pair} model is missing. Run this script "
                "with --install-translation-model once before scraping."
            )

    def translate(self, text: str) -> str:
        return self._translation.translate(text)


_INGREDIENT_TRANSLATIONS = {
    "nid vermicelle de riz": "rice vermicelli nest",
    "vermicelle de riz": "rice noodles",
    "vermicelles de riz": "rice noodles",
    "paquet vermicelle de soja": "packet of soy vermicelli",
    "vermicelle de soja": "soy vermicelli",
    "paquet vermicelle chinois": "packet of Chinese vermicelli",
    "vermicelle chinois": "Chinese vermicelli",
    "vermicelle cru": "uncooked vermicelli",
    "vermicelle de chocolat": "chocolate sprinkles",
    "vermicelle chocolat": "chocolate sprinkles",
    "paquet vermicelle": "packet of vermicelli",
    "nouille transparente (vermicelle)": "transparent noodles (vermicelli)",
    "vermicelle fin ou cheveu d'ange": "thin vermicelli or angel hair pasta",
    "vermicelle": "vermicelli",
    "vermicelles": "vermicelli",
}


def _ingredient_translation_key(text: str) -> str:
    normalized = (
        unicodedata.normalize("NFKD", text)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    return " ".join(normalized.casefold().split())


class IngredientTranslator:
    def __init__(self, translate: Callable[[str], str] | None = None) -> None:
        self._translate = (
            translate if translate is not None else LocalTranslator().translate
        )

    def translate(self, text: str) -> str:
        glossary_translation = _INGREDIENT_TRANSLATIONS.get(
            _ingredient_translation_key(text)
        )
        if glossary_translation is not None:
            return glossary_translation
        return self._translate(text)


class TranslationWriter:
    _STOP = None

    def __init__(
        self,
        output_path: Path,
        translate: Callable[[str], str],
        *,
        resume: bool,
    ) -> None:
        self.output_path = output_path
        self.translate = translate
        self.resume = resume
        self._queue: Queue[dict[str, str] | None] = Queue(maxsize=32)
        self._error: Exception | None = None
        self._closed = False
        self._thread = Thread(target=self._run, name="cuisineaz-translator", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            exists = self.output_path.exists() and self.output_path.stat().st_size > 0
            mode = "a" if self.resume and exists else "w"
            with self.output_path.open(mode, newline="", encoding="utf-8") as output_file:
                writer = csv.DictWriter(output_file, fieldnames=TRANSLATION_FIELDS)
                if not exists or not self.resume:
                    writer.writeheader()
                    output_file.flush()
                while (record := self._queue.get()) is not None:
                    translated = translate_record(record, self.translate)
                    writer.writerow({**translated, "translation_language": "en"})
                    output_file.flush()
        except Exception as error:
            self._error = error

    def submit(self, record: dict[str, str]) -> None:
        while True:
            if self._error is not None:
                raise RuntimeError("The local translation worker failed.") from self._error
            if self._closed:
                raise RuntimeError("Cannot submit to a closed translation writer.")
            try:
                self._queue.put(record, timeout=0.1)
                return
            except Full:
                continue

    def close(self) -> None:
        if self._closed:
            return
        while self._thread.is_alive():
            if self._error is not None:
                break
            try:
                self._queue.put(self._STOP, timeout=0.1)
                break
            except Full:
                continue
        self._thread.join()
        self._closed = True
        if self._error is not None:
            raise RuntimeError("The local translation worker failed.") from self._error


def untranslated_metadata_rows(
    metadata_path: Path,
    translated_urls: set[str],
) -> Iterator[dict[str, str]]:
    with metadata_path.open("r", newline="", encoding="utf-8") as metadata_file:
        for row in csv.DictReader(metadata_file):
            url = row.get("url")
            if url and row.get("status") == "matched" and url not in translated_urls:
                translated_urls.add(url)
                yield {field: row.get(field, "") or "" for field in FIELDS}
