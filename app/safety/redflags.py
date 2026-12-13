"""Fixed safety rules: observations + her raw words -> an alert level.

The model never decides alert levels. Gemini only extracts
{code, subject, negated, severity, confidence, quote}; this module, driven by
rules.yaml and keywords.yaml, decides EMERGENCY / URGENT / UNCLEAR / MONITOR.

- Negated observations ("jvara illa") never fire a rule.
- Baby observations are set aside: baby rules are v2 (fixed reply + flag).
- Subject "unclear" is treated as the mother: when in doubt, escalate.
- Keyword backup: a danger keyword the extraction did not cover (or any danger
  keyword when extraction failed) gives UNCLEAR, never "nothing found".
- A second UNCLEAR on the topic we just asked about becomes URGENT.

Based on published WHO and Indian health ministry postpartum danger signs,
pending clinician review. It does not catch every emergency.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
LEVELS = ("monitor", "unclear", "urgent", "emergency")  # low -> high
ALERT_LEVELS = ("unclear", "urgent", "emergency")
NOTIFY_LEVELS = ("urgent", "emergency")  # these also message her chosen contacts


def rank(level: str | None) -> int:
    return LEVELS.index(level) + 1 if level in LEVELS else 0


# ---------------------------------------------------------------- rule and keyword files


@dataclass(frozen=True)
class Rule:
    id: str
    codes: frozenset[str]
    level: str
    severity: frozenset[str] | None = None
    ask: str | None = None
    extra: str | None = None
    flag: bool = False  # monitor rules: also an alert on the health worker's dashboard
    support: str | None = None  # "mood": call offer, calm voice note, small steps

    def matches(self, code: str, severity: str) -> bool:
        return code in self.codes and (self.severity is None or severity in self.severity)


@dataclass(frozen=True)
class RuleBook:
    label: str
    codes: dict[str, dict[str, str]]
    rules: list[Rule]
    clarify: dict[str, dict[str, str]]
    extra: dict[str, dict[str, str]]


@lru_cache
def rulebook() -> RuleBook:
    data = yaml.safe_load((HERE / "rules.yaml").read_text(encoding="utf-8"))
    rules = [
        Rule(
            id=r["id"],
            codes=frozenset(r["codes"]),
            level=r["level"],
            severity=frozenset(r["severity"]) if r.get("severity") else None,
            ask=r.get("ask"),
            extra=r.get("extra"),
            flag=bool(r.get("flag", False)),
            support=r.get("support"),
        )
        for r in data["rules"]
    ]
    book = RuleBook(label=data["label"].strip(), codes=data["codes"], rules=rules,
                    clarify=data["clarify"], extra=data.get("extra", {}))  # fmt: skip
    _check(book)
    return book


def _check(book: RuleBook) -> None:
    """Fail at startup, not during an emergency, if the rule file is inconsistent."""
    for rule in book.rules:
        assert rule.level in LEVELS, f"{rule.id}: unknown level {rule.level}"
        assert rule.codes <= set(book.codes), f"{rule.id}: unknown code(s) {rule.codes - set(book.codes)}"
        assert rule.level != "unclear" or rule.ask in book.clarify, f"{rule.id}: unclear needs an `ask`"
        assert rule.extra is None or rule.extra in book.extra, f"{rule.id}: unknown extra {rule.extra}"
        assert not rule.flag or rule.level == "monitor", f"{rule.id}: `flag` is for monitor rules (others alert anyway)"
        assert rule.support in (None, "mood"), f"{rule.id}: unknown support {rule.support}"
    covered = {code for rule in book.rules for code in rule.codes}
    assert covered == set(book.codes), f"codes without a rule: {set(book.codes) - covered}"


def symptom_codes() -> tuple[str, ...]:
    return tuple(rulebook().codes)


def label(code: str, lang: str = "en") -> str:
    return rulebook().codes.get(code, rulebook().codes["other"])[lang]


@dataclass(frozen=True)
class Topic:
    name: str
    covers: frozenset[str]
    ask: str
    kn: tuple[str, ...]
    latin: tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class KeywordBook:
    topics: list[Topic]
    neg_after: tuple[str, ...]
    neg_before: frozenset[str]
    clause_split: re.Pattern[str]
    commands: dict[str, str]  # word -> command


def _latin_pattern(term: str) -> re.Pattern[str]:
    if term.endswith("*"):
        return re.compile(rf"\b{re.escape(term[:-1])}\w*", re.IGNORECASE)
    return re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)


@lru_cache
def keywordbook() -> KeywordBook:
    data = yaml.safe_load((HERE / "keywords.yaml").read_text(encoding="utf-8"))
    topics = [
        Topic(name=name, covers=frozenset(t["covers"]), ask=t["ask"], kn=tuple(t.get("kn", [])),
              latin=tuple(_latin_pattern(x) for x in t.get("latin", [])))  # fmt: skip
        for name, t in data["topics"].items()
    ]
    neg = data["negation"]
    breaks = "|".join(re.escape(w) for w in neg["clause_breaks"])
    commands = {w.lower(): cmd for cmd, words in data["commands"].items() for w in words}
    book = KeywordBook(
        topics=topics,
        neg_after=tuple(neg["after"]),
        neg_before=frozenset(w.lower() for w in neg["before"]),
        clause_split=re.compile(rf"[,.;!?\n]|\b(?:{breaks})\b|(?:{breaks})", re.IGNORECASE),
        commands=commands,
    )
    rules = rulebook()
    for topic in topics:
        assert topic.ask in rules.clarify, f"keyword topic {topic.name}: unknown ask {topic.ask}"
        assert topic.covers <= set(rules.codes), f"keyword topic {topic.name}: unknown codes"
    return book


# ---------------------------------------------------------------- keyword backup


@dataclass(frozen=True)
class KeywordHit:
    topic: str
    term: str
    negated: bool


def _negated(clause: str, start: int, end: int, book: KeywordBook) -> bool:
    after = clause[start:].lower()  # includes the word itself: "jvaravilla"
    if any(neg in after for neg in book.neg_after):
        return True
    before = re.findall(r"[\w']+", clause[:start].lower())[-4:]
    joined = " ".join(before)
    return any(w in book.neg_before for w in before) or "no more" in joined


def find_keywords(text: str) -> list[KeywordHit]:
    """Danger keywords in her raw words, one hit per topic, with negation per clause."""
    book = keywordbook()
    hits: dict[str, KeywordHit] = {}
    for clause in book.clause_split.split(text or ""):
        if not clause or not clause.strip():
            continue
        for topic in book.topics:
            spans = [(m.start(), m.end(), m.group(0)) for p in topic.latin for m in p.finditer(clause)]
            for term in topic.kn:
                i = clause.find(term)
                if i >= 0:
                    spans.append((i, i + len(term), term))
            for start, end, term in spans:
                hit = KeywordHit(topic.name, term, _negated(clause, start, end, book))
                # A non-negated mention anywhere wins over a negated one.
                if topic.name not in hits or (hits[topic.name].negated and not hit.negated):
                    hits[topic.name] = hit
    return list(hits.values())


# ---------------------------------------------------------------- assessment


@dataclass
class Finding:
    rule_id: str
    level: str
    code: str
    source: str  # "extraction" | "keyword" | "escalation"
    quote: str | None = None
    observation_id: int | None = None
    ask: str | None = None
    extra: str | None = None
    flag: bool = False
    support: str | None = None


@dataclass
class Assessment:
    level: str | None  # highest level found, or None
    findings: list[Finding] = field(default_factory=list)
    baby: list[dict[str, Any]] = field(default_factory=list)  # non-negated baby observations
    ask: str | None = None  # clarifying topic when level == "unclear"
    keyword_hits: list[KeywordHit] = field(default_factory=list)

    @property
    def top(self) -> list[Finding]:
        return [f for f in self.findings if f.level == self.level]

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "ask": self.ask, "baby": len(self.baby),
                "findings": [f.__dict__ for f in self.findings],
                "keywords": [h.__dict__ for h in self.keyword_hits]}  # fmt: skip


def rule_for(code: str, severity: str | None) -> Rule | None:
    severity = severity or "unknown"
    for rule in rulebook().rules:
        if rule.matches(code, severity):
            return rule
    return None


def assess(
    observations: list[dict[str, Any]],
    text: str,
    *,
    extraction_failed: bool = False,
    pending_ask: str | None = None,
) -> Assessment:
    """Decide the level for one message. Pure function: no model, no database."""
    findings: list[Finding] = []
    baby: list[dict[str, Any]] = []

    for obs in observations:
        if obs.get("negated"):
            continue
        if obs.get("subject") == "baby":
            baby.append(obs)
            continue
        # "mother" or "unclear" (when in doubt, apply the mother's rules)
        code = obs.get("code") or "other"
        rule = rule_for(code if code in rulebook().codes else "other", obs.get("severity"))
        if rule is not None:
            findings.append(Finding(rule.id, rule.level, code, "extraction", obs.get("quote"),
                                    obs.get("id"), rule.ask, rule.extra, rule.flag, rule.support))  # fmt: skip

    hits = find_keywords(text)
    extracted_codes = {obs.get("code") for obs in observations}
    book = {t.name: t for t in keywordbook().topics}
    for hit in hits:
        if hit.negated:
            continue
        topic = book[hit.topic]
        if extraction_failed or not (topic.covers & extracted_codes):
            code = sorted(topic.covers)[0]
            findings.append(Finding(f"KW-{topic.name.upper()}", "unclear", code, "keyword",
                                    hit.term, None, topic.ask))  # fmt: skip

    if pending_ask:
        for f in findings:
            if f.level == "unclear" and f.ask == pending_ask:
                f.level, f.rule_id, f.source = "urgent", f"ESCALATE-{pending_ask.upper()}", "escalation"

    level = max((f.level for f in findings), key=rank, default=None)
    ask = next((f.ask for f in findings if f.level == "unclear"), None) if level == "unclear" else None
    return Assessment(level=level, findings=findings, baby=baby, ask=ask, keyword_hits=hits)
