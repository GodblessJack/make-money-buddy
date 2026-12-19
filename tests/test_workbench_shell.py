from __future__ import annotations

import json
import tempfile
import threading
import subprocess
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from mmb import workbench


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


class WorkbenchShellRoutingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.box = tempfile.TemporaryDirectory()
        self.server = workbench.start(Path(self.box.name), 0, Path(workbench.__file__).resolve().parents[1])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.box.cleanup()

    def test_direct_page_opens_inside_workbench_shell(self) -> None:
        with urllib.request.urlopen(self.base + "/brain/growth", timeout=5) as response:
            body = response.read().decode("utf-8")
            final_url = response.geturl()

        parsed = urlsplit(final_url)
        self.assertEqual(parsed.path, "/")
        self.assertEqual(parse_qs(parsed.query).get("page"), ["/brain/growth"])
        self.assertIn('class="rail"', body)
        self.assertIn('class="topbar"', body)

    def test_markdown_record_cannot_be_opened_as_standalone_page(self) -> None:
        opener = urllib.request.build_opener(NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(self.base + "/brain/page/SOUL.md", timeout=5)

        self.assertEqual(caught.exception.code, 302)
        self.assertEqual(
            caught.exception.headers["Location"],
            "/?page=/brain/page/SOUL.md",
        )

    def test_embedded_content_fragment_is_served_without_nesting_shell(self) -> None:
        with urllib.request.urlopen(self.base + "/brain/growth?embed=1", timeout=5) as response:
            body = response.read().decode("utf-8")

        self.assertIn("长脑子", body)
        self.assertNotIn('class="rail"', body)

    def test_workbench_rejects_every_task_or_memory_write_request(self) -> None:
        request = urllib.request.Request(
            self.base + "/api/growth/run",
            data=b"{}",
            headers={"Content-Type": "application/json", "Origin": self.base},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 404)
        self.assertFalse((Path(self.box.name) / ".mmb" / "growth" / "continuous.json").exists())

    def test_running_workbench_identifies_its_build_version(self) -> None:
        with urllib.request.urlopen(self.base + "/api/version", timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))

        self.assertEqual(data["工作台"], "MMB")
        self.assertEqual(data["版本"], workbench.BUILD_VERSION)
        self.assertTrue(workbench.already_running(self.server.server_address[1]))

    def test_old_workbench_started_through_install_command_is_recognised_for_replacement(self) -> None:
        completed = mock.Mock(stdout="/Users/test/.local/bin/python3.12 install.py workbench --no-open\n")
        with mock.patch.object(subprocess, "run", return_value=completed):
            self.assertTrue(workbench._owned_process(12345))
        unrelated = mock.Mock(stdout="/usr/bin/notepad document.txt\n")
        with mock.patch.object(subprocess, "run", return_value=unrelated):
            self.assertFalse(workbench._owned_process(12345))


if __name__ == "__main__":
    unittest.main()
