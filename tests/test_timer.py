"""Tests for Timer.py.

The app is driven through its real tkinter widgets. Only the scheduler is
replaced, so a "10 minute" countdown runs instantly.

Tests marked @unittest.expectedFailure describe the CORRECT behaviour for a bug
that is still open (see the matching ID in docs/STATUS.md). When a bug gets
fixed its test reports "unexpected success" and the run fails: remove the
decorator so the test guards the fix from then on.
"""
import io
import json
import re
import shutil
import struct
import sys
import tempfile
import time
import tkinter as tk
import unittest
import wave
from pathlib import Path
from tkinter import font as tkfont
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import Timer  # noqa: E402
from Timer import DEFAULT_WARNINGS, VOICE, TimerApp  # noqa: E402


class FakeTimeRoot(tk.Tk):
    """A real, hidden Tk window whose after() queue runs on simulated time."""

    def __init__(self):
        self.now_ms = 0
        self.jobs = {}
        self.next_id = 0
        super().__init__()
        self.withdraw()

    def after(self, ms, func=None, *args):
        self.next_id += 1
        job_id = f"fake#{self.next_id}"
        self.jobs[job_id] = (self.now_ms + ms, self.next_id, lambda: func(*args))
        return job_id

    def after_cancel(self, job_id):
        self.jobs.pop(job_id, None)

    def advance(self, seconds):
        end = self.now_ms + int(seconds * 1000)
        while True:
            due = [(when, order, job_id)
                   for job_id, (when, order, _) in self.jobs.items() if when <= end]
            if not due:
                break
            when, _, job_id = min(due)
            self.now_ms = when
            self.jobs.pop(job_id)[2]()
        self.now_ms = end


class TimerTestCase(unittest.TestCase):
    def setUp(self):
        self.root = FakeTimeRoot()
        self.addCleanup(self.root.destroy)
        clock = mock.patch("Timer.monotonic", lambda: self.root.now_ms / 1000)
        clock.start()
        self.addCleanup(clock.stop)
        self.sounds = []  # (seconds since the start, sound, seconds left), not played
        sound = mock.patch("Timer.play_sound", lambda name, seconds: self.sounds.append(
            (self.root.now_ms / 1000, name, seconds)))
        sound.start()
        self.addCleanup(sound.stop)
        self.app = TimerApp(self.root)

    def show_unseen(self):
        """Really open the window, but transparent, off screen and not in the taskbar.

        Seeing it jump between sizes would be a fast flicker, which can trigger
        seizures.
        """
        self.root.attributes("-alpha", 0)
        self.root.attributes("-toolwindow", True)
        self.root.geometry("+-3000+0")
        self.root.deiconify()
        self.root.update()

    def enter(self, minutes="", seconds=""):
        for entry, value in ((self.app.minute_entry, minutes),
                             (self.app.second_entry, seconds)):
            entry.delete(0, "end")
            entry.insert(0, value)

    def start(self, minutes="", seconds=""):
        self.enter(minutes, seconds)
        self.app.start_button.invoke()

    @property
    def display(self):
        return self.app.timer_label["text"]

    @property
    def pause_text(self):
        return self.app.pause_button["text"]

    def countdown_jobs(self):
        """Scheduled callbacks other than the wall clock's."""
        return len(self.root.jobs) - 1


class InitialStateTests(TimerTestCase):
    def test_starts_idle(self):
        self.assertEqual(self.display, "00:00")
        self.assertEqual(self.pause_text, "Pause")
        self.assertFalse(self.app.running)

    def test_window_is_titled_and_always_on_top(self):
        self.assertEqual(self.root.title(), "Timer")
        self.assertTrue(self.root.attributes("-topmost"))

    def test_clock_shows_time_and_keeps_rescheduling(self):
        self.assertTrue(re.fullmatch(r"\d\d:\d\d:\d\d", self.app.clock_label["text"]))
        self.app.clock_label.config(text="stale")
        self.root.advance(1)
        self.assertNotEqual(self.app.clock_label["text"], "stale")
        self.assertEqual(len(self.root.jobs), 1)


