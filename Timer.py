import io
import json
import math
import os
import struct
import threading
import tkinter as tk
import wave
from datetime import datetime
from pathlib import Path
from time import monotonic
from tkinter import font as tkfont

try:
    import winsound
except ImportError:  # Not on Windows: the app works, without sound
    winsound = None

DEFAULT_WARNINGS = [600, 60, 10]  # Seconds left when a warning sounds
MAX_WARNINGS = 15  # So that the settings window fits on small screens
MAX_WARNING_SECONDS = 99999 * 60 + 59

# Sounds as (frequency in Hz, length in seconds); frequency 0 is silence
WARNING_SOUND = [(880, 0.15), (0, 0.1), (880, 0.15)]
FINISH_SOUND = [(660, 0.2), (880, 0.2), (1100, 0.4), (0, 0.2)] * 3


def make_wav(notes, rate=22050):
    """Return the notes as the bytes of a WAV file"""
    samples = []
    for frequency, length in notes:
        count = int(rate * length)
        for i in range(count):
            fade = min(1, i / 200, (count - i) / 200)  # Avoids clicks
            samples.append(int(16000 * fade * math.sin(2 * math.pi * frequency * i / rate)))
    file = io.BytesIO()
    with wave.open(file, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return file.getvalue()


def play_sound(notes):
    """Play the notes without making the window wait"""
    def play():
        try:
            winsound.PlaySound(make_wav(notes), winsound.SND_MEMORY)
        except RuntimeError:
            pass  # No sound device: the timer still has to work

    if winsound:
        threading.Thread(target=play, daemon=True).start()


def default_settings_path():
    return Path(os.environ.get("APPDATA") or Path.home()) / "Timer" / "settings.json"


def load_warnings(path):
    """Read the warnings, or the default ones if there is no usable file"""
    try:
        # utf-8-sig also reads files that Notepad saved with a byte order mark
        warnings = json.loads(path.read_text(encoding="utf-8-sig"))["warnings"]
        if isinstance(warnings, list) and all(
                type(seconds) is int and 0 < seconds <= MAX_WARNING_SECONDS
                for seconds in warnings):
            return sorted(set(warnings), reverse=True)[:MAX_WARNINGS]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return list(DEFAULT_WARNINGS)


def save_warnings(path, warnings):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"warnings": warnings}), encoding="utf-8")


