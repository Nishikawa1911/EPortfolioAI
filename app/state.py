# state.py - қолданба деңгейіндегі бірыңғай AI бағалаушы (.env жүктелгеннен кейін құрылады)
from __future__ import annotations

from typing import Optional

from .database import load_ai_params, load_weights
from .services.ai_evaluator import PortfolioAIEvaluator
from .services.document_validator import DocumentValidator

_evaluator: Optional[PortfolioAIEvaluator] = None
_validator: Optional[DocumentValidator] = None


def init_evaluator() -> PortfolioAIEvaluator:
    """Жаңа бағалаушы құрып, дерекқордағы салмақтарды жүктейді."""
    global _evaluator
    _evaluator = PortfolioAIEvaluator()
    _evaluator.category_weights = load_weights()
    apply_ai_params(_evaluator, load_ai_params())
    set_validator(DocumentValidator())
    return _evaluator


def apply_ai_params(evaluator: PortfolioAIEvaluator, params: dict) -> None:
    evaluator.level_multipliers = dict(params["level_multipliers"])
    PortfolioAIEvaluator.bonus_step = float(params["bonus_step"])
    PortfolioAIEvaluator.bonus_max = float(params["bonus_max"])


def get_evaluator() -> PortfolioAIEvaluator:
    return _evaluator if _evaluator is not None else init_evaluator()


def set_validator(validator: Optional[DocumentValidator]) -> None:
    """Тесттерде Gemini-ді алмастыру үшін де қолданылады."""
    global _validator
    _validator = validator


def get_validator() -> DocumentValidator:
    global _validator
    if _validator is None:
        _validator = DocumentValidator()
    return _validator
