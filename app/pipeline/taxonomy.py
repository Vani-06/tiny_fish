"""Interest tags -> keyword synonyms used for theme tagging and interest matching."""
import re

SYNONYMS: dict[str, list[str]] = {
    "AI/ML": ["ai", "ml", "machine learning", "artificial intelligence", "genai", "gen ai", "generative", "llm",
              "deep learning", "nlp", "computer vision", "agent", "agentic", "data science", "prompt"],
    "Web": ["web", "frontend", "front-end", "backend", "full stack", "fullstack", "react", "javascript", "website", "saas"],
    "Mobile": ["mobile", "android", "ios", "flutter", "app development", "react native"],
    "Web3": ["web3", "blockchain", "crypto", "ethereum", "solana", "defi", "nft", "smart contract", "polygon", "dao", "zk"],
    "Security": ["security", "cyber", "ctf", "capture the flag", "infosec", "privacy", "hacking", "cybersecurity"],
    "Design": ["design", "ui", "ux", "ui/ux", "figma", "designathon", "product design"],
    "Data": ["data", "analytics", "big data", "datathon", "visualization"],
    "Cloud/DevOps": ["cloud", "devops", "kubernetes", "aws", "gcp", "azure", "serverless", "google cloud"],
    "IoT/Hardware": ["iot", "hardware", "embedded", "robotics", "makeathon", "arduino", "electronics", "drone"],
    "FinTech": ["fintech", "finance", "banking", "payments", "trading"],
    "HealthTech": ["health", "healthtech", "medical", "healthcare", "biotech"],
    "EdTech": ["edtech", "education", "learning"],
    "Sustainability": ["sustainab", "climate", "green", "environment", "energy", "agritech", "agriculture"],
    "Gaming": ["game", "gaming", "game jam", "esports", "unity"],
    "Open Source": ["open source", "opensource", "foss", "github"],
}


def _has(text: str, kw: str) -> bool:
    if len(kw) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text) is not None
    return kw in text


def tag_themes(*texts: str) -> list[str]:
    t = " ".join(texts).lower()
    return [tag for tag, kws in SYNONYMS.items() if any(_has(t, k) for k in kws)]


def keyword_hits(interest: str, text: str) -> list[str]:
    t = text.lower()
    kws = SYNONYMS.get(interest, [interest.lower()])
    return [k for k in kws if _has(t, k)]
