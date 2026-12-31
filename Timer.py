import atexit
import ctypes
import functools
import io
import json
import math
import os
import shutil
import struct
import tempfile
import tkinter as tk
import uuid
import wave
from datetime import datetime
from pathlib import Path
from time import monotonic
from tkinter import font as tkfont

try:
    import winsound
except ImportError:  # Not on Windows: the app works, without sound
    winsound = None

# The sounds are for a quiet classroom during an assessment: soft, short and calm.
# Tones: (multiple of the note's frequency, loudness from 0 to 1, fading per second)
SOFT = [(1, 0.42, 2.2), (2, 0.1, 4), (3, 0.03, 7)]
WARM = [(1, 0.4, 2.6), (2, 0.07, 5)]
BOWL = [(1, 0.24, 1.1), (1.004, 0.18, 1.1), (2.71, 0.05, 2.5)]
HUM = [(1, 0.42, 0), (2, 0.04, 0)]
TAP = [(1, 0.42, 7), (2, 0.08, 12)]

# Notes: (start, length, frequency in Hz, time to reach full loudness, tone), in seconds
WARNING_TONES = {
    "Soft chime": [(0, 2, 523, 0.012, SOFT)],
    "Two notes": [(0, 1.2, 392, 0.02, WARM), (0.5, 1.6, 523, 0.02, WARM)],
    "Slow bowl": [(0, 3, 330, 0.06, BOWL)],
    "Gentle pulse": [(0, 0.4, 440, 0.09, HUM), (0.6, 0.4, 440, 0.09, HUM)],
    "Light tap": [(0, 0.8, 784, 0.006, TAP)],
}
END_TONES = {
    "Three chimes": [(0, 1.6, 523, 0.012, SOFT), (1, 1.6, 523, 0.012, SOFT),
                     (2, 2.4, 392, 0.012, SOFT)],
}
TONES = {**WARNING_TONES, **END_TONES}
VOICE = "Voice"  # Says how much time is left
WARNING_SOUNDS = [VOICE, *WARNING_TONES]
END_SOUNDS = [VOICE, *END_TONES]

# The sound to play at each number of seconds left, and for any other time
DEFAULT_WARNINGS = {600: VOICE, 60: VOICE, 10: "Soft chime"}
DEFAULT_SOUND = VOICE
DEFAULT_END_SOUND = VOICE
MAX_WARNINGS = 15  # So that the settings window fits on small screens
MAX_WARNING_SECONDS = 99999 * 60 + 59


def make_wav(notes, rate=22050):
    """Return the notes, mixed together, as the bytes of a WAV file"""
    samples = [0.0] * round(rate * max(start + length for start, length, *_ in notes))
    for start, length, frequency, attack, tone in notes:
        first = round(rate * start)
        count = min(round(rate * length), len(samples) - first)
        release = min(0.1, length / 4)
        for multiple, loudness, fading in tone:
            step = 2 * math.pi * frequency * multiple / rate
            for i in range(count):
                time = i / rate
                edge = min(1, time / attack, (count - i) / rate / release)
                edge *= edge * (3 - 2 * edge)  # Rounded, for a soft start and end
                samples[first + i] += (edge * loudness * math.exp(-fading * time)
                                       * math.sin(step * i))
    file = io.BytesIO()
    with wave.open(file, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack(f"<{len(samples)}h", *(int(32767 * s) for s in samples)))
    return file.getvalue()


@functools.cache
def sound_folder():
    """A temporary folder: Windows can only play in the background from a file"""
    folder = Path(tempfile.mkdtemp(prefix="Timer-"))
    atexit.register(remove_sounds, folder)
    return folder


def remove_sounds(folder):
    winsound.PlaySound(None, 0)  # Stop playing, so that the file can be deleted
    shutil.rmtree(folder, ignore_errors=True)


@functools.cache
def windows_voice():
    """Return the function speak(text, flags) of the voice built into Windows"""
    def guid(text):
        return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)

    # The COM object SpVoice, used through its interface ISpVoice. Any failure
    # below, or later in speak(), raises OSError.
    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitialize(None)
    voice = ctypes.c_void_p()
    ole32.CoCreateInstance(guid("96749377-3391-11D2-9EE3-00C04F797396"), None, 1,
                           guid("6C44DF74-72B9-4992-A1EC-EF996E0422D4"), ctypes.byref(voice))
    speak = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_wchar_p, ctypes.c_ulong,
                               ctypes.c_void_p)(20, "Speak")  # 20: its place in ISpVoice
    atexit.register(stop_voice)
    return lambda text, flags: speak(voice, text, flags, None)


