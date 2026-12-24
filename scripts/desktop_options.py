"""Optional desktop configuration for existing inference and speech controls."""

from typing import TYPE_CHECKING, Literal, cast

from app.desktop_state import AudioEngine, DesktopBudget, DesktopState, DesktopStore

if TYPE_CHECKING:
    import tkinter as tk
    from tkinter import ttk


def _dialog(parent: "tk.Tk", title: str) -> tuple["tk.Toplevel", "ttk.Frame"]:
    import tkinter as tk
    from tkinter import ttk

    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.minsize(630, 300)
    dialog.transient(parent)
    dialog.wait_visibility()
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    return dialog, frame


def configure_budget_dialog(
    parent: "tk.Tk", state: DesktopState, store: DesktopStore
) -> DesktopState:
    import tkinter as tk
    from tkinter import messagebox, ttk

    saved = state
    dialog, frame = _dialog(parent, "Límites de consumo de IA")
    fields = {
        "ai_daily_call_limit": "Llamadas por día",
        "ai_monthly_call_limit": "Llamadas por mes",
        "ai_daily_token_limit": "Tokens por día",
        "ai_monthly_token_limit": "Tokens por mes",
    }
    inputs = {}
    ttk.Label(
        frame,
        text="0 desactiva ese límite. Los contadores se acumulan en UTC, "
        "son compartidos por los modelos y no se reinician al cambiar de perfil. "
        "Los tokens son un umbral de uso registrado, no un tope de coste.",
        wraplength=570,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=6)
    for row, (name, label) in enumerate(fields.items(), 1):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
        variable = tk.StringVar(value=str(getattr(saved.budget, name)))
        ttk.Entry(frame, textvariable=variable).grid(
            row=row, column=1, sticky="ew", pady=5
        )
        inputs[name] = variable
    ttk.Label(
        frame,
        text="El audio remoto exige ambos límites de llamadas positivos. El proveedor "
        "puede facturar independientemente. Consulta Estado en el panel para ver el uso.",
        wraplength=570,
    ).grid(row=5, column=0, columnspan=2, sticky="w", pady=5)

    def save() -> None:
        nonlocal saved
        try:
            budget = DesktopBudget(
                **{name: int(var.get()) for name, var in inputs.items()}
            )
            candidate = saved.configure_budget(budget)
        except ValueError:
            messagebox.showerror(
                "Límites",
                "Introduce enteros no negativos dentro del rango admitido. "
                "Si el audio remoto está activado, mantén ambos límites de llamadas positivos.",
                parent=dialog,
            )
            return
        try:
            store.save(candidate)
        except (ValueError, OSError):
            messagebox.showerror(
                "Límites", "No se pudo guardar la configuración.", parent=dialog
            )
            return
        saved = candidate
        dialog.destroy()

    ttk.Button(frame, text="Guardar", command=save).grid(
        row=6, column=0, sticky="ew", pady=8
    )
    ttk.Button(frame, text="Cancelar", command=dialog.destroy).grid(
        row=6, column=1, sticky="ew", pady=8
    )
    dialog.wait_window()
    return saved