class StartTests(TimerTestCase):
    def test_minutes_and_seconds(self):
        self.start("1", "30")
        self.assertEqual(self.display, "01:30")
        self.assertTrue(self.app.running)

    def test_minutes_only(self):
        self.start(minutes="2")
        self.assertEqual(self.display, "02:00")

    def test_seconds_only(self):
        self.start(seconds="5")
        self.assertEqual(self.display, "00:05")

    def test_seconds_over_59_roll_into_minutes(self):
        self.start(seconds="90")
        self.assertEqual(self.display, "01:30")

    def test_surrounding_spaces_are_ignored(self):
        self.start(" 1 ", " 5 ")
        self.assertEqual(self.display, "01:05")

    def test_over_an_hour_is_shown_in_minutes(self):
        self.start(minutes="120")
        self.assertEqual(self.display, "120:00")

    def test_invalid_input_is_rejected(self):
        for minutes, seconds in (("", ""), ("0", "0"), ("abc", ""), ("1.5", ""),
                                 ("1", "x"), ("-1", "")):
            with self.subTest(minutes=minutes, seconds=seconds):
                self.start(minutes, seconds)
                self.assertEqual(self.display, "Invalid!")
                self.assertFalse(self.app.running)

    def test_restarting_does_not_leave_two_countdowns(self):
        """Regression: 'fixed bug with multiple loops' (f5e667b)."""
        self.start(seconds="30")
        self.app.start_button.invoke()
        self.app.start_button.invoke()
        self.assertEqual(self.countdown_jobs(), 1)
        self.root.advance(5)
        self.assertEqual(self.display, "00:25")

    def test_bug_T3_bad_input_while_running_leaves_consistent_state(self):
        # Either outcome is fine (keep counting, or stop), but not "running"
        # with nothing scheduled, which is a frozen timer.
        self.start(minutes="5")
        self.root.advance(3)
        self.start(minutes="x")
        self.assertEqual(self.app.running, self.countdown_jobs() == 1)

    def test_bad_input_while_running_does_not_stop_the_countdown(self):
        self.start(minutes="5")
        self.start(minutes="x")
        self.assertEqual(self.display, "Invalid!")
        self.root.advance(1)
        self.assertEqual(self.display, "04:59")

    def test_start_with_empty_boxes_while_running_loses_no_time(self):
        self.app.add_time_button.invoke()
        self.app.start_button.invoke()
        self.root.advance(20)
        for _ in range(4):
            self.app.start_button.invoke()
            self.root.advance(0.5)
        self.assertEqual(self.display, "00:38")
        self.assertEqual(self.countdown_jobs(), 1)

    @unittest.expectedFailure
    def test_bug_T6_negative_part_is_rejected(self):
        self.start("1", "-30")
        self.assertEqual(self.display, "Invalid!")


class CountdownTests(TimerTestCase):
    def test_ticks_once_per_second(self):
        self.start("1", "1")
        seen = [self.display]
        for _ in range(3):
            self.root.advance(1)
            seen.append(self.display)
        self.assertEqual(seen, ["01:01", "01:00", "00:59", "00:58"])

    def test_finishes_exactly_on_time(self):
        self.start(seconds="3")
        self.root.advance(2.999)
        self.assertEqual(self.display, "00:01")
        self.root.advance(0.001)
        self.assertEqual(self.display, "Time's up!")

    def test_finished_state_is_clean(self):
        self.start(seconds="2")
        self.root.advance(10)
        self.assertEqual(self.display, "Time's up!")
        self.assertFalse(self.app.running)
        self.assertEqual(self.pause_text, "Pause")
        self.assertEqual(self.countdown_jobs(), 0)

    def test_can_start_again_after_finishing(self):
        self.start(seconds="2")
        self.root.advance(5)
        self.app.start_button.invoke()
        self.assertEqual(self.display, "00:02")
        self.assertTrue(self.app.running)


class PauseTests(TimerTestCase):
    def test_pause_freezes_display(self):
        self.start(seconds="10")
        self.root.advance(3)
        self.app.pause_button.invoke()
        self.root.advance(60)
        self.assertEqual(self.display, "00:07")
        self.assertEqual(self.pause_text, "Resume")

    def test_resume_counts_down_to_the_end(self):
        self.start(seconds="10")
        self.app.pause_button.invoke()
        self.app.pause_button.invoke()
        self.assertEqual(self.pause_text, "Pause")
        self.root.advance(10)
        self.assertEqual(self.display, "Time's up!")

    def test_pausing_mid_second_neither_loses_nor_adds_time(self):
        self.start(seconds="10")
        for _ in range(5):
            self.root.advance(0.9)
            self.app.pause_button.invoke()
            self.root.advance(7)
            self.app.pause_button.invoke()
        self.root.advance(5.499)  # 4.5 s have run so far
        self.assertEqual(self.display, "00:01")
        self.root.advance(0.001)
        self.assertEqual(self.display, "Time's up!")

    def test_a_new_countdown_begins_with_a_full_second(self):
        def pause_then_reset():
            self.app.pause_button.invoke()
            self.app.reset_button.invoke()

        for name, interrupt in (("restart", lambda: None),
                                ("pause", self.app.pause_button.invoke),
                                ("reset", self.app.reset_button.invoke),
                                ("pause then reset", pause_then_reset)):
            with self.subTest(after=name):
                self.start(seconds="10")
                self.root.advance(2.7)
                interrupt()
                self.start(seconds="5")
                self.root.advance(0.999)
                self.assertEqual(self.display, "00:05")
                self.root.advance(0.001)
                self.assertEqual(self.display, "00:04")

    def test_pause_replaces_invalid_message_with_the_time(self):
        self.start(minutes="5")
        self.start(minutes="x")
        self.app.pause_button.invoke()
        self.assertEqual(self.display, "05:00")

    def test_pause_when_idle_does_nothing(self):
        self.app.pause_button.invoke()
        self.assertEqual(self.display, "00:00")
        self.assertEqual(self.pause_text, "Pause")
        self.assertFalse(self.app.running)

    def test_bug_T1_pause_and_resume_does_not_lose_time(self):
        self.start(seconds="10")
        for _ in range(3):
            self.app.pause_button.invoke()
            self.app.pause_button.invoke()
        self.assertEqual(self.display, "00:10")

    def test_bug_T2_resume_works_during_last_second(self):
        self.start(seconds="3")
        self.root.advance(2)
        self.app.pause_button.invoke()
        self.app.pause_button.invoke()
        self.root.advance(2)
        self.assertEqual(self.display, "Time's up!")

    @unittest.expectedFailure
    def test_bug_T5_pause_does_not_start_an_unstarted_timer(self):
        self.app.add_time_button.invoke()
        self.app.pause_button.invoke()
        self.assertFalse(self.app.running)


