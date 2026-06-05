import asyncio
import json
from services.llm_service import LocalLLM


class CodeReviewAgent:

    def __init__(self):
        self.llm = LocalLLM()

    async def review_diff(self, diff: str):

        prompt = f"""
You are a senior developer reviewing a GitHub pull request.

Analyze the following code diff and provide a review.

Focus on:
- Bugs
- Code quality
- Performance
- Security

GitHub Diff:
{diff}

Return feedback in bullet points.
"""

        review = await self.llm.generate(prompt)

        return review

    async def review_file(self, filename: str, patch: str):
        """Review a single file's patch and return a list of structured findings.

        Each finding: {"line": int, "severity": str, "category": str, "comment": str}
        where line is the line number in the NEW version of the file.
        """

        prompt = f"""
You are a senior software engineer reviewing one file in a GitHub pull request.

File: {filename}

Unified diff patch (lines starting with '+' are added, '-' are removed,
others are context; '@@ -a,b +c,d @@' headers tell you the starting line
number in the new file):

{patch}

Identify concrete issues ONLY in the added ('+') lines. For each issue,
report:
- "line": the line number in the NEW file (use the '+c' value from the
  nearest '@@' header and count down through '+' and context lines).
- "severity": one of "low", "medium", "high", "critical".
- "category": one of "bug", "security", "performance", "quality".
- "comment": a short actionable explanation (1-3 sentences).

Return ONLY valid JSON of the form:
{{"findings": [{{"line": 12, "severity": "high", "category": "security", "comment": "..."}}]}}

If there are no real issues, return {{"findings": []}}. Do not invent
issues. Do not include explanation outside the JSON.
"""

        raw = await self.llm.generate(prompt, format="json")

        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []

        findings = data.get("findings", []) if isinstance(data, dict) else []
        cleaned = []
        for f in findings:
            if not isinstance(f, dict):
                continue
            line = f.get("line")
            try:
                line = int(line)
            except (TypeError, ValueError):
                continue
            cleaned.append({
                "line": line,
                "severity": str(f.get("severity", "")).lower(),
                "category": str(f.get("category", "issue")).lower(),
                "comment": str(f.get("comment", "")).strip(),
            })
        return cleaned