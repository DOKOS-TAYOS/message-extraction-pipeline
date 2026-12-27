"""Regression tests for the demo's private terminal boundary."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch, sentinel

from scripts import demo


class DemoStartupTests(unittest.TestCase):
    def test_refuses_noninteractive_startup(self) -> None:
        for stdin_tty, stderr_tty in ((False, True), (True, False), (False, False)):
            with (
                self.subTest(stdin_tty=stdin_tty, stderr_tty=stderr_tty),
                patch.object(demo.sys.stdin, "isatty", return_value=stdin_tty),
                patch.object(demo.sys.stderr, "isatty", return_value=stderr_tty),
                patch.object(demo, "create_examples") as examples,
                patch.object(demo.secrets, "token_urlsafe") as generate,
                patch.object(demo.uvicorn, "run") as run,
            ):
                with self.assertRaisesRegex(SystemExit, "private interactive terminal"):
                    demo.main()
                examples.assert_not_called()
                generate.assert_not_called()
                run.assert_not_called()

    def test_credentials_only_on_interactive_stderr(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch.object(demo.sys.stdin, "isatty", return_value=True),
            patch.object(stderr, "isatty", return_value=True),
            patch.object(demo, "create_examples"),
            patch.object(demo.secrets, "token_urlsafe", return_value="fixture"),
            patch.object(demo, "Settings", return_value=sentinel.settings) as settings,
            patch.object(demo, "create_app", return_value=sentinel.app) as create_app,
            patch.object(demo.uvicorn, "run") as run,
        ):
            demo.main()

        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("password: fixture", stderr.getvalue())
        self.assertIn("Do not record, share or reuse", stderr.getvalue())
        self.assertEqual(settings.call_args.kwargs["admin_password"], "fixture")
        create_app.assert_called_once_with(sentinel.settings)
        run.assert_called_once_with(
            sentinel.app, host="127.0.0.1", port=8000, access_log=False
        )