class ResetTests(TimerTestCase):
    def test_reset_while_running(self):
        self.start(seconds="10")
        self.root.advance(2)
        self.app.reset_button.invoke()
        self.assertEqual(self.countdown_jobs(), 0)
        self.root.advance(5)
        self.assertEqual(self.display, "00:00")
        self.assertFalse(self.app.running)

    def test_reset_while_paused_restores_button(self):
        self.start(seconds="10")
        self.app.pause_button.invoke()
        self.app.reset_button.invoke()
        self.assertEqual(self.display, "00:00")
        self.assertEqual(self.pause_text, "Pause")

    def test_reset_keeps_typed_values(self):
        self.start("1", "15")
        self.app.reset_button.invoke()
        self.app.start_button.invoke()
        self.assertEqual(self.display, "01:15")


class AddTimeTests(TimerTestCase):
    def test_add_when_idle_accumulates_without_starting(self):
        self.app.add_time_button.invoke()
        self.app.add_30s_button.invoke()
        self.assertEqual(self.display, "01:30")
        self.assertFalse(self.app.running)
        self.assertEqual(self.countdown_jobs(), 0)

    def test_added_time_can_be_started(self):
        self.app.add_30s_button.invoke()
        self.app.start_button.invoke()
        self.root.advance(30)
        self.assertEqual(self.display, "Time's up!")

    def test_add_after_finish_starts_from_zero(self):
        self.start(seconds="1")
        self.root.advance(5)
        self.app.add_30s_button.invoke()
        self.assertEqual(self.display, "00:30")
        self.assertFalse(self.app.running)

    def test_add_while_running_keeps_one_countdown(self):
        self.start(seconds="10")
        self.app.add_time_button.invoke()
        self.assertTrue(self.app.running)
        self.assertEqual(self.countdown_jobs(), 1)

    def test_typed_values_take_priority_over_added_time(self):
        """Current, deliberate behaviour per the comments in start_timer()."""
        self.enter(minutes="5")
        self.app.add_time_button.invoke()
        self.app.start_button.invoke()
        self.assertEqual(self.display, "05:00")

    def test_bug_T1_add_while_running_adds_the_full_amount(self):
        self.start(seconds="10")
        self.app.add_time_button.invoke()
        self.assertEqual(self.display, "01:10")

    def test_bug_T4_start_during_last_second_of_added_time(self):
        self.app.add_30s_button.invoke()
        self.app.start_button.invoke()
        self.root.advance(29)
        self.app.start_button.invoke()
        self.assertNotEqual(self.display, "Invalid!")
        self.root.advance(30)
        self.assertEqual(self.display, "Time's up!")

    @unittest.expectedFailure
    def test_bug_T10_time_added_after_finish_can_be_started(self):
        self.start(minutes="5")
        self.root.advance(300)
        self.app.add_time_button.invoke()
        self.app.start_button.invoke()
        self.assertEqual(self.display, "01:00")


