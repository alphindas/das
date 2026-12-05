"""How well a job fits your resume, 0-100, worked out on this PC. No Groq, nothing sent.

  50  keywords: the share of the job's skill words that your resume has
  30  meaning:  each requirement sentence against its closest resume line (the e5 model)
  20  fit:      title, place, experience asked, energy company

Without the e5 model the other 70 points are scaled to 100.
"""

import re

import numpy as np

from backend.jobs import filters, resume
from backend.memory import embed

# Skill words DAS knows how to spot. "name": other ways of writing it.
SKILLS = {
    "Python": "", "C": r"(?<![\w-])C(?![\w+#.&-])", "SQL": "", "Java": r"\bjava\b(?!script)",
    "JavaScript": "javascript", "TypeScript": "typescript", "C++": r"c\+\+", "C#": r"c#",
    "Go": r"\bgolang\b|\bGo\b(?=[,/)]| and )", "Rust": r"\brust\b", "Ruby": r"\bruby\b", "PHP": r"\bphp\b",
    "Scala": r"\bscala\b", "Kotlin": "", "Swift": r"\bSwift\b(?! response)", "MATLAB": "", "Perl": "",
    "React": r"\breact(?:\.?js| native)?\b(?! to)", "Angular": "", "Node.js": r"node\.?js", "Django": "",
    "Flask": r"\bflask\b", "FastAPI": "", "Pydantic": "", "REST APIs": r"\brest(?:ful)?\b(?: apis?)?(?= api|ful)|rest apis?",
    "GraphQL": "", "gRPC": "", "Microservices": r"micro-?services?", "Pandas": "", "NumPy": "",
    "PyTorch": "", "TensorFlow": "", "scikit-learn": r"scikit[- ]learn|sklearn", "Hugging Face": r"hugging ?face",
    "LLM": r"\bllms?\b|large language models?", "RAG": r"\brag\b|retrieval[- ]augmented", "Agents": r"\bagent(?:s|ic)\b",
    "LangChain": "", "LangGraph": "", "LlamaIndex": "", "MCP": r"\bmcp\b", "Prompt Engineering": r"prompt (?:engineering|design)",
    "Function Calling": r"(?:function|tool)[- ]calling", "OpenAI": "", "Gemini": "", "Claude": "",
    "Fine-Tuning": r"fine[- ]?tun", "LoRA": r"\bq?lora\b", "Quantization": r"quantiz", "vLLM": "", "Ollama": "",
    "Vector Databases": r"vector (?:database|db|store|search)s?", "ChromaDB": r"chroma", "FAISS": "",
    "pgvector": "", "Qdrant": "", "Pinecone": "", "Weaviate": "", "BM25": "", "Reranking": r"re-?rank",
    "Evaluation": r"\bevals?\b|evaluation", "RAGAS": "", "LangSmith": "", "MLflow": "",
    "Guardrails": r"guard ?rails", "MLOps": r"\b(?:ml|llm)ops\b", "Machine Learning": r"machine learning",
    "Deep Learning": r"deep learning", "NLP": r"\bnlp\b|natural language", "Computer Vision": r"computer vision",
    "OpenCV": "", "OCR": r"\bocr\b", "Docling": "", "GCP": r"\bgcp\b|google cloud", "AWS": r"\baws\b|amazon web",
    "Azure": r"\bazure\b", "Docker": "", "Kubernetes": r"kubernetes|\bk8s\b", "Terraform": "", "Git": r"\bgit\b",
    "GitHub Actions": "", "CI/CD": r"\bci/?cd\b", "pytest": "", "Linux": "", "PostgreSQL": r"postgres(?:ql)?",
    "MySQL": "", "MongoDB": r"mongo(?:db)?", "Redis": "", "Kafka": "", "Spark": r"\bspark\b", "Airflow": "",
    "Elasticsearch": r"elastic ?search",
}
CASE_MATTERS = {"C", "Go", "Swift"}
_PATTERNS = {name: re.compile(pattern or rf"\b{re.escape(name)}\b", 0 if name in CASE_MATTERS else re.IGNORECASE)
             for name, pattern in SKILLS.items()}
MAX_REQUIREMENTS = 15
LOW, HIGH = 0.75, 0.90          # e5 similarities all sit high; this stretch is what tells them apart


def skills_in(text):
    return [name for name, pattern in _PATTERNS.items() if pattern.search(text or "")]


def requirement_sentences(description):
    sentences = [s.strip() for s in re.split(r"\n|(?<=[.;])\s+", description or "")]
    sentences = [s for s in sentences if 30 <= len(s) <= 300]
    with_skills = [s for s in sentences if skills_in(s)]
    return (with_skills or sentences)[:MAX_REQUIREMENTS]


def meaning_share(description, resume_vectors):
    """0..1, or None without the model."""
    sentences = requirement_sentences(description)
    if resume_vectors is None or not sentences:
        return None
    wanted = embed.vectors(sentences, "query")
    if wanted is None:
        return None
    best = (wanted @ resume_vectors.T).max(axis=1)          # the vectors have length 1
    return float(np.clip((best.mean() - LOW) / (HIGH - LOW), 0, 1))


def is_energy(one):
    """An energy company (marked "energy": true in the watch list). Used for the small bonus
    here, and by the resume rules: only then does "oil and gas" stay as written."""
    return bool(one.get("energy"))


def fit_points(one):
    """(0..20, the reasons)."""
    kind = filters.title_kind(one["title"], one["description"])
    place = filters.place_kind(one)
    points = {"ai": 8, "backend": 5}.get(kind, 0) + {"home": 6, "remote": 6, "abroad": 4}.get(place, 0)
    reasons = [text for text in ({"ai": "an AI role", "backend": "a Python backend role"}.get(kind),
                                 {"home": "in your cities", "remote": "remote, open to India",
                                  "abroad": "in a target country"}.get(place)) if text]
    years = filters.years_asked(one["description"])
    points += 2 if years is None else 4
    if years is not None:
        reasons.append(f"asks {years} years")
    if is_energy(one):
        points += 2
        reasons.append("energy company")
    if one.get("visa"):
        reasons.append("visa sponsorship listed")
    return min(points, 20), reasons


def score_all(jobs, my_resume):
    """(jobs with score, reasons, missing; best first, True if the model was used)."""
    mine = set(skills_in(resume.all_text(my_resume)))
    resume_vectors = embed.vectors(resume.lines(my_resume), "passage")
    used_model = resume_vectors is not None
    scored = []
    for one in jobs:
        asked = skills_in(f"{one['title']}\n{one['description']}")
        have = [name for name in asked if name in mine]
        keywords = 50 * len(have) / len(asked) if asked else 25.0
        fit, reasons = fit_points(one)
        meaning = meaning_share(one["description"], resume_vectors)
        if meaning is None:
            total = (keywords + fit) * 100 / 70
        else:
            total = keywords + 30 * meaning + fit
        if asked:
            reasons.insert(0, f"you have {len(have)} of {len(asked)} skills it names")
        scored.append({**one, "score": round(total), "reasons": reasons,
                       "missing": [name for name in asked if name not in mine]})
    return sorted(scored, key=lambda one: -one["score"]), used_model
