import asyncio
import logging
import os
import re

from flask import Flask, render_template, request

from agents.review_agent import CodeReviewAgent
from services.github_service import GitHubService, diff_position_for_line


# Central logging setup. Override level via LOG_LEVEL env var (e.g. DEBUG).
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}

# How many files we review against the LLM in parallel. Local Ollama serves
# one generation at a time per model, so 2-4 is the sweet spot; hosted APIs
# can usually go much higher. Override via REVIEW_CONCURRENCY env var.
REVIEW_CONCURRENCY = max(1, int(os.getenv("REVIEW_CONCURRENCY", "4")))

# Skip files whose patch exceeds this many characters - they blow the LLM's
# context window and produce unreliable line numbers. Override via
# MAX_PATCH_CHARS.
MAX_PATCH_CHARS = int(os.getenv("MAX_PATCH_CHARS", "20000"))

# Filenames / paths we never feed to the LLM. These are dominated by
# generated content, binaries, or pure noise.
_SKIP_BASENAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "Pipfile.lock", "composer.lock",
    "Gemfile.lock", "Cargo.lock", "go.sum",
}

_SKIP_EXT_RE = re.compile(
    r"\.(min\.js|min\.css|map|"
    r"png|jpe?g|gif|bmp|ico|svg|webp|"
    r"pdf|zip|tar|gz|tgz|7z|rar|jar|war|"
    r"woff2?|ttf|otf|eot|"
    r"mp3|mp4|mov|avi|wav|ogg|webm|"
    r"exe|dll|so|dylib|bin|class)$",
    re.IGNORECASE,
)

_SKIP_DIR_RE = re.compile(
    r"(^|/)(node_modules|dist|build|vendor|\.next|\.nuxt|"
    r"coverage|__snapshots__)(/|$)"
)


def _skip_reason(filename: str, patch: str) -> str | None:
    """Return a human-readable reason to skip this file, or None to review it."""
    if not patch:
        return "no patch (binary or rename)"

    base = filename.rsplit("/", 1)[-1]
    if base in _SKIP_BASENAMES:
        return "lockfile / generated"
    if _SKIP_EXT_RE.search(filename):
        return "binary / generated extension"
    if _SKIP_DIR_RE.search(filename):
        return "generated / vendored directory"
    if len(patch) > MAX_PATCH_CHARS:
        return f"patch too large ({len(patch)} > {MAX_PATCH_CHARS} chars)"

    # Pure deletion - no '+' lines, nothing to review.
    if not any(
        line.startswith("+") and not line.startswith("+++")
        for line in patch.split("\n")
    ):
        return "pure deletion"

    return None


app = Flask(__name__)


async def review_pr(token: str, repo_name: str, pr_number: int,
                    min_severity: str, post_to_github: bool):

    logger.info(
        "review_pr starting: repo=%s pr=%s min_severity=%s post_to_github=%s",
        repo_name, pr_number, min_severity, post_to_github,
    )

    github = GitHubService(token=token)
    agent = CodeReviewAgent()

    try:
        files = github.get_pull_request_files(repo_name, pr_number)
        logger.info("review_pr: %d files in PR %s#%s", len(files), repo_name, pr_number)

        threshold = SEVERITY_RANK.get(min_severity, 3)
        logger.debug("review_pr: severity threshold rank=%d", threshold)

        # Partition files into "review" vs "skip" up front so we can log a
        # clear summary and run the reviews concurrently.
        to_review = []
        skipped = []
        for f in files:
            reason = _skip_reason(f["filename"], f["patch"])
            if reason:
                skipped.append((f["filename"], reason))
                logger.debug(
                    "review_pr: skipping %s (%s)", f["filename"], reason,
                )
            else:
                to_review.append(f)

        logger.info(
            "review_pr: %d to review, %d skipped (concurrency=%d)",
            len(to_review), len(skipped), REVIEW_CONCURRENCY,
        )

        # Bounded concurrency: a semaphore caps in-flight LLM calls so we
        # don't queue everything into Ollama at once (which would also push
        # any single call past its timeout).
        sem = asyncio.Semaphore(REVIEW_CONCURRENCY)

        async def _review_one(f):
            filename, patch = f["filename"], f["patch"]
            async with sem:
                try:
                    findings = await agent.review_file(filename, patch)
                    logger.info(
                        "review_pr: %s produced %d findings",
                        filename, len(findings),
                    )
                    return filename, patch, findings, None
                except Exception as exc:  # don't let one bad file kill the run
                    logger.exception(
                        "review_pr: review_file failed for %s: %s", filename, exc,
                    )
                    return filename, patch, [], exc

        results = await asyncio.gather(
            *(_review_one(f) for f in to_review)
        )

        all_findings = []
        inline_comments = []
        fallback_lines = []
        failed_files = []

        for filename, patch, findings, err in results:
            if err is not None:
                failed_files.append(filename)
                continue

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
                    logger.debug(
                        "review_pr: filtering out %s:L%s severity=%s (below threshold)",
                        filename, finding["line"], severity,
                    )
                    continue

                body = (
                    f"**[{severity.upper()} \u00b7 {finding['category']}]** "
                    f"{finding['comment']}"
                )
                position = diff_position_for_line(patch, finding["line"])
                if position is None:
                    logger.warning(
                        "review_pr: could not anchor %s:L%s to diff position; using fallback",
                        filename, finding["line"],
                    )
                    fallback_lines.append(
                        f"- `{filename}` (line {finding['line']}): {body}"
                    )
                else:
                    logger.debug(
                        "review_pr: anchored %s:L%s -> position %d",
                        filename, finding["line"], position,
                    )
                    inline_comments.append({
                        "path": filename,
                        "position": position,
                        "body": body,
                    })

        posted = {"inline": 0, "fallback": False}

        if post_to_github:
            logger.info(
                "review_pr: posting to GitHub (inline=%d, fallback=%d)",
                len(inline_comments), len(fallback_lines),
            )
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
        else:
            logger.info("review_pr: dry-run (post_to_github=False); nothing posted")

        logger.info(
            "review_pr complete: reviewed=%d skipped=%d failed=%d "
            "total_findings=%d inline=%d fallback=%d",
            len(to_review) - len(failed_files), len(skipped), len(failed_files),
            len(all_findings), len(inline_comments), len(fallback_lines),
        )

        return {
            "files_reviewed": len(to_review) - len(failed_files),
            "files_skipped": len(skipped),
            "skipped": skipped,
            "files_failed": failed_files,
            "all_findings": all_findings,
            "inline_count": len(inline_comments),
            "fallback_count": len(fallback_lines),
            "posted": posted,
        }
    finally:
        # Always release the shared HTTP client, even on errors.
        await agent.aclose()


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

        logger.info(
            "POST /: repo=%r pr=%r min_severity=%s post_to_github=%s token_present=%s",
            form["repo_name"], form["pr_number"], form["min_severity"],
            form["post_to_github"], bool(token),
        )

        if not token:
            error = "GitHub token is required."
            logger.warning("Validation failed: missing token")
        elif not form["repo_name"] or "/" not in form["repo_name"]:
            error = "Repo must be in 'owner/repo' format."
            logger.warning("Validation failed: bad repo_name=%r", form["repo_name"])
        elif not form["pr_number"].isdigit():
            error = "PR number must be a positive integer."
            logger.warning("Validation failed: bad pr_number=%r", form["pr_number"])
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
                logger.exception(
                    "review_pr failed for %s#%s: %s",
                    form["repo_name"], form["pr_number"], e,
                )

    return render_template("index.html", result=result, error=error, form=form)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