class ResizeTests(TimerTestCase):
    def resize_window(self, factor_x, factor_y=None):
        """Resize the real window and let Tk react to it."""
        self.show_unseen()
        width = round(self.app.base_width * factor_x)
        height = round(self.app.base_height * (factor_y or factor_x))
        self.root.geometry(f"{width}x{height}")
        self.root.update()
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()),
                         (width, height))

    def text_widgets(self):
        app = self.app
        return [app.clock_label, app.timer_label, *app.entry_frame.winfo_children(),
                *app.button_frame.winfo_children(), *app.add_time_frame.winfo_children()]

    def text_heights(self):
        return [tkfont.Font(self.root, widget["font"]).metrics("linespace")
                for widget in self.text_widgets()]

    def test_clock_is_larger_than_the_labels_but_smaller_than_the_timer(self):
        clock, timer, *others = self.text_heights()
        self.assertGreater(clock, 1.5 * max(others))
        self.assertLess(clock, timer)

    def test_every_text_grows_and_shrinks_with_the_window(self):
        self.resize_window(1)
        normal = self.text_heights()
        self.assertEqual(len(normal), 12)
        for factor in (2, 0.75):
            with self.subTest(factor=factor):
                self.resize_window(factor)
                for before, after in zip(normal, self.text_heights()):
                    self.assertAlmostEqual(after / before, factor, delta=0.2)
        self.resize_window(1)
        self.assertEqual(self.text_heights(), normal)

    def test_buttons_grow_with_the_window(self):
        self.resize_window(1)
        width, height = (self.app.start_button.winfo_width(),
                         self.app.start_button.winfo_height())
        self.resize_window(2)
        self.assertGreater(self.app.start_button.winfo_width(), 1.6 * width)
        self.assertGreater(self.app.start_button.winfo_height(), 1.6 * height)

    def test_the_tighter_direction_sets_the_size(self):
        self.resize_window(1)
        normal = self.text_heights()
        for factors in ((3, 1), (1, 3)):
            with self.subTest(factors=factors):
                self.resize_window(*factors)
                self.assertEqual(self.text_heights(), normal)

    def test_contents_fit_at_every_size(self):
        self.app.pause_button.config(text="Resume")  # The widest texts
        self.app.timer_label.config(text="Time's up!")
        for percent in range(70, 401, 5):
            width = round(self.app.base_width * percent / 100)
            height = round(self.app.base_height * percent / 100)
            self.app.resize(width, height)
            self.root.update_idletasks()
            with self.subTest(percent=percent):
                self.assertLessEqual(self.root.winfo_reqwidth(), width)
                self.assertLessEqual(self.root.winfo_reqheight(), height)

    def test_window_opens_at_its_final_size(self):
        with mock.patch.object(self.app.clock_font, "configure") as configure:
            self.show_unseen()
        configure.assert_not_called()
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()),
                         (self.app.base_width, self.app.base_height))

    def test_text_is_not_redrawn_when_its_size_stays_the_same(self):
        self.resize_window(2)
        for name, geometry in (("moved", "+-2900+50"),
                               ("widened", f"{self.app.base_width * 3}x"
                                           f"{self.app.base_height * 2}")):
            with (self.subTest(name),
                  mock.patch.object(self.app.clock_font, "configure") as configure):
                self.root.geometry(geometry)
                self.root.update()
                configure.assert_not_called()

    def test_window_cannot_be_made_too_small_to_read(self):
        self.assertEqual(self.root.minsize(), (round(self.app.base_width * 0.7),
                                               round(self.app.base_height * 0.7)))

    def test_resizing_does_not_disturb_a_countdown(self):
        self.start(seconds="10")
        self.root.advance(3)
        self.resize_window(2)
        self.assertEqual(self.display, "00:07")
        self.assertEqual(self.countdown_jobs(), 1)
        self.root.advance(7)
        self.assertEqual(self.display, "Time's up!")


class SoundTests(TimerTestCase):
    def test_default_warnings_and_end_sound(self):
        self.start(minutes="11")
        self.root.advance(700)
        self.assertEqual(self.sounds, [(60, VOICE, 600), (600, VOICE, 60),
                                       (650, "Soft chime", 10), (660, VOICE, 0)])

    def test_no_warning_for_the_time_the_countdown_starts_from(self):
        self.start(minutes="1")
        self.root.advance(49.9)
        self.assertEqual(self.sounds, [])
        self.root.advance(0.1)
        self.assertEqual(self.sounds, [(50, "Soft chime", 10)])

    def test_custom_warnings(self):
        self.app.warnings = {25: "Two notes", 5: "Slow bowl"}
        self.app.end_sound = "Three chimes"
        self.start(seconds="30")
        self.root.advance(30)
        self.assertEqual(self.sounds, [(5, "Two notes", 25), (25, "Slow bowl", 5),
                                       (30, "Three chimes", 0)])

    def test_without_warnings_only_the_end_sounds(self):
        self.app.warnings = {}
        self.start(minutes="11")
        self.root.advance(660)
        self.assertEqual(self.sounds, [(660, VOICE, 0)])

    def test_pausing_at_a_warning_does_not_repeat_it(self):
        self.start(seconds="12")
        self.root.advance(2)
        for _ in range(4):
            self.app.pause_button.invoke()
        self.assertEqual(self.sounds, [(2, "Soft chime", 10)])

    def test_reset_is_silent(self):
        self.start(seconds="12")
        self.root.advance(1)
        self.app.reset_button.invoke()
        self.root.advance(20)
        self.assertEqual(self.sounds, [])


