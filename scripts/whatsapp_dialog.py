"""Desktop setup for the optional, separately bound Meta webhook."""

from typing import TYPE_CHECKING

from app.desktop_service import WEBHOOK_PORT, DesktopService
from app.desktop_state import DesktopState, DesktopStore

if TYPE_CHECKING:
    import tkinter as tk


def configure_whatsapp_dialog(
    parent: "tk.Tk", state: DesktopState, store: DesktopStore, service: DesktopService
) -> DesktopState:
    import tkinter as tk
    from tkinter import messagebox, ttk

    saved = state
    dialog = tk.Toplevel(parent)
    dialog.title("WhatsApp Business · Configuración de prueba")
    dialog.minsize(630, 400)
    dialog.transient(parent)
    dialog.wait_visibility()
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    phone = tk.StringVar()
    secret = tk.StringVar()
    token = tk.StringVar()
    status = tk.StringVar()

    ttk.Label(
        frame,
        text="Utiliza tu propia aplicación y número de prueba de Meta Cloud API. "
        "El túnel HTTPS externo debe apuntar exclusivamente al puerto local de WhatsApp, "
        "nunca al panel.",
        wraplength=570,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=6)
    ttk.Label(frame, text="Origen del túnel (HTTP local)").grid(
        row=1, column=0, sticky="w"
    )
    origin = ttk.Entry(frame)
    origin.insert(0, f"http://127.0.0.1:{WEBHOOK_PORT}")
    origin.configure(state="readonly")
    origin.grid(row=1, column=1, sticky="ew", pady=4)
    ttk.Label(frame, text="ID del número de teléfono (Meta)").grid(
        row=2, column=0, sticky="w"
    )
    ttk.Entry(frame, textvariable=phone).grid(row=2, column=1, sticky="ew", pady=4)
    ttk.Label(frame, text="Secreto de la aplicación").grid(row=3, column=0, sticky="w")
    ttk.Entry(frame, textvariable=secret, show="*").grid(
        row=3, column=1, sticky="ew", pady=4
    )
    ttk.Label(
        frame,
        text="Deja el secreto vacío para conservarlo solo si el ID del número no cambia.",
        wraplength=570,
    ).grid(row=4, column=0, columnspan=2, sticky="w", pady=4)
    ttk.Label(frame, text="Token de verificación para Meta").grid(
        row=5, column=0, sticky="w"
    )
    ttk.Entry(frame, textvariable=token, state="readonly").grid(
        row=5, column=1, sticky="ew", pady=4
    )
    ttk.Label(
        frame,
        text="Callback público: tu dominio HTTPS externo + /webhook. "
        "El programa no crea ni contrata el túnel.",
        wraplength=570,
    ).grid(row=6, column=0, columnspan=2, sticky="w", pady=6)
    ttk.Label(frame, textvariable=status, wraplength=570).grid(
        row=7, column=0, columnspan=2, sticky="w", pady=6
    )

    def refresh() -> None:
        whatsapp = saved.whatsapp
        phone.set(whatsapp.phone_id if whatsapp else "")
        secret.set("")
        token.set(whatsapp.verify_token if whatsapp else "")
        enabled = "activado" if whatsapp and whatsapp.enabled else "desactivado"
        runtime = (
            "Receptor activo hasta reiniciar el servicio."
            if service.ready and service.webhook_address
            else "El receptor aún no está activo."
        )
        status.set(
            f"Guardado: {enabled}. {runtime} Solo se activa en modo conectado tras iniciar o reiniciar."
        )

    def persist(candidate: DesktopState) -> None:
        nonlocal saved
        try:
            store.save(candidate)
        except (ValueError, OSError):
            messagebox.showerror(
                "WhatsApp",
                "No se pudo guardar la configuración cifrada.",
                parent=dialog,
            )
            return
        saved = candidate
        refresh()

    def enable() -> None:
        if not messagebox.askyesno(
            "Activar receptor de prueba",
            "El receptor aceptará mensajes firmados de tu número de prueba cuando "
            "el túnel esté activo. El intermediario HTTPS verá el tráfico; la IA "
            "podría enviar datos al proveedor configurado y generar costes. Usa "
            "solo mensajes ficticios hasta revisar los permisos, privacidad y "
            "condiciones de Meta, del túnel y del modelo. ¿Continuar?",
            parent=dialog,
        ):
            return
        try:
            candidate = saved.configure_whatsapp(
                phone.get(), secret.get(), allow_public=True
            )
        except ValueError:
            messagebox.showerror(
                "WhatsApp",
                "Comprueba el ID numérico y el secreto de Meta. Si cambia el número, "
                "debes indicar el secreto de nuevo. No reutilices otros secretos.",
                parent=dialog,
            )
            return
        persist(candidate)

    def disable() -> None:
        persist(saved.disable_whatsapp())

    def forget() -> None:
        if messagebox.askyesno(
            "Olvidar configuración de WhatsApp",
            "Se borrarán las credenciales locales guardadas; deberá reiniciarse "
            "el servicio. No se cancelan el túnel ni la suscripción de Meta "
            "y no se borran los mensajes ya importados. ¿Continuar?",
            parent=dialog,
        ):
            persist(saved.disable_whatsapp(forget=True))

    buttons = ttk.Frame(frame)
    buttons.grid(row=8, column=0, columnspan=2, sticky="ew", pady=8)
    for title, action in (
        ("Guardar y activar", enable),
        ("Desactivar", disable),
        ("Olvidar", forget),
        ("Cerrar", dialog.destroy),
    ):
        ttk.Button(buttons, text=title, command=action).pack(side="left", padx=(0, 5))
    refresh()
    dialog.wait_window()
    return saved