SPEAK_IN_BACKGROUND, SPEAK_INSTEAD, SPEAK_XML = 1, 2, 8


def stop_voice():
    if windows_voice.cache_info().currsize:  # Only if it has ever been used
        try:
            windows_voice()("", SPEAK_IN_BACKGROUND | SPEAK_INSTEAD)
        except OSError:
            pass  # It cannot speak at all, and that must not stop the tones


def spoken_text(seconds):
    if seconds == 0:
        return "Time is up. Please stop writing."
    parts = [f"{count} {unit}" + ("s" if count != 1 else "")
             for count, unit in zip(divmod(seconds, 60), ("minute", "second")) if count]
    return " and ".join(parts) + " remaining."


def play_sound(name, seconds):
    """Start a sound, instead of any that is still playing. At the end, seconds is 0."""
    if not winsound:
        return
    try:
        stop_voice()
        if name == VOICE:
            winsound.PlaySound(None, 0)
            try:
                # Prefer an English voice, and speak a little slower than normal
                windows_voice()(f'<voice optional="Language=409"><rate absspeed="-1">'
                                f"{spoken_text(seconds)}</rate></voice>",
                                SPEAK_IN_BACKGROUND | SPEAK_INSTEAD | SPEAK_XML)
                return
            except OSError:  # No voice on this computer: use a tone
                name = "Soft chime" if seconds else "Three chimes"
        path = sound_folder() / f"{name}.wav"
        if not path.exists():
            path.parent.mkdir(exist_ok=True)  # A clean-up program may have deleted it
            unfinished = path.with_suffix(".tmp")
            unfinished.write_bytes(make_wav(TONES[name]))
            unfinished.replace(path)  # So that a cut-off file is never played
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_NODEFAULT)
    except (OSError, RuntimeError):
        pass  # No sound device or full disk: the timer still has to work


def default_settings_path():
    return Path(os.environ.get("APPDATA") or Path.home()) / "Timer" / "settings.json"


def load_settings(path):
    """Return the warnings and the end sound, using the defaults for what is unusable"""
    try:
        # utf-8-sig also reads files that Notepad saved with a byte order mark
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(saved["warnings"], list):
            warnings = {}
            for warning in saved["warnings"]:
                if type(warning) is int:  # Version 1.1.0 saved only the seconds
                    warning = {"seconds": warning, "sound": None}
                seconds, sound = warning["seconds"], warning["sound"]
                if type(seconds) is not int or not 0 < seconds <= MAX_WARNING_SECONDS:
                    raise ValueError(seconds)
                if sound not in WARNING_SOUNDS:
                    sound = DEFAULT_WARNINGS.get(seconds, DEFAULT_SOUND)
                warnings[seconds] = sound
            end_sound = saved.get("end_sound")
            return (dict(sorted(warnings.items(), reverse=True)[:MAX_WARNINGS]),
                    end_sound if end_sound in END_SOUNDS else DEFAULT_END_SOUND)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return dict(DEFAULT_WARNINGS), DEFAULT_END_SOUND


def save_settings(path, warnings, end_sound):
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = [{"seconds": seconds, "sound": sound} for seconds, sound in warnings.items()]
    path.write_text(json.dumps({"warnings": saved, "end_sound": end_sound}), encoding="utf-8")


