import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel, Field
from llm_gateway import call_llm

# Add backend and repo root to path to ensure robust imports
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.append(str(BACKEND_ROOT.parent))

try:
    from database.models import log_flagged_evaluation
except ImportError:
    try:
        from backend.database.models import log_flagged_evaluation
    except ImportError:
        def log_flagged_evaluation(*args, **kwargs):
            print("Fallback: log_flagged_evaluation not imported.")

def _get_api_key():
    from dotenv import load_dotenv
    _ENV_CANDIDATES = [
        BACKEND_ROOT / ".env",
        BACKEND_ROOT / "env",
        BACKEND_ROOT.parent / ".env",
    ]
    for env_path in _ENV_CANDIDATES:
        if env_path.exists():
            load_dotenv(dotenv_path=env_path, override=False)
            
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
    return api_key

# Severity per misconception tag. The catalogue (shared/misconception_tags.json)
# is the source of truth; the legacy uppercase names are kept so older stored
# tags still get capped.
_LEGACY_SEVERITY_MAP = {
    "CONVEX_REAL_IMAGE": "HIGH", "VIRTUAL_ON_SCREEN": "HIGH", "PLANE_REAL_IMAGE": "HIGH",
    "REFRACTION_REFLECTION_CONFUSED": "HIGH", "SPEED_OF_LIGHT_MEDIUM": "HIGH",
    "TOTAL_INTERNAL_LESS_DENSE": "HIGH", "CONCAVE_LENS_REAL_IMAGE": "HIGH", "EYE_DEFECT_LENS_WRONG": "HIGH",
    "CONCAVE_ALWAYS_REAL": "MEDIUM", "FOCAL_LENGTH_NEGATIVE": "MEDIUM", "CONCAVE_ALWAYS_VIRTUAL": "MEDIUM",
    "LENS_MIRROR_CONFUSED": "MEDIUM", "OBJECT_AT_FOCUS": "MEDIUM", "IMAGE_SAME_SIDE_VIRTUAL": "MEDIUM",
    "MIRROR_FORMULA_INVERTED": "MEDIUM", "CRITICAL_ANGLE_CONFUSION": "MEDIUM", "SCATTERING_ALL_EQUAL": "MEDIUM",
    "CONVEX_LENS_ALWAYS_MAGNIFIED": "MEDIUM", "RAINBOW_REFLECTION_ONLY": "MEDIUM", "NOVEL_UNTAGGED_ERROR": "MEDIUM",
    "CONVEX_INVERTED": "LOW", "FOCAL_POINT_ON_MIRROR": "LOW", "MAGNIFICATION_ALWAYS_POSITIVE": "LOW",
    "OBJECT_BEYOND_CENTRE": "LOW", "LENS_FOCAL_BOTH_SIDES": "LOW", "POWER_UNIT_WRONG": "LOW",
    "APERTURE_BRIGHTNESS_WRONG": "LOW", "DISPERSION_SINGLE_COLOUR": "LOW", "HUMAN_EYE_INVERTED_IGNORED": "LOW",
    "ACCOMMODATION_PERMANENT": "LOW",
}

_CATALOGUE_PATH = BACKEND_ROOT.parent / "shared" / "misconception_tags.json"


def _load_severity_map() -> dict:
    severity = dict(_LEGACY_SEVERITY_MAP)
    try:
        catalogue = json.loads(_CATALOGUE_PATH.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError):
        return severity
    for tag, entry in catalogue.items():
        sev = str(entry.get("severity", "")).upper()
        if sev in {"HIGH", "MEDIUM", "LOW"}:
            severity[tag.upper()] = sev
    return severity


SEVERITY_MAP = _load_severity_map()
CAP_VALUES = {"HIGH": 2.5, "MEDIUM": 5.5, "LOW": 8.5}

# Bump when the grading prompt changes: it is part of the grade-cache key.
PROMPT_VERSION = "grader-v2"


def _load_tag_hints() -> dict:
    try:
        catalogue = json.loads(_CATALOGUE_PATH.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError):
        return {}
    hints = {}
    for tag, entry in catalogue.items():
        text = str(entry.get("explanation", "")).strip()
        hints[tag] = text[:220] + ("..." if len(text) > 220 else "")
    return hints


TAG_HINTS = _load_tag_hints()

try:
    from assesment_agent import grade_cache
except ImportError:  # pragma: no cover - when imported as backend.<pkg>
    from backend.assesment_agent import grade_cache


