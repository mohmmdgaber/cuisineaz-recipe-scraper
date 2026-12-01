from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from cuisineaz_local_matcher import (
    _ollama_classify,
    _validate_local_ollama_url,
    generate_suggestions,
)


class CuisineAZLocalMatcherTests(unittest.TestCase):
    def _write_inputs(self, directory: Path) -> tuple[Path, Path, Path]:
        prices_path = directory / "grocery_prices_eur.csv"
        with prices_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=(
                    "title",
                    "source_type",
                    "price",
                    "currency",
                    "price_per",
                    "date",
                ),
            )
            writer.writeheader()
            writer.writerow(
                {
                    "title": "Almonds",
                    "source_type": "CATEGORY",
                    "price": "8",
                    "currency": "EUR",
                    "price_per": "KILOGRAM",
                    "date": "2025-01-01",
                }
            )

        ingredients_path = directory / "ingredients.csv"
        with ingredients_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=(
                    "tokenized_item",
                    "tokenized_item_translation",
                    "cost_status",
                    "raw_ingredient",
                ),
            )
            writer.writeheader()
            writer.writerows(
                [
                    {
                        "tokenized_item": "poudre d'amandes",
                        "tokenized_item_translation": "almond powder",
                        "cost_status": "no_price_match",
                        "raw_ingredient": "100 g Poudre d'amandes",
                    },
                    {
                        "tokenized_item": "poudre d'amandes",
                        "tokenized_item_translation": "almond powder",
                        "cost_status": "incompatible_units",
                        "raw_ingredient": "1 sachet Poudre d'amandes",
                    },
                ]
            )
        return ingredients_path, prices_path, directory / "suggestions.csv"

    def test_suggestions_group_duplicates_and_preserve_approvals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            ingredients_path, prices_path, output_path = self._write_inputs(
                Path(directory)
            )
            classifier_calls = 0
            progress = []

            def classify(ingredient, candidates):
                nonlocal classifier_calls
                classifier_calls += 1
                self.assertEqual(ingredient["tokenized_item"], "poudre d'amandes")
                self.assertEqual(len(candidates), 1)
                return {
                    "candidate_id": candidates[0]["candidate_id"],
                    "relation": "equivalent",
                    "confidence": 0.97,
                }

            self.assertEqual(
                generate_suggestions(
                    ingredients_path,
                    prices_path,
                    output_path,
                    classify=classify,
                    progress=lambda current, total: progress.append((current, total)),
                ),
                1,
            )
            self.assertEqual(classifier_calls, 1)
            self.assertEqual(progress, [(1, 1)])
            with output_path.open(newline="", encoding="utf-8") as file:
                suggestion = next(csv.DictReader(file))
            self.assertEqual(suggestion["occurrences"], "2")
            self.assertEqual(suggestion["candidate_title"], "Almonds")
            self.assertEqual(suggestion["decision"], "review")

            with output_path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
                fields = rows[0].keys()
            rows[0]["decision"] = "approved"
            with output_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)

            generate_suggestions(
                ingredients_path,
                prices_path,
                output_path,
                classify=classify,
            )
            self.assertEqual(classifier_calls, 1)
            with output_path.open(newline="", encoding="utf-8") as file:
                suggestion = next(csv.DictReader(file))
            self.assertEqual(suggestion["decision"], "approved")

    def test_invalid_model_candidate_is_recorded_and_processing_continues(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            ingredients_path, prices_path, output_path = self._write_inputs(
                Path(directory)
            )
            with ingredients_path.open("a", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "tokenized_item",
                        "tokenized_item_translation",
                        "cost_status",
                        "raw_ingredient",
                    ),
                )
                writer.writerow(
                    {
                        "tokenized_item": "amandes moulues",
                        "tokenized_item_translation": "ground almonds",
                        "cost_status": "no_price_match",
                        "raw_ingredient": "100 g Amandes moulues",
                    }
                )
            calls = 0

            def classify(ingredient, candidates):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return {
                        "candidate_id": "not-a-real-candidate",
                        "relation": "equivalent",
                        "confidence": 0.99,
                    }
                return {
                    "candidate_id": candidates[0]["candidate_id"],
                    "relation": "equivalent",
                    "confidence": 0.95,
                }

            self.assertEqual(
                generate_suggestions(
                    ingredients_path,
                    prices_path,
                    output_path,
                    classify=classify,
                ),
                2,
            )
            self.assertEqual(calls, 2)
            with output_path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["classification_status"], "invalid_model_response")
            self.assertEqual(rows[0]["relation"], "invalid_response")
            self.assertIn("outside the provided shortlist", rows[0]["model_error"])
            self.assertEqual(rows[0]["candidate_id"], "")
            self.assertTrue(json.loads(rows[0]["candidate_shortlist"]))
            self.assertEqual(rows[0]["decision"], "review")
            self.assertEqual(rows[1]["classification_status"], "classified")

    def test_interrupted_run_resumes_from_saved_suggestions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            ingredients_path, prices_path, output_path = self._write_inputs(
                Path(directory)
            )
            with ingredients_path.open("a", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=(
                        "tokenized_item",
                        "tokenized_item_translation",
                        "cost_status",
                        "raw_ingredient",
                    ),
                )
                writer.writerow(
                    {
                        "tokenized_item": "amandes moulues",
                        "tokenized_item_translation": "ground almonds",
                        "cost_status": "no_price_match",
                        "raw_ingredient": "100 g Amandes moulues",
                    }
                )

            first_run_calls = []

            def interrupt_after_one(ingredient, candidates):
                first_run_calls.append(ingredient["tokenized_item"])
                if len(first_run_calls) == 2:
                    raise RuntimeError("simulated interruption")
                return {
                    "candidate_id": candidates[0]["candidate_id"],
                    "relation": "equivalent",
                    "confidence": 0.97,
                }

            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                generate_suggestions(
                    ingredients_path,
                    prices_path,
                    output_path,
                    classify=interrupt_after_one,
                )

            checkpoint_path = output_path.with_name(
                f".{output_path.name}.progress.jsonl"
            )
            self.assertTrue(checkpoint_path.is_file())
            with checkpoint_path.open("ab") as file:
                file.write(b'{"partial":')
            resumed_calls = []

            def classify_remaining(ingredient, candidates):
                resumed_calls.append(ingredient["tokenized_item"])
                return {
                    "candidate_id": candidates[0]["candidate_id"],
                    "relation": "equivalent",
                    "confidence": 0.97,
                }

            self.assertEqual(
                generate_suggestions(
                    ingredients_path,
                    prices_path,
                    output_path,
                    classify=classify_remaining,
                ),
                2,
            )
            self.assertEqual(len(resumed_calls), 1)
            self.assertFalse(checkpoint_path.exists())
            with output_path.open(newline="", encoding="utf-8") as file:
                self.assertEqual(len(list(csv.DictReader(file))), 2)

    def test_ollama_endpoint_must_be_local(self) -> None:
        self.assertEqual(
            _validate_local_ollama_url("http://localhost:11434/"),
            "http://localhost:11434",
        )
        with self.assertRaisesRegex(ValueError, "localhost"):
            _validate_local_ollama_url("https://example.com")

    def test_missing_ollama_model_error_includes_pull_command(self) -> None:
        error = HTTPError(
            "http://localhost:11434/api/chat",
            404,
            "Not Found",
            {},
            io.BytesIO(b"{\"error\":\"model 'qwen2.5:3b' not found\"}"),
        )
        with patch(
            "cuisineaz_local_matcher.urllib.request.urlopen",
            side_effect=error,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                r"ollama pull qwen2\.5:3b",
            ):
                _ollama_classify(
                    "qwen2.5:3b",
                    "http://localhost:11434",
                    {},
                    [],
                )


if __name__ == "__main__":
    unittest.main()
