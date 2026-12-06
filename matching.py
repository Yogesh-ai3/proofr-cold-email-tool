"""Explainable profile-to-founder matching and email draft generation."""
import re


def normalise_terms(value: str) -> set[str]:
    return {
        item.strip().lower()
        for item in re.split(r"[,;\n|]+", value or "")
        if item.strip()
    }


def find_matching_phrases(value: str, targets: list[str]) -> list[str]:
    """Find target terms inside free-form profile text without partial-word hits."""
    text = (value or "").casefold()
    hits = []

    for target in targets:
        phrase = target.casefold().strip()
        if not phrase:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
        if re.search(pattern, text):
            hits.append(target)

    return sorted(set(hits), key=str.casefold)


def score_founder(profile: dict, startup: dict) -> tuple[int, list[str], str]:
    target = startup.get("tech_stack", []) + startup.get("keywords", [])

    skill_hits = find_matching_phrases(profile.get("skills", ""), target)
    interest_hits = find_matching_phrases(profile.get("interests", ""), target)
    exp_hits = find_matching_phrases(profile.get("experience", ""), target)
    edu_hits = find_matching_phrases(profile.get("education", ""), target)

    score = min(45, len(skill_hits) * 15)
    score += min(30, len(interest_hits) * 15)
    score += min(15, len(exp_hits) * 7)
    score += min(10, len(edu_hits) * 5)

    reasons = []

    if skill_hits:
        reasons.append("Skills: " + ", ".join(skill_hits))
    if interest_hits:
        reasons.append("Interests: " + ", ".join(interest_hits))
    if exp_hits:
        reasons.append("Experience: " + ", ".join(exp_hits))
    if edu_hits:
        reasons.append("Education: " + ", ".join(edu_hits))

    if not reasons:
        reasons.append(
            "Potential sector/company fit; add more profile keywords "
            "for a stronger evidence-based match."
        )

    hits = skill_hits + interest_hits + exp_hits + edu_hits

    return min(100, score), hits, " · ".join(reasons)


def make_email(profile: dict, startup: dict, reason: str) -> tuple[str, str]:
    """Create a conservative editable draft from facts supplied in the profile/data."""
    candidate = profile.get("name", "").strip() or "[Your name]"

    interests = [
        item.strip()
        for item in re.split(r"[,;\n]+", profile.get("interests", ""))
        if item.strip()
    ]
    skills = [
        item.strip()
        for item in re.split(r"[,;\n]+", profile.get("skills", ""))
        if item.strip()
    ]

    interest = interests[0] if interests else startup["sector"]
    skill = skills[0] if skills else "software engineering"
    founder_first = startup["founder"].split()[0]
    company_fact = str(
    startup.get("key_facts")
    or startup.get("description")
    or startup.get("about")
    or "your company's work and products"
).strip()

    overlap = (
        reason
        if reason and "Potential sector/company fit" not in reason
        else "I am exploring teams working in this space."
    )

    subject = f"Early-career engineer interested in {startup['company']}"

    body = (
        f"Hi {founder_first},\n\n"
        f"I'm {candidate}, an early-career engineer interested in {interest}. "
        f"I came across {startup['company']} and was interested in its work: "
        f"{company_fact}\n\n"
        f"My background includes {skill}. The overlap I noticed is: "
        f"{overlap}. I'd value the chance to learn how your team approaches "
        "engineering and where someone with my background could contribute.\n\n"
        "If useful, I can share my CV and a project I've built.\n\n"
        f"Best,\n{candidate}"
    )

    return subject, body


def extract_cv_facts(text: str, known_skills: list[str]) -> dict[str, str]:
    """Conservative keyword extraction; user reviews before applying."""
    lower = text.lower()

    skills = [
        skill
        for skill in known_skills
        if re.search(
            rf"(?<![a-z0-9+#]){re.escape(skill.lower())}(?![a-z0-9+#])",
            lower,
        )
    ]

    lines = [
        line.strip(" •\t-")
        for line in text.splitlines()
        if line.strip()
    ]

    education_lines = [
        line for line in lines
        if re.search(
            r"\b(b\.?tech|bachelor|master|m\.?tech|bsc|msc|university|college|computer science|engineering)\b",
            line,
            re.I,
        )
    ]

    experience_lines = [
        line for line in lines
        if re.search(
            r"\b(project|intern|developer|engineer|built|developed|implemented|experience)\b",
            line,
            re.I,
        )
    ]

    return {
        "skills": ", ".join(skills),
        "education": "\n".join(education_lines[:5]),
        "experience": "\n".join(experience_lines[:8]),
    }