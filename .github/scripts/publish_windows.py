#!/usr/bin/env python3
"""Prepare a Windows release offline or promote a successful Windows push."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile


ARTIFACT = "chronicletwo-windows-x64"
PACKAGE = ARTIFACT + ".zip"


def api(repo, path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{path}"]))


def select_run(repo, selection):
    if selection:
        run_id = selection.removeprefix(f"https://github.com/{repo}/actions/runs/").rstrip("/")
        if not re.fullmatch(r"[1-9][0-9]*", run_id):
            raise SystemExit("Enter a Windows run ID or a run URL from this repository.")
        run = api(repo, f"actions/runs/{run_id}")
    else:
        runs = api(repo, "actions/workflows/windows.yml/runs?branch=master&event=push&status=success&per_page=1")
        if not runs["workflow_runs"]:
            raise SystemExit("No successful Windows push found on master.")
        run = runs["workflow_runs"][0]

    if not (
        run["path"] == ".github/workflows/windows.yml"
        and run["event"] == "push"
        and run["head_branch"] == "master"
        and run["head_repository"]["full_name"] == repo
        and run["status"] == "completed"
        and run["conclusion"] == "success"
    ):
        raise SystemExit("Choose a successful Windows push to master in this repository.")
    return run


def download(repo, run_id, destination):
    result = api(repo, f"actions/runs/{run_id}/artifacts?name={ARTIFACT}")
    artifacts = [item for item in result["artifacts"] if item["name"] == ARTIFACT]
    if len(artifacts) != 1 or artifacts[0]["expired"]:
        raise SystemExit(f"Run {run_id} needs one unexpired {ARTIFACT} artifact.")
    artifact = artifacts[0]
    url = f"repos/{repo}/actions/artifacts/{artifact['id']}/zip"
    data = subprocess.check_output(["gh", "api", url])
    if artifact["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
        raise SystemExit("The download does not match the Actions artifact digest.")

    # Actions wraps the already packaged runtime. Publish the inner ZIP byte for byte.
    with zipfile.ZipFile(io.BytesIO(data)) as outer:
        if outer.namelist() != [PACKAGE]:
            raise SystemExit(f"Expected only {PACKAGE} in the artifact.")
        destination.write_bytes(outer.read(PACKAGE))
    return validate_package(destination)


def validate_package(package):
    if package.name != PACKAGE:
        raise SystemExit(f"Expected a file named {PACKAGE}.")
    required = {
        "darkchronicle.exe", "dc2data.exe", "vulkan-1.dll", "assets/data.zip",
        "glyphs/glyphs.json", "scripts/mainchr/max.luau", "fonts/ChronicleTwoMessage-Regular.ttf",
    }
    try:
        with zipfile.ZipFile(package) as runtime:
            names = runtime.namelist()
            if names == [PACKAGE]:
                raise SystemExit(f"Extract the inner {PACKAGE} from the Actions download first.")
            if not required <= set(names) or len(names) != len(set(names)):
                raise SystemExit("Incomplete Windows package or duplicate entries.")
            if runtime.testzip() is not None:
                raise SystemExit("Corrupt Windows package.")
        return hashlib.sha256(package.read_bytes()).hexdigest()
    except (OSError, zipfile.BadZipFile) as error:
        raise SystemExit(f"Cannot read {package}: {error}") from error


def release_details(sha, digest, run=None):
    source = f"Windows x64 build of {sha}"
    if run:
        source += f" from [Windows run {run['id']}]({run['html_url']})"
    notes = (f"{source}.\n\nDownload `{PACKAGE}`. Game data must be supplied separately.\n\n"
             f"SHA-256 of `{PACKAGE}`: `{digest}`")
    return f"windows-{sha[:12]}", f"Windows x64 ({sha[:12]})", notes


def promote():
    repo = os.environ["GITHUB_REPOSITORY"]
    run = select_run(repo, os.environ.get("WINDOWS_RUN", "").strip())
    sha = run["head_sha"]
    with tempfile.TemporaryDirectory() as temp:
        package = Path(temp) / PACKAGE
        digest = download(repo, run["id"], package)
        tag, title, notes = release_details(sha, digest, run)
        print(f"Promoting {run['html_url']} at {sha} as {tag}", flush=True)
        target = ["--target", sha]
        for ref in api(repo, f"git/matching-refs/tags/{tag}"):
            if ref["ref"] == f"refs/tags/{tag}":
                if ref["object"]["sha"] != sha:
                    raise SystemExit(f"{tag} must be a lightweight tag at {sha}.")
                target = ["--verify-tag"]

        subprocess.run([
            "gh", "release", "create", tag, str(package), "--repo", repo, *target,
            "--prerelease", "--latest=false", "--title", title, "--notes", notes,
        ], check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    prepare = modes.add_parser("prepare", help="Check a local ZIP and print release details offline")
    prepare.add_argument("package", type=Path, help=PACKAGE)
    prepare.add_argument("commit", help="Full commit SHA used for the build")
    modes.add_parser("promote", help="Publish the selected Actions build from the workflow")
    args = parser.parse_args(argv)
    if args.mode == "promote":
        promote()
        return

    if not re.fullmatch(r"[0-9a-fA-F]{40}", args.commit):
        parser.error("Supply the full 40-character commit SHA used for the build.")
    sha = args.commit.lower()
    tag, title, notes = release_details(sha, validate_package(args.package))
    print(f"Tag: {tag}\nTarget: {sha}\nTitle: {title}\nPre-release: yes\n\n{notes}")


if __name__ == "__main__":
    main()
