# ai_evaluator.py - Студенттің E-Portfolio артефактілерін шынайы AI (Gemini) талдау және бағалау модулі
# 2-этап: google-genai кітапханасы тек Gemini шақырылғанда импортталады; қате мәтіні пайдаланушыға берілмейді.
import hashlib
import json
import logging
import math
import os
import re
from typing import Dict, Iterable, List, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger("eportfolio.ai")

SAFE_FALLBACK_NOTE = "Gemini қолжетімсіз болды, резервтік талдау қолданылды."


class AIArtifactEvaluation(BaseModel):
    category: str = Field(
        ...,
        description="Бағыты: тек 'science', 'olympiad', 'project', немесе 'social' біреуі",
    )
    level: str = Field(
        ...,
        description="Деңгейі: тек 'university', 'regional', 'republican', немесе 'international' біреуі",
    )
    completeness: float = Field(
        ...,
        ge=0.1,
        le=1.0,
        description="Құжаттың толықтығы мен мазмұндылығы (0.1 - 1.0)",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Бағалау сенімділігі (0.0 - 1.0)",
    )
    quality_factor: float = Field(
        ...,
        ge=0.2,
        le=1.3,
        description="Мәтіндегі нақты дәлелдер, нәтижелер, сертификат/жоба/мақала сапасына қарай сапа коэффициенті (0.2 - 1.3)",
    )
    feedback: str = Field(
        ...,
        description="Қазақ тілінде нақты дәлелдерге сүйенген қысқаша талдау, күшті/әлсіз тұсы және ұсыныс",
    )


SYSTEM_PROMPT = """
Сен — ЖОО студенттерінің электронды портфолиосын (E-Portfolio) әділ әрі объективті бағалайтын AI-сарапшысың.
Міндетті ережелер:
1. Кездейсоқ сандар қойма. Тек берілген атау, сипаттама және құжат мәтініндегі нақты фактілерге сүйен.
2. Егер мәтін бос, өте қысқа, мазмұнсыз немесе жай ғана жалпы сөздер болса, completeness пен quality_factor-ды төмен қой және feedback ішінде нақты не жетіспейтінін жаз.
3. Мәтінде жоқ жетістіктерді (мысалы, мәтінде жоқ халықаралық орын немесе Scopus мақаланы) ойдан шығарма.
4. category тек мына төртеуінің бірі болсын: science, olympiad, project, social.
5. level тек мына төртеуінің бірі болсын: university, regional, republican, international.
6. feedback-ті қазақ тілінде нақты, түсінікті әрі пайдалы етіп жаз.
"""


def _stem(token: str) -> str:
    return token[:5]


def _tokens(text: str) -> List[str]:
    return [_stem(t) for t in re.findall(r"[^\W_]+", text.lower()) if len(t) > 1]


