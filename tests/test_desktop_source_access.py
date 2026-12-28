"""Headless desktop mail permission and stale-session regression tests."""

import sys
import unittest
from concurrent.futures import Future
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from integrations.outlook import FOLDER, Inbox, OutlookAccount, OutlookError, Preview
from scripts import email_file_dialog, outlook_dialog
from scripts.desktop_access import ConnectedSession


def connected_service() -> SimpleNamespace:
    return SimpleNamespace(
        ready=True,
        active_mode="connected",
        thread=object(),
        address="http://127.0.0.1:8765",
        active_profile="local",
        active_model="llama_cpp: fictional",
    )


class FakeTk(ModuleType):
    """Minimal UI doubles: capture actual button callbacks without a display."""

    def __init__(self) -> None:
        super().__init__("tkinter")
        self.commands = {}
        self.END = "end"
        self.Toplevel = Mock(return_value=MagicMock())
        self.Listbox = Mock(return_value=MagicMock())
        self.StringVar = Mock(
            side_effect=lambda value="": SimpleNamespace(get=lambda: value, set=Mock())
        )
        self.messagebox = SimpleNamespace(
            askyesno=Mock(), showinfo=Mock(), showerror=Mock()
        )
        self.simpledialog = SimpleNamespace(askstring=Mock(return_value="orders"))
        self.filedialog = SimpleNamespace(
            askopenfilenames=Mock(return_value=("fictional.eml",))
        )
        self.ttk = SimpleNamespace(
            Frame=Mock(return_value=MagicMock()),
            Label=Mock(return_value=MagicMock()),
            Entry=Mock(return_value=MagicMock()),
            Button=Mock(side_effect=self.button),
        )

    def button(
        self, _parent: object, *, text: str, command: object, **_kwargs: object
    ) -> MagicMock:
        self.commands[text] = command
        return MagicMock()


def executor_double() -> MagicMock:
    executor = MagicMock()
    executor.submit.side_effect = lambda *_args, **_kwargs: Future()
    return executor


class DesktopSourceAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tk = FakeTk()
        self.service = connected_service()
        self.executor = executor_double()
        self.parent = MagicMock()
        self.cache = MagicMock()
        self.cache.load.return_value = OutlookAccount(
            client_id="00000000-0000-4000-8000-000000000001",
            tenant="common",
            account_id="fictional",
            refresh_token="fixture-token",
        )
        tk_patch = patch.dict(sys.modules, {"tkinter": self.tk})
        tk_patch.start()
        self.addCleanup(tk_patch.stop)

    def open_eml(self) -> None:
        with patch.object(
            email_file_dialog, "ThreadPoolExecutor", return_value=self.executor
        ):
            email_file_dialog.open_email_file_dialog(
                self.parent, self.service, "fixture"
            )

    def open_outlook(self) -> None:
        with patch.object(
            outlook_dialog, "ThreadPoolExecutor", return_value=self.executor
        ):
            outlook_dialog.open_outlook_dialog(
                self.parent, self.service, self.cache, "fixture"
            )

    def test_eml_no_or_closed_never_opens_picker_or_parser(self) -> None:
        for response in (False, None):
            with self.subTest(response=response):
                self.tk.messagebox.askyesno.return_value = response
                self.open_eml()
                self.tk.simpledialog.askstring.assert_not_called()
                self.tk.filedialog.askopenfilenames.assert_not_called()
                self.executor.submit.assert_not_called()
                self.assertEqual(
                    self.tk.messagebox.askyesno.call_args.kwargs["default"], "no"
                )

    def test_eml_yes_schedules_read_and_only_then_parses(self) -> None:
        self.tk.messagebox.askyesno.return_value = True
        self.open_eml()
        self.tk.filedialog.askopenfilenames.assert_called_once()
        work = self.executor.submit.call_args.args[0]
        with patch.object(
            email_file_dialog, "read_email_files", return_value=[]
        ) as parse:
            self.assertEqual(work(), [])
            parse.assert_called_once()

    def test_eml_job_refuses_stale_session_before_read(self) -> None:
        self.tk.messagebox.askyesno.return_value = True
        self.open_eml()
        work = self.executor.submit.call_args.args[0]
        self.service.thread = object()
        with patch.object(email_file_dialog, "read_email_files") as parse:
            with self.assertRaises(email_file_dialog.EmailFileError):
                work()
            parse.assert_not_called()

    def test_eml_restart_during_prompt_never_opens_picker(self) -> None:
        def restart(*_args: object, **_kwargs: object) -> bool:
            self.service.thread = object()
            return True

        self.tk.messagebox.askyesno.side_effect = restart
        self.open_eml()
        self.tk.simpledialog.askstring.assert_not_called()
        self.executor.submit.assert_not_called()

    def test_outlook_cached_token_does_not_skip_preview_permission(self) -> None:
        self.open_outlook()
        for response in (False, None):
            with self.subTest(response=response):
                self.tk.messagebox.askyesno.return_value = response
                self.tk.commands["Ver carpeta"]()
                self.executor.submit.assert_not_called()
                call = self.tk.messagebox.askyesno.call_args
                self.assertEqual(call.kwargs["default"], "no")
                self.assertIn(FOLDER, call.args[1])
                self.assertIn("Mail.Read", call.args[1])

    def test_outlook_connection_no_never_schedules_oauth(self) -> None:
        self.open_outlook()
        self.tk.messagebox.askyesno.return_value = False
        self.tk.commands["Conectar"]()
        self.executor.submit.assert_not_called()
        call = self.tk.messagebox.askyesno.call_args
        self.assertIn("extraer pedidos", call.args[1])
        self.assertEqual(call.kwargs["default"], "no")

    def test_outlook_yes_then_stale_worker_never_contacts_microsoft(self) -> None:
        self.open_outlook()
        self.tk.messagebox.askyesno.return_value = True
        self.tk.commands["Ver carpeta"]()
        work = self.executor.submit.call_args.args[0]
        self.service.thread = object()
        with patch.object(outlook_dialog.httpx, "Client") as http:
            with self.assertRaises(OutlookError):
                work()
            http.assert_not_called()
            self.cache.save.assert_not_called()

    def test_outlook_yes_refreshes_and_previews_mocked_account(self) -> None:
        self.open_outlook()
        self.tk.messagebox.askyesno.return_value = True
        self.tk.commands["Ver carpeta"]()
        work = self.executor.submit.call_args.args[0]
        with (
            patch.object(outlook_dialog.httpx, "Client") as http,
            patch.object(outlook_dialog, "OutlookClient") as client,
        ):
            api = client.return_value
            api.refresh.return_value = SimpleNamespace(access="access", refresh="new")
            api.account_id.return_value = "fictional"
            api.inbox.return_value = "fictional-preview"
            refreshed, preview = work()
            self.assertEqual(refreshed.refresh_token, "new")
            self.assertEqual(preview, "fictional-preview")
            http.assert_called_once()
            api.inbox.assert_called_once_with("access", "fictional")
            self.cache.save.assert_called_once()

    def test_outlook_import_decline_does_not_schedule_body_fetch(self) -> None:
        future = Future()
        self.executor.submit.side_effect = None
        self.executor.submit.return_value = future
        self.open_outlook()
        self.tk.messagebox.askyesno.return_value = True
        self.tk.commands["Ver carpeta"]()
        future.set_result(
            (
                self.cache.load.return_value,
                Inbox(
                    "fictional",
                    "folder",
                    (Preview("message", "subject", "sender", "2026-01-01"),),
                    False,
                ),
            )
        )
        self.tk.Toplevel.return_value.after.call_args.args[1]()
        self.tk.Listbox.return_value.curselection.return_value = (0,)
        self.tk.messagebox.askyesno.return_value = False
        self.tk.commands["Importar selección"]()
        self.executor.submit.assert_called_once()

    def test_eml_import_decline_does_not_submit_selected_body(self) -> None:
        future = Future()
        self.executor.submit.side_effect = None
        self.executor.submit.return_value = future
        self.tk.messagebox.askyesno.return_value = True
        self.open_eml()
        future.set_result(
            [
                SimpleNamespace(
                    filename="fictional.eml",
                    sender="sender",
                    subject="subject",
                    incoming=SimpleNamespace(timestamp=1),
                )
            ]
        )
        self.tk.Toplevel.return_value.after.call_args.args[1]()
        self.tk.Listbox.return_value.curselection.return_value = (0,)
        self.tk.messagebox.askyesno.return_value = False
        self.tk.commands["Importar selección"]()
        self.executor.submit.assert_called_once()

    def test_session_requires_exact_active_thread_address_and_profile(self) -> None:
        session = ConnectedSession.capture(self.service)
        assert session is not None
        self.assertTrue(session.matches(self.service))
        for field, value in (
            ("thread", object()),
            ("address", "http://127.0.0.1:9999"),
            ("active_profile", "cloud"),
            ("active_model", "other"),
            ("active_mode", "demo"),
            ("ready", False),
        ):
            with self.subTest(field=field):
                with patch.object(self.service, field, value):
                    self.assertFalse(session.matches(self.service))


if __name__ == "__main__":
    unittest.main()
