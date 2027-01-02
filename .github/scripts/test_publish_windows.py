"""Offline checks for the manual Windows release workflow."""

from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import publish_windows as publish


def archive(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as output:
        for name, content in entries.items():
            output.writestr(name, content)
    return data.getvalue()


class WindowsReleaseTests(unittest.TestCase):
    repo = "owner/project"
    success = dict(path=".github/workflows/windows.yml", event="push", head_branch="master",
               head_repository={"full_name": repo}, status="completed", conclusion="success")

    def test_default_and_explicit_run(self):
        with patch.object(publish, "api", return_value={"workflow_runs": [self.success]}) as api:
            self.assertEqual(publish.select_run(self.repo, ""), self.success)
            api.return_value = self.success
            for value in ("123", f"https://github.com/{self.repo}/actions/runs/123"):
                self.assertEqual(publish.select_run(self.repo, value), self.success)
                api.assert_called_with(self.repo, "actions/runs/123")

    def test_reject_ineligible_runs(self):
        for field, value in (("event", "pull_request"), ("event", "workflow_dispatch"),
                             ("path", "other.yml"), ("head_branch", "topic"),
                             ("head_repository", {"full_name": "fork/project"}),
                             ("status", "in_progress"), ("conclusion", "failure")):
            with self.subTest(field=field, value=value), patch.object(
                publish, "api", return_value={**self.success, field: value}
            ), self.assertRaises(SystemExit):
                publish.select_run(self.repo, "123")

    files = {
        "darkchronicle.exe": b"game", "dc2data.exe": b"tool", "vulkan-1.dll": b"loader",
        "assets/data.zip": b"assets", "glyphs/glyphs.json": b"glyphs",
        "scripts/mainchr/max.luau": b"script", "fonts/ChronicleTwoMessage-Regular.ttf": b"font",
    }
    runtime = archive(files)

    def test_reject_flattened_assets_and_missing_glyphs(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / publish.PACKAGE
            for key in ("assets/data.zip", "glyphs/glyphs.json"):
                entries = self.files.copy()
                entries[Path(key).name] = entries.pop(key)
                package.write_bytes(archive(entries))
                with self.subTest(key=key), self.assertRaisesRegex(SystemExit, "Incomplete"):
                    publish.validate_package(package)

    def test_prepare_offline(self):
        sha = "abcdef12" * 5
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp, patch.object(publish, "subprocess") as commands:
            package = Path(temp) / publish.PACKAGE
            package.write_bytes(self.runtime)
            with redirect_stdout(output):
                publish.main(["prepare", str(package), sha])
            self.assertEqual(commands.mock_calls, [])
            self.assertEqual(package.read_bytes(), self.runtime)
            digest = hashlib.sha256(self.runtime).hexdigest()
            for text in (sha, "windows-abcdef12abcd", "Windows x64 (abcdef12abcd)", digest):
                self.assertIn(text, output.getvalue())
            self.assertNotIn("Windows run", output.getvalue())

    def test_reject_wrapper_and_incomplete_zip(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / publish.PACKAGE
            package.write_bytes(archive({publish.PACKAGE: self.runtime}))
            with self.assertRaisesRegex(SystemExit, "inner"):
                publish.validate_package(package)
            package.write_bytes(archive({"darkchronicle.exe": b"game"}))
            with self.assertRaisesRegex(SystemExit, "Incomplete"):
                publish.validate_package(package)

    def test_only_publish_the_verified_inner_zip(self):
        runtime = self.runtime
        outer = archive({publish.PACKAGE: runtime})
        item = dict(name=publish.ARTIFACT, id=1, expired=False,
                    digest="sha256:" + hashlib.sha256(outer).hexdigest())
        with tempfile.TemporaryDirectory() as temp, patch.object(
            publish, "api", return_value={"artifacts": [item]}
        ), patch.object(publish.subprocess, "check_output", return_value=outer) as download:
            dest = Path(temp) / publish.PACKAGE
            self.assertEqual(publish.download(self.repo, 123, dest), hashlib.sha256(runtime).hexdigest())
            self.assertEqual(dest.read_bytes(), runtime)
            download.return_value = b"changed"
            with self.assertRaisesRegex(SystemExit, "digest"):
                publish.download(self.repo, 123, dest)
            item["expired"] = True
            with self.assertRaisesRegex(SystemExit, "unexpired"):
                publish.download(self.repo, 123, dest)


if __name__ == "__main__":
    unittest.main()
