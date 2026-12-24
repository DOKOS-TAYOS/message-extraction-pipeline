"""Desktop-only Outlook import: explicit connection, preview and message selection."""

import threading
import webbrowser
from concurrent.futures import Future, ThreadPoolExecutor
from queue import Empty, SimpleQueue
from typing import TYPE_CHECKING, Any, Callable

import httpx

from integrations.outlook import (
    FOLDER,
    Inbox,
    OutlookAccount,
    OutlookClient,
    OutlookError,
    submit_messages,
)
from scripts.desktop_access import ConnectedSession

if TYPE_CHECKING:
    import tkinter as tk

    from app.desktop_service import DesktopService
    from app.desktop_state import ProtectedStore


def open_outlook_dialog(
    parent: "tk.Tk",
    service: "DesktopService",
    cache: "ProtectedStore[OutlookAccount]",
    ingress_secret: str,
) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    session = ConnectedSession.capture(service)
    if session is None:
        messagebox.showinfo(
            "Outlook", "Inicia primero el modo conectado.", parent=parent
        )
        return
    try:
        account = cache.load()
    except FileNotFoundError:
        account = None
    except ValueError:
        messagebox.showerror(
            "Outlook",
            "No se puede leer la autorización cifrada. Conserva el archivo.",
            parent=parent,
        )
        return

    dialog = tk.Toplevel(parent)
    dialog.title("Outlook · Importación local")
    dialog.minsize(630, 460)
    dialog.transient(parent)
    dialog.wait_visibility()
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(5, weight=1)
    client_id = tk.StringVar(value=account.client_id if account else "")
    tenant = tk.StringVar(value=account.tenant if account else "common")
    status = tk.StringVar(
        value="Autorización guardada. Puedes consultar la carpeta."
        if account
        else "Registra tu propia aplicación pública en Microsoft Entra."
    )
    code_text = tk.StringVar()
    rows: Inbox | None = None
    current_account = account
    cancel = threading.Event()
    updates: SimpleQueue[str] = SimpleQueue()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="outlook")
    pending: Future[Any] | None = None
    completion: Callable[[Any], None] | None = None
    closing = False

    ttk.Label(frame, text="ID de aplicación (cliente)").grid(
        row=0, column=0, sticky="w"
    )
    ttk.Entry(frame, textvariable=client_id).grid(row=0, column=1, sticky="ew", pady=4)
    ttk.Label(frame, text="Tenant o common").grid(row=1, column=0, sticky="w")
    ttk.Entry(frame, textvariable=tenant).grid(row=1, column=1, sticky="ew", pady=4)
    ttk.Label(
        frame,
        text="Mail.Read permite leer el buzón autenticado; el programa limita las consultas "
        f"a la carpeta raíz «{FOLDER}». Piloto: usa solo correo ficticio. No se modifica el buzón.",
        wraplength=560,
    ).grid(row=2, column=0, columnspan=2, sticky="w", pady=5)
    ttk.Label(frame, textvariable=code_text, wraplength=560).grid(
        row=3, column=0, columnspan=2, sticky="w"
    )
    browser_button = ttk.Button(
        frame,
        text="Abrir inicio de sesión de Microsoft",
        command=lambda: (
            webbrowser.open("https://microsoft.com/devicelogin")
            if session.matches(service) and not cancel.is_set()
            else None
        ),
        state="disabled",
    )
    browser_button.grid(row=4, column=0, columnspan=2, sticky="w", pady=4)
    listing = tk.Listbox(frame, selectmode="extended", exportselection=False)
    listing.grid(row=5, column=0, columnspan=2, sticky="nsew", pady=8)
    ttk.Label(frame, textvariable=status, wraplength=560).grid(
        row=7, column=0, columnspan=2, sticky="w", pady=5
    )
    buttons = ttk.Frame(frame)
    buttons.grid(row=6, column=0, columnspan=2, sticky="ew")

    def launch(
        work: Callable[[], Any], done: Callable[[Any], None], message: str
    ) -> None:
        nonlocal pending, completion
        if pending is None and not closing and session.matches(service):
            cancel.clear()
            pending = executor.submit(work)
            completion = done
            status.set(message)
        elif not session.matches(service):
            status.set("El servicio conectado cambió. Abre otra vez el diálogo.")

    def require_session() -> None:
        if cancel.is_set() or not session.matches(service):
            raise OutlookError("The connected service stopped or changed. Open again.")

    def connected(result: OutlookAccount) -> None:
        nonlocal current_account, rows
        current_account = result
        rows = None
        listing.delete(0, tk.END)
        client_id.set(result.client_id)
        tenant.set(result.tenant)
        status.set("Autorización guardada. Consulta la carpeta dedicada.")

    def connect() -> None:
        cid, authority = client_id.get().strip(), tenant.get().strip()
        if not messagebox.askyesno(
            "Conectar Outlook",
            "Autorizas el acceso de Microsoft Graph para extraer pedidos de tu "
            "buzón de prueba. Usa tu propia aplicación registrada. Mail.Read da "
            "acceso de lectura al buzón autenticado, no solo a la carpeta dedicada; "
            "el programa limita las consultas a esa carpeta. Se solicita también "
            "identificación de cuenta y acceso sin conexión para renovar el token. "
            "Usa solo mensajes ficticios; no se enviarán ni modificarán correos. "
            "¿Autorizas iniciar la conexión?",
            default="no",
            parent=dialog,
        ):
            return

        def work() -> OutlookAccount:
            require_session()
            with httpx.Client() as http:
                api = OutlookClient(http, cid, authority)
                device = api.begin()
                require_session()
                updates.put(device.user_code)
                tokens = api.authorize(device, cancel)
                require_session()
                account_id = api.account_id(tokens.access)
                result = OutlookAccount(
                    client_id=api.client_id,
                    tenant=api.tenant,
                    account_id=account_id,
                    refresh_token=tokens.refresh,
                )
                require_session()
                cache.save(result)
                return result

        launch(work, connected, "Solicitando autorización a Microsoft…")

    def require_account() -> OutlookAccount | None:
        if current_account is None or (
            client_id.get().strip(),
            tenant.get().strip(),
        ) != (current_account.client_id, current_account.tenant):
            messagebox.showinfo(
                "Outlook", "Conecta primero la configuración indicada.", parent=dialog
            )
            return None
        return current_account

    def refresh_account(
        api: OutlookClient, saved: OutlookAccount
    ) -> tuple[OutlookAccount, str]:
        require_session()
        tokens = api.refresh(saved)
        require_session()
        if api.account_id(tokens.access) != saved.account_id:
            raise OutlookError("The Microsoft account changed. Connect again.")
        refreshed = saved.model_copy(update={"refresh_token": tokens.refresh})
        require_session()
        cache.save(refreshed)
        return refreshed, tokens.access

    def load_preview() -> None:
        nonlocal rows
        saved = require_account()
        if saved is None or not session.matches(service):
            return
        if not messagebox.askyesno(
            "Autorizar consulta de Outlook",
            f"Vas a consultar remitentes, asuntos y fechas de la carpeta «{FOLDER}» "
            "para seleccionar pedidos ficticios. Mail.Read permite leer el buzón "
            "autenticado; la limitación de carpeta la aplica este programa. "
            "La consulta renueva la autorización guardada si es necesario. "
            "No se leerán cuerpos para importar hasta una confirmación aparte. "
            "¿Autorizas esta consulta?",
            default="no",
            parent=dialog,
        ):
            return
        rows = None
        listing.delete(0, tk.END)

        def work() -> tuple[OutlookAccount, Inbox]:
            require_session()
            with httpx.Client() as http:
                api = OutlookClient(http, saved.client_id, saved.tenant)
                refreshed, access = refresh_account(api, saved)
                require_session()
                return refreshed, api.inbox(access, refreshed.account_id)

        def done(result: tuple[OutlookAccount, Inbox]) -> None:
            nonlocal current_account, rows
            current_account, rows = result
            listing.delete(0, tk.END)
            for item in rows.messages:
                # The listbox does not interpret HTML or links.
                label = f"{item.received[:10]} · {item.sender} · {item.subject}"
                listing.insert(tk.END, label.replace("\n", " ").replace("\r", " "))
            suffix = (
                " (hay más; mueve los ya tratados fuera de la carpeta)"
                if rows.has_more
                else ""
            )
            status.set(
                f"{len(rows.messages)} mensajes visibles{suffix}. Selecciona los que deseas importar."
            )

        launch(work, done, "Consultando solo la carpeta dedicada…")

    def import_selection() -> None:
        saved = require_account()
        if saved is None or rows is None:
            return
        selected = tuple(rows.messages[index].id for index in listing.curselection())
        if not selected:
            messagebox.showinfo("Outlook", "Selecciona algún mensaje.", parent=dialog)
            return
        if not session.matches(service):
            messagebox.showerror(
                "Outlook",
                "El servicio conectado cambió. Abre otra vez el diálogo.",
                parent=dialog,
            )
            return
        if not messagebox.askyesno(
            "Importar selección",
            f"Vas a importar {len(selected)} correos seleccionados y autorizados al "
            "procesador local. El contenido quedará en los datos conectados y podrá "
            "procesarse por el modelo elegido, incluso tras un cambio posterior a nube. "
            "En este piloto usa solo mensajes ficticios de prueba. ¿Continuar?",
            default="no",
            parent=dialog,
        ):
            return
        snapshot = rows

        def work() -> tuple[OutlookAccount, int]:
            require_session()
            with httpx.Client() as http:
                api = OutlookClient(http, saved.client_id, saved.tenant)
                refreshed, access = refresh_account(api, saved)
                require_session()
                messages = api.selected_messages(
                    access, snapshot, selected, cancel=cancel
                )
            require_session()
            with httpx.Client(trust_env=False) as local:
                count = submit_messages(
                    local, session.address, ingress_secret, messages, cancel=cancel
                )
            return refreshed, count

        def done(result: tuple[OutlookAccount, int]) -> None:
            nonlocal current_account
            current_account, count = result
            status.set(
                f"{count} mensajes aceptados por el servicio (incluye posibles duplicados). Revisa las propuestas."
            )

        launch(work, done, "Importando únicamente los correos seleccionados…")

    def disconnect() -> None:
        nonlocal current_account, rows
        if not messagebox.askyesno(
            "Desconectar Outlook",
            "Se eliminará la autorización guardada en este equipo. Revoca también el "
            "permiso en Microsoft si procede. Los pedidos y correos ya importados "
            "no se borran automáticamente.",
            default="no",
            parent=dialog,
        ):
            return
        try:
            cache.path.unlink(missing_ok=True)
        except OSError:
            status.set("No se pudo eliminar la autorización local.")
            return
        current_account = None
        rows = None
        listing.delete(0, tk.END)
        status.set("Autorización local eliminada.")

    def close() -> None:
        nonlocal closing
        closing = True
        cancel.set()
        status.set("Cerrando conexión…")

    connect_button = ttk.Button(buttons, text="Conectar", command=connect)
    preview_button = ttk.Button(buttons, text="Ver carpeta", command=load_preview)
    import_button = ttk.Button(
        buttons, text="Importar selección", command=import_selection
    )
    disconnect_button = ttk.Button(buttons, text="Desconectar", command=disconnect)
    cancel_button = ttk.Button(buttons, text="Cancelar operación", command=cancel.set)
    for button in (
        connect_button,
        preview_button,
        import_button,
        disconnect_button,
        cancel_button,
    ):
        button.pack(side="left", padx=(0, 5))

    def poll() -> None:
        nonlocal pending, completion, current_account, rows
        current = session.matches(service)
        if not current:
            cancel.set()
            rows = None
            listing.delete(0, tk.END)
            status.set("El servicio conectado cambió. Abre otra vez el diálogo.")
        while True:
            try:
                code = updates.get_nowait()
            except Empty:
                break
            if not closing and not cancel.is_set():
                code_text.set(
                    f"Código: {code}. Introduce el código solo en el sitio oficial de Microsoft."
                )
                browser_button.configure(state="normal")
        if pending is not None and pending.done():
            try:
                result = pending.result()
                if not closing and completion is not None and current:
                    completion(result)
            except Exception as error:
                # OutlookError diagnostics are fixed/redacted by the adapter.
                # Never surface raw network errors, token payloads or personal data.
                if not closing:
                    status.set(
                        str(error)
                        if isinstance(error, OutlookError)
                        else "Operación no completada. Comprueba permisos, conexión, carpeta y servicio activo; reintenta."
                    )
                # A rotated refresh token may already have been persisted.
                try:
                    current_account = cache.load()
                except (FileNotFoundError, ValueError):
                    current_account = None
            pending = None
            completion = None
            code_text.set("")
            browser_button.configure(state="disabled")
        if closing and pending is None:
            executor.shutdown(wait=True)
            dialog.destroy()
            return
        busy = pending is not None or closing
        unavailable = busy or not current
        connect_button.configure(state="disabled" if unavailable else "normal")
        preview_button.configure(
            state="disabled" if unavailable or current_account is None else "normal"
        )
        import_button.configure(
            state="disabled"
            if unavailable or rows is None or current_account is None
            else "normal"
        )
        disconnect_button.configure(
            state="disabled" if busy or current_account is None else "normal"
        )
        cancel_button.configure(
            state="normal" if pending is not None and not closing else "disabled"
        )
        dialog.after(150, poll)

    def destroyed(event: object) -> None:
        if getattr(event, "widget", None) is dialog:
            cancel.set()
            executor.shutdown(wait=False, cancel_futures=True)

    dialog.bind("<Destroy>", destroyed)
    dialog.protocol("WM_DELETE_WINDOW", close)
    poll()
