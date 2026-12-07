import sys
import types

import pytest

from app.services.ai_evaluator import PortfolioAIEvaluator, SAFE_FALLBACK_NOTE


def test_empty_text_scores_zero():
    r = PortfolioAIEvaluator().classify_and_score("   ")
    assert r["ai_score"] == 0.0 and r["engine"] == "empty-check" and r["quality_factor"] == 1.0


def test_fallback_without_api_key_classifies():
    r = PortfolioAIEvaluator().classify_and_score("Республикалық ғылыми конференцияда баяндама жасадым, мақала жарияланды")
    assert r["engine"] == "tfidf-fallback" and r["category"] == "science" and r["level"] == "republican"


def test_score_formula_and_diversity_bonus():
    ev = PortfolioAIEvaluator()
    assert ev.compute_score("science", "international", 1.0, 1.0) == 70.0  # 100*0.35*2.0
    assert ev.compute_score("unknown", "bad", 1.0) == 10.0                # social, university
    assert PortfolioAIEvaluator.diversity_bonus(["a"]) == 0.0
    assert PortfolioAIEvaluator.diversity_bonus(["a", "b", "c", "d"]) == 15.0


def _fake_genai(monkeypatch, generate):
    client_cls = type("Client", (), {})

    def init(self, api_key=None):
        self.models = types.SimpleNamespace(generate_content=generate)
    client_cls.__init__ = init
    genai = types.ModuleType("google.genai")
    genai.Client = client_cls
    genai.types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
    google = types.ModuleType("google")
    google.genai = genai
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", genai.types)
    monkeypatch.setenv("GEMINI_API_KEY", "key-for-test")


def test_gemini_error_does_not_leak_details(monkeypatch, caplog):
    def boom(**kw):
        raise RuntimeError("SECRET-DETAIL key=abc123 https://internal/url")
    _fake_genai(monkeypatch, boom)
    with caplog.at_level("ERROR", logger="eportfolio.ai"):
        r = PortfolioAIEvaluator().classify_and_score("Олимпиада дипломы, республикалық жарыс")
    assert r["engine"] == "tfidf-fallback"
    assert "SECRET-DETAIL" not in r["feedback"] and "abc123" not in r["feedback"]
    assert SAFE_FALLBACK_NOTE in r["feedback"]
    assert "SECRET-DETAIL" in caplog.text  # толық ақпарат тек логта


def test_gemini_success_is_used_and_clamped(monkeypatch):
    payload = ('{"category":"project","level":"international","completeness":2.5,"confidence":0.9,'
               '"quality_factor":1.2,"feedback":"Жақсы жоба."}')
    _fake_genai(monkeypatch, lambda **kw: types.SimpleNamespace(text=payload))
    ev = PortfolioAIEvaluator()
    r = ev.classify_and_score("GitHub репозиторий, жоба")
    assert r["engine"].startswith("gemini:") and r["category"] == "project"
    assert r["completeness"] == 1.0 and r["quality_factor"] == 1.2
    assert r["ai_score"] == round(100 * 0.25 * 2.0 * 1.0 * 1.2, 2)


def test_gemini_empty_response_falls_back(monkeypatch):
    _fake_genai(monkeypatch, lambda **kw: types.SimpleNamespace(text=""))
    assert PortfolioAIEvaluator().classify_and_score("жоба github")["engine"] == "tfidf-fallback"


def test_missing_genai_package_falls_back(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setitem(sys.modules, "google", None)  # импорт ImportError береді
    r = PortfolioAIEvaluator().classify_and_score("жоба github")
    assert r["engine"] == "tfidf-fallback" and SAFE_FALLBACK_NOTE in r["feedback"]
