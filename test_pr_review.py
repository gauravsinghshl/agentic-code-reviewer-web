import asyncio
from agents.review_agent import CodeReviewAgent
from services.github_service import GitHubService, diff_position_for_line


HIGH_SEVERITIES = {"high", "critical"}


async def run():

    github = GitHubService()
    agent = CodeReviewAgent()

    repo_name = 'ABC/XYZ'
    pr_number = 559

    files = github.get_pull_request_files(repo_name, pr_number)

    inline_comments = []
    fallback_lines = []
    all_findings = []

    for f in files:
        filename, patch = f["filename"], f["patch"]
        if not patch:
            continue

        findings = await agent.review_file(filename, patch)

        for finding in findings:
            severity = finding["severity"]
            all_findings.append((filename, finding))

            if severity not in HIGH_SEVERITIES:
                continue

            body = (
                f"**[{severity.upper()} · {finding['category']}]** "
                f"{finding['comment']}"
            )

            position = diff_position_for_line(patch, finding["line"])
            if position is None:
                fallback_lines.append(
                    f"- `{filename}` (line {finding['line']}): {body}"
                )
                continue

            inline_comments.append({
                "path": filename,
                "position": position,
                "body": body,
            })

    print(f"\nReviewed {len(files)} file(s). Total findings: {len(all_findings)}.")
    print(f"High/critical inline comments to post: {len(inline_comments)}")
    print(f"High/critical without a mappable position: {len(fallback_lines)}\n")

    if all_findings:
        print("All findings (filtered ones marked SKIPPED):")
        for filename, finding in all_findings:
            severity = finding["severity"]
            kept = "POST" if severity in HIGH_SEVERITIES else "SKIPPED"
            print(
                f"  [{kept}] {filename}:{finding['line']} "
                f"({severity}/{finding['category']}) {finding['comment'][:160]}"
            )
        print()

    for c in inline_comments:
        print(f"  {c['path']} (pos {c['position']}): {c['body'][:140]}")

    if inline_comments:
        github.post_inline_review(
            repo_name,
            pr_number,
            body="Automated AI review - showing only **high** and **critical** issues.",
            comments=inline_comments,
        )
        print("\nPosted inline review to the PR.")

    if fallback_lines:
        fallback_body = (
            "Automated AI review - high/critical issues that could not be "
            "anchored to a specific diff line:\n\n" + "\n".join(fallback_lines)
        )
        github.comment_on_pr(repo_name, pr_number, fallback_body)
        print("Posted fallback summary comment for unmappable findings.")

    if not inline_comments and not fallback_lines:
        print("No high or critical issues found. Nothing posted.")


asyncio.run(run())