class SettingsWindow:
    """Lets the user edit, add and remove the warnings"""

    def __init__(self, app):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.withdraw()  # Windows ignores the position if it is already shown
        self.window.title("Timer settings")
        self.window.resizable(False, False)
        self.window.transient(app.root)
        self.window.attributes("-topmost", True)  # Or the timer would cover it

        tk.Label(self.window, text="Play a warning sound when\nthis much time is left:").pack(
            padx=15, pady=(10, 5))

        self.rows = []  # (frame, minute entry, second entry) of each warning
        self.rows_frame = tk.Frame(self.window)
        self.rows_frame.pack()
        self.no_warnings_label = tk.Label(self.rows_frame, text="No warnings")

        self.add_button = tk.Button(self.window, text="Add warning", command=self.add_row)
        self.add_button.pack(pady=5)

        self.message_label = tk.Label(self.window, text="", fg="red", wraplength=200)
        self.message_label.pack(padx=15)

        button_frame = tk.Frame(self.window)
        button_frame.pack(pady=(5, 10))
        self.save_button = tk.Button(button_frame, text="Save", command=self.save)
        self.save_button.grid(row=0, column=0, padx=5)
        self.cancel_button = tk.Button(button_frame, text="Cancel", command=self.window.destroy)
        self.cancel_button.grid(row=0, column=1, padx=5)
        self.window.bind("<Return>", self.on_enter)
        self.window.bind("<Escape>", lambda event: self.window.destroy())

        for seconds in app.warnings:
            self.add_row(*divmod(seconds, 60))
        self.rows_changed()
        self.keep_on_screen(app.root.winfo_rootx(), app.root.winfo_rooty())
        self.window.deiconify()
        self.window.focus_set()

    def on_enter(self, event):
        if isinstance(event.widget, tk.Button):
            event.widget.invoke()  # Enter on Cancel must not save
        else:
            self.save()

    def add_row(self, minutes="", seconds=""):
        frame = tk.Frame(self.rows_frame)
        frame.pack(pady=2)
        entries = []
        for text, value in (("Min:", minutes), ("Sec:", seconds)):
            tk.Label(frame, text=text).pack(side="left")
            entry = tk.Entry(frame, width=5, justify="center")
            entry.insert(0, value)
            entry.pack(side="left")
            entries.append(entry)
        row = (frame, *entries)
        tk.Button(frame, text="Remove", command=lambda: self.remove_row(row)).pack(
            side="left", padx=(8, 0))
        self.rows.append(row)
        self.rows_changed()
        if minutes == "":  # Added with the button: ready to type
            entries[0].focus_set()
            self.keep_on_screen(self.window.winfo_x(), self.window.winfo_y())

    def remove_row(self, row):
        self.rows.remove(row)
        row[0].destroy()
        self.rows_changed()

    def rows_changed(self):
        self.message_label.config(text="")
        if self.rows:
            self.no_warnings_label.pack_forget()
        else:
            self.no_warnings_label.pack()
        full = len(self.rows) >= MAX_WARNINGS
        self.add_button.config(state="disabled" if full else "normal")

    def keep_on_screen(self, x, y):
        """Move the window to x, y, or as near as all of it can be seen"""
        window = self.window
        window.update_idletasks()  # Work out its size
        right = window.winfo_vrootx() + window.winfo_vrootwidth()
        bottom = window.winfo_vrooty() + window.winfo_vrootheight()
        x = max(window.winfo_vrootx(), min(x, right - window.winfo_reqwidth() - 20))
        y = max(window.winfo_vrooty(), min(y, bottom - window.winfo_reqheight() - 80))
        window.geometry(f"+{x}+{y}")

    def save(self):
        warnings = set()
        for _, minute_entry, second_entry in self.rows:
            texts = [minute_entry.get().strip(), second_entry.get().strip()]
            if texts == ["", ""]:
                continue  # Nothing typed: no warning
            if not all(text == "" or (text.isascii() and text.isdigit() and len(text) <= 5)
                       for text in texts):
                return self.reject(minute_entry, "Use whole numbers of up to 5 digits.")
            minutes, seconds = (int(text or 0) for text in texts)
            total = minutes * 60 + seconds
            if total == 0:
                return self.reject(minute_entry, "A warning needs at least 1 second.")
            if total > MAX_WARNING_SECONDS:
                return self.reject(minute_entry, "This time is too long.")
            warnings.add(total)

        self.app.warnings = sorted(warnings, reverse=True)
        try:
            self.app.save_settings()
        except OSError:
            self.message_label.config(text="In use now, but could not be saved for next time.")
            return
        self.window.destroy()

    def reject(self, entry, message):
        self.message_label.config(text=message)
        entry.focus_set()


