"""Regression tests for the demo's private terminal boundary."""

import io
import unittest
import warnings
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
                patch.object(demo.getpass, "getpass") as prompt,
                patch.object(demo.uvicorn, "run") as run,
            ):
                with self.assertRaisesRegex(SystemExit, "private interactive terminal"):
                    demo.main()
                examples.assert_not_called()
                prompt.assert_not_called()
                run.assert_not_called()

    def test_password_is_never_displayed(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        credential = "fixture-only-" + "x" * 16
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch.object(demo.sys.stdin, "isatty", return_value=True),
            patch.object(stderr, "isatty", return_value=True),
            patch.object(demo, "create_examples"),
            patch.object(demo.getpass, "getpass", return_value=credential),
            patch.object(demo, "Settings", return_value=sentinel.settings) as settings,
            patch.object(demo, "create_app", return_value=sentinel.app) as create_app,
            patch.object(demo.uvicorn, "run") as run,
        ):
            demo.main()

        self.assertIn("http://127.0.0.1:8000", stdout.getvalue())
        self.assertNotIn(credential, stdout.getvalue() + stderr.getvalue())
        self.assertEqual(settings.call_args.kwargs["admin_password"], credential)
        create_app.assert_called_once_with(sentinel.settings)
        run.assert_called_once_with(
            sentinel.app, host="127.0.0.1", port=8000, access_log=False
        )

    def test_refuses_password_input_if_echo_cannot_be_disabled(self) -> None:
        def echo_fallback(*args: object, **kwargs: object) -> str:
            warnings.warn("Cannot disable echo", demo.getpass.GetPassWarning)
            self.fail("Password reading must stop before falling back to echoed input")

        with (
            patch.object(demo.sys.stdin, "isatty", return_value=True),
            patch.object(demo.sys.stderr, "isatty", return_value=True),
            patch.object(demo.getpass, "getpass", side_effect=echo_fallback),
            patch.object(demo, "create_examples") as examples,
            patch.object(demo.uvicorn, "run") as run,
        ):
            with self.assertRaisesRegex(SystemExit, "without echo"):
                demo.main()
            examples.assert_not_called()
            run.assert_not_called()

    def test_refuses_invalid_password_before_creating_fixtures(self) -> None:
        for invalid in ("short", "x" * 16 + "\n", "x" * 16 + "é"):
            with (
                self.subTest(),
                patch.object(demo.sys.stdin, "isatty", return_value=True),
                patch.object(demo.sys.stderr, "isatty", return_value=True),
                patch.object(demo.getpass, "getpass", return_value=invalid),
                patch.object(demo, "create_examples") as examples,
                patch.object(demo.uvicorn, "run") as run,
            ):
                with self.assertRaisesRegex(SystemExit, "printable ASCII"):
                    demo.main()
                examples.assert_not_called()
                run.assert_not_called()