class PlaySoundTests(unittest.TestCase):
    """play_sound() itself, with the Windows sound module and voice replaced."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.speak = mock.Mock()
        voice = mock.Mock(return_value=self.speak)
        voice.cache_info.return_value.currsize = 1
        for name, replacement in (
                ("sound_folder", lambda: self.folder), ("windows_voice", voice),
                ("winsound", mock.Mock(SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4))):
            patch = mock.patch(f"Timer.{name}", replacement)
            patch.start()
            self.addCleanup(patch.stop)

    def played(self):
        """The names of the files played since the last call."""
        calls = [call.args for call in Timer.winsound.PlaySound.call_args_list]
        Timer.winsound.PlaySound.reset_mock()
        return [Path(file).stem for file, _ in calls if file]

    def test_plays_a_file_without_waiting(self):
        for _ in range(2):  # The second time, the file is already there
            Timer.play_sound("Slow bowl", 10)
            Timer.winsound.PlaySound.assert_called_once_with(
                str(self.folder / "Slow bowl.wav"), 1 | 2 | 4)
            Timer.winsound.PlaySound.reset_mock()
        self.assertEqual((self.folder / "Slow bowl.wav").read_bytes(),
                         Timer.make_wav(Timer.TONES["Slow bowl"]))

    def test_tones_are_different_calm_and_loud_enough(self):
        files = {name: Timer.make_wav(notes) for name, notes in Timer.TONES.items()}
        self.assertEqual(len(set(files.values())), 6)
        for name, content in files.items():
            with self.subTest(name), wave.open(io.BytesIO(content)) as wav:
                self.assertLess(wav.getnframes() / wav.getframerate(), 5)
                data = wav.readframes(wav.getnframes())
                samples = struct.unpack(f"<{len(data) // 2}h", data)
                peak = max(map(abs, samples)) / 32767
                self.assertGreater(peak, 0.4)
                self.assertLess(peak, 0.6)
                # No sudden start: the first 2 ms stay quiet
                self.assertLess(max(map(abs, samples[:44])) / 32767, 0.15)

    def test_every_default_and_choice_exists(self):
        self.assertEqual(len(Timer.WARNING_TONES), 5)
        self.assertLessEqual({Timer.DEFAULT_SOUND, *DEFAULT_WARNINGS.values()},
                             set(Timer.WARNING_SOUNDS))
        self.assertIn(Timer.DEFAULT_END_SOUND, Timer.END_SOUNDS)
        self.assertEqual({*Timer.WARNING_SOUNDS, *Timer.END_SOUNDS} - {VOICE}, set(Timer.TONES))

    def test_spoken_text(self):
        for seconds, text in ((600, "10 minutes remaining."), (60, "1 minute remaining."),
                              (10, "10 seconds remaining."), (1, "1 second remaining."),
                              (150, "2 minutes and 30 seconds remaining."),
                              (61, "1 minute and 1 second remaining."),
                              (0, "Time is up. Please stop writing.")):
            self.assertEqual(Timer.spoken_text(seconds), text)

    def test_voice_speaks_in_the_background_instead_of_other_sounds(self):
        Timer.play_sound(VOICE, 600)
        Timer.winsound.PlaySound.assert_called_once_with(None, 0)
        text, flags = self.speak.call_args.args
        self.assertIn(">10 minutes remaining.<", text)
        self.assertEqual(flags, 1 | 2 | 8)

    def test_a_tone_stops_the_voice(self):
        Timer.play_sound("Light tap", 10)
        self.speak.assert_called_once_with("", 1 | 2)
        self.assertEqual(self.played(), ["Light tap"])

    def test_the_voice_is_not_started_just_to_stop_it(self):
        Timer.windows_voice.cache_info.return_value.currsize = 0
        Timer.play_sound("Light tap", 10)
        Timer.windows_voice.assert_not_called()

    def test_without_a_voice_a_tone_plays(self):
        Timer.windows_voice.cache_info.return_value.currsize = 0
        Timer.windows_voice.side_effect = OSError("Class not registered")
        Timer.play_sound(VOICE, 600)
        self.assertEqual(self.played(), ["Soft chime"])
        Timer.play_sound(VOICE, 0)
        self.assertEqual(self.played(), ["Three chimes"])

    def test_a_voice_that_cannot_speak_does_not_silence_the_tones(self):
        self.speak.side_effect = OSError("No voice found")
        for name, seconds, tone in ((VOICE, 600, "Soft chime"), (VOICE, 60, "Soft chime"),
                                    ("Light tap", 10, "Light tap"), (VOICE, 0, "Three chimes")):
            Timer.play_sound(name, seconds)
            self.assertEqual(self.played(), [tone])
        Timer.stop_voice()  # Also runs when the app closes

    def test_a_missing_sound_device_is_ignored(self):
        Timer.winsound.PlaySound.side_effect = RuntimeError("Failed to play sound")
        self.speak.side_effect = OSError("No audio device")
        for name in ("Light tap", VOICE):
            Timer.play_sound(name, 10)

    def test_sounds_come_back_after_their_folder_is_deleted(self):
        self.folder = self.folder / "sounds"
        for _ in range(2):
            Timer.play_sound("Three chimes", 0)
            self.assertEqual(self.played(), ["Three chimes"])
            self.assertTrue((self.folder / "Three chimes.wav").exists())
            shutil.rmtree(self.folder)

    def test_a_folder_that_cannot_be_written_is_ignored(self):
        self.folder = self.folder / "file"
        self.folder.write_text("a file where the folder should be")
        Timer.play_sound("Light tap", 10)
        self.assertEqual(self.played(), [])

    def test_a_partly_written_sound_is_not_kept(self):
        def disk_full(path, content):
            path.open("wb").close()
            raise OSError("No space left on device")

        with mock.patch("Timer.Path.write_bytes", disk_full):
            Timer.play_sound("Light tap", 10)
        self.assertEqual(self.played(), [])
        Timer.play_sound("Light tap", 10)
        self.assertEqual(self.played(), ["Light tap"])
        self.assertEqual((self.folder / "Light tap.wav").read_bytes(),
                         Timer.make_wav(Timer.TONES["Light tap"]))

    def test_works_without_the_windows_sound_module(self):
        with mock.patch("Timer.winsound", None):
            Timer.play_sound("Light tap", 10)
            Timer.play_sound(VOICE, 10)
        self.speak.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_sound_files_are_removed_after_stopping_the_sound(self):
        Timer.play_sound("Light tap", 10)
        Timer.remove_sounds(self.folder)
        Timer.winsound.PlaySound.assert_called_with(None, 0)
        self.assertFalse(self.folder.exists())
        self.folder.mkdir()  # For the clean-up of this test


class WindowsVoiceTests(unittest.TestCase):
    def test_the_real_voice_accepts_text_and_is_stopped_at_exit(self):
        Timer.windows_voice.cache_clear()
        self.addCleanup(Timer.windows_voice.cache_clear)
        with mock.patch("Timer.atexit.register") as register:
            try:
                speak = Timer.windows_voice()
                speak('<volume level="0">1 minute remaining.</volume>', 1 | 2 | 8)
                speak("", 1 | 2)
            except OSError as error:
                self.skipTest(f"No voice on this computer: {error}")
        register.assert_called_once_with(Timer.stop_voice)


class SoundFolderTests(unittest.TestCase):
    def test_one_folder_is_made_and_removed_at_exit(self):
        Timer.sound_folder.cache_clear()
        self.addCleanup(Timer.sound_folder.cache_clear)
        with (mock.patch("Timer.tempfile.mkdtemp", return_value="sounds") as mkdtemp,
              mock.patch("Timer.atexit.register") as register):
            self.assertEqual(Timer.sound_folder(), Path("sounds"))
            self.assertEqual(Timer.sound_folder(), Path("sounds"))
        mkdtemp.assert_called_once()
        register.assert_called_once_with(Timer.remove_sounds, Path("sounds"))


class UnseenToplevel(tk.Toplevel):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.attributes("-alpha", 0)


class SettingsTests(TimerTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new folder" / "settings.json"
        self.app.settings_path = self.path

    def open(self):
        # The dialog stays hidden, because the window it belongs to is
        self.app.settings_button.invoke()
        return self.app.settings_window

    def fill(self, settings, *values):
        """Make the rows exactly these (minutes, seconds)."""
        while settings.rows:
            self.remove(settings, 0)
        for minutes, seconds in values:
            settings.add_button.invoke()
            _, minute_entry, second_entry, _ = settings.rows[-1]
            minute_entry.insert(0, minutes)
            second_entry.insert(0, seconds)

    def remove(self, settings, index):
        settings.rows[index][0].winfo_children()[-1].invoke()

    def is_open(self, settings):
        return bool(settings.window.winfo_exists())

    def test_shows_the_current_warnings(self):
        rows = self.open().rows
        self.assertEqual([(m.get(), s.get(), sound.get()) for _, m, s, sound in rows],
                         [("10", "0", VOICE), ("1", "0", VOICE), ("0", "10", "Soft chime")])

    def test_save_applies_and_remembers(self):
        settings = self.open()
        self.fill(settings, ("", "5"), ("2", "30"), ("", "90"), ("1", "30"), ("", ""))
        settings.save_button.invoke()
        self.assertFalse(self.is_open(settings))
        expected = [(150, VOICE), (90, VOICE), (5, VOICE)]  # Longest first
        self.assertEqual(list(self.app.warnings.items()), expected)
        self.assertEqual(list(Timer.load_settings(self.path)[0].items()), expected)

    def sound_menu(self, settings, frame):
        """The menu of the sounds that can be chosen in this frame."""
        button, = [widget for widget in frame.winfo_children()
                   if isinstance(widget, tk.OptionMenu)]
        return settings.window.nametowidget(button["menu"])

    def labels(self, menu):
        return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)]

    def test_each_warning_has_its_own_sound(self):
        settings = self.open()
        self.fill(settings, ("2", ""), ("1", ""), ("", ""), ("x", ""))
        menus = [self.sound_menu(settings, row[0]) for row in settings.rows]
        self.assertEqual(self.labels(menus[0]), ["Voice", "Soft chime", "Two notes", "Slow bowl",
                                                 "Gentle pulse", "Light tap"])
        menus[0].invoke(2)
        for menu in menus[1:]:
            menu.invoke(0)
        # Choosing plays it, for the typed time or else for a minute as an example
        self.assertEqual(self.sounds, [(0, "Two notes", 120), (0, VOICE, 60), (0, VOICE, 60),
                                       (0, VOICE, 60)])
        self.remove(settings, 3)
        settings.save_button.invoke()
        self.assertEqual(self.app.warnings, {120: "Two notes", 60: VOICE})
        self.assertEqual(Timer.load_settings(self.path)[0], {120: "Two notes", 60: VOICE})

    def test_with_the_same_time_twice_the_last_sound_wins(self):
        settings = self.open()
        self.fill(settings, ("1", ""), ("", "60"))
        settings.rows[1][3].set("Light tap")
        settings.save_button.invoke()
        self.assertEqual(self.app.warnings, {60: "Light tap"})

    def test_end_sound_can_be_chosen(self):
        settings = self.open()
        frame, = [widget for widget in settings.window.winfo_children()
                  if any(isinstance(child, tk.OptionMenu) for child in widget.winfo_children())]
        menu = self.sound_menu(settings, frame)
        self.assertEqual(self.labels(menu), ["Voice", "Three chimes"])
        menu.invoke(1)
        self.assertEqual(self.sounds, [(0, "Three chimes", 0)])
        self.assertEqual(self.app.end_sound, VOICE)  # Not before Save
        settings.save_button.invoke()
        self.assertEqual(self.app.end_sound, "Three chimes")
        self.assertEqual(Timer.load_settings(self.path), (DEFAULT_WARNINGS, "Three chimes"))
        self.assertEqual(self.open().end_sound.get(), "Three chimes")

    def test_one_warning_can_be_removed(self):
        settings = self.open()
        self.remove(settings, 1)
        settings.save_button.invoke()
        self.assertEqual(self.app.warnings, {600: VOICE, 10: "Soft chime"})

    def test_all_warnings_can_be_removed(self):
        settings = self.open()
        self.assertEqual(settings.no_warnings_label.winfo_manager(), "")
        self.fill(settings)
        self.assertEqual(settings.no_warnings_label.winfo_manager(), "pack")
        settings.save_button.invoke()
        self.assertEqual(self.app.warnings, {})
        self.assertEqual(Timer.load_settings(self.path)[0], {})

    def test_cancel_changes_nothing(self):
        settings = self.open()
        self.fill(settings, ("7", ""))
        settings.cancel_button.invoke()
        self.assertFalse(self.is_open(settings))
        self.assertEqual(self.app.warnings, DEFAULT_WARNINGS)
        self.assertFalse(self.path.exists())

    def test_bad_input_is_refused_and_explained(self):
        for values in (("x", ""), ("1", "-30"), ("1.5", ""), ("0", "0"), ("1_0", ""),
                       ("9" * 5000, ""), ("99999", "60")):
            with self.subTest(values=values):
                settings = self.open()
                self.fill(settings, ("3", ""), values)
                settings.save_button.invoke()
                self.assertTrue(self.is_open(settings))
                self.assertNotEqual(settings.message_label["text"], "")
                self.assertEqual(self.app.warnings, DEFAULT_WARNINGS)
                settings.cancel_button.invoke()

    def test_enter_saves_except_on_a_button(self):
        def press_enter(widget):
            # Call the binding: Tk only delivers real keys to a focused window
            settings.on_enter(mock.Mock(widget=widget))

        settings = self.open()
        self.assertIn("on_enter", settings.window.bind("<Return>"))
        self.assertTrue(settings.window.bind("<Escape>"))
        self.fill(settings, ("7", ""))
        press_enter(next(widget for widget in settings.rows[0][0].winfo_children()
                         if isinstance(widget, tk.OptionMenu)))
        self.assertTrue(self.is_open(settings))
        press_enter(settings.add_button)
        self.assertEqual(len(settings.rows), 2)
        press_enter(settings.cancel_button)
        self.assertFalse(self.is_open(settings))
        self.assertEqual(self.app.warnings, DEFAULT_WARNINGS)

        settings = self.open()
        self.fill(settings, ("7", ""))
        press_enter(settings.rows[0][1])
        self.assertFalse(self.is_open(settings))
        self.assertEqual(self.app.warnings, {420: VOICE})

    def test_opens_over_the_timer_and_stays_there(self):
        self.show_unseen()
        self.root.geometry("+-3000+150")
        self.root.update()
        with mock.patch("Timer.tk.Toplevel", UnseenToplevel):
            settings = self.open()
        # Level with the timer, but moved right onto the screen
        expected = (self.root.winfo_vrootx(), self.root.winfo_rooty())
        for action in (lambda: None, settings.add_button.invoke):
            action()
            self.root.update()
            self.assertEqual((settings.window.winfo_x(), settings.window.winfo_y()), expected)

    def test_number_of_warnings_is_limited(self):
        settings = self.open()
        self.fill(settings, *[("1", str(n)) for n in range(Timer.MAX_WARNINGS)])
        self.assertEqual(settings.add_button["state"], "disabled")
        self.remove(settings, 0)
        self.assertEqual(settings.add_button["state"], "normal")

    def test_only_one_settings_window(self):
        first = self.open()
        self.assertIs(self.open(), first)
        first.cancel_button.invoke()
        self.assertIsNot(self.open(), first)

    def test_a_failed_save_is_reported_but_still_applies(self):
        self.path.parent.write_text("a file where the folder should go")
        settings = self.open()
        self.fill(settings, ("3", ""))
        settings.save_button.invoke()
        self.assertTrue(self.is_open(settings))
        self.assertIn("could not be saved", settings.message_label["text"])
        self.assertEqual(self.app.warnings, {180: VOICE})

    def test_changes_apply_to_a_running_countdown(self):
        self.start(seconds="30")
        self.root.advance(5)
        settings = self.open()
        self.fill(settings, ("", "20"))
        settings.save_button.invoke()
        self.root.advance(25)
        self.assertEqual(self.sounds, [(10, VOICE, 20), (30, VOICE, 0)])

    def test_saved_warnings_are_loaded_at_launch(self):
        Timer.save_settings(self.path, {42: "Slow bowl"}, "Three chimes")
        root = FakeTimeRoot()
        self.addCleanup(root.destroy)
        app = TimerApp(root, self.path)
        self.assertEqual((app.warnings, app.end_sound), ({42: "Slow bowl"}, "Three chimes"))

    def test_hand_edited_settings_files(self):
        self.path.parent.mkdir()
        self.path.write_text('{"warnings": [{"seconds": 5, "sound": "Light tap"}]}',
                             encoding="utf-8-sig")
        self.assertEqual(Timer.load_settings(self.path), ({5: "Light tap"}, VOICE))
        for unknown in ('"Trumpet"', "[]", "null", '"Three chimes"'):
            self.path.write_text('{"warnings": [{"seconds": 5, "sound": %s}, '
                                 '{"seconds": 10, "sound": %s}], "end_sound": "Light tap"}'
                                 % (unknown, unknown))
            self.assertEqual(Timer.load_settings(self.path), ({10: "Soft chime", 5: VOICE}, VOICE))
        self.path.write_text(json.dumps({"warnings": list(range(1, 100))}))
        self.assertEqual(len(Timer.load_settings(self.path)[0]), Timer.MAX_WARNINGS)

    def test_settings_saved_by_version_1_1_0_still_load(self):
        self.path.parent.mkdir()
        self.path.write_text('{"warnings": [600, 42, 10]}')
        self.assertEqual(Timer.load_settings(self.path),
                         ({600: VOICE, 42: VOICE, 10: "Soft chime"}, VOICE))
        self.path.write_text('{"warnings": []}')
        self.assertEqual(Timer.load_settings(self.path), ({}, VOICE))

    def test_unusable_settings_file_gives_the_defaults(self):
        self.path.parent.mkdir()
        for content in ("", "not json", "[]", "{}", '{"warnings": 5}',
                        json.dumps({"warnings": [60, "x"]}), '{"warnings": [0]}',
                        '{"warnings": {}}', '{"warnings": ""}', '{"warnings": [9999999]}',
                        "[" * 100000, '{"warnings": [-5]}', '{"warnings": [true]}', '{"warnings": [1.5]}',
                        '{"warnings": [{}]}', '{"warnings": [{"seconds": 5}]}',
                        '{"warnings": [{"seconds": "5", "sound": "Voice"}]}'):
            with self.subTest(content=content):
                self.path.write_text(content)
                self.assertEqual(Timer.load_settings(self.path), (DEFAULT_WARNINGS, VOICE))


class RealTimeSmokeTest(unittest.TestCase):
    @mock.patch("Timer.play_sound", mock.Mock())
    def test_one_second_countdown_on_the_real_tk_scheduler(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        app = TimerApp(root)
        # Leave no clock callback pending when the window is destroyed.
        self.addCleanup(lambda: [root.after_cancel(job)
                                 for job in root.tk.splitlist(root.tk.call("after", "info"))])
        app.second_entry.insert(0, "1")
        began = time.monotonic()
        app.start_button.invoke()
        while app.running and time.monotonic() - began < 5:
            root.update()
            time.sleep(0.01)
        elapsed = time.monotonic() - began
        self.assertEqual(app.timer_label["text"], "Time's up!")
        self.assertGreater(elapsed, 0.9)


if __name__ == "__main__":
    unittest.main()