def _normalise_tag(tag, allowed_tags):
    """Map the model's tag onto a valid one; never return an invented name."""
    text = str(tag).strip()
    lookup = {t.lower(): t for t in allowed_tags}
    if text.lower() in lookup:
        return lookup[text.lower()]
    if text.upper() == "NOVEL_UNTAGGED_ERROR":
        return "NOVEL_UNTAGGED_ERROR"
    return "general_concept_gap" if "general_concept_gap" in lookup else "NOVEL_UNTAGGED_ERROR"


def _severity_caps_text() -> str:
    lines = ["SEVERITY CAPS (apply to BOTH understanding and completeness scores if tag is not null):"]
    for level in ("HIGH", "MEDIUM", "LOW"):
        names = sorted(t for t, s in SEVERITY_MAP.items() if s == level)
        lines.append(f"- {level} severity misconceptions: maximum allowed score = {CAP_VALUES[level]} / 10")
        lines.append("  Tags: " + ", ".join(names))
    return "\n".join(lines)


# 1. Pydantic Schemas for Validation
class EvaluationScores(BaseModel):
    understanding: int = Field(ge=0, le=10, description="Score for conceptual understanding, physical correctness, and semantic intent (0-10). Heaviest weight.")
    completeness: int = Field(ge=0, le=10, description="Score for addressing all required parts of the question rubric (0-10). Secondary weight.")
    keywords: int = Field(ge=0, le=10, description="Score for scientific terminology/keyword usage (0-10). Minimal weight.")

class DescriptiveEvaluation(BaseModel):
    reasoning_trace: List[str] = Field(description="Step-by-step Chain-of-Thought reasoning tracing the semantic evaluation process.")
    contradicted_span: Optional[str] = Field(None, description="Exact phrase from student answer violating physical laws, or null.")
    misconception_tag: Optional[str] = Field(None, description="Tag for the main misconception detected. Use NOVEL_UNTAGGED_ERROR if incorrect but no specific tag fits. Use null if correct.")
    scores: EvaluationScores
    feedback: str = Field(description="Encouraging and constructive text correcting errors or praising correct understanding.")