class PortfolioAIEvaluator:
    def __init__(self, model_name: Optional[str] = None):
        self.model_name = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.category_weights = {
            "science": 0.35,   # Ғылыми мақалалар мен конференциялар
            "olympiad": 0.30,  # Олимпиадалар мен хакатондар
            "project": 0.25,   # Бағдарламалық жобалар мен стартаптар
            "social": 0.10,    # Қоғамдық және волонтерлік қызмет
        }
        self.level_multipliers = {
            "university": 1.0,
            "regional": 1.2,
            "republican": 1.5,
            "international": 2.0,
        }
        self.keywords = {
            "science": [
                "мақала", "журнал", "удк", "конференция", "ғылыми", "article",
                "scopus", "зерттеу", "баяндама", "доклад", "публикация", "thesis",
            ],
            "olympiad": [
                "олимпиада", "хакатон", "жүлдегер", "диплом", "і орын", "ii орын",
                "iii орын", "hackathon", "байқау", "жарыс", "чемпионат", "contest",
            ],
            "project": [
                "жоба", "қосымша", "github", "жүйе", "бағдарлама", "стартап",
                "software", "сайт", "application", "репозиторий", "приложение",
            ],
            "social": [
                "волонтер", "алғыс хат", "белсенді", "ұйымдастырушы", "тренинг",
                "қоғамдық", "акция", "іс-шара", "куратор",
            ],
        }
        self._build_tfidf()

    # ---------- TF-IDF + косинустық ұқсастық (API кілті жоқ кезде резерв ретінде) ----------
    def _build_tfidf(self):
        self._ref_tokens = {c: _tokens(" ".join(kws)) for c, kws in self.keywords.items()}
        n_docs = len(self._ref_tokens)
        df: Dict[str, int] = {}
        for toks in self._ref_tokens.values():
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        self._idf = {t: math.log((1 + n_docs) / (1 + d)) + 1.0 for t, d in df.items()}
        self._ref_vec = {c: self._vectorize(toks) for c, toks in self._ref_tokens.items()}

    def _vectorize(self, toks: Iterable[str]) -> Dict[str, float]:
        tf: Dict[str, int] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        return {t: c * self._idf[t] for t, c in tf.items() if t in self._idf}

    @staticmethod
    def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        dot = sum(v * b.get(k, 0.0) for k, v in a.items())
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        return dot / (na * nb) if na and nb else 0.0

    # ---------- Қосалқы функциялар ----------
    def compute_file_hash(self, content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def detect_level(self, text_lower: str) -> str:
        if any(w in text_lower for w in ["халықаралық", "international", "ieee"]):
            return "international"
        if any(w in text_lower for w in ["республикалық", "ұлттық", "national", "республиканск"]):
            return "republican"
        if any(w in text_lower for w in ["өңірлік", "облыстық", "аймақтық", "regional", "областн"]):
            return "regional"
        return "university"

    def compute_score(
        self,
        category: str,
        level: str,
        completeness: float,
        quality_factor: float = 1.0,
    ) -> float:
        cat = category if category in self.category_weights else "social"
        lvl = level if level in self.level_multipliers else "university"
        base_points = 100.0 * self.category_weights[cat]
        score = base_points * self.level_multipliers[lvl] * completeness * quality_factor
        return round(max(0.0, score), 2)

    # әкімші өзгерте алатын әртүрлілік бонусының параметрлері (барлық бағалаушыға ортақ)
    bonus_step = 5.0
    bonus_max = 15.0

    @classmethod
    def diversity_bonus(cls, categories: Iterable[str]) -> float:
        n = len(set(categories))
        return float(min(cls.bonus_max, cls.bonus_step * (n - 1))) if n >= 2 else 0.0

    def _fallback_evaluate(self, text: str) -> Dict:
        text_lower = text.lower()
        q_vec = self._vectorize(_tokens(text_lower))

        combined = {}
        for cat, kws in self.keywords.items():
            hits = sum(1 for kw in kws if kw in text_lower)
            cos = self._cosine(q_vec, self._ref_vec[cat])
            combined[cat] = hits + 5.0 * cos

        best_category = max(combined, key=combined.get)
        total = sum(combined.values())
        if combined[best_category] <= 0:
            best_category = "social"
            confidence = 0.30
        else:
            confidence = round(min(0.99, 0.40 + 0.60 * combined[best_category] / total), 2)

        level = self.detect_level(text_lower)
        # 5-этап: балл дерекқорға сақталатын (дөңгелектенген) мәнмен есептеледі - қайта есептеуде "жылжу" болмайды
        completeness = round(min(1.0, max(0.3, len(text_lower.split()) / 50.0)), 2)
        final_score = self.compute_score(best_category, level, completeness, 1.0)

        return {
            "category": best_category,
            "level": level,
            "completeness": round(completeness, 2),
            "confidence": confidence,
            "ai_score": final_score,
            "quality_factor": 1.0,
            "feedback": (
                f"Резервтік талдау (GEMINI_API_KEY орнатылмаған): бағыты '{best_category}', "
                f"деңгейі '{level}', толықтығы {round(completeness, 2)}."
            ),
            "engine": "tfidf-fallback",
        }

    # ---------- Негізгі функция ----------
    def classify_and_score(self, text: str) -> Dict:
        cleaned = (text or "").strip()
        if not cleaned:
            return {
                "category": "social",
                "level": "university",
                "completeness": 0.1,
                "confidence": 0.9,
                "ai_score": 0.0,
                "quality_factor": 1.0,
                "feedback": "Құжаттан мәтін табылмады немесе сипаттама бос. Мазмұны бар файл жүктеңіз.",
                "engine": "empty-check",
            }

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            return self._fallback_evaluate(cleaned)

        try:
            from google import genai  # кешіктірілген импорт: кітапхана жоқ болса резервке өтеді
            from google.genai import types

            clipped = cleaned[:40000]
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=self.model_name,
                contents=f"Төмендегі студент портфолиосының деректерін талдап бағала:\n\n{clipped}",
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    temperature=0.1,
                    response_mime_type="application/json",
                    response_schema=AIArtifactEvaluation,
                ),
            )
            if not response.text:
                return self._fallback_evaluate(cleaned)

            data = json.loads(response.text)
            category = data.get("category", "social")
            if category not in self.category_weights:
                category = "social"

            level = data.get("level", "university")
            if level not in self.level_multipliers:
                level = "university"

            completeness = float(data.get("completeness", 0.5))
            completeness = round(max(0.1, min(1.0, completeness)), 2)

            confidence = float(data.get("confidence", 0.75))
            confidence = max(0.0, min(1.0, confidence))

            quality_factor = float(data.get("quality_factor", 1.0))
            quality_factor = round(max(0.2, min(1.3, quality_factor)), 2)   # 5-этап: сақталатын мәнмен есептеу

            final_score = self.compute_score(category, level, completeness, quality_factor)
            feedback = (data.get("feedback") or "").strip() or "AI талдауы орындалды."

            return {
                "category": category,
                "level": level,
                "completeness": round(completeness, 2),
                "confidence": round(confidence, 2),
                "ai_score": final_score,
                "quality_factor": round(quality_factor, 2),
                "feedback": feedback,
                "engine": f"gemini:{self.model_name}",
            }
        except Exception as exc:
            # Толық қате тек логқа жазылады; пайдаланушыға техникалық ақпарат берілмейді
            logger.error("Gemini шақыруы сәтсіз (%s): %s", exc.__class__.__name__, exc, exc_info=True)
            fallback = self._fallback_evaluate(cleaned)
            fallback["feedback"] = f"{fallback['feedback']} {SAFE_FALLBACK_NOTE}"
            return fallback
