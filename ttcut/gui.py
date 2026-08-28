from __future__ import annotations

import os
import queue
import sys
import threading

from .app import run

def launch_gui() -> int:
    """Launch the small native frontend without importing Tk for CLI users."""

    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        print("ttcut: no Linux display is available; use the terminal workflow instead.")
        return 1
    if (
        sys.platform == "darwin"
        and not os.environ.get("TTCUT_FORCE_GUI")
        and not any(os.environ.get(name) for name in ("TERM_PROGRAM", "TERM_SESSION_ID", "__CFBundleIdentifier"))
    ):
        print("ttcut: no macOS window session is available; use the terminal workflow instead.")
        return 1

    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print(
            "ttcut: the optional desktop window needs Tk. "
            "Install python3-tk (Linux) or use a Python build with Tk (macOS).",
        )
        return 1

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"ttcut: could not open a desktop window: {exc}")
        return 1

    root.title("TTcut")
    root.minsize(650, 390)
    root.geometry("760x470")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(1, weight=1)

    video = tk.StringVar()
    mode = tk.StringVar(value="highlights")
    threshold = tk.StringVar(value="5")
    pre_roll = tk.StringVar(value="2.5")
    post_roll = tk.StringVar(value="1")
    device = tk.StringVar(value="auto")
    status = tk.StringVar(value="Choose an MP4 or MOV video to begin.")
    progress_value = tk.DoubleVar(value=0)
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    running = {"value": False}

    header = ttk.Frame(root, padding=(22, 18, 22, 8))
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(0, weight=1)
    ttk.Label(header, text="TTcut", font=("TkDefaultFont", 22, "bold")).grid(
        row=0, column=0, sticky="w",
    )
    ttk.Label(
        header,
        text="Local table-tennis rally cutter for macOS and Linux",
    ).grid(row=1, column=0, sticky="w", pady=(2, 0))

    body = ttk.Frame(root, padding=(22, 8, 22, 8))
    body.grid(row=1, column=0, sticky="nsew")
    body.columnconfigure(1, weight=1)

    ttk.Label(body, text="Video").grid(row=0, column=0, sticky="w", pady=6)
    video_entry = ttk.Entry(body, textvariable=video)
    video_entry.grid(row=0, column=1, sticky="ew", padx=(14, 8), pady=6)
    choose_button = ttk.Button(body, text="Choose…")
    choose_button.grid(row=0, column=2, sticky="e", pady=6)

    ttk.Label(body, text="Mode").grid(row=1, column=0, sticky="w", pady=6)
    mode_frame = ttk.Frame(body)
    mode_frame.grid(row=1, column=1, columnspan=2, sticky="w", padx=(14, 0), pady=6)
    highlights_radio = ttk.Radiobutton(mode_frame, text="Highlights", value="highlights", variable=mode)
    highlights_radio.grid(
        row=0, column=0, padx=(0, 14), sticky="w",
    )
    all_radio = ttk.Radiobutton(mode_frame, text="All rallies", value="all", variable=mode)
    all_radio.grid(
        row=0, column=1, sticky="w",
    )

    ttk.Label(body, text="Highlight threshold").grid(row=2, column=0, sticky="w", pady=6)
    threshold_box = ttk.Combobox(
        body, textvariable=threshold, values=("3", "5", "7"), state="readonly", width=7,
    )
    threshold_box.grid(row=2, column=1, sticky="w", padx=(14, 0), pady=6)

    ttk.Label(body, text="Before / after (seconds)").grid(row=3, column=0, sticky="w", pady=6)
    padding_frame = ttk.Frame(body)
    padding_frame.grid(row=3, column=1, columnspan=2, sticky="w", padx=(14, 0), pady=6)
    pre_roll_entry = ttk.Entry(padding_frame, textvariable=pre_roll, width=8)
    pre_roll_entry.grid(row=0, column=0)
    ttk.Label(padding_frame, text="  /  ").grid(row=0, column=1)
    post_roll_entry = ttk.Entry(padding_frame, textvariable=post_roll, width=8)
    post_roll_entry.grid(row=0, column=2)

    ttk.Label(body, text="Inference device").grid(row=4, column=0, sticky="w", pady=6)
    device_box = ttk.Combobox(
        body,
        textvariable=device,
        values=("auto", "cpu", "mps", "cuda"),
        state="readonly",
        width=9,
    )
    device_box.grid(row=4, column=1, sticky="w", padx=(14, 0), pady=6)

    ttk.Separator(body).grid(row=5, column=0, columnspan=3, sticky="ew", pady=(18, 14))
    ttk.Label(
        body,
        text="No table model or account is required. The local BlurBall model tracks the full frame.",
        wraplength=650,
    ).grid(row=6, column=0, columnspan=3, sticky="w", pady=(0, 12))

    progress = ttk.Progressbar(body, variable=progress_value, maximum=100)
    progress.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(4, 4))
    ttk.Label(body, textvariable=status, wraplength=650).grid(
        row=8, column=0, columnspan=3, sticky="w", pady=(4, 8),
    )

    actions = ttk.Frame(root, padding=(22, 8, 22, 18))
    actions.grid(row=2, column=0, sticky="ew")
    actions.columnconfigure(0, weight=1)
    start_button = ttk.Button(actions, text="Analyze and export")
    start_button.grid(row=0, column=1, sticky="e")

    controls = [
        video_entry,
        choose_button,
        highlights_radio,
        all_radio,
        threshold_box,
        pre_roll_entry,
        post_roll_entry,
        device_box,
        start_button,
    ]

    def set_running(value: bool) -> None:
        running["value"] = value
        state = "disabled" if value else "normal"
        for control in controls:
            control.configure(state=state)
        if value:
            threshold_box.configure(state="disabled")
            device_box.configure(state="disabled")
        elif mode.get() == "highlights":
            threshold_box.configure(state="readonly")
            device_box.configure(state="readonly")
        else:
            threshold_box.configure(state="disabled")
            device_box.configure(state="readonly")

    def choose_video() -> None:
        selected = filedialog.askopenfilename(
            title="Choose a table-tennis video",
            filetypes=[("MP4 or MOV video", "*.mp4 *.MP4 *.mov *.MOV"), ("All files", "*")],
        )
        if selected:
            video.set(selected)
            status.set("Ready to analyze.")

    def update_threshold(*_args) -> None:
        if not running["value"]:
            threshold_box.configure(state="readonly" if mode.get() == "highlights" else "disabled")

    def start() -> None:
        if running["value"]:
            return
        if not video.get().strip():
            messagebox.showwarning("TTcut", "Choose an MP4 or MOV video first.")
            return
        try:
            before = float(pre_roll.get())
            after = float(post_roll.get())
            if before < 0 or after < 0:
                raise ValueError
            selected_threshold = int(threshold.get())
        except ValueError:
            messagebox.showwarning("TTcut", "Padding and threshold values are invalid.")
            return

        selected_video = video.get().strip()
        selected_mode = mode.get()
        selected_device = device.get()
        set_running(True)
        progress_value.set(0)
        status.set("Starting local analysis…")

        def worker() -> None:
            try:
                result = run(
                    selected_video,
                    mode=selected_mode,
                    threshold=selected_threshold,
                    pre_roll_seconds=before,
                    post_roll_seconds=after,
                    device=selected_device,
                    progress_callback=lambda stage, current, total: events.put(
                        ("progress", (stage, current, total)),
                    ),
                )
                events.put(("done", result))
            except BaseException as exc:
                events.put(("error", exc))

        threading.Thread(target=worker, name="ttcut-analysis", daemon=True).start()

    choose_button.configure(command=choose_video)
    start_button.configure(command=start)
    mode.trace_add("write", update_threshold)
    update_threshold()

    def poll() -> None:
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "progress":
                    stage, current, total = payload  # type: ignore[misc]
                    percent = (float(current) / float(total) * 100) if total else 0
                    progress_value.set(max(0, min(100, percent)))
                    status.set(f"{str(stage).replace('_', ' ').title()}…")
                elif kind == "done":
                    set_running(False)
                    result = payload
                    progress_value.set(100)
                    status.set(f"Finished: {result.output.name}")
                    messagebox.showinfo(
                        "TTcut complete",
                        f"Exported {result.segment_count} clip group(s).\n\n{result.output}",
                    )
                elif kind == "error":
                    set_running(False)
                    progress_value.set(0)
                    status.set("The run did not complete.")
                    messagebox.showerror("TTcut", str(payload))
        except queue.Empty:
            pass
        root.after(100, poll)

    def close() -> None:
        if running["value"]:
            messagebox.showwarning("TTcut", "Analysis is still running. Please wait for it to finish.")
            return
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()
    return 0
