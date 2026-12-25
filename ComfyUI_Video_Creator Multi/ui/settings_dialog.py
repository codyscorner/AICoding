from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QRadioButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from config import ConfigManager
from file_ops import browse_start
from ui.pods_dialog import MAX_SERVERS
from ui.styles import COLORS
from ui.widgets import FilterComboBox, NoScrollComboBox
from workflow_tools import list_workflows


class SettingsDialog(QDialog):
    def __init__(self, config: ConfigManager, parent=None):
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Settings")
        self.setMinimumWidth(1120)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet(parent.styleSheet() if parent else "")

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # Tabs rather than columns: the dialog is only ever as tall as its
        # tallest page, so a group can grow (the pod lists did) without
        # pushing the whole thing off a 1080p screen, and each page gets the
        # full width instead of half of it.
        tabs = QTabWidget()
        layout.addWidget(tabs)

        def page(title: str) -> QVBoxLayout:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setSpacing(12)
            lay.setContentsMargins(16, 16, 16, 16)
            tabs.addTab(w, title)
            return lay

        server_tab = page("Server")
        folders_tab = page("Folders")
        runpod_tab = page("RunPod")
        prompt_tab = page("Prompts")
        models_tab = page("Models")

        # ── ComfyUI Server ───────────────────────────────────────────────
        server_group = QGroupBox("ComfyUI Server")
        sl = QVBoxLayout(server_group)
        sl.setSpacing(10)
        mode_row = QHBoxLayout()
        self._local_radio = QRadioButton("Local")
        self._runpod_radio = QRadioButton("RunPod")
        grp = QButtonGroup(self)
        grp.addButton(self._local_radio)
        grp.addButton(self._runpod_radio)
        (self._runpod_radio if config.get("mode", "local") == "runpod" else self._local_radio).setChecked(True)
        mode_row.addWidget(self._local_radio)
        mode_row.addWidget(self._runpod_radio)
        mode_row.addStretch()
        sl.addLayout(mode_row)
        self._local_url = self._text_row(sl, "Local URL:", config.get("comfyui_url", ""), "http://127.0.0.1:8000")
        self._runpod_url = self._text_row(sl, "RunPod URL:", config.get("runpod_url", ""),
                                          "https://xxxxxx-8188.proxy.runpod.net")
        test_row = QHBoxLayout()
        test_row.addStretch()
        test_btn = QPushButton("Test connection")
        test_btn.setObjectName("secondary_btn")
        test_btn.clicked.connect(self._test_connection)
        test_row.addWidget(test_btn)
        sl.addLayout(test_row)
        self._test_status = QLabel("")
        self._test_status.setWordWrap(True)
        self._test_status.setObjectName("status_dim")
        sl.addWidget(self._test_status)
        server_tab.addWidget(server_group)

        # ── Folders ──────────────────────────────────────────────────────
        folders_group = QGroupBox("Folders")
        fl = QVBoxLayout(folders_group)
        fl.setSpacing(10)
        self._image_dir = self._folder_row(fl, "Images:", config.get("image_dir", ""),
                                           "Folder of starting images (Image → Video tab)…")
        self._workflow_dir = self._folder_row(fl, "Workflows:", config.get("workflow_dir", ""),
                                              "Folder of API-format workflow .json files (subfolders included)…")
        self._output_dir = self._folder_row(fl, "Output:", config.get("output_dir", ""),
                                            "Where finished videos are downloaded to…")
        self._loras_dir = self._folder_row(fl, "LoRAs:", config.get("loras_dir", ""),
                                           "ComfyUI models/loras folder — fills the LoRA dropdowns…")
        self._library_dir = self._folder_row(fl, "Library:", config.get("library_dir", ""),
                                             "Folder shown on the Library tab (blank = the Output folder)…")
        self._archive_dir = self._folder_row(fl, "Archive:", config.get("archive_dir", ""),
                                             "Where archived videos are moved to (watch later in Desktop Video Browser)…")
        self._per_workflow = QCheckBox("Save each workflow's videos in its own folder inside Output")
        self._per_workflow.setToolTip(
            "On: a run of Series 1/MiniMax_Foo.json saves to <Output>/Series 1/MiniMax_Foo/.\n"
            "An image then only counts as done for the workflow that made its video, so the same "
            "image stays available for other workflows.\nOff: every video goes straight into Output.")
        self._per_workflow.setChecked(bool(config.get("output_per_workflow", True)))
        fl.addWidget(self._per_workflow)
        folders_tab.addWidget(folders_group)

        # ── Staging ──────────────────────────────────────────────────────
        stage_group = QGroupBox("Folder-loader workflows (Load Image List From Dir)")
        stl = QVBoxLayout(stage_group)
        stl.setSpacing(10)
        note = QLabel("Batch-style workflows read a whole folder instead of one LoadImage node. "
                      "The selected image is staged alone into a run folder here and the loader is pointed at it.")
        note.setWordWrap(True)
        note.setObjectName("status_dim")
        stl.addWidget(note)
        self._staging_dir = self._folder_row(stl, "Local staging:", config.get("staging_dir_local", ""),
                                             "Local folder for staged images (blank = app's temp folder)…")
        self._runpod_input = self._text_row(stl, "RunPod input:", config.get("runpod_input_dir", ""),
                                            "Absolute path of ComfyUI's input folder on the pod…")
        server_tab.addWidget(stage_group)

        # ── FFmpeg ───────────────────────────────────────────────────────
        ff_group = QGroupBox("FFmpeg")
        ffl = QVBoxLayout(ff_group)
        ffl.setSpacing(10)
        self._ffmpeg = self._file_row(ffl, "FFmpeg path:", config.get("ffmpeg_path", ""),
                                      "Blank = ffmpeg.exe next to the app, then PATH…")
        ff_note = QLabel("Used for video thumbnails, last-frame extraction and appending the new clip to the source video.")
        ff_note.setWordWrap(True)
        ff_note.setObjectName("status_dim")
        ffl.addWidget(ff_note)
        folders_tab.addWidget(ff_group)

        # ── Editor ───────────────────────────────────────────────────────
        ed_group = QGroupBox("Prompt editor")
        edl = QHBoxLayout(ed_group)
        edl.addWidget(QLabel("Text size:"))
        self._font_spin = QSpinBox()
        self._font_spin.setRange(7, 20)
        self._font_spin.setValue(int(config.get("prompt_font_size", 10) or 10))
        edl.addWidget(self._font_spin)
        edl.addStretch()
        prompt_tab.addWidget(ed_group)

        # ── Blank workflow templates ─────────────────────────────────────
        blank_group = QGroupBox("New blank workflow")
        bl = QVBoxLayout(blank_group)
        bl.setSpacing(10)
        blank_note = QLabel("The ✚ New button on the Image → Video and Text → Video tabs copies the "
                            "workflow picked here under a new name, with every prompt emptied and every "
                            "LoRA switched off. The template itself is never changed.")
        blank_note.setWordWrap(True)
        blank_note.setObjectName("status_dim")
        bl.addWidget(blank_note)
        wf_rels = list_workflows(Path(config.get("workflow_dir", "") or "")) \
            if (config.get("workflow_dir", "") or "").strip() else []
        self._blank_image = self._template_row(bl, "Image → Video:", wf_rels,
                                               config.get("image_blank_template", ""))
        self._blank_text = self._template_row(bl, "Text → Video:", wf_rels,
                                              config.get("text_blank_template", ""))
        prompt_tab.addWidget(blank_group)

        # ── AI Prompt Rewriter ──────────────────────────────────────────
        import llm_providers as lp
        rw_group = QGroupBox("AI Prompt Rewriter")
        rwl = QVBoxLayout(rw_group)
        rwl.setSpacing(8)
        rw_note = QLabel("Turns a rough idea — or a Premise + Style — into a correctly-formatted MiniMax H3 "
                          "prompt. Local LM Studio keeps everything on this PC; OpenRouter, Gemini and Groq "
                          "have free models. 👁 = the model can see pictures ('Use picture').")
        rw_note.setWordWrap(True)
        rw_note.setObjectName("status_dim")
        rwl.addWidget(rw_note)

        # what is being edited, per provider: models from the config, keys from api_keys.json
        self._rw_models = {k: dict(v) for k, v in (config.get("rewriter_models") or {}).items()
                           if isinstance(v, dict)}
        self._rw_models[lp.LOCAL] = {"model": config.get("rewriter_model", "") or "",
                                     "vision": config.get("rewriter_vision_model", "") or ""}
        saved_keys = lp.load_keys()
        self._rw_keys = {pid: saved_keys.get(info["key"], "") for pid, info in lp.PROVIDERS.items() if info["key"]}
        self._rw_provider = config.get("rewriter_provider", lp.LOCAL) or lp.LOCAL
        if self._rw_provider not in lp.PROVIDERS:
            self._rw_provider = lp.LOCAL

        prov_row = QHBoxLayout()
        prov_row.addWidget(self._label("Provider:"))
        self._rewriter_provider = NoScrollComboBox()
        for pid, info in lp.PROVIDERS.items():
            self._rewriter_provider.addItem(info["label"], pid)
        prov_row.addWidget(self._rewriter_provider, stretch=1)
        rwl.addLayout(prov_row)
        self._rewriter_hint = QLabel("")
        self._rewriter_hint.setWordWrap(True)
        self._rewriter_hint.setObjectName("status_dim")
        rwl.addWidget(self._rewriter_hint)

        self._rw_url_row = QWidget()
        ur = QHBoxLayout(self._rw_url_row)
        ur.setContentsMargins(0, 0, 0, 0)
        ur.addWidget(self._label("LM Studio URL:"))
        self._rewriter_url = QLineEdit(config.get("rewriter_base_url", "") or "")
        self._rewriter_url.setPlaceholderText("http://127.0.0.1:1234/v1")
        ur.addWidget(self._rewriter_url, stretch=1)
        rwl.addWidget(self._rw_url_row)

        self._rw_key_row = QWidget()
        kr = QHBoxLayout(self._rw_key_row)
        kr.setContentsMargins(0, 0, 0, 0)
        kr.addWidget(self._label("API key:"))
        self._rewriter_key = QLineEdit()
        self._rewriter_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._rewriter_key.setPlaceholderText("Paste the key — saved in api_keys.json next to the app, never in the settings file")
        kr.addWidget(self._rewriter_key, stretch=1)
        copy_keys = QPushButton("Copy Keys from Other Apps")
        copy_keys.setObjectName("secondary_btn")
        copy_keys.setToolTip("Take the OpenRouter / Gemini / Groq / Anthropic keys already saved in "
                             "Prompt Enhancer and Style Randomizer (only fills keys that are blank here)")
        copy_keys.clicked.connect(self._copy_sibling_keys)
        kr.addWidget(copy_keys)
        rwl.addWidget(self._rw_key_row)

        model_row = QHBoxLayout()
        model_row.addWidget(self._label("Model:"))
        self._rewriter_model = FilterComboBox(strict=False, placeholder="Type any part of a model name to filter…")
        self._rewriter_model.setToolTip("Used for text-only requests (and for pictures too when "
                                        "Vision model is blank). Type to filter, or type any model id.")
        model_row.addWidget(self._rewriter_model, stretch=1)
        self._rw_free_only = QCheckBox("Free models only")
        self._rw_free_only.setChecked(bool(config.get("openrouter_free_only", False)))
        self._rw_free_only.setToolTip("List only OpenRouter's :free models (no credit used, but rate limited)")
        self._rw_free_only.toggled.connect(lambda _v: self._fetch_rewriter_models())
        model_row.addWidget(self._rw_free_only)
        fetch_btn = QPushButton("Fetch Models")
        fetch_btn.setObjectName("secondary_btn")
        fetch_btn.clicked.connect(self._fetch_rewriter_models)
        model_row.addWidget(fetch_btn)
        rwl.addLayout(model_row)
        vis_row = QHBoxLayout()
        vis_row.addWidget(self._label("Vision model:"))
        self._rewriter_vision = FilterComboBox(strict=False, placeholder="(blank = use the Model above)")
        self._rewriter_vision.setToolTip(
            "Used instead of the Model above whenever 'Use picture' sends the selected image "
            "along — it has to be able to see pictures (👁 in the list after Fetch Models). "
            "Leave blank if the Model above can already see images.")
        vis_row.addWidget(self._rewriter_vision, stretch=1)
        rwl.addLayout(vis_row)
        self._rewriter_cost = QLabel("")
        self._rewriter_cost.setWordWrap(True)
        self._rewriter_cost.setObjectName("status_dim")
        rwl.addWidget(self._rewriter_cost)
        self._rewriter_model.currentTextChanged.connect(lambda _t: self._update_rw_cost())
        self._rewriter_vision.currentTextChanged.connect(lambda _t: self._update_rw_cost())
        self._rewriter_status = QLabel("")
        self._rewriter_status.setWordWrap(True)
        self._rewriter_status.setObjectName("status_dim")
        rwl.addWidget(self._rewriter_status)
        self._rewriter_provider.setCurrentIndex(self._rewriter_provider.findData(self._rw_provider))
        self._show_rw_provider(self._rw_provider)
        self._rewriter_provider.currentIndexChanged.connect(self._on_rw_provider_changed)
        prompt_tab.addWidget(rw_group)

        # ── RunPod pod control ───────────────────────────────────────────
        pod_group = QGroupBox("RunPod pod control")
        pl = QVBoxLayout(pod_group)
        pl.setSpacing(10)

        # Account balance, fetched with the pod list. Account-wide: the
        # rate is every pod and volume on the account, not just ours.
        self._balance_lbl = QLabel("")
        self._balance_lbl.setObjectName("subtitle")
        self._balance_lbl.setToolTip(
            "Your RunPod account balance and what the whole account is spending right now\n"
            "(every running pod plus storage). Hours left = balance / that rate.\n"
            "Refreshes with the pod list.")
        pl.addWidget(self._balance_lbl)

        # GPU priority sorts the pod list by card when it is changed, and
        # places new or rebuilt pods; it never locks the pod list into groups.
        pl.addWidget(self._caption("GPU priority — moving a card here sorts the pod "
                                   "list below by card:"))
        gpu_row = QHBoxLayout()
        self._gpu_list = QListWidget()
        self._gpu_list.setFixedHeight(72)
        self._gpu_list.setToolTip("Card models on your account, best first.\n"
                                  "Moving a card re-sorts the pod list by card; after that\n"
                                  "you can still move any pod anywhere with its own ▲▼.\n"
                                  "New or rebuilt pods join the pods with the same card.")
        self._gpu_list.model().rowsMoved.connect(lambda *_: self._sort_pods_by_gpu())
        gpu_row.addWidget(self._gpu_list, stretch=1)
        gpu_btns = QVBoxLayout()
        gpu_btns.setSpacing(2)
        for text, slot in (("▲", lambda: self._move_gpu(-1)), ("▼", lambda: self._move_gpu(1))):
            b = QPushButton(text)
            b.setObjectName("small_btn")
            b.setFixedWidth(40)
            b.clicked.connect(slot)
            gpu_btns.addWidget(b)
        gpu_btns.addStretch()
        gpu_row.addLayout(gpu_btns)
        pl.addLayout(gpu_row)

        pl.addWidget(self._caption("Pod order — the chain works down this list:"))
        list_row = QHBoxLayout()
        self._pod_list = QListWidget()
        # Fixed, not minimum: QListWidget asks for 256px by default, which
        # over-commits the column and makes Qt overlap the rows below it.
        self._pod_list.setFixedHeight(196)
        self._pod_list.setToolTip("The real chain order: pods are tried top to bottom.\n"
                                  "▲▼ moves a pod anywhere in the list.\n"
                                  "Several are started at once, up to Max servers.\n"
                                  "Existing pods only — never created or terminated.\n"
                                  "Double-click a pod to point the RunPod URL at it.")
        self._pod_list.itemDoubleClicked.connect(self._use_pod)
        list_row.addWidget(self._pod_list, stretch=1)
        btn_col = QVBoxLayout()
        btn_col.setSpacing(2)
        for text, slot in (("▲", lambda: self._move_pod(-1)), ("▼", lambda: self._move_pod(1))):
            b = QPushButton(text)
            b.setObjectName("small_btn")
            b.setFixedWidth(40)
            b.clicked.connect(slot)
            btn_col.addWidget(b)
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setObjectName("small_btn")
        refresh_btn.setToolTip("Fetch the pod list from RunPod")
        refresh_btn.clicked.connect(self._refresh_pods)
        btn_col.addWidget(refresh_btn)
        btn_col.addStretch()
        list_row.addLayout(btn_col)
        pl.addLayout(list_row)

        limit_row = QHBoxLayout()
        limit_row.addWidget(self._label("Spend limit:"))
        self._spend_limit = QDoubleSpinBox()
        self._spend_limit.setRange(0.0, 10000.0)
        self._spend_limit.setDecimals(2)
        self._spend_limit.setPrefix("$ ")
        self._spend_limit.setSpecialValueText("off")
        self._spend_limit.setValue(float(config.get("runpod_spend_limit", 0) or 0))
        limit_row.addWidget(self._spend_limit)
        limit_row.addWidget(QLabel("per pod,"))
        self._total_limit = QDoubleSpinBox()
        self._total_limit.setRange(0.0, 10000.0)
        self._total_limit.setDecimals(2)
        self._total_limit.setPrefix("$ ")
        self._total_limit.setSpecialValueText("off")
        self._total_limit.setValue(float(config.get("runpod_total_limit", 0) or 0))
        self._total_limit.setToolTip(
            "What all pods together may cost while the app is open; 0 = off.\n"
            "At the limit no new runs start, and each pod stops after the video it is on.\n"
            "Unticked pods count too, but aren't stopped.\n"
            "Compute only, and it can only act while the app is running.")
        limit_row.addWidget(self._total_limit)
        limit_row.addWidget(QLabel("all pods — 0 = off"))
        limit_row.addStretch()
        pl.addLayout(limit_row)

        idle_row = QHBoxLayout()
        idle_row.addWidget(self._label("Max servers:"))
        self._max_servers = QSpinBox()
        self._max_servers.setRange(1, MAX_SERVERS)
        self._max_servers.setValue(int(config.get("runpod_max_servers", 2) or 1))
        self._max_servers.setToolTip(
            "How many pods to use at once, each time the app opens. If fewer are available\n"
            "it runs on the ones it gets. For one session, change it in the main window or in\n"
            "the window that offers to start the pods: that doesn't change this number.")
        idle_row.addWidget(self._max_servers)
        idle_row.addWidget(QLabel("when the app opens"))
        idle_row.addSpacing(18)
        idle_row.addWidget(QLabel("Idle stop:"))
        self._idle_stop = QSpinBox()
        self._idle_stop.setRange(0, 600)
        self._idle_stop.setSingleStep(10)
        self._idle_stop.setSuffix(" min")
        self._idle_stop.setSpecialValueText("off")
        self._idle_stop.setValue(int(config.get("runpod_idle_stop_min", 0) or 0))
        self._idle_stop.setToolTip(
            "A pod that has run out of work is stopped after this long, even while other pods "
            "are still busy.\n"
            "A new run cancels the countdown. Unticked pods are never stopped. "
            "Only works while the app is running.")
        idle_row.addWidget(self._idle_stop)
        idle_row.addWidget(QLabel("without work — 0 = off"))
        idle_row.addStretch()
        pl.addLayout(idle_row)

        # As a tooltip rather than a label: the right column is full at 1080p,
        # and a wrapped note here pushes the group past its allocation.
        self._spend_limit.setToolTip(
            "What one pod may cost each time it is started; it then stops after the video it is on.\n"
            "Compute only — storage bills separately.\n"
            "A safety net, not a hard cap: it can only act while the app is running, "
            "so a crash or reboot leaves the pod up.")

        retry_row = QHBoxLayout()
        retry_row.addWidget(self._label("Keep trying:"))
        self._retry_interval = QSpinBox()
        self._retry_interval.setRange(1, 120)
        self._retry_interval.setSuffix(" min")
        self._retry_interval.setValue(int(config.get("runpod_retry_interval_min", 10) or 10))
        retry_row.addWidget(self._retry_interval)
        retry_row.addWidget(QLabel("for"))
        self._retry_window = QSpinBox()
        self._retry_window.setRange(5, 1440)
        self._retry_window.setSuffix(" min")
        self._retry_window.setSingleStep(15)
        self._retry_window.setValue(int(config.get("runpod_retry_window_min", 120) or 120))
        self._retry_window.setToolTip("Give up after this long and stop looking")
        retry_row.addWidget(self._retry_window)
        self._retry_interval.setToolTip("No pod at all could be started: how often to try again, if you pick Keep Trying")
        retry_row.addSpacing(18)
        retry_row.addWidget(QLabel("Look for missing pods every:"))
        self._fill_interval = QSpinBox()
        self._fill_interval.setRange(0, 120)
        self._fill_interval.setSuffix(" min")
        self._fill_interval.setSpecialValueText("off")
        self._fill_interval.setValue(int(config.get("runpod_fill_interval_min", 2) or 0))
        self._fill_interval.setToolTip(
            "Some pods are up, but fewer than Max servers: how often to look for the rest.\n"
            "Only while videos are waiting in the queue. A pod it finds starts, and bills, without asking.\n"
            "Unticked pods keep their place, and a pod you stop, or that a spend limit stops, isn't replaced.\n"
            "0 = off: only Add Pods looks for more.")
        retry_row.addWidget(self._fill_interval)
        retry_row.addWidget(QLabel("0 = off"))
        retry_row.addStretch()
        pl.addLayout(retry_row)

        import alerts
        self._alert_sound = self._file_row(
            pl, "Alert sound:", config.get("alert_sound_path", ""),
            "Played when a pod is found, when giving up, and when a queue of 2+ runs finishes (.wav plays inline)…",
            caption="Select an alert sound", filt=alerts.WAV_FILTER)
        sound_row = QHBoxLayout()
        self._alert_enabled = QCheckBox("Play alert sound")
        self._alert_enabled.setChecked(bool(config.get("alert_sound_enabled", True)))
        sound_row.addWidget(self._alert_enabled)
        test_sound = QPushButton("Test")
        test_sound.setObjectName("small_btn")
        test_sound.setFixedWidth(60)
        test_sound.clicked.connect(self._test_sound)
        sound_row.addWidget(test_sound)
        sound_row.addStretch()
        pl.addLayout(sound_row)

        self._pod_prompt = QCheckBox("Ask on launch")
        self._pod_prompt.setToolTip("Offer to start pods each time the app opens")
        self._pod_prompt.setChecked(bool(config.get("runpod_auto_prompt", True)))
        self._pod_autostop = QCheckBox("Ask to stop pods on exit")
        self._pod_autostop.setToolTip("When quitting with pods connected, ask which ones to stop and which to leave running")
        self._pod_autostop.setChecked(bool(config.get("runpod_auto_stop_on_exit", True)))
        checks = QHBoxLayout()
        checks.addWidget(self._pod_prompt)
        checks.addWidget(self._pod_autostop)
        checks.addStretch()
        pl.addLayout(checks)

        pod_test_row = QHBoxLayout()
        pod_test_row.addStretch()
        pod_test_btn = QPushButton("Test API key")
        pod_test_btn.setObjectName("secondary_btn")
        pod_test_btn.clicked.connect(self._test_runpod_api)
        pod_test_row.addWidget(pod_test_btn)
        pl.addLayout(pod_test_row)
        self._pod_status = QLabel("")
        self._pod_status.setWordWrap(True)
        self._pod_status.setObjectName("status_dim")
        pl.addWidget(self._pod_status)
        runpod_tab.addWidget(pod_group)
        self._load_pod_order()

        # ── Model check & sync (RunPod volume via S3) ─────────────────────
        import model_sync as ms
        sync_group = QGroupBox("Model check && sync — RunPod volume via S3")
        syl = QVBoxLayout(sync_group)
        syl.setSpacing(10)
        syl.addWidget(self._caption(
            "Before a RunPod run, every model file the workflow names (checkpoints, diffusion models, "
            "VAEs, text encoders, CLIP vision, upscalers, LoRAs) is looked for in the local models folder "
            "and on the pod's volume. Files the pod lacks are uploaded from here before the run starts "
            "(and, if the box below is ticked, files only on the pod are downloaded to this PC). "
            "Same S3 access as the S3 Browser app and the Chain Automator."))
        self._sync_enabled = QCheckBox("Check and sync models before each RunPod run")
        self._sync_enabled.setChecked(bool(config.get(ms.CFG_MODEL_CHECK, True)))
        syl.addWidget(self._sync_enabled)
        self._sync_download = QCheckBox("Always download pod-only models to this PC without asking "
                                        "(off: you are asked each time — the pod run works either way)")
        self._sync_download.setChecked(bool(config.get(ms.CFG_DOWNLOAD, False)))
        syl.addWidget(self._sync_download)
        self._models_dir = self._folder_row(syl, "Models folder:", config.get(ms.CFG_MODELS_DIR, ""),
                                            "ComfyUI/models root — blank = the parent of the LoRAs folder…")
        self._s3_profile = self._text_row(syl, "AWS profile:", config.get(ms.CFG_S3_PROFILE, "runpod-s3"),
                                          "Profile in %USERPROFILE%\\.aws\\credentials holding the RunPod S3 keys (e.g. runpod-s3)…")
        self._s3_endpoint = self._text_row(syl, "Endpoint URL:", config.get(ms.CFG_S3_ENDPOINT, ""),
                                           "https://s3api-<datacenter>.runpod.io")
        self._s3_region = self._text_row(syl, "Region:", config.get(ms.CFG_S3_REGION, ""),
                                         "RunPod datacenter id (e.g. us-ks-2)")
        self._s3_bucket = self._text_row(syl, "Bucket:", config.get(ms.CFG_S3_BUCKET, ""),
                                         "Network volume id (e.g. pjez3nxwp9)")
        self._s3_prefix = self._text_row(syl, "Models prefix:", config.get(ms.CFG_S3_MODELS_PREFIX, ""),
                                         "Path of ComfyUI's models folder inside the bucket (e.g. runpod-slim/ComfyUI/models/)")
        s3_btn_row = QHBoxLayout()
        s3_btn_row.addStretch()
        s3_import = QPushButton("Import from S3 Browser config…")
        s3_import.setObjectName("secondary_btn")
        s3_import.setToolTip("Copy profile / endpoint / region / bucket from the S3 Browser app's config.json")
        s3_import.clicked.connect(self._import_s3_browser)
        s3_btn_row.addWidget(s3_import)
        s3_test = QPushButton("Test connection")
        s3_test.setObjectName("secondary_btn")
        s3_test.clicked.connect(self._test_s3)
        s3_btn_row.addWidget(s3_test)
        syl.addLayout(s3_btn_row)
        self._s3_status = QLabel("")
        self._s3_status.setWordWrap(True)
        self._s3_status.setObjectName("status_dim")
        syl.addWidget(self._s3_status)
        models_tab.addWidget(sync_group)

        # ── Pod volume cleanup (delete results after download) ────────────
        import remote_cleanup as rc
        clean_group = QGroupBox("Pod volume cleanup — results")
        cll = QVBoxLayout(clean_group)
        cll.setSpacing(10)
        cll.addWidget(self._caption(
            "ComfyUI keeps every finished video in its output folder on the pod's volume, which is billed "
            "per GB. With this ticked, each RunPod result is deleted from the volume (through the S3 "
            "connection above) right after it has been downloaded — and only if the downloaded file's "
            "size matches the one on the volume. A failed cleanup never fails the run."))
        self._delete_after = QCheckBox("Delete results from the pod volume after they are downloaded")
        self._delete_after.setChecked(bool(config.get(rc.CFG_DELETE_AFTER, False)))
        cll.addWidget(self._delete_after)
        self._output_prefix = self._text_row(
            cll, "Output prefix:", config.get(rc.CFG_OUTPUT_PREFIX, rc.DEFAULT_OUTPUT_PREFIX),
            "Path of ComfyUI's output folder inside the bucket (e.g. runpod-slim/ComfyUI/output/)")
        models_tab.addWidget(clean_group)

        # ── Pod folder cleanup (bulk, on demand) ─────────────────────────
        folders_group = QGroupBox("Pod volume cleanup — this app's folders")
        fcl = QVBoxLayout(folders_group)
        fcl.setSpacing(10)
        fcl.addWidget(self._caption(
            f"Everything this app puts on the volume lives in two folders: <Output prefix>{rc.APP_FOLDER}/ "
            "(results — including the first-frame .png and -audio intermediates the per-run delete above "
            f"never sees) and <Input prefix>{rc.APP_FOLDER}/ (the source images and videos uploaded for each "
            "run). Clean up lists both, shows what it found, and only deletes after you confirm. Other apps' "
            "folders in the bucket are never touched, and nothing on this PC is affected."))
        self._input_prefix = self._text_row(
            fcl, "Input prefix:", config.get(rc.CFG_INPUT_PREFIX, rc.DEFAULT_INPUT_PREFIX),
            "Path of ComfyUI's input folder inside the bucket (e.g. runpod-slim/ComfyUI/input/)")
        fc_row = QHBoxLayout()
        fc_row.addStretch()
        self._cleanup_cancel = QPushButton("Cancel")
        self._cleanup_cancel.setObjectName("secondary_btn")
        self._cleanup_cancel.setVisible(False)
        self._cleanup_cancel.clicked.connect(self._cancel_folder_cleanup)
        fc_row.addWidget(self._cleanup_cancel)
        self._cleanup_btn = QPushButton("🧹 Clean up pod folders…")
        self._cleanup_btn.setObjectName("secondary_btn")
        self._cleanup_btn.setToolTip("Scan this app's two folders on the pod volume and delete everything in them after confirmation")
        self._cleanup_btn.clicked.connect(self._start_folder_cleanup)
        fc_row.addWidget(self._cleanup_btn)
        fcl.addLayout(fc_row)
        self._cleanup_status = QLabel("")
        self._cleanup_status.setWordWrap(True)
        self._cleanup_status.setObjectName("status_dim")
        fcl.addWidget(self._cleanup_status)
        models_tab.addWidget(folders_group)
        self._cleanup_worker = None

        for lay in (server_tab, folders_tab, runpod_tab, prompt_tab, models_tab):
            lay.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------ #

    def _label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFixedWidth(110)
        return lbl

    def _caption(self, text: str) -> QLabel:
        """Full-width heading above a list — unlike _label, which pins itself
        to 110px to keep the form's label column aligned."""
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setObjectName("status_dim")
        return lbl

    def _text_row(self, parent, label, value, placeholder) -> QLineEdit:
        row = QHBoxLayout()
        row.addWidget(self._label(label))
        edit = QLineEdit(value or "")
        edit.setPlaceholderText(placeholder)
        row.addWidget(edit, stretch=1)
        parent.addLayout(row)
        return edit

    def _template_row(self, parent, label, rels: list[str], current: str) -> NoScrollComboBox:
        row = QHBoxLayout()
        row.addWidget(self._label(label))
        combo = NoScrollComboBox()
        combo.addItem("No template selected — please select a workflow (JSON) file for ✚ New", "")
        for rel in rels:
            combo.addItem(rel, rel)
        if current and combo.findData(current) < 0:
            combo.addItem(f"{current}  (missing)", current)
        combo.setCurrentIndex(max(combo.findData(current or ""), 0))
        row.addWidget(combo, stretch=1)
        parent.addLayout(row)
        return combo

    def _folder_row(self, parent, label, value, placeholder) -> QLineEdit:
        row = QHBoxLayout()
        row.addWidget(self._label(label))
        edit = QLineEdit(value or "")
        edit.setPlaceholderText(placeholder)
        btn = QPushButton("Browse")
        btn.setObjectName("small_btn")
        btn.clicked.connect(lambda: self._browse_folder(edit))
        row.addWidget(edit, stretch=1)
        row.addWidget(btn)
        parent.addLayout(row)
        return edit

    def _file_row(self, parent, label, value, placeholder,
                  caption: str = "Select ffmpeg.exe",
                  filt: str = "Executables (*.exe);;All Files (*)") -> QLineEdit:
        row = QHBoxLayout()
        row.addWidget(self._label(label))
        edit = QLineEdit(value or "")
        edit.setPlaceholderText(placeholder)
        btn = QPushButton("Browse")
        btn.setObjectName("small_btn")
        btn.clicked.connect(lambda: self._browse_file(edit, caption, filt))
        row.addWidget(edit, stretch=1)
        row.addWidget(btn)
        parent.addLayout(row)
        return edit

    def _browse_folder(self, edit: QLineEdit):
        folder = QFileDialog.getExistingDirectory(self, "Select Folder", browse_start(edit.text().strip()))
        if folder:
            edit.setText(folder)

    def _browse_file(self, edit: QLineEdit, caption: str = "Select ffmpeg.exe",
                     filt: str = "Executables (*.exe);;All Files (*)"):
        current = edit.text().strip()
        path, _ = QFileDialog.getOpenFileName(self, caption, current or str(Path.home()), filt)
        if path:
            edit.setText(path)

    # ── AI Prompt Rewriter: provider switching ──────────────────────────
    VISION_MARK = "  👁"
    PRICE_SEP = "  · "

    @staticmethod
    def _model_id(text: str) -> str:
        # list entries read "<id>  👁  · <price>"; model ids never hold two spaces
        return (text or "").split("  ")[0].strip()

    def _update_rw_cost(self):
        """OpenRouter only: what one prompt costs with the chosen models."""
        import llm_providers as lp
        if self._rw_provider != "openrouter":
            self._rewriter_cost.setText("")
            return
        text_id = self._model_id(self._rewriter_model.currentText())
        vis_id = self._model_id(self._rewriter_vision.currentText()) or text_id
        parts = []
        for label, mid, img in (("text only", text_id, False), ("with the picture", vis_id, True)):
            cost = lp.estimate_cost(mid, img) if mid else None
            if cost is not None:
                parts.append(f"{label} ≈ {'free' if cost == 0 else f'${cost:.4f}'}")
        self._rewriter_cost.setText(
            ("Cost per prompt: " + ",  ".join(parts) + "  (estimate; the H3 guide makes each request ~5-6k tokens)")
            if parts else "Fetch Models to see prices.")

    def _stash_rw_provider(self):
        """Keep what is on screen for the provider being left."""
        pid = self._rw_provider
        self._rw_models[pid] = {"model": self._model_id(self._rewriter_model.currentText()),
                                "vision": self._model_id(self._rewriter_vision.currentText())}
        if pid in self._rw_keys:
            self._rw_keys[pid] = self._rewriter_key.text().strip()

    def _show_rw_provider(self, pid: str):
        import llm_providers as lp
        self._rw_provider = pid
        info = lp.PROVIDERS[pid]
        self._rewriter_hint.setText(info["hint"])
        self._rw_url_row.setVisible(pid == lp.LOCAL)
        self._rw_key_row.setVisible(pid != lp.LOCAL)
        self._rw_free_only.setVisible(pid == "openrouter")
        self._rewriter_key.setText(self._rw_keys.get(pid, ""))
        pair = self._rw_models.get(pid) or {}
        for combo, val in ((self._rewriter_model, pair.get("model", "")),
                           (self._rewriter_vision, pair.get("vision", ""))):
            combo.clear()
            if combo is self._rewriter_vision:
                combo.addItem("")
            if val:
                combo.addItem(val)
            combo.setCurrentText(val)
        self._rewriter_status.setText("")
        self._update_rw_cost()

    def _on_rw_provider_changed(self, _idx: int):
        self._stash_rw_provider()
        self._show_rw_provider(self._rewriter_provider.currentData())

    def _copy_sibling_keys(self):
        import llm_providers as lp
        self._stash_rw_provider()
        found, sources = lp.keys_from_siblings()
        filled, dead = [], []
        for pid, info in lp.PROVIDERS.items():
            v = found.get(info["key"], "")
            if not v or self._rw_keys.get(pid):
                continue
            if pid == "openrouter":            # the one we can check for free: is it still a live key?
                try:
                    lp.openrouter_credits(v)
                except lp.LLMError:
                    dead.append(info["label"])
                    continue
            self._rw_keys[pid] = v
            filled.append(info["label"])
        self._rewriter_key.setText(self._rw_keys.get(self._rw_provider, ""))
        lines = []
        if filled:
            lines.append(f"Copied {', '.join(filled)} from {', '.join(sources)} — saved when you press Save.")
        if dead:
            lines.append(f"Skipped the {', '.join(dead)} key in the other apps: it is no longer valid "
                         "(rejected by the provider). Paste your current key instead.")
        if not lines:
            lines.append("No new keys found in Prompt Enhancer or Style Randomizer.")
        self._rewriter_status.setText("\n".join(lines))
        self._rewriter_status.setStyleSheet(
            f"color: {COLORS['success'] if filled and not dead else COLORS['error'] if dead else COLORS['fg_secondary']};")

    def _fetch_rewriter_models(self):
        import llm_providers as lp
        pid = self._rw_provider
        url = self._rewriter_url.text().strip()
        if pid == lp.LOCAL and not url:
            self._rewriter_status.setText("Enter the LM Studio URL first.")
            return
        self._rewriter_status.setText(f"Fetching models from {lp.PROVIDERS[pid]['label']} …")
        self._rewriter_status.setStyleSheet("")
        self._rewriter_status.repaint()
        try:
            models = lp.list_models(pid, api_key=self._rewriter_key.text().strip(), base_url=url,
                                    free_only=self._rw_free_only.isChecked())
        except lp.LLMError as e:
            self._rewriter_status.setText(str(e))
            self._rewriter_status.setStyleSheet(f"color: {COLORS['error']};")
            return
        if not models:
            self._rewriter_status.setText("The provider returned no models.")
            return

        def shown(mid, vision):
            price = lp.price_text(mid)
            return mid + (self.VISION_MARK if vision else "") + (self.PRICE_SEP + price if price else "")

        def refill(combo, items, blank):
            current = self._model_id(combo.currentText())
            combo.clear()
            if blank:
                combo.addItem("")
            for mid, label, vision in items:
                combo.addItem(shown(mid, vision))
                combo.setItemData(combo.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
            match = next((shown(m, v) for m, _l, v in items if m == current), current)
            combo.setCurrentText(match)

        refill(self._rewriter_model, models, False)
        seeing = [m for m in models if m[2] is not False]
        refill(self._rewriter_vision, seeing, True)
        n_vis = sum(1 for m in models if m[2])
        msg = f"Found {len(models)} model(s)" + (f", {n_vis} can see pictures (👁)." if n_vis else ".")
        key = self._rewriter_key.text().strip()
        if pid == "openrouter" and key:
            try:
                bought, used = lp.openrouter_credits(key)
                msg += f"   Credit left: ${bought - used:.2f} (of ${bought:.2f} bought)."
            except lp.LLMError as e:
                msg += f"   (Couldn't read the credit: {e})"
        self._rewriter_status.setText(msg)
        self._rewriter_status.setStyleSheet(f"color: {COLORS['success']};")
        self._update_rw_cost()

    # ── Model check & sync ──────────────────────────────────────────────

    def _s3_config_from_fields(self) -> dict:
        import model_sync as ms
        return {
            ms.CFG_S3_PROFILE: self._s3_profile.text().strip(),
            ms.CFG_S3_ENDPOINT: self._s3_endpoint.text().strip(),
            ms.CFG_S3_REGION: self._s3_region.text().strip(),
            ms.CFG_S3_BUCKET: self._s3_bucket.text().strip(),
            ms.CFG_S3_MODELS_PREFIX: self._s3_prefix.text().strip() or ms.S3_DEFAULTS[ms.CFG_S3_MODELS_PREFIX],
        }

    def _import_s3_browser(self):
        import model_sync as ms
        start = Path(r"P:/Apps/VibeCoded/S3 Browser/config.json")
        path, _ = QFileDialog.getOpenFileName(
            self, "Select the S3 Browser config.json",
            str(start if start.exists() else Path.home()), "JSON (*.json);;All Files (*)")
        if not path:
            return
        try:
            values = ms.import_s3_browser_config(path)
        except Exception as e:  # noqa: BLE001
            self._s3_status.setText(f"Could not read {path}: {e}")
            self._s3_status.setStyleSheet(f"color: {COLORS['error']};")
            return
        self._s3_profile.setText(values.get(ms.CFG_S3_PROFILE, self._s3_profile.text()))
        self._s3_endpoint.setText(values.get(ms.CFG_S3_ENDPOINT, self._s3_endpoint.text()))
        self._s3_region.setText(values.get(ms.CFG_S3_REGION, self._s3_region.text()))
        self._s3_bucket.setText(values.get(ms.CFG_S3_BUCKET, self._s3_bucket.text()))
        self._s3_status.setText(f"Imported {len(values)} value(s) from {Path(path).name}. Press Test connection to verify.")
        self._s3_status.setStyleSheet(f"color: {COLORS['fg_dim']};")

    def _test_s3(self):
        import model_sync as ms
        self._s3_status.setText("Connecting…")
        self._s3_status.setStyleSheet(f"color: {COLORS['fg_dim']};")
        self._s3_status.repaint()
        try:
            store = ms.S3ModelStore(self._s3_config_from_fields())
            store.test_connection()
            folders = store.list_folders()
            local = ms.local_models_dir({**self._config.get_all(), ms.CFG_MODELS_DIR: self._models_dir.text().strip()})
            self._s3_status.setText(
                f"OK — {len(folders)} model folder(s) under {store.prefix}: {', '.join(folders[:12])}"
                f"{'…' if len(folders) > 12 else ''}\nLocal models folder: {local or '(not set — set the LoRAs or Models folder)'}")
            self._s3_status.setStyleSheet(f"color: {COLORS['success']};")
        except ImportError:
            self._s3_status.setText("boto3 is not installed in the Python running this app — use the built EXE or the repo .venv")
            self._s3_status.setStyleSheet(f"color: {COLORS['error']};")
        except Exception as e:  # noqa: BLE001
            self._s3_status.setText(f"Failed: {type(e).__name__}: {e}")
            self._s3_status.setStyleSheet(f"color: {COLORS['error']};")

    # ── RunPod pod control ───────────────────────────────────────────────

    # The two saved preferences, read back out of the widgets.
    def _current_gpu_order(self) -> list[str]:
        return [self._gpu_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self._gpu_list.count())]

    def _current_pod_order(self) -> list[str]:
        return [self._pod_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self._pod_list.count())]

    def _load_pod_order(self):
        """Seed both lists from the config, then fetch the real pods.

        Until the fetch lands the pod list can only show bare ids, which say
        nothing about which card a row is — so the fetch is fired immediately
        rather than waiting for someone to press Refresh. It runs on a thread:
        opening Settings must not block on RunPod being reachable.
        """
        self._pods = {}
        self._list_worker = None

        self._gpu_list.clear()
        for gid in (self._config.get("runpod_gpu_order", []) or []):
            item = QListWidgetItem(gid)
            item.setData(Qt.ItemDataRole.UserRole, gid)
            self._gpu_list.addItem(item)

        self._pod_list.clear()
        for pod_id in (self._config.get("runpod_pod_order", []) or []):
            item = QListWidgetItem(pod_id)
            item.setData(Qt.ItemDataRole.UserRole, pod_id)
            self._pod_list.addItem(item)

        import runpod_api
        if runpod_api.have_key():
            self._refresh_pods()
        else:
            self._pod_status.setText(
                f"No API key — add one to {runpod_api.KEY_FILE_NAME} next to the app "
                f"to see pod names and GPUs.")
            self._pod_status.setStyleSheet(f"color: {COLORS['fg_dim']};")

    def _set_pods(self, pods: list[dict]):
        """Adopt a freshly fetched pod list into both widgets."""
        import runpod_api
        self._pods = {p.get("id"): p for p in pods if p.get("id")}

        # GPU models: saved ranking first, then anything new in account order.
        ranked = [g for g in self._current_gpu_order()
                  if any(runpod_api.gpu_id(p) == g for p in pods)]
        counts = dict(runpod_api.gpu_types(pods))
        for gid, _n in runpod_api.gpu_types(pods):
            if gid not in ranked:
                ranked.append(gid)

        self._gpu_list.clear()
        for gid in ranked:
            n = counts.get(gid, 0)
            item = QListWidgetItem(f"{gid}  —  {n} pod{'s' if n != 1 else ''}")
            item.setData(Qt.ItemDataRole.UserRole, gid)
            self._gpu_list.addItem(item)

        self._rebuild_pod_list()

    def _rebuild_pod_list(self, select_id: str | None = None):
        """Redraw the pod list as the order the chain will actually use.

        The list is the preview: resolve_order runs here exactly as
        wake_first_available runs it, so what you see is what runs.
        """
        if not self._pods:
            return
        import runpod_api
        order = runpod_api.resolve_order(list(self._pods.values()),
                                         self._current_pod_order(),
                                         self._current_gpu_order())
        self._pod_list.clear()
        for n, pid in enumerate(order, 1):
            pod = self._pods[pid]
            item = QListWidgetItem(f"{n}.  {runpod_api.describe(pod)}")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            item.setData(Qt.ItemDataRole.UserRole + 1, runpod_api.gpu_id(pod))
            self._pod_list.addItem(item)
        if select_id in order:
            self._pod_list.setCurrentRow(order.index(select_id))

    def _move_gpu(self, delta: int):
        row = self._gpu_list.currentRow()
        new = row + delta
        if row < 0 or not (0 <= new < self._gpu_list.count()):
            return
        self._gpu_list.insertItem(new, self._gpu_list.takeItem(row))
        self._gpu_list.setCurrentRow(new)
        self._sort_pods_by_gpu()

    def _sort_pods_by_gpu(self):
        """Changing GPU priority is an explicit 'sort my pods by card': re-sort
        the pod list by the new card order, keeping the hand order inside each
        card. The pods can then be moved freely again with ▲▼."""
        if not self._pods:
            return
        import runpod_api
        current = self._pod_list.currentItem()
        keep = current.data(Qt.ItemDataRole.UserRole) if current else None
        order = runpod_api.sort_by_gpu(self._current_pod_order(),
                                       list(self._pods.values()),
                                       self._current_gpu_order())
        self._pod_list.clear()
        for pid in order:
            item = QListWidgetItem(pid)
            item.setData(Qt.ItemDataRole.UserRole, pid)
            self._pod_list.addItem(item)
        self._rebuild_pod_list(select_id=keep)

    def _test_sound(self):
        import alerts
        path = self._alert_sound.text().strip()
        if alerts.play(path):
            self._pod_status.setText(f"Playing {Path(path).name}")
            self._pod_status.setStyleSheet(f"color: {COLORS['success']};")
        else:
            self._pod_status.setText("Pick an existing sound file first.")
            self._pod_status.setStyleSheet(f"color: {COLORS['error']};")

    def _use_pod(self, item):
        """Double-click: point the connection at this pod.

        The proxy URL is derived from the pod id and is stable for the life of
        the pod, so this needs no network call — it just fills in the RunPod URL
        and switches the mode across. Whether the pod is actually running is a
        separate question; Test connection answers that.
        """
        import runpod_api
        pod_id = item.data(Qt.ItemDataRole.UserRole)
        if not pod_id:
            return
        url = runpod_api.proxy_url(pod_id)
        self._runpod_url.setText(url)
        self._runpod_radio.setChecked(True)
        self._pod_status.setText(f"RunPod URL set to {pod_id}. Save to apply.")
        self._pod_status.setStyleSheet(f"color: {COLORS['success']};")

    def _move_pod(self, delta: int):
        """Move a pod one row up or down — anywhere in the list.

        No grouping is imposed: the list is the order the chain uses, so any
        pod may sit above or below any other, whatever card it has.
        """
        row = self._pod_list.currentRow()
        new = row + delta
        if row < 0 or not (0 <= new < self._pod_list.count()):
            return
        pod_id = self._pod_list.item(row).data(Qt.ItemDataRole.UserRole)
        self._pod_list.insertItem(new, self._pod_list.takeItem(row))
        self._pod_list.setCurrentRow(new)
        self._rebuild_pod_list(select_id=pod_id)     # renumber the rows

    def _refresh_pods(self):
        """Fetch the account's pods on a thread, keeping both saved orders."""
        from ui.pod_worker import PodListWorker
        if self._list_worker is not None:
            return
        self._pod_status.setText("Fetching pods…")
        self._pod_status.setStyleSheet(f"color: {COLORS['fg_dim']};")
        self._list_worker = PodListWorker()
        self._list_worker.done.connect(self._pods_fetched)
        self._list_worker.balance.connect(self._balance_fetched)
        self._list_worker.finished.connect(self._list_worker_finished)
        self._list_worker.start()

    def _list_worker_finished(self):
        self._list_worker.wait()        # see _model_check_finished in main_window
        self._list_worker = None

    def _balance_fetched(self, info: dict, error: str):
        import runpod_api
        if error or not info:
            self._balance_lbl.setText(
                f"<span style='color:{COLORS['fg_dim']}'>Balance unavailable — {error or 'no data'}</span>")
            return
        # Solid light text; the dot carries the status (green, red when the
        # balance is nearly gone) — same scheme as the header readout.
        dot = COLORS["success"] if info["balance"] >= 20 else COLORS["error"]
        self._balance_lbl.setText(
            f"<span style='color:{dot}'>●</span> <span style='color:{COLORS['fg_primary']}'>"
            f"Account {runpod_api.balance_summary(info)}</span>")

    def _pods_fetched(self, pods: list, error: str):
        if error:
            self._pod_status.setText(error)
            self._pod_status.setStyleSheet(f"color: {COLORS['error']};")
            return
        self._set_pods(pods)
        groups = len({self._gpu_list.item(i).data(Qt.ItemDataRole.UserRole)
                      for i in range(self._gpu_list.count())})
        self._pod_status.setText(
            f"{len(pods)} pod(s) across {groups} card model(s). "
            f"Order the cards first, then the pods within each.")
        self._pod_status.setStyleSheet(f"color: {COLORS['success']};")

    def _test_runpod_api(self):
        import runpod_api
        self._pod_status.setText("Checking RunPod…")
        self._pod_status.setStyleSheet(f"color: {COLORS['fg_dim']};")
        self._pod_status.repaint()
        ok, msg = runpod_api.test_connection()
        self._pod_status.setText(msg)
        self._pod_status.setStyleSheet(f"color: {COLORS['success' if ok else 'error']};")

    def _test_connection(self):
        from comfy_client import ComfyClient
        url = (self._runpod_url if self._runpod_radio.isChecked() else self._local_url).text().strip()
        if not url:
            self._test_status.setText("Enter a URL for the selected mode first.")
            return
        self._test_status.setText(f"Connecting to {url} …")
        self._test_status.repaint()
        try:
            stats = ComfyClient(url).test()
            sysinfo = stats.get("system", {}) or {}
            devs = stats.get("devices", []) or []
            gpu = devs[0].get("name", "") if devs else "no GPU reported"
            vram = devs[0].get("vram_total", 0) // (1024 ** 3) if devs else 0
            self._test_status.setText(
                f"OK — ComfyUI {sysinfo.get('comfyui_version', '')} · {gpu}"
                + (f" ({vram} GB)" if vram else ""))
            self._test_status.setStyleSheet(f"color: {COLORS['success']};")
        except Exception as e:  # noqa: BLE001
            self._test_status.setText(f"Failed: {type(e).__name__}: {e}")
            self._test_status.setStyleSheet(f"color: {COLORS['error']};")

    # ------------------------------------------------------------------ #
    # Pod folder cleanup
    # ------------------------------------------------------------------ #

    def _cleanup_cfg(self) -> dict:
        import remote_cleanup as rc
        cfg = self._s3_config_from_fields()
        cfg[rc.CFG_OUTPUT_PREFIX] = self._output_prefix.text().strip() or rc.DEFAULT_OUTPUT_PREFIX
        cfg[rc.CFG_INPUT_PREFIX] = self._input_prefix.text().strip() or rc.DEFAULT_INPUT_PREFIX
        return cfg

    def _set_cleanup_status(self, text: str, colour: str = "fg_dim"):
        self._cleanup_status.setText(text)
        self._cleanup_status.setStyleSheet(f"color: {COLORS[colour]};")

    def _start_folder_cleanup(self):
        import remote_cleanup as rc
        parent = self.parent()
        running = getattr(parent, "_generation_running", None)
        if callable(running) and running():
            QMessageBox.warning(self, "Run in progress",
                                "A run (or model transfer) is in progress. The pod reads its source image from "
                                "the input folder and writes results to the output folder, so cleaning up now "
                                "could break it.\n\nWait for the queue to finish, then try again.")
            return
        self._cleanup_btn.setEnabled(False)
        self._set_cleanup_status("Scanning the pod volume…")
        self._cleanup_worker = rc.FolderScanWorker(self._cleanup_cfg(), self)
        self._cleanup_worker.scanned.connect(self._confirm_folder_cleanup)
        self._cleanup_worker.failed.connect(self._folder_cleanup_failed)
        self._cleanup_worker.start()

    def _confirm_folder_cleanup(self, scans: list):
        import remote_cleanup as rc
        total_files = sum(s.count for s in scans)
        total_bytes = sum(s.size for s in scans)
        if total_files == 0 and not any(s.folders for s in scans):
            self._cleanup_btn.setEnabled(True)
            self._set_cleanup_status("Nothing to clean — both folders are already empty.", "success")
            return
        lines = [f"{s.label}:  {s.count:,} file(s), {rc.fmt_size(s.size)}"
                 + (f", {len(s.folders)} folder(s)" if s.folders else "")
                 + f"\n    {s.prefix}" for s in scans]
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle("Clean up pod folders")
        msg.setText(f"Delete {total_files:,} file(s), {rc.fmt_size(total_bytes)} from the pod volume?")
        msg.setInformativeText("\n".join(lines) + "\n\nThis cannot be undone. Videos already downloaded to this PC are not affected.")
        yes = msg.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        msg.addButton(QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(QMessageBox.StandardButton.Cancel)
        msg.exec()
        if msg.clickedButton() is not yes:
            self._cleanup_btn.setEnabled(True)
            self._set_cleanup_status("Cleanup cancelled — nothing deleted.")
            return
        self._cleanup_cancel.setVisible(True)
        self._cleanup_worker = rc.FolderCleanupWorker(self._cleanup_cfg(), scans, self)
        self._cleanup_worker.progress.connect(self._folder_cleanup_progress)
        self._cleanup_worker.finished_cleanup.connect(self._folder_cleanup_done)
        self._cleanup_worker.failed.connect(self._folder_cleanup_failed)
        self._cleanup_worker.start()

    def _folder_cleanup_progress(self, done: int, total: int, key: str):
        name = key.rstrip("/").rsplit("/", 1)[-1] if key else ""
        self._set_cleanup_status(f"Deleting {done:,} / {total:,}…  {name}")

    def _folder_cleanup_done(self, files: int, folders: int, freed: int, errors: list):
        import remote_cleanup as rc
        self._cleanup_cancel.setVisible(False)
        self._cleanup_btn.setEnabled(True)
        text = f"Deleted {files:,} file(s) ({rc.fmt_size(freed)}) and {folders} folder(s) from the pod volume."
        if errors:
            text += f"  {len(errors)} failed — first: {errors[0]}"
            self._set_cleanup_status(text, "warning")
        else:
            self._set_cleanup_status(text, "success")
        log = getattr(self.parent(), "_log_everywhere", None)
        if callable(log):
            log("Pod folder cleanup: " + text)

    def _folder_cleanup_failed(self, err: str):
        self._cleanup_cancel.setVisible(False)
        self._cleanup_btn.setEnabled(True)
        self._set_cleanup_status(f"Failed: {err}", "error")

    def _cancel_folder_cleanup(self):
        if self._cleanup_worker is not None:
            self._cleanup_worker.cancel()
            self._set_cleanup_status("Cancelling after the current file…")

    def _save(self):
        c = self._config
        c.set("mode", "runpod" if self._runpod_radio.isChecked() else "local")
        c.set("comfyui_url", self._local_url.text().strip())
        c.set("runpod_url", self._runpod_url.text().strip())
        c.set("image_dir", self._image_dir.text().strip())
        c.set("workflow_dir", self._workflow_dir.text().strip())
        c.set("output_dir", self._output_dir.text().strip())
        c.set("loras_dir", self._loras_dir.text().strip())
        c.set("library_dir", self._library_dir.text().strip())
        c.set("output_per_workflow", bool(self._per_workflow.isChecked()))
        c.set("archive_dir", self._archive_dir.text().strip())
        c.set("staging_dir_local", self._staging_dir.text().strip())
        c.set("runpod_input_dir", self._runpod_input.text().strip())
        c.set("ffmpeg_path", self._ffmpeg.text().strip())
        c.set("prompt_font_size", int(self._font_spin.value()))
        c.set("image_blank_template", self._blank_image.currentData() or "")
        c.set("text_blank_template", self._blank_text.currentData() or "")
        import llm_providers as lp
        self._stash_rw_provider()
        c.set("rewriter_provider", self._rw_provider)
        c.set("openrouter_free_only", self._rw_free_only.isChecked())
        c.set("rewriter_base_url", self._rewriter_url.text().strip())
        local = self._rw_models.get(lp.LOCAL) or {}
        c.set("rewriter_model", local.get("model", ""))
        c.set("rewriter_vision_model", local.get("vision", ""))
        c.set("rewriter_models", {k: v for k, v in self._rw_models.items() if k != lp.LOCAL})
        try:
            lp.save_keys({lp.PROVIDERS[pid]["key"]: v for pid, v in self._rw_keys.items()})
        except OSError as e:
            QMessageBox.warning(self, "Keys not saved", f"Couldn't write {lp.KEY_FILE_NAME}: {e}")
        c.set("runpod_gpu_order", self._current_gpu_order())
        c.set("runpod_pod_order", self._current_pod_order())
        c.set("runpod_spend_limit", float(self._spend_limit.value()))
        c.set("runpod_total_limit", float(self._total_limit.value()))
        c.set("runpod_max_servers", int(self._max_servers.value()))
        c.set("runpod_idle_stop_min", int(round(self._idle_stop.value() / 10) * 10))
        c.set("runpod_auto_prompt", bool(self._pod_prompt.isChecked()))
        c.set("runpod_auto_stop_on_exit", bool(self._pod_autostop.isChecked()))
        c.set("runpod_retry_interval_min", int(self._retry_interval.value()))
        c.set("runpod_fill_interval_min", int(self._fill_interval.value()))
        c.set("runpod_retry_window_min", int(self._retry_window.value()))
        c.set("alert_sound_path", self._alert_sound.text().strip())
        c.set("alert_sound_enabled", bool(self._alert_enabled.isChecked()))
        import model_sync as ms
        c.set(ms.CFG_MODEL_CHECK, bool(self._sync_enabled.isChecked()))
        c.set(ms.CFG_DOWNLOAD, bool(self._sync_download.isChecked()))
        c.set(ms.CFG_MODELS_DIR, self._models_dir.text().strip())
        import remote_cleanup as rc
        c.set(rc.CFG_DELETE_AFTER, bool(self._delete_after.isChecked()))
        c.set(rc.CFG_OUTPUT_PREFIX, self._output_prefix.text().strip() or rc.DEFAULT_OUTPUT_PREFIX)
        c.set(rc.CFG_INPUT_PREFIX, self._input_prefix.text().strip() or rc.DEFAULT_INPUT_PREFIX)
        for key, value in self._s3_config_from_fields().items():
            c.set(key, value)
        c.save()
        self.accept()
