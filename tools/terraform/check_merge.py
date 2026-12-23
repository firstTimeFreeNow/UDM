#!/usr/bin/env python3
"""Require the main commit to be the result of a merged PR before GCP auth."""
import json
import os
import re
import urllib.request


def is_merged_commit(pulls, repository, commit):
    return any(
        pull.get("merged_at") and pull.get("merge_commit_sha") == commit
        and pull.get("base", {}).get("ref") == "main"
        and pull.get("base", {}).get("repo", {}).get("full_name") == repository
        for pull in pulls)


def main():
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    commit = os.environ.get("GITHUB_SHA", "")
    if repository != "firstTimeFreeNow/UDM" or not re.fullmatch(r"[a-f0-9]{40,64}", commit):
        raise SystemExit("Invalid apply repository or commit")
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise SystemExit("Apply requires main")
    url = f"https://api.github.com/repos/{repository}/commits/{commit}/pulls?per_page=100"
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        pulls = json.load(response)
    if not is_merged_commit(pulls, repository, commit):
        raise SystemExit("This main commit is not a merged pull request; refusing automatic apply")
    print("Verified merged PR commit for automatic apply")


if __name__ == "__main__":
    main()
