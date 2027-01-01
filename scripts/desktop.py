"""Windows-only, no-admin desktop launcher for the existing local application."""

import argparse
import os
import webbrowser
from pathlib import Path
from typing import Literal, NoReturn

from app.desktop_service import DesktopService
from app.desktop_state import (
    CLOUD_PROVIDERS,
    ConnectedPilotDesktopStore,
    DesktopStore,
    KeylessDesktopStore,
    ProtectedStore,
)
from app.windows_dpapi import WindowsDPAPI
from integrations.outlook import OutlookAccount
from scripts.desktop_options import configure_audio_dialog, configure_budget_dialog
from scripts.email_file_dialog import open_email_file_dialog
from scripts.outlook_dialog import open_outlook_dialog
from scripts.whatsapp_dialog import configure_whatsapp_dialog

ROOT = Path(__file__).resolve().parents[1]
LABELS = {
    "demo": "Demostración (sin llamadas de IA)",
    "connected": "Conectado (fuentes autorizadas)",
}
PROFILE_LABELS = {"local": "Local", "cloud": "Nube"}
ENDPOINTS = {
    "llama_cpp": "http://127.0.0.1:8080/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "",
    "chat_completions": "",
    "azure_openai": "",
}


def launch(
    directory: Path,
    store: DesktopStore,
    *,
    local_only: bool = False,
    connected_pilot: bool = False,
) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    saved = store.load_or_create()
    if local_only:
        saved.require_keyless_local()
    if connected_pilot:
        saved.require_connected_pilot()
    service = DesktopService(
        directory,
        ROOT / "config" / "mapping.json",
        local_only=local_only,
        connected_pilot=connected_pilot,
    )
    root = tk.Tk()
    variant = ""
    if local_only:
        variant = " · Solo local"
    elif connected_pilot:
        variant = " · Piloto conectado"
    root.title("Message Extraction Pipeline" + variant)
    root.minsize(630, 650)
    root.columnconfigure(0, weight=1)
    frame = ttk.Frame(root, padding=18)
    frame.grid(row=0, column=0, sticky="nsew")
    frame.columnconfigure(1, weight=1)

    mode = tk.StringVar(value=LABELS[saved.mode])
    slot = tk.StringVar(value=PROFILE_LABELS[saved.profiles.active])
    provider = tk.StringVar()
    model = tk.StringVar()
    endpoint = tk.StringVar()
    fallback = tk.StringVar()
    timeout = tk.StringVar()
    key = tk.StringVar()
    remove_key = tk.BooleanVar()
    credential_status = tk.StringVar()
    status = tk.StringVar(
        value=f"Guardado: {LABELS[saved.mode]} · {PROFILE_LABELS[saved.profiles.active]}."
    )
    runtime_status = tk.StringVar(value="Servicio detenido.")
    restart_pending = False
    closing = False

    def label(text: str, row: int) -> None:
        ttk.Label(frame, text=text).grid(row=row, column=0, sticky="w", pady=5)

    def entry(text: str, row: int, variable: tk.StringVar, **options: str) -> None:
        label(text, row)
        ttk.Entry(frame, textvariable=variable, **options).grid(
            row=row, column=1, sticky="ew", pady=5
        )

    ttk.Label(frame, text="Configuración de escritorio", font=("Segoe UI", 15)).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
    )
    label("Modo de uso", 1)
    ttk.Combobox(
        frame, textvariable=mode, values=list(LABELS.values()), state="readonly"
    ).grid(row=1, column=1, sticky="ew", pady=5)
    label("Perfil de IA", 2)
    profile_select = ttk.Combobox(
        frame,
        textvariable=slot,
        values=[PROFILE_LABELS["local"]]
        if local_only
        else list(PROFILE_LABELS.values()),
        state="readonly",
    )
    profile_select.grid(row=2, column=1, sticky="ew", pady=5)
    label("Proveedor", 3)
    provider_select = ttk.Combobox(frame, textvariable=provider, state="readonly")
    provider_select.grid(row=3, column=1, sticky="ew", pady=5)
    entry("Modelo", 4, model)
    entry("URL de la API", 5, endpoint)
    entry("Modelo alternativo (opcional)", 6, fallback)
    entry("Tiempo límite (s)", 7, timeout)
    if not local_only:
        entry("Nueva clave API (opcional)", 8, key, show="*")
        ttk.Label(frame, textvariable=credential_status).grid(
            row=9, column=1, sticky="w"
        )
        ttk.Checkbutton(
            frame, text="Eliminar la clave guardada", variable=remove_key
        ).grid(row=10, column=1, sticky="w")
    ttk.Label(
        frame,
        text="El modelo local debe estar en ejecución por separado. "
        + (
            "Esta variante no admite credenciales externas."
            if local_only
            else "Para nube, utiliza tu propia cuenta del proveedor."
        ),
        wraplength=560,
    ).grid(row=11, column=0, columnspan=2, sticky="w", pady=8)

    def selected_slot() -> Literal["local", "cloud"]:
        return "local" if slot.get() == PROFILE_LABELS["local"] else "cloud"

    def selected_mode() -> Literal["demo", "connected"]:
        return "demo" if mode.get() == LABELS["demo"] else "connected"

    def refresh_profile() -> None:
        name = selected_slot()
        if name == "local":
            choices = ("llama_cpp",)
        else:
            choices = ("openai",) if connected_pilot else CLOUD_PROVIDERS
        provider_select.configure(values=choices)
        profile = saved.profiles.profiles.get(name)
        provider.set(profile.provider if profile else choices[0])
        model.set(profile.model if profile else "")
        endpoint.set(
            (
                profile.openai_base_url
                if profile.provider == "openai"
                else profile.base_url
            )
            if profile
            else ENDPOINTS[provider.get()]
        )
        fallback.set(profile.fallback_model if profile else "")
        timeout.set(str(profile.timeout_seconds if profile else 35))
        key.set("")
        remove_key.set(False)
        credential_status.set(
            "Clave guardada; déjala vacía para conservarla."
            if profile and profile.key_env
            else "No hay una clave guardada."
        )

    def change_provider(_event: object) -> None:
        endpoint.set(ENDPOINTS[provider.get()])
        model.set("")
        fallback.set("")
        key.set("")
        remove_key.set(False)
        credential_status.set("Introduce la clave del nuevo proveedor si es necesaria.")

    def save() -> None:
        nonlocal saved
        name = selected_slot()
        remote = name == "cloud"
        if remote and not messagebox.askyesno(
            "Autorizar IA en la nube",
            "El proveedor configurado podría recibir los mensajes y cobrar por la API "
            "en modo conectado. ¿Guardar esta selección?",
            parent=root,
            default="no",
        ):
            return
        try:
            candidate = saved.configure(
                mode=selected_mode(),
                slot=name,
                provider=provider.get(),
                model=model.get(),
                endpoint=endpoint.get(),
                fallback=fallback.get(),
                timeout=int(timeout.get()),
                credential=key.get(),
                clear_credential=remove_key.get(),
                allow_remote=remote,
            )
            if local_only:
                candidate.require_keyless_local()
            if connected_pilot:
                candidate.require_connected_pilot()
            store.save(candidate)
        except (ValueError, OSError):
            messagebox.showerror(
                "No se guardó la configuración",
                "Comprueba el modelo, la URL, el tiempo límite y la clave del proveedor. "
                "Si cambias el proveedor o la URL, indica de nuevo su clave. "
                "Comprueba también los permisos de la carpeta de configuración.",
                parent=root,
            )
            return
        saved = candidate
        refresh_profile()
        timing = (
            "El cambio se aplicará cuando reinicies el servicio."
            if service.running
            else "Se aplicará al iniciar el servicio."
        )
        status.set(
            f"Guardado: {LABELS[saved.mode]} · {PROFILE_LABELS[saved.profiles.active]}. {timing}"
        )

    def start() -> None:
        if service.running:
            return
        remote = (
            connected_pilot
            and saved.mode == "connected"
            and saved.profiles.active == "cloud"
        )
        if remote and not messagebox.askyesno(
            "Autorizar fuentes para OpenAI",
            "Se enviarán a la API de OpenAI los datos necesarios de los pedidos, "
            "su contexto y catálogo en esta carpeta conectada, incluidos los "
            "mensajes pendientes de esta misma carpeta. Podrán llegar por JSON "
            "autenticado, correo importado y WhatsApp si está habilitado. "
            "No se importarán automáticamente las carpetas de otros perfiles. "
            "Puede haber retención de datos y costes. Los límites de llamadas "
            "son por carpeta, no un tope de euros o dólares. Usa solo datos "
            "ficticios en este piloto. ¿Autorizar esta sesión?",
            parent=root,
            default="no",
        ):
            return
        try:
            service.start(saved, allow_remote=remote)
        except Exception:
            messagebox.showerror(
                "No se pudo iniciar",
                "Comprueba que el puerto local 8765 (y 8766 si WhatsApp está activado) esté libre y, en modo conectado, "
                "que catalog.xlsx y template.xlsx sean válidos en la carpeta de datos. "
                "Revisa la configuración guardada y el registro en logs/desktop.log."
                + (
                    " En el piloto de OpenAI, activa límites diario y mensual de llamadas "
                    "y prepara el catálogo y la plantilla en la carpeta del perfil guardado."
                    if connected_pilot
                    else ""
                ),
                parent=root,
            )
            return
        runtime_status.set("Iniciando servicio local…")

    def restart() -> None:
        nonlocal restart_pending
        if service.running:
            restart_pending = True
            service.stop()
            runtime_status.set("Deteniendo el servicio antes de reiniciar…")
        else:
            start()

    def open_panel() -> None:
        if service.ready:
            webbrowser.open(service.address)

    def connected_folder() -> None:
        folder = directory / "connected"
        if connected_pilot:
            pending = saved.model_copy(update={"mode": "connected"})
            folder = pending.settings(
                directory, ROOT / "config" / "mapping.json", connected_pilot=True
            ).data
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    def credentials() -> None:
        dialog = tk.Toplevel(root)
        dialog.title("Credenciales locales")
        dialog.transient(root)
        credentials_frame = ttk.Frame(dialog, padding=16)
        credentials_frame.pack(fill="both", expand=True)
        values = (
            ("Usuario del panel", "admin"),
            ("Contraseña del panel", saved.operator_password),
            ("Entrada JSON autenticada", "http://127.0.0.1:8765/ingest/desktop"),
            ("Secreto HMAC de la entrada JSON", saved.ingress_secret),
        )
        for name, value in values:
            ttk.Label(credentials_frame, text=name).pack(anchor="w", pady=(6, 0))
            field = ttk.Entry(credentials_frame, width=65)
            field.insert(0, value)
            field.configure(state="readonly")
            field.pack(fill="x")
        ttk.Label(
            credentials_frame,
            text="No compartas estos secretos. Cierra la ventana cuando termines.",
        ).pack(anchor="w", pady=(12, 0))

    def close() -> None:
        nonlocal closing, restart_pending
        closing = True
        restart_pending = False
        service.stop()
        runtime_status.set("Esperando el cierre seguro…")

    ttk.Button(frame, text="Guardar perfil y modo", command=save).grid(
        row=12, column=0, columnspan=2, sticky="ew", pady=5
    )
    ttk.Label(frame, textvariable=status, wraplength=560).grid(
        row=13, column=0, columnspan=2, sticky="w", pady=5
    )
    buttons = ttk.Frame(frame)
    buttons.grid(row=14, column=0, columnspan=2, sticky="ew", pady=(12, 4))
    start_button = ttk.Button(buttons, text="Iniciar", command=start)
    stop_button = ttk.Button(buttons, text="Detener", command=service.stop)
    restart_button = ttk.Button(buttons, text="Reiniciar", command=restart)
    panel_button = ttk.Button(buttons, text="Abrir panel", command=open_panel)
    for button in (start_button, stop_button, restart_button, panel_button):
        button.pack(side="left", padx=(0, 6))
    ttk.Label(frame, textvariable=runtime_status, wraplength=560).grid(
        row=15, column=0, columnspan=2, sticky="w"
    )
    ttk.Button(frame, text="Credenciales locales", command=credentials).grid(
        row=16, column=0, sticky="ew", pady=10
    )
    ttk.Button(
        frame, text="Carpeta de datos conectados", command=connected_folder
    ).grid(row=16, column=1, sticky="ew", pady=10)

    def outlook() -> None:
        if local_only or connected_pilot:
            return
        open_outlook_dialog(
            root,
            service,
            ProtectedStore(
                directory / "outlook-state.bin", store.cipher, OutlookAccount
            ),
            saved.ingress_secret,
        )

    outlook_button = ttk.Button(frame, text="Importar Outlook", command=outlook)
    if not local_only and not connected_pilot:
        outlook_button.grid(row=17, column=0, sticky="ew", pady=5)
    email_button = ttk.Button(
        frame,
        text="Importar correo (.eml)",
        command=lambda: open_email_file_dialog(root, service, saved.ingress_secret),
    )
    email_button.grid(row=17, column=1, sticky="ew", pady=5)

    def whatsapp() -> None:
        nonlocal saved
        if local_only:
            return
        previous = saved
        saved = configure_whatsapp_dialog(root, saved, store, service)
        if saved != previous:
            status.set(
                "Configuración de WhatsApp guardada. "
                + (
                    "Reinicia el servicio para aplicarla."
                    if service.running
                    else "Se aplicará al iniciar el servicio."
                )
            )

    def options(kind: str) -> None:
        nonlocal saved
        if (local_only or connected_pilot) and kind != "Límites":
            return
        previous = saved
        configure = (
            configure_budget_dialog if kind == "Límites" else configure_audio_dialog
        )
        saved = configure(root, saved, store)
        if saved != previous:
            status.set(
                f"{kind}: configuración guardada. "
                + (
                    "Reinicia el servicio para aplicarla."
                    if service.running
                    else "Se aplicará al iniciar el servicio."
                )
            )

    option_buttons = ttk.Frame(frame)
    option_buttons.grid(row=18, column=0, columnspan=2, sticky="ew", pady=5)
    whatsapp_button = ttk.Button(
        option_buttons, text="WhatsApp Business", command=whatsapp
    )
    audio_button = ttk.Button(
        option_buttons, text="Audio de WhatsApp", command=lambda: options("Audio")
    )
    budget_button = ttk.Button(
        option_buttons, text="Límites de IA", command=lambda: options("Límites")
    )
    visible_options = (
        (budget_button,)
        if local_only
        else (whatsapp_button, budget_button)
        if connected_pilot
        else (whatsapp_button, audio_button, budget_button)
    )
    for button in visible_options:
        button.pack(side="left", expand=True, fill="x", padx=(0, 5))

    def poll() -> None:
        nonlocal restart_pending
        if closing and not service.running:
            root.destroy()
            return
        if restart_pending and not service.running:
            restart_pending = False
            start()
        stopping = service.server is not None and service.server.should_exit
        if service.ready and not stopping:
            runtime_status.set(
                f"Servicio activo: {LABELS[service.active_mode]} · "
                f"{PROFILE_LABELS[service.active_profile]} · {service.address}"
                f"\nModelo: {service.active_model} · Audio: {service.active_audio}"
                + (
                    f"\nWebhook de WhatsApp activo: {service.webhook_address}/webhook"
                    if service.webhook_address
                    else ""
                )
            )
        elif stopping and service.running:
            runtime_status.set("Deteniendo el servicio de forma segura…")
        elif not service.running:
            runtime_status.set(service.error or "Servicio detenido.")
        start_button.configure(
            state="disabled" if service.running or closing else "normal"
        )
        stop_button.configure(
            state="normal"
            if service.running and not closing and not stopping
            else "disabled"
        )
        restart_button.configure(
            state="disabled" if closing or stopping and service.running else "normal"
        )
        panel_button.configure(
            state="normal"
            if service.ready and not stopping and not closing
            else "disabled"
        )
        import_state = (
            "normal"
            if service.ready
            and service.active_mode == "connected"
            and not stopping
            and not closing
            else "disabled"
        )
        outlook_button.configure(
            state="disabled" if local_only or connected_pilot else import_state
        )
        email_button.configure(state=import_state)
        for button in visible_options:
            button.configure(state="disabled" if closing else "normal")
        root.after(200, poll)

    profile_select.bind("<<ComboboxSelected>>", lambda _event: refresh_profile())
    provider_select.bind("<<ComboboxSelected>>", change_provider)
    root.protocol("WM_DELETE_WINDOW", close)
    refresh_profile()
    poll()
    try:
        root.mainloop()
    finally:
        service.stop()
        if service.thread is not None:
            service.thread.join()


