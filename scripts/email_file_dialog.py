"""Desktop-only, offline email-file selection and signed loopback import."""

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from integrations.email_file import (
    MAX_FILES,
    EmailFileError,
    EmailPreview,
    mailbox_scope,
    read_email_files,
)
from integrations.local_ingress import LocalIngressError, submit_messages
from scripts.desktop_access import ConnectedSession

if TYPE_CHECKING:
    import tkinter as tk

    from app.desktop_service import DesktopService


def open_email_file_dialog(
    parent: "tk.Tk", service: "DesktopService", ingress_secret: str
) -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    session = ConnectedSession.capture(service)
    if session is None:
        messagebox.showinfo(
            "Correo", "Inicia primero el modo conectado.", parent=parent
        )
        return
    if not messagebox.askyesno(
        "Autorizar lectura de archivos",
        "Este piloto leerá los encabezados y cuerpos de los archivos EML que "
        "selecciones, antes de mostrar la vista previa, para extraer pedidos. "
        "La lectura de archivos se realiza en este equipo. Usa solo mensajes "
        "ficticios en el piloto; no incluyas datos sensibles ni mensajes sin "
        "autorización. La importación al procesador se confirma por separado. "
        "¿Autorizas esta lectura?",
        default="no",
        parent=parent,
    ):
        return
    if not session.matches(service):
        return
    alias = simpledialog.askstring(
        "Buzón de origen",
        "Introduce un alias estable para el buzón, por ejemplo pedidos@gmail.com. "
        "Usa el mismo alias en futuras importaciones del mismo buzón.",
        parent=parent,
    )
    if alias is None or not session.matches(service):
        return
    try:
        mailbox_scope(alias)
    except EmailFileError as error:
        messagebox.showerror("Correo", str(error), parent=parent)
        return
    files = filedialog.askopenfilenames(
        parent=parent,
        title=f"Seleccionar hasta {MAX_FILES} mensajes de correo",
        filetypes=[("Mensajes de correo EML", "*.eml")],
    )
    if not files or not session.matches(service):
        return
    if len(files) > MAX_FILES:
        messagebox.showerror(
            "Correo", f"Selecciona hasta {MAX_FILES} archivos.", parent=parent
        )
        return
    paths = tuple(Path(file) for file in files)
    dialog = tk.Toplevel(parent)
    dialog.title("Correo · Importación de archivos EML")
    dialog.minsize(630, 360)
    dialog.transient(parent)
    dialog.wait_visibility()
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill="both", expand=True)
    ttk.Label(
        frame,
        text="Selecciona los mensajes que quieras importar. Solo se usa el cuerpo "
        "en texto plano; no se abren adjuntos ni enlaces.",
        wraplength=590,
    ).pack(anchor="w", pady=5)
    listing = tk.Listbox(frame, selectmode="extended", exportselection=False)
    listing.pack(fill="both", expand=True, pady=5)
    status = tk.StringVar(value="Leyendo archivos seleccionados en este equipo…")
    ttk.Label(frame, textvariable=status, wraplength=590).pack(anchor="w", pady=5)

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="email-file")
    cancel = threading.Event()

    def read_selection() -> list[EmailPreview]:
        if cancel.is_set() or not session.matches(service):
            raise EmailFileError(
                "The connected service stopped or changed. Select again."
            )
        return read_email_files(paths, alias, cancel=cancel)

    parsing: Future[list[EmailPreview]] | None = executor.submit(read_selection)
    importing: Future[int] | None = None
    preview: list[EmailPreview] = []
    closing = False

    def import_selection() -> None:
        nonlocal importing
        if closing or parsing is not None or importing is not None:
            return
        selected = [preview[index].incoming for index in listing.curselection()]
        if not selected:
            messagebox.showinfo("Correo", "Selecciona algún mensaje.", parent=dialog)
            return
        if not session.matches(service):
            messagebox.showerror(
                "Correo",
                "El servicio conectado cambió. Abre otra vez el diálogo.",
                parent=dialog,
            )
            return
        if not messagebox.askyesno(
            "Importar selección",
            f"Vas a importar {len(selected)} correos al procesador local. "
            "Los cuerpos pueden contener texto citado de correos anteriores. "
            "Se guardarán en los datos conectados y podrán procesarse con el modelo "
            "elegido, incluso tras un cambio posterior a nube. En este piloto "
            "usa solo mensajes ficticios de prueba. ¿Continuar?",
            default="no",
            parent=dialog,
        ):
            return
        if not session.matches(service):
            return

        def work() -> int:
            if cancel.is_set() or not session.matches(service):
                raise LocalIngressError(
                    "The connected service stopped or changed. Select again."
                )
            with httpx.Client(trust_env=False) as local:
                return submit_messages(
                    local,
                    session.address,
                    ingress_secret,
                    sorted(selected, key=lambda message: message.timestamp),
                    cancel=cancel,
                )

        importing = executor.submit(work)
        status.set("Importando correos seleccionados…")

    def close() -> None:
        nonlocal closing
        closing = True
        cancel.set()
        status.set("Cerrando importación…")

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    import_button = ttk.Button(
        buttons, text="Importar selección", command=import_selection, state="disabled"
    )
    import_button.pack(side="left", padx=(0, 5))
    ttk.Button(buttons, text="Cerrar / cancelar", command=close).pack(side="left")

    def poll() -> None:
        nonlocal parsing, importing, preview
        current = session.matches(service)
        if not current:
            cancel.set()
            preview = []
            listing.delete(0, tk.END)
            status.set("El servicio conectado cambió. Abre otra vez el diálogo.")
        if parsing is not None and parsing.done():
            try:
                result = parsing.result()
                if not closing and current:
                    preview = result
                    for item in preview:
                        label = f"{item.filename} · {item.sender} · {item.subject}"
                        listing.insert(
                            tk.END, label.replace("\n", " ").replace("\r", " ")
                        )
                    status.set(
                        f"{len(preview)} archivos válidos. Selecciona los correos que deseas importar."
                    )
            except Exception as error:
                if not closing and current:
                    status.set(
                        str(error)
                        if isinstance(error, EmailFileError)
                        else "No se pudieron leer los archivos seleccionados."
                    )
            parsing = None
        if importing is not None and importing.done():
            try:
                count = importing.result()
                if not closing and current:
                    status.set(
                        f"{count} mensajes aceptados (incluye posibles duplicados). Revisa las propuestas."
                    )
            except Exception as error:
                if not closing and current:
                    status.set(
                        str(error)
                        if isinstance(error, LocalIngressError)
                        else "No se completó la importación. Puedes reintentar la selección."
                    )
            importing = None
        if closing and parsing is None and importing is None:
            executor.shutdown(wait=True)
            dialog.destroy()
            return
        import_button.configure(
            state="normal"
            if preview and importing is None and not closing and current
            else "disabled"
        )
        dialog.after(150, poll)

    def destroyed(event: object) -> None:
        if getattr(event, "widget", None) is dialog:
            cancel.set()
            executor.shutdown(wait=False, cancel_futures=True)

    dialog.bind("<Destroy>", destroyed)
    dialog.protocol("WM_DELETE_WINDOW", close)
    poll()
