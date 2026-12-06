import tkinter as tk

from devices import list_wasapi_devices, save_settings, sd, load_settings


def run_gui(eng, io, init_devs=(None, None)):
    from tkinter import messagebox, ttk

    ins, outs = list_wasapi_devices()
    in_map = dict(ins)
    out_map = dict(outs)
    in_rev = {i: lab for lab, i in ins}
    out_rev = {i: lab for lab, i in outs}

    def save_current_settings():
        prev = load_settings()  # デバイス未接続のとき、保存済みの名前を消さないため
        save_settings({
            "replace_enabled": eng.replace_enabled,
            "volume": eng.volume,
            "se_volume": eng.se_volume,
            "master": eng.master,
            "input_device_name": (
                sd.query_devices(io.in_idx)["name"]
                if io.in_idx is not None else prev["input_device_name"]
            ),
            "output_device_name": (
                sd.query_devices(io.out_idx)["name"]
                if io.out_idx is not None else prev["output_device_name"]
            ),
            "language": language.get()
        })

    root = tk.Tk()
    root.title("Splatoon3Volume")
    root.geometry("420x600")
    root.resizable(False, False)

    settings = load_settings()
    language = tk.StringVar(value=settings["language"])

    translations = {
        "日本語": {
            "language": "言語",
            "replace_on": "BGM置き換え: オン",
            "replace_off": "BGM置き換え: オフ",
            "music": "音楽",
            "effects": "効果音",
            "master": "主音量",
            "input": "入力デバイス",
            "output": "出力デバイス",
            "detected": "検出",
            "replacing": "置き換え曲",
            "device_error": "デバイスを開けません",
            "device_error_detail": "元のデバイスに戻します",
            "loading": "{name} をロード中... ({n}/{total})",
            "load_failed": "読み込みに失敗しました: {err}",
            "no_device": "入力/出力デバイスが未選択です。下から選択してください",
        },
        "English": {
            "language": "Language",
            "replace_on": "Replace Music: On",
            "replace_off": "Replace Music: Off",
            "music": "Music",
            "effects": "Sound effects",
            "master": "Master volume",
            "input": "Input device",
            "output": "Output device",
            "detected": "Detected",
            "replacing": "Replacement track",
            "device_error": "Unable to open device",
            "device_error_detail": "Reverting to the previous devices.",
            "loading": "Loading {name}... ({n}/{total})",
            "load_failed": "Failed to load: {err}",
            "no_device": "No input/output device selected. Please choose one below.",
        },
    }
    language = tk.StringVar(value=load_settings()["language"])

    loading_label = tk.Label(root, anchor="w", justify="left", height=2,
                             wraplength=388, font=("", 10, "bold"))
    loading_label.pack(fill="x", padx=16, pady=(8, 0))

    lang_row = tk.Frame(root)
    lang_row.pack(fill="x", padx=16, pady=(2, 2))
    lang_label = tk.Label(lang_row, text="言語")
    lang_label.pack(side="left")
    lang_cb = ttk.Combobox(
        lang_row, textvariable=language, values=("日本語", "English"),
        state="readonly", width=12
    )
    lang_cb.pack(side="right")

    btn = tk.Button(root, font=("", 14, "bold"), height=2, width=24)
    btn.pack(pady=(10, 4))

    def refresh_btn():
        t = translations[language.get()]
        if eng.replace_enabled:
            btn.config(text=t["replace_on"], bg="#3cb371", fg="white",
                       activebackground="#3cb371")
        else:
            btn.config(text=t["replace_off"], bg="#bbbbbb", fg="black",
                       activebackground="#bbbbbb")

    def toggle():
        eng.replace_enabled = not eng.replace_enabled
        refresh_btn()
        save_current_settings()

    btn.config(command=toggle)

    slider_labels = {}
    def slider(key, attr, maxv=150):
        label = tk.Label(root)
        label.pack(anchor="w", padx=16, pady=(8, 0))
        slider_labels[key] = label

        def on_change(v):
            setattr(eng, attr, int(v) / 100)
            save_current_settings()

        sc = tk.Scale(root, from_=0, to=maxv, orient="horizontal", length=380,
                      command=on_change)
        sc.set(int(round(getattr(eng, attr) * 100)))
        sc.pack(padx=16)

    slider("master", "master", 500)
    slider("music", "volume")
    slider("effects", "se_volume")

    device_labels = {}
    def combo(key, labels, current):
        label = tk.Label(root)
        label.pack(anchor="w", padx=16, pady=(10, 0))
        device_labels[key] = label
        cb = ttk.Combobox(root, values=labels, state="readonly", width=52)
        if current is not None:
            cb.set(current)
        cb.pack(padx=16)
        return cb

    cur_in = io.in_idx if io.in_idx is not None else init_devs[0]
    cur_out = io.out_idx if io.out_idx is not None else init_devs[1]
    in_cb = combo("input", [l for l, _ in ins], in_rev.get(cur_in))
    out_cb = combo("output", [l for l, _ in outs], out_rev.get(cur_out))
    if not eng.ready:
        in_cb.config(state="disabled")
        out_cb.config(state="disabled")

    def on_device(_event=None):
        if in_cb.get() not in in_map or out_cb.get() not in out_map:
            return  # 片方が未選択のときは、両方そろうまで開始しない
        try:
            io.start(in_map[in_cb.get()], out_map[out_cb.get()])
        except Exception as e:
            t = translations[language.get()]
            messagebox.showerror(
                t["device_error"],
                f"{e}\n\n{t['device_error_detail']}"
            )
        if io.in_idx in in_rev:
            in_cb.set(in_rev[io.in_idx])
        if io.out_idx in out_rev:
            out_cb.set(out_rev[io.out_idx])
        save_current_settings()

    in_cb.bind("<<ComboboxSelected>>", on_device)
    out_cb.bind("<<ComboboxSelected>>", on_device)

    s1 = tk.Label(root, anchor="w", justify="left")
    s2 = tk.Label(root, anchor="w", justify="left")
    s1.pack(fill="x", padx=16, pady=(12, 0))
    s2.pack(fill="x", padx=16)

    def refresh_language(*_):
        t = translations[language.get()]
        lang_label.config(text=t["language"])
        for key, label in slider_labels.items():
            label.config(text=t[key])
        device_labels["input"].config(text=t["input"])
        device_labels["output"].config(text=t["output"])
        refresh_btn()
        update_status()

    def update_status():
        t = translations[language.get()]
        ld = eng.loading
        if eng.load_error:
            loading_label.config(text=t["load_failed"].format(err=eng.load_error),
                                 fg="#cc0000")
        elif ld:
            loading_label.config(
                text=t["loading"].format(name=ld[0], n=ld[1], total=ld[2]),
                fg="#1e6bd6")
        elif eng.ready and io.stream is None:
            loading_label.config(text=t["no_device"], fg="#cc7a00")
        else:
            loading_label.config(text="")
        if eng.ready and str(in_cb.cget("state")) == "disabled":
            in_cb.config(state="readonly")
            out_cb.config(state="readonly")
        s1.config(text=f'{t["detected"]}: {eng.detected_name}')
        s2.config(text=f'{t["replacing"]}: {eng.rep_name}')

    def tick():
        update_status()
        root.after(200, tick)

    lang_cb.bind("<<ComboboxSelected>>", refresh_language)
    refresh_language()
    tick()

    def on_close():
        save_current_settings()
        eng.running = False
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()
