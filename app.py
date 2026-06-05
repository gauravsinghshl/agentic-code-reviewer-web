import asyncio
import os

from flask import Flask, render_template, request

from agents.review_agent import CodeReviewAgent
from services.github_service import GitHubService, diff_position_for_line


SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}

app = Flask(__name__)


async def review_pr(token: str, repo_name: str, pr_number: int,
                    min_severity: str, post_to_github: bool):

    github = GitHubService(token=token)
    agent = CodeReviewAgent()

    files = github.get_pull_request_files(repo_name, pr_number)

    threshold = SEVERITY_RANK.get(min_severity, 3)

    all_findings = []
    inline_comments = []
    fallback_lines = []

    for f in files:
        filename, patch = f["filename"], f["patch"]
        if not patch:
            continue

        findings = await agent.review_file(filename, patch)

        for finding in findings:
            severity = finding.get("severity", "")
            rank = SEVERITY_RANK.get(severity, 0)
            should_post = rank >= threshold

            entry = {
                "filename": filename,
                "line": finding["line"],
                "severity": severity,
                "category": finding["category"],
                "comment": finding["comment"],
                "post": should_post,
            }
            all_findings.append(entry)

            if not should_post:
                continue

            body = (
                f"**[{severity.upper()} \u00b7 {finding['category']}]** "
                f"{finding['comment']}"
            )
            position = diff_position_for_line(patch, finding["line"])
            if position is None:
                fallback_lines.append(
                    f"- `{filename}` (line {finding['line']}): {body}"
                )
            else:
                inline_comments.append({
                    "path": filename,
                    "position": position,
                    "body": body,
                })

    posted = {"inline": 0, "fallback": False}

    if post_to_github:
        if inline_comments:
            github.post_inline_review(
                repo_name,
                pr_number,
                body=f"Automated AI review - showing **{min_severity}+** issues.",
                comments=inline_comments,
            )
            posted["inline"] = len(inline_comments)

        if fallback_lines:
            fallback_body = (
                "Automated AI review - issues that could not be anchored "
                "to a specific diff line:\n\n" + "\n".join(fallback_lines)
            )
            github.comment_on_pr(repo_name, pr_number, fallback_body)
            posted["fallback"] = True

    return {
        "files_reviewed": len([f for f in files if f["patch"]]),
        "all_findings": all_findings,
        "inline_count": len(inline_comments),
        "fallback_count": len(fallback_lines),
        "posted": posted,
    }


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    error = None
    form = {
        "repo_name": "",
        "pr_number": "",
        "min_severity": "high",
        "post_to_github": False,
    }

    if request.method == "POST":
        token = request.form.get("token", "").strip()
        form["repo_name"] = request.form.get("repo_name", "").strip()
        form["pr_number"] = request.form.get("pr_number", "").strip()
        form["min_severity"] = request.form.get("min_severity", "high")
        form["post_to_github"] = request.form.get("post_to_github") == "on"

        if not token:
            error = "GitHub token is required."
        elif not form["repo_name"] or "/" not in form["repo_name"]:
            error = "Repo must be in 'owner/repo' format."
        elif not form["pr_number"].isdigit():
            error = "PR number must be a positive integer."
        else:
            try:
                result = asyncio.run(review_pr(
                    token=token,
                    repo_name=form["repo_name"],
                    pr_number=int(form["pr_number"]),
                    min_severity=form["min_severity"],
                    post_to_github=form["post_to_github"],
                ))
            except Exception as e:
                error = f"{type(e).__name__}: {e}"

    return render_template("index.html", result=result, error=error, form=form)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