def _fail_startup(message: str) -> NoReturn:
    """Report a sanitized startup error even when no main window was created."""
    try:
        from tkinter import TclError, messagebox
    except ImportError:
        pass
    else:
        try:
            messagebox.showerror(
                "No se pudo abrir Message Extraction Pipeline", message
            )
        except (TclError, OSError, RuntimeError):
            # Keep the error visible in a console if Tk itself cannot start.
            pass
    raise SystemExit(message) from None


def main(*, local_only: bool = False, connected_pilot: bool = False) -> None:
    if local_only and connected_pilot:
        raise SystemExit("Choose only one restricted desktop variant.")
    if os.name != "nt":
        raise SystemExit("The desktop launcher requires Windows and DPAPI.")
    import msvcrt

    variant = "Desktop"
    if local_only:
        variant = "DesktopLocalOnly"
    elif connected_pilot:
        variant = "DesktopConnectedPilot"
    directory = Path(os.environ["LOCALAPPDATA"]) / "MessageExtractionPipeline" / variant
    try:
        directory.mkdir(parents=True, exist_ok=True)
        lock = (directory / "desktop.lock").open("a+b")
    except OSError:
        _fail_startup(
            "No se pudo acceder a la carpeta de configuración. "
            "Comprueba sus permisos sin eliminar los datos existentes."
        )
    # Hold a single-instance lock for the entire launcher/service lifetime.
    # Closing the descriptor releases the lock even after abnormal exit.
    with lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            _fail_startup(
                "No se pudo obtener el bloqueo de la aplicación. "
                "Comprueba si ya está abierta para este usuario y cierra esa "
                "instancia antes de volver a intentarlo."
            )
        try:
            store_type = DesktopStore
            if local_only:
                store_type = KeylessDesktopStore
            elif connected_pilot:
                store_type = ConnectedPilotDesktopStore
            launch(
                directory,
                store_type(directory / "desktop-state.bin", WindowsDPAPI()),
                local_only=local_only,
                connected_pilot=connected_pilot,
            )
        except (OSError, ValueError):
            _fail_startup(
                "No se pudo abrir el lanzador o su configuración protegida. "
                "No se restablecerá automáticamente.\n\n"
                "Si no se puede descifrar o validar la configuración, conserva "
                "desktop-state.bin en "
                f"%LOCALAPPDATA%\\MessageExtractionPipeline\\{directory.name}. "
                "Con la aplicación cerrada, restaura una copia válida del mismo "
                "usuario y variante, o guarda el archivo cifrado en otra ubicación "
                "privada antes de volver a configurar desde cero. "
                "Se crearán credenciales locales nuevas; no se recuperarán las "
                "anteriores. No muevas las carpetas demo ni connected."
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument(
        "--local-only", action="store_true", help="Separate keyless local preview"
    )
    variants.add_argument(
        "--connected-pilot", action="store_true", help="Isolated connected text pilot"
    )
    args = parser.parse_args()
    main(local_only=args.local_only, connected_pilot=args.connected_pilot)