class DescriptiveEvaluator:
    def __init__(self):
        self.api_key = _get_api_key()
        self.api_url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"

    def run_smart_gate(self, student_answer: str, required_keywords: List[str]) -> tuple[bool, str | None]:
        """Stage 1: Smart Gate.
        Checks length (>= 4 words), keyword overlap (supporting formulas/symbols/multi-word phrases),
        and syntactic/lexical structure (preventing pure keyword dumps).
        """
        cleaned_ans = student_answer.strip()
        words = re.findall(r"\b\w+\b", cleaned_ans.lower())
        if len(words) < 4:
            return False, "Your answer is too short (must be at least 4 words). Please write a complete explanation."

        if required_keywords:
            cleaned_lower = cleaned_ans.lower()
            cleaned_no_spaces = cleaned_lower.replace(" ", "")
            student_tokens = set(words)
            
            has_kw_match = False
            for kw in required_keywords:
                kw_clean = str(kw).strip().lower()
                if not kw_clean:
                    continue
                if kw_clean in cleaned_lower or kw_clean.replace(" ", "") in cleaned_no_spaces:
                    has_kw_match = True
                    break
                kw_tokens = set(re.findall(r"\b\w+\b", kw_clean))
                meaningful_kw_tokens = {t for t in kw_tokens if len(t) > 1 or t in {"u", "v", "f", "r", "p", "i", "m", "c"}}
                if meaningful_kw_tokens and (meaningful_kw_tokens.issubset(student_tokens) or kw_tokens.intersection(student_tokens)):
                    has_kw_match = True
                    break
            
            if not has_kw_match:
                example_kws = ", ".join(required_keywords[:3])
                return False, f"Your answer does not contain the key concepts required (e.g. {example_kws}). Please focus on the physics elements of the question."

        common_verbs_connectors = {
            "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
            "do", "does", "did", "form", "forms", "formed", "forming", "reflect", "reflects",
            "reflected", "reflecting", "refract", "refracts", "refracted", "refracting",
            "bend", "bends", "bent", "bending", "converge", "converges", "converged", "converging",
            "diverge", "diverges", "diverged", "diverging", "meet", "meets", "met", "meeting",
            "cross", "crosses", "crossed", "crossing", "create", "creates", "created", "creating",
            "cause", "causes", "caused", "causing", "make", "makes", "made", "making",
            "produce", "produces", "produced", "producing", "behave", "behaves", "behaved",
            "travel", "travels", "traveled", "travelling", "pass", "passes", "passed", "passing",
            "lie", "lies", "lay", "lying", "appear", "appears", "appeared", "appearing",
            "act", "acts", "acted", "acting", "show", "shows", "showed", "showing",
            "happen", "happens", "happened", "equal", "equals", "equalled", "spread", "spreads",
            "smash", "smashes", "turn", "turns", "bounce", "bounces", "go", "goes", "went",
            "come", "comes", "came", "because", "since", "so", "when", "where", "why", "which",
            "that", "as", "than", "if", "while", "due", "thus", "hence", "therefore", "inwards", "outwards",
            "interacts", "focuses", "focused", "focusing", "intersects", "intersect", "intersecting",
            "enters", "exits", "strikes", "struck", "striking", "placed", "places", "gets", "got",
            "gives", "given", "takes", "took", "see", "sees", "seen", "look", "looks", "looked",
            "held", "holds", "varies", "depends", "increases", "decreases", "remains", "stays", "changes",
            "moves", "moved", "moving", "can", "could", "will", "would", "should", "may", "might", "must",
            "between", "through", "along", "into", "from", "with", "by", "of", "to", "for", "in", "on", "at"
        }

        has_verb_or_connector = any(w in common_verbs_connectors for w in words)
        keyword_tokens_full = set()
        for k in (required_keywords or []):
            keyword_tokens_full.update(re.findall(r"\b\w+\b", str(k).lower()))
            
        is_pure_keyword_list = len(words) >= 4 and set(words).issubset(keyword_tokens_full.union({"and", "or", "the", "a", "an"})) and not any(w in common_verbs_connectors - {"of", "to", "for", "in", "on", "at", "and", "or"} for w in words)

        if not has_verb_or_connector or is_pure_keyword_list:
            return False, "Your answer appears to be a list of isolated keywords. Please write a complete, coherent sentence expressing full lexical meaning and explanation."

        return True, None

    def _call_llm(self, system_instruction: str, prompt: str) -> str:
        """Call LLM via the centralised llm_gateway with json_mode=True."""
        return call_llm(
            system_instruction=system_instruction,
            user_prompt=prompt,
            temperature=0.0,
            json_mode=True,
        )

    def evaluate_answer(
        self,
        student_id: str,
        question_id: int,
        question: str,
        student_answer: str,
        rubric_items: List[str],
        known_misconceptions: List[str],
        required_keywords: List[str]
    ) -> dict:
        # --- STAGE 1: SMART GATE ---
        passed_gate, gate_error = self.run_smart_gate(student_answer, required_keywords)
        if not passed_gate:
            return {
                "reasoning_trace": ["Stage 1 Smart Gate check failed."],
                "contradicted_span": None,
                "misconception_tag": "UNKNOWN_MISCONCEPTION",
                "scores": {
                    "understanding": 0,
                    "completeness": 0,
                    "keywords": 0
                },
                "feedback": gate_error
            }

        # --- STAGE 2: UNIFIED CoT LLM ENGINE ---
        # Same answer, same question, same tags -> same grade, with no model call.
        cache_key = grade_cache.make_key(
            version=PROMPT_VERSION,
            question_text=question,
            rubric_items=rubric_items,
            allowed_tags=[f"{t}|{TAG_HINTS.get(t, '')}" for t in known_misconceptions],
            severity_map=SEVERITY_MAP,
            answer=student_answer,
        )
        cached = grade_cache.get(cache_key)
        if cached is not None:
            return cached

        severity_caps_info = _severity_caps_text()

        system_instruction = f"""You are an expert Class 10 Physics examiner grading a student's descriptive answer using Chain-of-Thought (CoT) reasoning.

CRITICAL OBJECTIVES & GRADING DIRECTIVES:
1. SOLVE THE LEXICAL GAP PROBLEM: You MUST evaluate conceptual understanding and physical semantic intent. Do NOT penalize students for missing textbook jargon or using informal words (e.g. if they write "curves inwards and light smashes together" instead of "concave mirror converging rays", grade their understanding as 10/10).
2. SOLVE THE NEGATION PROBLEM: Pay strict attention to polar terms ("always", "never", "equal", "opposite"). Verify physical entailment rather than vector proximity to catch polar opposite statements.
3. SCORING WEIGHT DISTRIBUTION:
   - "understanding": Conceptual accuracy & correctness (HEAVIEST WEIGHT, 70%).
   - "completeness": Coverage of required rubric points (SECONDARY WEIGHT, 25%).
   - "keywords": Scientific terminology usage (MINIMAL WEIGHT, 5%).
4. LEXICAL MEANING vs KEYWORD DUMPING:
   - An acceptable answer MUST convey genuine lexical and conceptual meaning through coherent sentence structure connecting ideas.
   - KEYWORD DUMPING PENALTY: If the student merely lists or strings together keywords/phrases without proper syntactic structure, verbs, or explanatory context (e.g. "concave mirror light rays focus real image"), you MUST assign VERY LOW scores for "understanding" (0-2 out of 10) and "completeness" (0-2 out of 10). Isolated keywords do NOT demonstrate conceptual understanding or lexical meaning.

{severity_caps_info}

Output your evaluation strictly as a single JSON object conforming to this schema:
{{
  "reasoning_trace": [
    "Step 1: Analyze semantic intent and check for lexical gap equivalence.",
    "Step 2: Verify negation and physical entailment accuracy.",
    "Step 3: Check rubric completeness and identify misconception tags."
  ],
  "contradicted_span": "Exact text containing physical error, or null if correct.",
  "misconception_tag": "Specific tag from allowed list, or 'NOVEL_UNTAGGED_ERROR' if incorrect without matching tag, or null if correct.",
  "scores": {{
    "understanding": 0-10,
    "completeness": 0-10,
    "keywords": 0-10
  }},
  "feedback": "Encouraging pedagogical explanation focusing on physics understanding."
}}"""

        few_shot_anchors = """
### Few-Shot Anchors:

Anchor Example 1 (Exemplary Understanding - High Score):
- Question: Why does a concave mirror form a real image but a convex mirror forms a virtual one?
- Rubric:
  * Concave mirrors physically converge light rays to a point.
  * Real images form where rays intersect.
  * Convex mirrors diverge light.
  * Virtual images form where rays appear to meet behind mirror.
- Student Answer: "A concave mirror caves inwards and makes light rays smash together at a point in front. Since the rays actually cross, it creates a real image. A convex mirror curves outwards and spreads light apart, so they only look like they meet inside the mirror."
- Expected Output JSON:
{
  "reasoning_trace": [
    "Step 1: Analyzed student semantic intent. Resolving lexical gap: 'caves inwards and smashes together' equals convergence; 'spreads light apart' equals divergence.",
    "Step 2: Verified physical entailment. Correctly links actual ray crossing to real image, and virtual intersection behind mirror to virtual image.",
    "Step 3: Checked for misconceptions. Found none."
  ],
  "contradicted_span": null,
  "misconception_tag": null,
  "scores": {
    "understanding": 10,
    "completeness": 10,
    "keywords": 8
  },
  "feedback": "Outstanding understanding! You clearly explained why light converges to form a real image in concave mirrors and diverges in convex mirrors to produce virtual images."
}

Anchor Example 2 (Partially Correct - Mid Score):
- Question: Why does a concave mirror form a real image but a convex mirror forms a virtual one?
- Rubric (same as above)
- Student Answer: "Concave mirrors cave in so the light rays reflect and meet at the center of curvature. Convex mirrors reflect light outwards so they form virtual images behind the mirror."
- Expected Output JSON:
{
  "reasoning_trace": [
    "Step 1: Student understands concave reflects inwards and convex reflects outwards.",
    "Step 2: Checked physics accuracy. Student states rays meet at center of curvature instead of focus.",
    "Step 3: Tagged center_of_curvature_confusion misconception."
  ],
  "contradicted_span": "meet at the center of curvature",
  "misconception_tag": "center_of_curvature_confusion",
  "scores": {
    "understanding": 6,
    "completeness": 6,
    "keywords": 5
  },
  "feedback": "Good attempt! You understand that concave mirrors reflect light inwards, but parallel rays meet at the Principal Focus (F) rather than the Center of Curvature (C)."
}

Anchor Example 3 (Incorrect / Negation Violation - Low Score):
- Question: Why does a concave mirror form a real image but a convex mirror forms a virtual one?
- Rubric (same as above)
- Student Answer: "Convex mirrors reflect light inwards and always form real images because the shiny part is on the inside, while concave mirrors form virtual images because they diverge the light."
- Expected Output JSON:
{
  "reasoning_trace": [
    "Step 1: Analyzed student answer. Student completely inverted mirror behaviors.",
    "Step 2: Solved negation/polar error: Convex mirrors do not reflect inwards or form real images.",
    "Step 3: Found concave_convex_confusion misconception."
  ],
  "contradicted_span": "Convex mirrors reflect light inwards and always form real images",
  "misconception_tag": "concave_convex_confusion",
  "scores": {
    "understanding": 1,
    "completeness": 2,
    "keywords": 2
  },
  "feedback": "It looks like you mixed up the two mirrors! A concave mirror curves inwards and converges light, whereas a convex mirror curves outwards and diverges light."
}

Anchor Example 4 (Keyword Dump / Lack of Lexical Meaning - Low Score):
- Question: Why does a concave mirror form a real image but a convex mirror forms a virtual one?
- Rubric (same as above)
- Student Answer: "concave mirror light rays focus real image convex mirror virtual image"
- Expected Output JSON:
{
  "reasoning_trace": [
    "Step 1: Analyzed student answer structure. Student listed scientific terms/keywords without proper sentence syntax or explanatory verbs.",
    "Step 2: Applied Keyword Dumping penalty. Isolated keywords do not express full lexical meaning or explain physical mechanism.",
    "Step 3: Assigned low understanding (1/10) and completeness (1/10)."
  ],
  "contradicted_span": null,
  "misconception_tag": "NOVEL_UNTAGGED_ERROR",
  "scores": {
    "understanding": 1,
    "completeness": 1,
    "keywords": 5
  },
  "feedback": "Your answer contains relevant keywords but lacks sentence structure and clear lexical explanation. Please write complete sentences explaining how and why light rays form real or virtual images."
}
"""

        tag_lines = "\n".join(
            f"- {t}: {TAG_HINTS.get(t, '')}" for t in known_misconceptions
        )
        prompt = f"""
Question: {question}

Rubric Requirements:
{json.dumps(rubric_items, indent=2)}

Allowed Misconception Tags (use the exact name; the description says when to use it):
{tag_lines}

{few_shot_anchors}

Student Answer to Evaluate:
"{student_answer}"

Evaluate the student answer following the Chain of Thought grading process and output JSON strictly conforming to the schema.
"""

        # Severity caps come from the module-level SEVERITY_MAP (catalogue-driven).
        severity_map = SEVERITY_MAP
        cap_values = CAP_VALUES

        raw_response = ""
        last_error = ""

        # --- STAGE 3: RELIABILITY LAYER ---
        for attempt in range(2):
            try:
                raw_response = self._call_llm(system_instruction, prompt)
                
                cleaned = raw_response.strip()
                if cleaned.startswith("```json"):
                    cleaned = cleaned[7:]
                elif cleaned.startswith("```"):
                    cleaned = cleaned[3:]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()

                parsed_dict = json.loads(cleaned)
                if parsed_dict.get("misconception_tag"):
                    parsed_dict["misconception_tag"] = _normalise_tag(
                        parsed_dict["misconception_tag"], known_misconceptions
                    )
                
                # Apply severity caps in python
                tag = parsed_dict.get("misconception_tag")
                if tag:
                    tag_upper = str(tag).strip().upper()
                    if tag_upper in severity_map:
                        severity = severity_map[tag_upper]
                        cap = cap_values[severity]
                        if "scores" in parsed_dict:
                            if "understanding" in parsed_dict["scores"]:
                                parsed_dict["scores"]["understanding"] = int(round(min(float(parsed_dict["scores"]["understanding"]), cap)))
                            if "completeness" in parsed_dict["scores"]:
                                parsed_dict["scores"]["completeness"] = int(round(min(float(parsed_dict["scores"]["completeness"]), cap)))
                            if "keywords" in parsed_dict["scores"]:
                                parsed_dict["scores"]["keywords"] = int(round(min(float(parsed_dict["scores"]["keywords"]), cap)))

                val = DescriptiveEvaluation(**parsed_dict)
                result = val.model_dump()
                grade_cache.put(cache_key, result)
                return result
            except Exception as e:
                last_error = str(e)

        try:
            log_flagged_evaluation(
                student_id=student_id,
                question_id=question_id,
                student_answer=student_answer,
                raw_response=raw_response or None,
                error_message=last_error
            )
        except Exception as db_err:
            print(f"Failed to log flagged evaluation to DB: {db_err}")

        return {
            "reasoning_trace": ["Reliability layer double failure fallback.", last_error],
            "contradicted_span": None,
            "misconception_tag": "NOVEL_UNTAGGED_ERROR",
            "scores": {
                "understanding": 0,
                "completeness": 0,
                "keywords": 0
            },
            "feedback": "We had trouble evaluating this answer. It has been securely forwarded to your instructor for manual grading."
        }
