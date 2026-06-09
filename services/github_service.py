import logging
import os
import re

from dotenv import load_dotenv
from github import Github

load_dotenv()

logger = logging.getLogger(__name__)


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
            logger.error("GitHubService init failed: GITHUB_TOKEN not set")
            raise Exception("GITHUB_TOKEN not set")

        # Support corporate proxies / self-signed CA chains.
        # GITHUB_CA_BUNDLE = path to a PEM bundle to trust.
        # GITHUB_SSL_VERIFY = "false" to disable verification (insecure).
        ca_bundle = (
            os.getenv("GITHUB_CA_BUNDLE")
            or os.getenv("REQUESTS_CA_BUNDLE")
            or os.getenv("SSL_CERT_FILE")
        )
        verify_env = os.getenv("GITHUB_SSL_VERIFY", "").strip().lower()

        if verify_env in ("false", "0", "no"):
            verify: bool | str = False
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            logger.warning(
                "GitHub SSL verification DISABLED via GITHUB_SSL_VERIFY=%s (insecure)",
                verify_env,
            )
        elif ca_bundle:
            verify = ca_bundle
            logger.info("GitHub SSL using CA bundle: %s", ca_bundle)
        else:
            verify = True
            logger.debug("GitHub SSL using default verification")

        self.github = Github(token, verify=verify)
        logger.debug("GitHubService initialized")

    def get_pull_request_diff(self, repo_name, pr_number):

        logger.info("Fetching PR diff: %s#%s", repo_name, pr_number)
        repo = self.github.get_repo(repo_name)

        pr = repo.get_pull(pr_number)

        diff = ""

        files = pr.get_files()

        for file in files:
            diff += f"\nFile: {file.filename}\n"
            diff += file.patch + "\n"

        logger.debug("PR diff fetched: %s#%s (chars=%d)", repo_name, pr_number, len(diff))
        return diff

    def get_pull_request_files(self, repo_name, pr_number):
        """Return [{filename, patch}] for every file in the PR."""
        logger.info("Fetching PR files: %s#%s", repo_name, pr_number)
        repo = self.github.get_repo(repo_name)
        pr = repo.get_pull(pr_number)
        files = [
            {"filename": f.filename, "patch": f.patch or ""}
            for f in pr.get_files()
        ]
        logger.info(
            "Fetched %d files for PR %s#%s (with patch: %d)",
            len(files), repo_name, pr_number,
            sum(1 for f in files if f["patch"]),
        )
        return files

    def comment_on_pr(self, repo_name, pr_number, comment):

        logger.info(
            "Posting issue comment to %s#%s (chars=%d)",
            repo_name, pr_number, len(comment) if comment else 0,
        )
        repo = self.github.get_repo(repo_name)

        pr = repo.get_pull(pr_number)

        pr.create_issue_comment(comment)
        logger.debug("Issue comment posted to %s#%s", repo_name, pr_number)

    def post_inline_review(self, repo_name, pr_number, body, comments):
        """Post a single review with inline comments.

        `comments` is a list of {"path": str, "position": int, "body": str}.
        """
        if not comments:
            logger.debug(
                "post_inline_review skipped (no comments) for %s#%s",
                repo_name, pr_number,
            )
            return

        logger.info(
            "Posting inline review to %s#%s (comments=%d)",
            repo_name, pr_number, len(comments),
        )
        repo = self.github.get_repo(repo_name)
        pr = repo.get_pull(pr_number)
        latest_commit = list(pr.get_commits())[-1]
        logger.debug("Anchoring review on commit %s", latest_commit.sha)

        pr.create_review(
            commit=latest_commit,
            body=body,
            event="COMMENT",
            comments=comments,
        )
        logger.info(
            "Inline review posted to %s#%s (comments=%d)",
            repo_name, pr_number, len(comments),
        )