class TimerApp:
    MIN_SCALE = 0.7  # Smallest window, compared with the size it opens at

    def __init__(self, root, settings_path=None):
        """Without a settings_path, settings are neither loaded nor saved"""
        self.root = root
        self.settings_path = settings_path
        self.warnings = load_warnings(settings_path) if settings_path else list(DEFAULT_WARNINGS)
        self.settings_window = None
        root.title("Timer")
        root.attributes("-topmost", True)

        # Every widget uses one of these fonts, so resize() can scale them all
        text_family = tkfont.nametofont("TkDefaultFont", root).actual("family")
        self.clock_font = tkfont.Font(root, family="Helvetica", size=20)
        self.timer_font = tkfont.Font(root, family="Helvetica", size=30)
        self.text_font = tkfont.Font(root, family=text_family, size=9)

        self.total_seconds = 0
        self.running = False
        self.countdown_job = None  # Track the scheduled countdown callback
        self.tick_due = 0  # When that callback should run, by monotonic()
        self.tick_left_ms = 1000  # Unfinished part of the current second

        # Real-time clock display
        self.clock_label = tk.Label(root, text="", font=self.clock_font)
        self.clock_label.pack(pady=5)
        self.update_clock()  # start updating the clock

        # Inputs
        self.entry_frame = tk.Frame(root)
        self.entry_frame.pack(pady=5)

        tk.Label(self.entry_frame, text="Min:", font=self.text_font).grid(row=0, column=0)
        self.minute_entry = tk.Entry(self.entry_frame, width=4, justify="center",
                                     font=self.text_font)
        self.minute_entry.grid(row=0, column=1)

        tk.Label(self.entry_frame, text="Sec:", font=self.text_font).grid(row=0, column=2)
        self.second_entry = tk.Entry(self.entry_frame, width=4, justify="center",
                                     font=self.text_font)
        self.second_entry.grid(row=0, column=3)

        # Timer display
        self.timer_label = tk.Label(root, text="00:00", font=self.timer_font)
        self.timer_label.pack(expand=True)

        # Buttons
        self.button_frame = tk.Frame(root)
        self.button_frame.pack(pady=5)

        self.start_button = tk.Button(self.button_frame, text="Start", font=self.text_font,
                                      command=self.start_timer)
        self.start_button.grid(row=0, column=0, padx=5)

        self.pause_button = tk.Button(self.button_frame, text="Pause", font=self.text_font,
                                      command=self.toggle_pause)
        self.pause_button.grid(row=0, column=1, padx=5)

        self.reset_button = tk.Button(self.button_frame, text="Reset", font=self.text_font,
                                      command=self.reset_timer)
        self.reset_button.grid(row=0, column=2, padx=5)

        # Add Time button (separate row)
        self.add_time_frame = tk.Frame(root)
        self.add_time_frame.pack(pady=2)

        self.add_time_button = tk.Button(self.add_time_frame, text="+1 Min", font=self.text_font,
                                         command=self.add_minute)
        self.add_time_button.grid(row=0, column=0, padx=2)

        self.add_30s_button = tk.Button(self.add_time_frame, text="+30s", font=self.text_font,
                                        command=self.add_30_seconds)
        self.add_30s_button.grid(row=0, column=1, padx=2)

        self.settings_button = tk.Button(self.add_time_frame, text="Settings", font=self.text_font,
                                         command=self.open_settings)
        self.settings_button.grid(row=0, column=2, padx=2)

        self.set_up_resizing()

    def set_up_resizing(self):
        """Open the window at the size its contents need, and scale them with it"""
        # Sizes at scale 1, in whole pixels
        self.font_sizes = [(font, round(self.root.winfo_fpixels(f"{font.cget('size')}p")))
                           for font in (self.clock_font, self.timer_font, self.text_font)]
        for font, pixels in self.font_sizes:
            font.configure(size=-pixels)  # Negative means pixels, not points
        self.paddings = [
            (self.clock_label.pack_configure, "pady", 5),
            (self.entry_frame.pack_configure, "pady", 5),
            (self.button_frame.pack_configure, "pady", 5),
            (self.start_button.grid_configure, "padx", 5),
            (self.pause_button.grid_configure, "padx", 5),
            (self.reset_button.grid_configure, "padx", 5),
            (self.add_time_frame.pack_configure, "pady", 2),
            (self.add_time_button.grid_configure, "padx", 2),
            (self.add_30s_button.grid_configure, "padx", 2),
            (self.settings_button.grid_configure, "padx", 2),
        ]

        self.root.update_idletasks()  # Work out how much room the widgets need
        widest_text = self.timer_font.measure("Time's up!")
        self.base_width = max(self.root.winfo_reqwidth(), widest_text) + 40
        self.base_height = self.root.winfo_reqheight() + 16
        self.root.geometry(f"{self.base_width}x{self.base_height}")
        self.root.minsize(round(self.base_width * self.MIN_SCALE),
                          round(self.base_height * self.MIN_SCALE))
        self.applied_sizes = None
        self.resize(self.base_width, self.base_height)
        self.root.bind("<Configure>", self.on_configure)

    def on_configure(self, event):
        # The window's bindings also receive the events of the widgets inside it
        if event.widget is self.root:
            self.resize(event.width, event.height)

    def resize(self, width, height):
        """Scale text, buttons and spacing to fit a window of this size"""
        scale = min(width / self.base_width, height / self.base_height)
        # Round text down so that it always fits
        text_sizes = [max(1, int(pixels * scale)) for _, pixels in self.font_sizes]
        spaces = [round(pixels * scale) for _, _, pixels in self.paddings]
        if (text_sizes, spaces) == self.applied_sizes:
            return  # The window was only moved, or changed too little to matter
        self.applied_sizes = (text_sizes, spaces)

        for (font, _), size in zip(self.font_sizes, text_sizes):
            font.configure(size=-size)
        for (configure, option, _), space in zip(self.paddings, spaces):
            configure(**{option: space})

    def open_settings(self):
        if self.settings_window and self.settings_window.window.winfo_exists():
            self.settings_window.window.lift()
            self.settings_window.window.focus_set()
        else:
            self.settings_window = SettingsWindow(self)

    def save_settings(self):
        if self.settings_path:
            save_warnings(self.settings_path, self.warnings)

    def update_clock(self):
        now = datetime.now().strftime("%H:%M:%S")
        self.clock_label.config(text=now)
        self.root.after(1000, self.update_clock)  # update every second

    def start_timer(self):
        # Check the input first, so a typo does not disturb a running countdown.
        # Values in the input fields take priority over added time.
        try:
            minutes_input = self.minute_entry.get().strip()
            seconds_input = self.second_entry.get().strip()

            # If either field has content, use input fields (higher priority)
            if minutes_input or seconds_input:
                minutes = int(minutes_input or 0)
                seconds = int(seconds_input or 0)
                new_total = minutes * 60 + seconds
                if new_total <= 0:
                    self.timer_label.config(text="Invalid!")
                    return
                self.cancel_countdown()
                self.total_seconds = new_total
                self.tick_left_ms = 1000
            # Otherwise, if we have time from add buttons, use that
            elif self.total_seconds <= 0:
                self.timer_label.config(text="Invalid!")
                return

        except ValueError:
            self.timer_label.config(text="Invalid!")
            return

        self.run_countdown()

    def toggle_pause(self):
        if self.running:
            # Pause the timer
            self.running = False
            self.cancel_countdown()  # Cancel the scheduled callback
            self.show_time()  # May be showing "Invalid!"
            self.pause_button.config(text="Resume")
        else:
            # Resume the timer
            if self.total_seconds > 0:
                self.run_countdown()

    def reset_timer(self):
        self.running = False
        self.cancel_countdown()  # Cancel any scheduled callback
        self.total_seconds = 0
        self.tick_left_ms = 1000
        self.timer_label.config(text="00:00")
        self.pause_button.config(text="Pause")  # reset label

    def cancel_countdown(self):
        """Cancel any scheduled countdown callback"""
        if self.countdown_job is not None:
            self.root.after_cancel(self.countdown_job)
            self.countdown_job = None
            # Remember the rest of this second, so pausing neither loses nor adds time
            left = round((self.tick_due - monotonic()) * 1000)
            self.tick_left_ms = max(0, min(1000, left))

    def schedule_tick(self, delay_ms):
        self.tick_due = monotonic() + delay_ms / 1000
        # Store the job ID so we can cancel it later
        self.countdown_job = self.root.after(delay_ms, self.countdown)

    def add_minute(self):
        """Add 1 minute to the current timer"""
        # If timer is finished (negative or "Time's up!"), start fresh
        if self.total_seconds < 0:
            self.total_seconds = 60
            self.running = False  # Don't auto-start, wait for Start button
        else:
            self.total_seconds += 60

        # Update display immediately
        mins, secs = divmod(self.total_seconds, 60)
        self.timer_label.config(text=f"{mins:02d}:{secs:02d}")

    def add_30_seconds(self):
        """Add 30 seconds to the current timer"""
        # If timer is finished (negative or "Time's up!"), start fresh
        if self.total_seconds < 0:
            self.total_seconds = 30
            self.running = False  # Don't auto-start, wait for Start button
        else:
            self.total_seconds += 30

        # Update display immediately
        mins, secs = divmod(self.total_seconds, 60)
        self.timer_label.config(text=f"{mins:02d}:{secs:02d}")

    def show_time(self):
        mins, secs = divmod(self.total_seconds, 60)
        self.timer_label.config(text=f"{mins:02d}:{secs:02d}")

    def run_countdown(self):
        """Start or resume counting down from total_seconds"""
        self.cancel_countdown()  # Never leave two countdowns running
        self.running = True
        self.pause_button.config(text="Pause")
        self.show_time()
        self.schedule_tick(self.tick_left_ms)

    def countdown(self):
        """Called when one more second has passed"""
        self.total_seconds -= 1
        if self.total_seconds > 0:
            self.show_time()
            self.schedule_tick(1000)
            if self.total_seconds in self.warnings:
                play_sound(WARNING_SOUND)
        else:  # Timer finished
            self.timer_label.config(text="Time's up!")
            self.running = False
            self.countdown_job = None
            self.tick_left_ms = 1000
            self.pause_button.config(text="Pause")
            play_sound(FINISH_SOUND)


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()  # Stay hidden until the size is set, so it does not jump
    app = TimerApp(root, default_settings_path())
    root.deiconify()
    root.mainloop()
