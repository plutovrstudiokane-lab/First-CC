"""
Pomodoro Timer - 桌面番茄钟
A clean, feature-rich Pomodoro timer built with Python tkinter.
"""
import tkinter as tk
from tkinter import ttk, messagebox
import json
import os
from datetime import datetime, date
from dataclasses import dataclass, asdict
from datetime import timedelta
import winsound  # Windows sound notifications

# ─── Configuration ───────────────────────────────────────────────────────────

@dataclass
class Config:
    work_minutes: int = 25
    short_break_minutes: int = 5
    long_break_minutes: int = 15
    long_break_interval: int = 4  # Long break after every N pomodoros
    daily_goal: int = 12


CONFIG = Config()
DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pomodoro_data.json")

# ─── Data Persistence ────────────────────────────────────────────────────────

@dataclass
class DayRecord:
    date: str  # ISO format
    completed: int = 0
    total_focus_minutes: int = 0


class DataStore:
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.records: dict[str, DayRecord] = {}
        self._load()

    def _load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                for k, v in raw.items():
                    self.records[k] = DayRecord(**v)
            except (json.JSONDecodeError, KeyError):
                self.records = {}

    def save(self):
        raw = {k: asdict(v) for k, v in self.records.items()}
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)

    def today(self) -> DayRecord:
        today_str = date.today().isoformat()
        if today_str not in self.records:
            self.records[today_str] = DayRecord(date=today_str)
        return self.records[today_str]

    def record_pomodoro(self, minutes: int):
        rec = self.today()
        rec.completed += 1
        rec.total_focus_minutes += minutes
        self.save()

    def total_completed(self) -> int:
        return sum(r.completed for r in self.records.values())

    def streak(self) -> int:
        """Consecutive days with at least 1 pomodoro up to today."""
        current = date.today()
        count = 0
        for _ in range(365):
            key = current.isoformat()
            if key in self.records and self.records[key].completed > 0:
                count += 1
                current -= timedelta(days=1)
            else:
                break
        return count


# ─── Task Management ─────────────────────────────────────────────────────────

class Task:
    def __init__(self, text: str, done: bool = False):
        self.text = text
        self.done = done


class TaskManager:
    def __init__(self, filepath: str):
        self.filepath = filepath.replace("pomodoro_data.json", "tasks.json")
        self.tasks: list[Task] = []
        self._load()

    def _load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.tasks = [Task(**t) for t in raw]
            except (json.JSONDecodeError, KeyError):
                self.tasks = []

    def save(self):
        raw = [{"text": t.text, "done": t.done} for t in self.tasks]
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)

    def add(self, text: str):
        self.tasks.append(Task(text))
        self.save()

    def toggle(self, index: int):
        if 0 <= index < len(self.tasks):
            self.tasks[index].done = not self.tasks[index].done
            self.save()

    def remove(self, index: int):
        if 0 <= index < len(self.tasks):
            self.tasks.pop(index)
            self.save()

    def active_count(self) -> int:
        return sum(1 for t in self.tasks if not t.done)


# ─── Pomodoro Timer Application ──────────────────────────────────────────────

