import os
import re
from dotenv import load_dotenv
from github import Github

load_dotenv()


_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def diff_position_for_line(patch: str, target_new_line: int):
    """Convert a line number in the new file to a GitHub diff 'position'.

    GitHub counts the line just below the first '@@' header as position 1,
    and continues counting (including subsequent '@@' headers) until the
    end of the file's patch. Returns None if the target line isn't in the
    patch (e.g. it's a context line outside any hunk, or a removed line).
    """
    if not patch or target_new_line is None:
        return None

    position = 0
    new_line = 0
    started = False

    for line in patch.split("\n"):
        if line.startswith("@@"):
            m = _HUNK_HEADER_RE.match(line)
            if not started:
                started = True
                if m:
                    new_line = int(m.group(1)) - 1
                continue
            position += 1
            if m:
                new_line = int(m.group(1)) - 1
            continue

        if not started:
            continue

        position += 1
        if line.startswith("-"):
            continue
        # '+' or context line
        new_line += 1
        if line.startswith("+") and new_line == target_new_line:
            return position

    return None


class GitHubService:

    def __init__(self, token: str | None = None):
        token = token or os.getenv("GITHUB_TOKEN")

        if not token:
            raise Exception("GITHUB_TOKEN not set")

        self.github = Github(token)

    def get_pull_request_diff(self, repo_name, pr_number):

        repo = self.github.get_repo(repo_name)

        pr = repo.get_pull(pr_number)

        diff = ""

        files = pr.get_files()

        for file in files:
            diff += f"\nFile: {file.filename}\n"
            diff += file.patch + "\n"

        return diff

    def get_pull_request_files(self, repo_name, pr_number):
        """Return [{filename, patch}] for every file in the PR."""
        repo = self.github.get_repo(repo_name)
        pr = repo.get_pull(pr_number)
        return [
            {"filename": f.filename, "patch": f.patch or ""}
            for f in pr.get_files()
        ]

    def comment_on_pr(self, repo_name, pr_number, comment):

        repo = self.github.get_repo(repo_name)

        pr = repo.get_pull(pr_number)

        pr.create_issue_comment(comment)

    def post_inline_review(self, repo_name, pr_number, body, comments):
        """Post a single review with inline comments.

        `comments` is a list of {"path": str, "position": int, "body": str}.
        """
        if not comments:
            return

        repo = self.github.get_repo(repo_name)
        pr = repo.get_pull(pr_number)
        latest_commit = list(pr.get_commits())[-1]

        pr.create_review(
            commit=latest_commit,
            body=body,
            event="COMMENT",
            comments=comments,
        )