class SettingsWindow:
    """Lets the user edit, add and remove the warnings, and choose the end sound"""

    def __init__(self, app):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.withdraw()  # Windows ignores the position if it is already shown
        self.window.title("Timer settings")
        self.window.resizable(False, False)
        self.window.transient(app.root)
        self.window.attributes("-topmost", True)  # Or the timer would cover it

        tk.Label(self.window, text="Give a warning when this much time is left.\n"
                                   "Choosing a sound plays it.").pack(padx=15, pady=(10, 5))

        self.rows = []  # (frame, minute entry, second entry, sound variable)
        self.rows_frame = tk.Frame(self.window)
        self.rows_frame.pack()
        self.no_warnings_label = tk.Label(self.rows_frame, text="No warnings")

        self.add_button = tk.Button(self.window, text="Add warning", command=self.add_row)
        self.add_button.pack(pady=5)

        end_frame = tk.Frame(self.window)
        end_frame.pack(pady=5)
        tk.Label(end_frame, text="When time is up:").pack(side="left")
        self.end_sound = tk.StringVar(end_frame, app.end_sound)
        self.add_sound_menu(end_frame, self.end_sound, END_SOUNDS, lambda: 0)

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

        for seconds, sound in app.warnings.items():
            self.add_row(*divmod(seconds, 60), sound)
        self.rows_changed()
        self.keep_on_screen(app.root.winfo_rootx(), app.root.winfo_rooty())
        self.window.deiconify()
        self.window.focus_set()

    def on_enter(self, event):
        if isinstance(event.widget, tk.Button):
            event.widget.invoke()  # Enter on Cancel must not save
        elif not isinstance(event.widget, tk.Menubutton):  # Space opens a sound menu
            self.save()

    def add_sound_menu(self, frame, variable, sounds, get_seconds):
        menu = tk.OptionMenu(frame, variable, *sounds,
                             command=lambda name: play_sound(name, get_seconds()))
        menu.config(width=max(map(len, WARNING_SOUNDS + END_SOUNDS)), takefocus=True, pady=2)
        menu.pack(side="left", padx=(8, 0))

    def add_row(self, minutes="", seconds="", sound=DEFAULT_SOUND):
        frame = tk.Frame(self.rows_frame)
        frame.pack(pady=2)
        entries = []
        for text, value in (("Min:", minutes), ("Sec:", seconds)):
            tk.Label(frame, text=text).pack(side="left")
            entry = tk.Entry(frame, width=5, justify="center")
            entry.insert(0, value)
            entry.pack(side="left")
            entries.append(entry)
        sound_variable = tk.StringVar(frame, sound)
        # With no usable time typed yet, the voice says a minute as an example
        self.add_sound_menu(frame, sound_variable, WARNING_SOUNDS,
                            lambda: self.read_time(*entries)[0] or 60)
        row = (frame, *entries, sound_variable)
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

    def read_time(self, minute_entry, second_entry):
        """Return (seconds, None), (None, what is wrong), or (None, None) if empty"""
        texts = [minute_entry.get().strip(), second_entry.get().strip()]
        if texts == ["", ""]:
            return None, None
        if not all(text == "" or (text.isascii() and text.isdigit() and len(text) <= 5)
                   for text in texts):
            return None, "Use whole numbers of up to 5 digits."
        minutes, seconds = (int(text or 0) for text in texts)
        total = minutes * 60 + seconds
        if total == 0:
            return None, "A warning needs at least 1 second."
        if total > MAX_WARNING_SECONDS:
            return None, "This time is too long."
        return total, None

    def save(self):
        warnings = {}
        for _, minute_entry, second_entry, sound_variable in self.rows:
            seconds, problem = self.read_time(minute_entry, second_entry)
            if problem:
                self.message_label.config(text=problem)
                minute_entry.focus_set()
                return
            if seconds:  # An empty row is no warning
                warnings[seconds] = sound_variable.get()

        self.app.warnings = dict(sorted(warnings.items(), reverse=True))
        self.app.end_sound = self.end_sound.get()
        try:
            self.app.save_settings()
        except OSError:
            self.message_label.config(text="In use now, but could not be saved for next time.")
            return
        self.window.destroy()


class TimerApp:
    MIN_SCALE = 0.7  # Smallest window, compared with the size it opens at

    def __init__(self, root, settings_path=None):
        """Without a settings_path, settings are neither loaded nor saved"""
        self.root = root
        self.settings_path = settings_path
        self.warnings, self.end_sound = dict(DEFAULT_WARNINGS), DEFAULT_END_SOUND
        if settings_path:
            self.warnings, self.end_sound = load_settings(settings_path)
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
            save_settings(self.settings_path, self.warnings, self.end_sound)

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
                play_sound(self.warnings[self.total_seconds], self.total_seconds)
        else:  # Timer finished
            self.timer_label.config(text="Time's up!")
            self.running = False
            self.countdown_job = None
            self.tick_left_ms = 1000
            self.pause_button.config(text="Pause")
            play_sound(self.end_sound, 0)


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()  # Stay hidden until the size is set, so it does not jump
    app = TimerApp(root, default_settings_path())
    root.deiconify()
    root.mainloop()