def configure_audio_dialog(
    parent: "tk.Tk", state: DesktopState, store: DesktopStore
) -> DesktopState:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    saved = state
    dialog, frame = _dialog(parent, "Audio de WhatsApp · Configuración de prueba")
    dialog.minsize(690, 540)
    previous = saved.audio
    engine = tk.StringVar(value=previous.engine if previous else "parakeet")
    python = tk.StringVar(value=previous.python if previous else "")
    model_dir = tk.StringVar(value=previous.model_dir if previous else "")
    language = tk.StringVar(value=previous.language if previous else "es")
    preprocess = tk.StringVar(value=previous.preprocess if previous else "raw")
    graph_version = tk.StringVar(value=previous.graph_version if previous else "")
    media_token = tk.StringVar()
    api_key = tk.StringVar()
    target = tk.StringVar(
        value=(previous.api_model or previous.azure_resource) if previous else ""
    )
    target_label = tk.StringVar()
    status = tk.StringVar(
        value="Audio guardado: "
        + ("activado" if previous and previous.enabled else "desactivado")
    )

    ttk.Label(
        frame,
        text="Audio opcional, solo para el número de WhatsApp configurado. "
        "Instala por separado un runtime de confianza como se indica en la guía. "
        "La transcripción se elige independientemente del modelo que interpreta los pedidos.",
        wraplength=620,
    ).grid(row=0, column=0, columnspan=3, sticky="w", pady=6)

    def entry(
        label: str, row: int, variable: tk.StringVar, **options: str
    ) -> "ttk.Entry":
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
        field = ttk.Entry(frame, textvariable=variable, **options)
        field.grid(row=row, column=1, sticky="ew", pady=4)
        return field

    ttk.Label(frame, text="Motor de transcripción").grid(row=1, column=0, sticky="w")
    engine_select = ttk.Combobox(
        frame,
        textvariable=engine,
        values=("parakeet", "whisper", "cohere", "gemini", "azure_speech"),
        state="readonly",
    )
    engine_select.grid(row=1, column=1, sticky="ew", pady=4)
    entry("Python de audio (ruta absoluta)", 2, python)
    model_entry = entry("Carpeta del modelo local", 3, model_dir)
    ttk.Label(frame, text="Idioma").grid(row=4, column=0, sticky="w")
    ttk.Combobox(
        frame, textvariable=language, values=("es", "en", "auto"), state="readonly"
    ).grid(row=4, column=1, sticky="ew", pady=4)
    ttk.Label(frame, text="Preprocesado").grid(row=5, column=0, sticky="w")
    preprocess_select = ttk.Combobox(
        frame,
        textvariable=preprocess,
        values=("raw", "standard", "denoise", "dehum"),
        state="readonly",
    )
    preprocess_select.grid(row=5, column=1, sticky="ew", pady=4)
    entry("Versión Graph (Meta, vN.N)", 6, graph_version)
    entry("Token de acceso a medios (Meta)", 7, media_token, show="*")
    ttk.Label(frame, textvariable=target_label).grid(row=8, column=0, sticky="w")
    target_entry = ttk.Entry(frame, textvariable=target)
    target_entry.grid(row=8, column=1, sticky="ew", pady=4)
    key_entry = entry("Clave del proveedor de audio", 9, api_key, show="*")
    ttk.Label(
        frame,
        text="Los campos de credenciales vacíos conservan los guardados solo para "
        "el mismo destino. Para audio en nube, configura primero ambos límites de llamadas. "
        "No se instala ni prueba el modelo automáticamente.",
        wraplength=620,
    ).grid(row=10, column=0, columnspan=3, sticky="w", pady=5)
    ttk.Label(frame, textvariable=status, wraplength=620).grid(
        row=11, column=0, columnspan=3, sticky="w", pady=5
    )

    def browse_python() -> None:
        path = filedialog.askopenfilename(
            parent=dialog,
            title="Seleccionar el Python del runtime de audio",
            filetypes=[("Ejecutable Python", "*.exe"), ("Todos los archivos", "*")],
        )
        if path:
            python.set(path)

    def browse_model() -> None:
        path = filedialog.askdirectory(
            parent=dialog, title="Carpeta del modelo local", mustexist=True
        )
        if path:
            model_dir.set(path)

    ttk.Button(frame, text="Examinar", command=browse_python).grid(
        row=2, column=2, padx=4
    )
    model_button = ttk.Button(frame, text="Examinar", command=browse_model)
    model_button.grid(row=3, column=2, padx=4)

    def update_fields(_event: object = None) -> None:
        selected = engine.get()
        remote = selected in {"gemini", "azure_speech"}
        for widget in (model_entry, model_button):
            widget.configure(state="disabled" if remote else "normal")
        for widget in (target_entry, key_entry):
            widget.configure(state="normal" if remote else "disabled")
        target_label.set(
            "Recurso de Azure Speech"
            if selected == "azure_speech"
            else "Modelo Gemini (nube)"
            if remote
            else "Destino de audio remoto"
        )
        restricted = remote or selected == "cohere"
        if restricted:
            preprocess.set("raw")
        if selected == "cohere":
            language.set("es")
        preprocess_select.configure(state="disabled" if restricted else "readonly")

    def change_engine(event: object) -> None:
        target.set("")
        api_key.set("")
        update_fields(event)

    engine_select.bind("<<ComboboxSelected>>", change_engine)
    update_fields()

    def persist(candidate: DesktopState) -> None:
        nonlocal saved
        try:
            store.save(candidate)
        except (ValueError, OSError):
            messagebox.showerror(
                "Audio", "No se pudo guardar la configuración cifrada.", parent=dialog
            )
            return
        saved = candidate
        dialog.destroy()

    def save() -> None:
        selected = cast(AudioEngine, engine.get())
        remote = selected in {"gemini", "azure_speech"}
        if not saved.whatsapp or not saved.whatsapp.enabled:
            messagebox.showinfo(
                "Audio", "Configura primero el receptor de WhatsApp.", parent=dialog
            )
            return
        if remote and not saved.budget.call_limits_enabled:
            messagebox.showinfo(
                "Audio",
                "Configura primero los límites diarios y mensuales de llamadas de IA.",
                parent=dialog,
            )
            return
        warning = (
            "La voz original se enviará al proveedor de transcripción sin anonimizar, "
            "aunque el modelo de pedidos sea local. Puede generar costes. "
            if remote
            else "El audio se descargará desde Meta y será transcrito localmente. "
        )
        if not messagebox.askyesno(
            "Activar audio de prueba",
            warning
            + "Usa solo mensajes ficticios hasta revisar permisos y privacidad. "
            "No se descargará ningún modelo. ¿Continuar?",
            parent=dialog,
        ):
            return
        try:
            candidate = saved.configure_audio(
                engine=selected,
                python=python.get().strip(),
                model_dir=model_dir.get().strip(),
                language=cast(Literal["es", "en", "auto"], language.get()),
                preprocess=cast(
                    Literal["raw", "standard", "denoise", "dehum"], preprocess.get()
                ),
                graph_version=graph_version.get().strip(),
                media_token=media_token.get(),
                api_model=target.get().strip() if selected == "gemini" else "",
                azure_resource=target.get().strip()
                if selected == "azure_speech"
                else "",
                api_key=api_key.get(),
                allow_remote=remote,
            )
        except ValueError:
            messagebox.showerror(
                "Audio",
                "Comprueba el runtime y los archivos del modelo, la versión Graph, "
                "los permisos y las credenciales independientes. Si cambia el destino "
                "remoto, introduce una nueva clave. No se realizará ninguna llamada de prueba.",
                parent=dialog,
            )
            return
        persist(candidate)

    def disable(forget: bool = False) -> None:
        if messagebox.askyesno(
            "Desactivar audio",
            ("Se eliminará la configuración guardada. " if forget else "")
            + "El cambio se aplicará al reiniciar. Los audios pendientes pueden "
            "requerir revisión o reactivación de la misma fuente; los datos ya "
            "transcritos no se borran. ¿Continuar?",
            parent=dialog,
        ):
            persist(saved.disable_audio(forget=forget))

    buttons = ttk.Frame(frame)
    buttons.grid(row=12, column=0, columnspan=3, sticky="ew", pady=6)
    for title, action in (
        ("Guardar y activar", save),
        ("Desactivar", disable),
        ("Olvidar", lambda: disable(forget=True)),
        ("Cancelar", dialog.destroy),
    ):
        ttk.Button(buttons, text=title, command=action).pack(side="left", padx=(0, 5))
    dialog.wait_window()
    return saved