class PomodoroApp:
    PHASE_WORK = "work"
    PHASE_SHORT_BREAK = "short_break"
    PHASE_LONG_BREAK = "long_break"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("番茄钟")
        self.root.geometry("480x680")
        self.root.minsize(400, 600)

        # Try to set icon, use a solid color if no icon file
        self.root.configure(bg="#2b2b2b")

        self.data = DataStore(DATA_FILE)
        self.task_manager = TaskManager(DATA_FILE)

        # Timer state
        self.phase = self.PHASE_WORK
        self.running = False
        self.paused = False
        self.time_remaining = CONFIG.work_minutes * 60
        self.pomodoro_count = 0  # Completed pomodoros in current cycle
        self.timer_thread: Optional[threading.Thread] = None
        self.update_job: Optional[str] = None

        self._setup_ui()
        self._update_display()
        self._refresh_task_list()
        self._update_stats()

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ─── UI Setup ────────────────────────────────────────────────────────────

    def _setup_ui(self):
        style = ttk.Style()
        style.theme_use("clam")

        # Configure colors
        BG = "#2b2b2b"
        FG = "#ffffff"
        ACCENT = "#e74c3c"
        CARD = "#363636"
        BTN_BG = "#444444"

        style.configure("TFrame", background=BG)
        style.configure("TLabelframe", background=BG, foreground=FG)
        style.configure("TLabelframe.Label", background=BG, foreground=FG)

        self.root.configure(bg=BG)

        # ── Top: Phase label + Timer ──
        top_frame = tk.Frame(self.root, bg=BG)
        top_frame.pack(fill="x", padx=20, pady=(20, 5))

        self.phase_label = tk.Label(
            top_frame, text="专注时间", font=("Segoe UI", 14),
            fg="#aaaaaa", bg=BG
        )
        self.phase_label.pack()

        self.pomodoro_counter = tk.Label(
            top_frame, text="", font=("Segoe UI", 10),
            fg="#888888", bg=BG
        )
        self.pomodoro_counter.pack()

        # Big timer display
        self.timer_label = tk.Label(
            self.root, text="25:00", font=("Segoe UI", 72, "bold"),
            fg=ACCENT, bg=BG
        )
        self.timer_label.pack(pady=(10, 5))

        # Progress bar (canvas)
        self.progress_canvas = tk.Canvas(
            self.root, height=6, bg=CARD, highlightthickness=0
        )
        self.progress_canvas.pack(fill="x", padx=20, pady=(0, 10))
        self.progress_bar = self.progress_canvas.create_rectangle(
            0, 0, 0, 6, fill=ACCENT, width=0
        )

        # ── Control buttons ──
        btn_frame = tk.Frame(self.root, bg=BG)
        btn_frame.pack(pady=(5, 15))

        btn_style = {"font": ("Segoe UI", 12), "width": 8, "relief": "flat",
                      "cursor": "hand2", "border": 0}

        self.start_btn = tk.Button(
            btn_frame, text="▶  开始", bg="#27ae60", fg="white",
            command=self._toggle_start, **btn_style
        )
        self.start_btn.pack(side="left", padx=4)

        self.pause_btn = tk.Button(
            btn_frame, text="⏸  暂停", bg="#f39c12", fg="white",
            command=self._toggle_pause, state="disabled", **btn_style
        )
        self.pause_btn.pack(side="left", padx=4)

        self.reset_btn = tk.Button(
            btn_frame, text="↺  重置", bg=BTN_BG, fg="white",
            command=self._reset, **btn_style
        )
        self.reset_btn.pack(side="left", padx=4)

        # ── Phase quick switch ──
        phase_frame = tk.Frame(self.root, bg=BG)
        phase_frame.pack(pady=(0, 15))

        self.work_btn = tk.Button(
            phase_frame, text="专注", bg=ACCENT, fg="white",
            font=("Segoe UI", 10), width=6, relief="flat", cursor="hand2",
            command=lambda: self._switch_phase(self.PHASE_WORK)
        )
        self.work_btn.pack(side="left", padx=2)

        self.short_break_btn = tk.Button(
            phase_frame, text="短休息", bg=BTN_BG, fg="white",
            font=("Segoe UI", 10), width=6, relief="flat", cursor="hand2",
            command=lambda: self._switch_phase(self.PHASE_SHORT_BREAK)
        )
        self.short_break_btn.pack(side="left", padx=2)

        self.long_break_btn = tk.Button(
            phase_frame, text="长休息", bg=BTN_BG, fg="white",
            font=("Segoe UI", 10), width=6, relief="flat", cursor="hand2",
            command=lambda: self._switch_phase(self.PHASE_LONG_BREAK)
        )
        self.long_break_btn.pack(side="left", padx=2)

        # ── Separator ──
        sep = tk.Frame(self.root, height=1, bg="#444444")
        sep.pack(fill="x", padx=20, pady=5)

        # ── Task section ──
        task_section = tk.Frame(self.root, bg=BG)
        task_section.pack(fill="both", expand=True, padx=20, pady=(10, 0))

        task_header = tk.Frame(task_section, bg=BG)
        task_header.pack(fill="x")

        tk.Label(task_header, text="待办事项", font=("Segoe UI", 12, "bold"),
                 fg=FG, bg=BG).pack(side="left")

        self.task_count_label = tk.Label(task_header, text="", font=("Segoe UI", 10),
                                          fg="#888888", bg=BG)
        self.task_count_label.pack(side="right")

        # Task input
        input_frame = tk.Frame(task_section, bg=BG)
        input_frame.pack(fill="x", pady=(5, 5))

        self.task_entry = tk.Entry(
            input_frame, font=("Segoe UI", 11), bg=CARD, fg=FG,
            insertbackground=FG, relief="flat", borderwidth=8
        )
        self.task_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.task_entry.bind("<Return>", lambda e: self._add_task())

        add_task_btn = tk.Button(
            input_frame, text="＋", font=("Segoe UI", 14), bg=ACCENT, fg="white",
            width=2, relief="flat", cursor="hand2", command=self._add_task
        )
        add_task_btn.pack(side="left", padx=(5, 0))

        # Task list (scrollable)
        list_container = tk.Frame(task_section, bg=BG)
        list_container.pack(fill="both", expand=True)

        self.task_canvas = tk.Canvas(list_container, bg=BG, highlightthickness=0)
        self.task_scrollbar = tk.Scrollbar(
            list_container, orient="vertical", command=self.task_canvas.yview
        )
        self.task_list_frame = tk.Frame(self.task_canvas, bg=BG)

        self.task_list_frame.bind(
            "<Configure>",
            lambda e: self.task_canvas.configure(scrollregion=self.task_canvas.bbox("all"))
        )

        self.task_canvas.create_window((0, 0), window=self.task_list_frame, anchor="nw")
        self.task_canvas.configure(yscrollcommand=self.task_scrollbar.set)

        self.task_canvas.pack(side="left", fill="both", expand=True)
        self.task_scrollbar.pack(side="right", fill="y")

        # ── Separator ──
        sep2 = tk.Frame(self.root, height=1, bg="#444444")
        sep2.pack(fill="x", padx=20, pady=5)

        # ── Stats section ──
        stats_frame = tk.Frame(self.root, bg=BG)
        stats_frame.pack(fill="x", padx=20, pady=(5, 15))

        tk.Label(stats_frame, text="今日统计", font=("Segoe UI", 12, "bold"),
                 fg=FG, bg=BG).pack(anchor="w")

        stats_row = tk.Frame(stats_frame, bg=BG)
        stats_row.pack(fill="x", pady=(5, 0))

        # Today completed
        self.today_stat = tk.Label(
            stats_row, text="今日: 0", font=("Segoe UI", 10),
            fg="#aaaaaa", bg=BG
        )
        self.today_stat.pack(side="left", padx=(0, 15))

        # Total
        self.total_stat = tk.Label(
            stats_row, text="总计: 0", font=("Segoe UI", 10),
            fg="#aaaaaa", bg=BG
        )
        self.total_stat.pack(side="left", padx=(0, 15))

        # Streak
        self.streak_stat = tk.Label(
            stats_row, text="连续: 0 天", font=("Segoe UI", 10),
            fg="#aaaaaa", bg=BG
        )
        self.streak_stat.pack(side="left")

        # Focus time today
        self.focus_stat = tk.Label(
            stats_row, text="", font=("Segoe UI", 10),
            fg="#aaaaaa", bg=BG
        )
        self.focus_stat.pack(side="right")

        # ── Keyboard shortcuts ──
        self.root.bind("<space>", lambda e: self._toggle_start())
        self.root.bind("<Control-n>", lambda e: self._add_task())
        self.root.bind("<Escape>", lambda e: self._reset())

    # ─── Timer Logic ─────────────────────────────────────────────────────────

    def _get_phase_duration(self) -> int:
        if self.phase == self.PHASE_WORK:
            return CONFIG.work_minutes * 60
        elif self.phase == self.PHASE_SHORT_BREAK:
            return CONFIG.short_break_minutes * 60
        else:
            return CONFIG.long_break_minutes * 60

    def _get_phase_label(self) -> str:
        labels = {
            self.PHASE_WORK: "专注时间",
            self.PHASE_SHORT_BREAK: "短休息",
            self.PHASE_LONG_BREAK: "长休息",
        }
        return labels.get(self.phase, "")

    def _switch_phase(self, phase: str):
        if self.running and not self.paused:
            self._toggle_pause()
        self.phase = phase
        self.time_remaining = self._get_phase_duration()
        self.running = False
        self.paused = False
        self._update_phase_buttons()
        self._update_display()
        self._update_button_states()

    def _update_phase_buttons(self):
        active_bg = "#e74c3c"
        inactive_bg = "#444444"
        self.work_btn.configure(bg=active_bg if self.phase == self.PHASE_WORK else inactive_bg)
        self.short_break_btn.configure(
            bg=active_bg if self.phase == self.PHASE_SHORT_BREAK else inactive_bg
        )
        self.long_break_btn.configure(
            bg=active_bg if self.phase == self.PHASE_LONG_BREAK else inactive_bg
        )

    def _toggle_start(self):
        if not self.running:
            self.running = True
            self.paused = False
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal", text="⏸  暂停")
            self._run_timer()
            self._update_button_states()

    def _toggle_pause(self):
        if self.running:
            self.paused = not self.paused
            if self.paused:
                self.pause_btn.configure(text="▶  继续")
                self.root.title("⏸ 番茄钟 - 已暂停")
            else:
                self.pause_btn.configure(text="⏸  暂停")
                self.root.title("番茄钟")
                self._run_timer()

    def _run_timer(self):
        if self.update_job:
            self.root.after_cancel(self.update_job)
            self.update_job = None

        def tick():
            if not self.running or self.paused:
                return
            if self.time_remaining > 0:
                self.time_remaining -= 1
                self._update_display()
                self.update_job = self.root.after(1000, tick)
            else:
                self._on_timer_complete()

        tick()

    def _on_timer_complete(self):
        self.running = False
        self.paused = False
        self._update_button_states()
        self.start_btn.configure(state="normal")

        # Play sound
        try:
            winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
        except Exception:
            pass

        if self.phase == self.PHASE_WORK:
            self.pomodoro_count += 1
            self.data.record_pomodoro(CONFIG.work_minutes)
            self._update_stats()
            self._show_notification(
                "🍅 番茄完成！",
                f"第 {self.pomodoro_count} 个番茄已完成！"
            )
            # Auto-switch to break
            if self.pomodoro_count % CONFIG.long_break_interval == 0:
                self.phase = self.PHASE_LONG_BREAK
            else:
                self.phase = self.PHASE_SHORT_BREAK
        else:
            self._show_notification("休息结束", "该继续专注了！")
            self.phase = self.PHASE_WORK

        self.time_remaining = self._get_phase_duration()
        self._update_phase_buttons()
        self._update_display()

    def _show_notification(self, title: str, message: str):
        """Show a notification window."""
        notif = tk.Toplevel(self.root)
        notif.title(title)
        notif.geometry("300x150+{}+{}".format(
            self.root.winfo_x() + 90, self.root.winfo_y() + 260
        ))
        notif.configure(bg="#2b2b2b")
        notif.resizable(False, False)
        notif.attributes("-topmost", True)

        tk.Label(notif, text=title, font=("Segoe UI", 16, "bold"),
                 fg="#e74c3c", bg="#2b2b2b").pack(pady=(20, 5))
        tk.Label(notif, text=message, font=("Segoe UI", 11),
                 fg="#cccccc", bg="#2b2b2b").pack(pady=5)
        tk.Button(notif, text="确定", bg="#e74c3c", fg="white",
                  font=("Segoe UI", 10), relief="flat", cursor="hand2",
                  command=notif.destroy).pack(pady=10)

        notif.after(5000, notif.destroy)  # Auto-close after 5s

    def _reset(self):
        if self.running:
            self.running = False
            self.paused = False
            if self.update_job:
                self.root.after_cancel(self.update_job)
                self.update_job = None
        self.time_remaining = self._get_phase_duration()
        self._update_display()
        self._update_button_states()
        self.start_btn.configure(state="normal")
        self.pause_btn.configure(state="disabled", text="⏸  暂停")
        self.root.title("番茄钟")

    def _update_display(self):
        minutes = self.time_remaining // 60
        seconds = self.time_remaining % 60
        self.timer_label.configure(text=f"{minutes:02d}:{seconds:02d}")

        # Update progress bar
        total = self._get_phase_duration()
        fraction = 1.0 - (self.time_remaining / total) if total > 0 else 0
        canvas_width = self.progress_canvas.winfo_width()
        bar_width = int(canvas_width * fraction)
        self.progress_canvas.coords(self.progress_bar, 0, 0, bar_width, 6)

        # Update phase label
        self.phase_label.configure(text=self._get_phase_label())

        # Update pomodoro counter
        if self.phase == self.PHASE_WORK:
            cycle_pos = (self.pomodoro_count % CONFIG.long_break_interval) + 1
            self.pomodoro_counter.configure(
                text=f"🍅 第 {cycle_pos}/{CONFIG.long_break_interval} 个番茄"
            )
        else:
            self.pomodoro_counter.configure(text="")

        # Window title
        if self.running and not self.paused:
            self.root.title(f"{minutes:02d}:{seconds:02d} - 番茄钟")

    def _update_button_states(self):
        state = "normal" if not self.running or self.paused else "disabled"
        self.work_btn.configure(state=state)
        self.short_break_btn.configure(state=state)
        self.long_break_btn.configure(state=state)

    # ─── Tasks ───────────────────────────────────────────────────────────────

    def _add_task(self):
        text = self.task_entry.get().strip()
        if text:
            self.task_manager.add(text)
            self.task_entry.delete(0, "end")
            self._refresh_task_list()

    def _refresh_task_list(self):
        for w in self.task_list_frame.winfo_children():
            w.destroy()

        tasks = self.task_manager.tasks
        if not tasks:
            empty_lbl = tk.Label(
                self.task_list_frame, text="还没有待办事项\n输入任务后按 Enter 添加",
                font=("Segoe UI", 10), fg="#666666", bg="#2b2b2b", justify="center"
            )
            empty_lbl.pack(pady=20)
        else:
            for i, task in enumerate(tasks):
                self._render_task(i, task)

        active = self.task_manager.active_count()
        total = len(tasks)
        self.task_count_label.configure(
            text=f"{active}/{total}" if total > 0 else ""
        )

    def _render_task(self, index: int, task: Task):
        frame = tk.Frame(self.task_list_frame, bg="#363636", padx=8, pady=4)
        frame.pack(fill="x", pady=2)

        # Checkbox-like toggle
        cb_text = "✅" if task.done else "⬜"
        cb = tk.Button(
            frame, text=cb_text, font=("Segoe UI", 12),
            bg="#363636", fg="white", relief="flat", cursor="hand2",
            command=lambda i=index: self._toggle_task(i), width=2
        )
        cb.pack(side="left")

        # Task text
        text_fg = "#888888" if task.done else "#e0e0e0"
        font_style = ("Segoe UI", 11, "overstrike" if task.done else "normal")
        lbl = tk.Label(
            frame, text=task.text, font=font_style,
            fg=text_fg, bg="#363636", anchor="w",
            wraplength=280, justify="left"
        )
        lbl.pack(side="left", fill="x", expand=True, padx=(5, 5))

        # Delete button
        del_btn = tk.Button(
            frame, text="✕", font=("Segoe UI", 10),
            bg="#363636", fg="#666666", relief="flat", cursor="hand2",
            command=lambda i=index: self._delete_task(i)
        )
        del_btn.pack(side="right")

    def _toggle_task(self, index: int):
        self.task_manager.toggle(index)
        self._refresh_task_list()

    def _delete_task(self, index: int):
        self.task_manager.remove(index)
        self._refresh_task_list()

    # ─── Stats ───────────────────────────────────────────────────────────────

    def _update_stats(self):
        today = self.data.today()
        total = self.data.total_completed()
        streak = self.data.streak()

        self.today_stat.configure(text=f"今日: {today.completed}")
        self.total_stat.configure(text=f"总计: {total}")
        self.streak_stat.configure(text=f"连续: {streak} 天")

        if today.total_focus_minutes > 0:
            hours = today.total_focus_minutes // 60
            mins = today.total_focus_minutes % 60
            if hours > 0:
                self.focus_stat.configure(text=f"专注: {hours}h{mins}m")
            else:
                self.focus_stat.configure(text=f"专注: {mins}m")
        else:
            self.focus_stat.configure(text="")

    # ─── Window Close ────────────────────────────────────────────────────────

    def _on_close(self):
        if self.running:
            result = messagebox.askyesno(
                "确认退出",
                "计时器正在运行，确定要退出吗？"
            )
            if not result:
                return
        if self.update_job:
            self.root.after_cancel(self.update_job)
        self.root.destroy()

    # ─── Run ─────────────────────────────────────────────────────────────────

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = PomodoroApp()
    app.run()
