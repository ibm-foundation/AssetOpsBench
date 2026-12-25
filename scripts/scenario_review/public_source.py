#!/usr/bin/env python3
"""Check public source/proposal identity before a separate checkout; execute no task code."""
import argparse
import base64
import json
import re
import urllib.request
import urllib.error
from pathlib import Path, PurePosixPath
import tomllib


def validate_identity(repository, sha, task_path, proposal_repository, proposal):
    for value in (repository, proposal_repository):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
            raise ValueError("Expected owner/repository")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Use a full lowercase commit SHA")
    parts = PurePosixPath(task_path).parts
    if (len(parts) != 3 or parts[0] != "tasks" or
            not all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", p) for p in parts[1:]) or
            str(PurePosixPath(task_path)) != task_path):
        raise ValueError("Expected tasks/<family>/<kebab-case-name>")
    if not isinstance(proposal, int) or isinstance(proposal, bool) or proposal < 1:
        raise ValueError("Proposal must be a positive issue number")


def get_public(path):
    request = urllib.request.Request("https://api.github.com/" + path,
                                     headers={"Accept": "application/vnd.github+json",
                                              "User-Agent": "AssetOpsBench-public-scenario-review"})
    # Deliberately unauthenticated: do not permit a privileged token to reveal a private source.
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def check_source(repository, sha, task_path, proposal_repository, proposal, get=get_public):
    validate_identity(repository, sha, task_path, proposal_repository, proposal)
    info = get("repos/" + repository)
    if info.get("private") is not False or info.get("visibility") != "public":
        raise ValueError("Only public task repositories are eligible")
    commit = get(f"repos/{repository}/commits/{sha}")
    if commit.get("sha") != sha:
        raise ValueError("Source commit mismatch")
    issue = get(f"repos/{proposal_repository}/issues/{proposal}")
    if (issue.get("state") != "open" or "pull_request" in issue or
            "proposal-approved" not in {x["name"] for x in issue.get("labels", [])}):
        raise ValueError("Proposal must be an open, approved issue in the runtime repository")
    return {"repository": repository, "sha": sha, "task_path": task_path,
            "proposal_repository": proposal_repository, "proposal": proposal}


def check_request(request_repository, request_sha, proposal_repository, get=get_public):
    """Read one pinned public PR manifest as data, never execute its code."""
    validate_identity(request_repository, request_sha, 'tasks/request/manifest', proposal_repository, 1)
    info = get('repos/' + request_repository)
    if info.get('private') is not False or info.get('visibility') != 'public':
        raise ValueError('Validation requests must be public')
    file = get(f'repos/{request_repository}/contents/.github/scenario-validation-request.toml?ref={request_sha}')
    if file.get('type') != 'file' or file.get('encoding') != 'base64' or not 0 < file.get('size', 0) <= 8192:
        raise ValueError('Expected a small regular TOML request file')
    try:
        content = base64.b64decode(file['content']).decode('utf-8')
        if len(content.encode('utf-8')) > 8192: raise ValueError('request too large')
        request = tomllib.loads(content)
        if set(request) != {'repository', 'sha', 'task_path', 'proposal'}: raise ValueError('unexpected fields')
        if not all(isinstance(request[k], str) for k in ('repository','sha','task_path')):
            raise ValueError('unexpected types')
    except (KeyError, TypeError, ValueError):
        raise ValueError('Invalid validation request') from None
    report = check_source(request['repository'], request['sha'], request['task_path'],
                          proposal_repository, request['proposal'], get=get)
    report.update(request_repository=request_repository, request_sha=request_sha)
    return report


def main(argv=None, get=get_public):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("request-repository", "request-sha", "proposal-repository"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument('--github-output', type=Path)
    args = parser.parse_args(argv)
    try:
        report = check_request(args.request_repository, args.request_sha, args.proposal_repository, get=get)
    except Exception as error:
        # A rejected request is not a task failure; API/setup outages are not policy violations.
        infrastructure = isinstance(error, (OSError, urllib.error.URLError, json.JSONDecodeError))
        blocked = type(error) is ValueError
        report = {"schema": "aob.scenario-source.v1", "stage": "public-source",
                  "status": "blocked" if blocked else "failed",
                  "category": "infrastructure" if infrastructure else "policy" if blocked else "setup",
                  "error_type": type(error).__name__,
                  "detail": str(error) if blocked else "Public source lookup or setup failed; no task executed"}
        print(json.dumps(report))
        return 1
    report.update(schema="aob.scenario-source.v1", status="passed")
    if args.github_output:
        # Values have already passed strict identity/type checks: no newlines or expressions.
        with args.github_output.open('a') as output:
            for key in ('repository','sha','task_path','proposal'):
                output.write(f'{key}={report[key]}\n')
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
