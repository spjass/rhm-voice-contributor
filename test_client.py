import unittest

from client import can_run, encode_pcm, endpoint, prompt, validate_job


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.job = dict(
            id="a" * 64,
            lease="b" * 64,
            text="Kokolle.",
            form="pass",
            lang="fi",
            steps=8,
            take=1,
            style="name",
        )

    def test_empty_buffer_coalesces_refills_while_uploads_drain(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import Mock, patch

        from session import _Transfers

        release = Event()
        claim = Mock(return_value=[self.job])
        with (
            ThreadPoolExecutor(4) as uploads,
            ThreadPoolExecutor(1) as refills,
            patch("session.time.monotonic", return_value=10),
        ):
            tx = _Transfers(
                uploads,
                refills,
                claim,
                lambda *_: release.wait(3),
                Event(),
                lambda *_: None,
                lambda: True,
            )
            tx.next_refill = 12
            tx.enqueue([self.job], [b"pcm"])
            self.assertIsNone(tx.refill)
            release.set()
            self.assertEqual(tx.next_jobs(lambda: True), [self.job])
            claim.assert_called_once()

    def test_four_uploads_overlap_refill_and_stale_results_are_excluded(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier, Event

        from session import _Transfers

        group = Barrier(5, timeout=4)
        jobs = [dict(self.job, id=f"{i:064x}") for i in range(6)]
        sent = []

        def send(job, audio):
            if job in jobs[:4]:
                group.wait()
            sent.append(job)

        def claim():
            group.wait()
            return jobs

        with ThreadPoolExecutor(4) as uploads, ThreadPoolExecutor(1) as refills:
            tx = _Transfers(
                uploads, refills, claim, send, Event(), lambda event: None, lambda: True
            )
            tx.jobs = jobs.copy()
            tx.enqueue(jobs[:5], [b"pcm"] * 5)
            tx.refill.result(timeout=5)
            for future in tx.pending.values():
                future.result(timeout=5)
            tx._collect()
            self.assertEqual(tx.jobs, jobs[5:])
            self.assertCountEqual(sent, jobs[:5])

    def test_inflight_snapshot_cannot_reintroduce_a_later_upload(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from session import _Transfers

        release = Event()
        jobs = [dict(self.job, id=f"{i:064x}") for i in range(3)]

        def claim():
            self.assertTrue(release.wait(4))
            return jobs

        with ThreadPoolExecutor(4) as uploads, ThreadPoolExecutor(1) as refills:
            tx = _Transfers(
                uploads, refills, claim, lambda *_: None, Event(), lambda *_: None, lambda: True
            )
            tx.jobs = jobs.copy()
            tx.enqueue(jobs[:1], [b"pcm"])
            tx.enqueue(jobs[1:2], [b"pcm"])
            for future in tx.pending.values():
                future.result(timeout=3)
            tx._collect()
            release.set()
            tx.refill.result(timeout=3)
            self.assertEqual(tx.next_jobs(lambda: True), jobs[2:])

    def test_overlapping_uploads_count_once(self):
        from dashboard import PhaseTimes

        times = PhaseTimes()
        times.record("upload", 1, 1)
        times.record("upload", 1, 2)
        times.record("render", 1, 2)
        times.record("upload", -1, 3)
        self.assertEqual(times.seconds("upload", 4), 3)
        times.record("upload", -1, 5)
        self.assertEqual(times.seconds("upload", 6), 4)
        self.assertEqual(times.seconds("render", 6), 4)
        self.assertEqual(times.seconds("wait", 6), 0)

    def test_pipeline_overlaps_upload_with_next_render(self):
        from threading import Event
        from types import SimpleNamespace

        from session import pipeline

        stop, uploading, rendering = Event(), Event(), Event()
        source = [dict(self.job, id=f"{i:064x}") for i in range(8)]
        sent = []
        reports = []

        def submit(job, pcm):
            uploading.set()
            self.assertTrue(rendering.wait(3))
            sent.append(job)
            if len(sent) == len(source):
                stop.set()

        def render(batch):
            if batch[0] == source[2]:
                rendering.set()
                self.assertTrue(uploading.wait(3))
            return [[0.2, -0.2] * 2400 for _ in batch]

        def claim():
            return [job for job in source if job not in sent]

        pipeline(
            lambda: True,
            stop,
            reports.append,
            claim,
            submit,
            lambda: render,
            SimpleNamespace(values={"parallel": 2}),
            None,
            None,
            lambda: True,
        )
        self.assertCountEqual(sent, source)
        self.assertEqual(reports.count("created"), 8)
        self.assertEqual(reports.count("sent"), 8)

    def test_tuning_backs_off_and_respects_manual_maximum(self):
        from session import BatchSize

        tuning = BatchSize()
        for width, seconds in [(1, 1), (2, 1.1), (4, 4)]:
            for _ in range(4):
                self.assertEqual(tuning.choose({"parallel": 0}, 8), width)
                tuning.observe([bytes(48000)] * width, seconds)
        self.assertEqual(tuning.choose({"parallel": 0}, 8), 2)
        self.assertEqual(tuning.choose({"parallel": 8}, 8), 8)
        tuning.reduce(7)
        self.assertEqual(tuning.choose({"parallel": 8}, 8), 4)

    def test_large_batch_tuning_and_memory_backoff(self):
        from session import BatchSize

        tuning = BatchSize()
        for size in (1, 2, 4, 8, 16, 24, 32, 32):
            for _ in range(4):
                self.assertEqual(tuning.choose({"parallel": 0}, 8), size)
                tuning.observe([bytes(4800)] * size, 1)
        for size in (256, 192, 128, 64, 32, 24, 16, 8, 4, 2, 1):
            self.assertEqual(tuning.choose({"parallel": 256}, 8), size)
            tuning.reduce(size)

    def test_complete_large_window_and_reject_overflow(self):
        from types import SimpleNamespace

        from session import BatchSize, _checked_window, _produce

        source = [dict(self.job, id=f"{i:064x}") for i in range(257)]
        with self.assertRaises(ValueError):
            _checked_window(lambda: source)
        jobs = _checked_window(lambda: source[:-1])

        def generate(batch):
            self.assertEqual(batch, jobs)
            return [[0.1, -0.1] * 2400] * len(batch)

        events = []
        batch, clips = _produce(
            jobs, SimpleNamespace(values={"parallel": 256}), BatchSize(), generate, events.append
        )
        self.assertEqual(batch, jobs)
        self.assertEqual(len(clips), 256)
        self.assertIn(("parallel", 256), events)

    def test_invalid_middle_row_keeps_other_leases_and_retries_only_the_bad_take(self):
        from threading import Event
        from types import SimpleNamespace

        from session import pipeline

        jobs = [dict(self.job, id=f"{i:064x}") for i in range(3)]
        good = [0.1, -0.1] * 2400
        sent = []
        stop = Event()
        calls = []

        def render(batch):
            calls.append(batch)
            if isinstance(batch, list):
                return [good, [], good[::-1]]
            return good

        def submit(job, pcm):
            sent.append((job, pcm))
            if len(sent) == 3:
                stop.set()

        def claim():
            used = [job for job, _ in sent]
            return [job for job in jobs if job not in used]

        pipeline(
            lambda: True,
            stop,
            lambda msg: None,
            claim,
            submit,
            lambda: render,
            SimpleNamespace(values={"parallel": 128}),
            None,
            None,
            lambda: True,
        )
        self.assertEqual(calls, [jobs, jobs[1]])
        self.assertCountEqual(
            sent,
            [
                (jobs[0], encode_pcm(good)),
                (jobs[2], encode_pcm(good[::-1])),
                (jobs[1], encode_pcm(good)),
            ],
        )

    def test_automatic_downshift_drains_rows_without_admitting_more(self):
        from types import SimpleNamespace

        from session import BatchSize, _produce

        jobs = [dict(self.job, id=f"{i:064x}") for i in range(4)]
        tuning = BatchSize()
        controls = SimpleNamespace(values={"parallel": 0})
        tuning.choose(controls.values, jobs[0]["steps"])
        tuning.profile.width = 2
        tuning.running = {(job["id"], job["lease"]) for job in jobs[:3]}

        def render(batch):
            self.assertEqual(batch, jobs[:3])
            return [None, None, [0.1, -0.1] * 2400]

        sent, _ = _produce(jobs, controls, tuning, render, lambda message: None)
        self.assertEqual(sent, [jobs[2]])

    def test_refill_prioritizes_continuations_and_preserves_task_order(self):
        from types import SimpleNamespace

        from session import BatchSize, _produce

        jobs = [dict(self.job, id=f"{i:064x}") for i in range(4)]
        tuning = BatchSize()
        controls = SimpleNamespace(values={"parallel": 2})
        good = [0.1, -0.1] * 2400
        calls = []

        def render(batch):
            calls.append(batch)
            if len(batch) == 1:
                return [good]
            return [None, good]

        for offered, expected in [
            (jobs, 1),
            ([jobs[2], jobs[0], jobs[3]], 2),
            ([jobs[3], jobs[0]], 3),
            ([jobs[0]], 0),
        ]:
            sent, audio = _produce(offered, controls, tuning, render, lambda message: None)
            self.assertEqual(sent, [jobs[expected]])
            self.assertEqual(audio, [encode_pcm(good)])
        self.assertEqual(calls, [[jobs[0], jobs[i]] for i in (1, 2, 3)] + [[jobs[0]]])
        self.assertFalse(tuning.running)

    def test_tuner_counts_completed_rows_across_refills(self):
        from session import BatchSize

        tuning = BatchSize()
        for size in (1, 2, 4, 8):
            for _ in range(size * 4):
                self.assertEqual(tuning.choose({"parallel": 0}, 8), size)
                tuning.observe([bytes(4800)], 1 / size, size)
        self.assertEqual(tuning.choose({"parallel": 0}, 8), 16)

    def test_bad_window_and_memory_retry(self):
        from session import BatchSize, _checked_window, _render_batch

        with self.assertRaises(ValueError):
            _checked_window(lambda: [self.job, self.job])
        tuning = BatchSize()
        tuning.choose({"parallel": 4}, 8)

        def oom(jobs):
            raise MemoryError()

        self.assertIsNone(_render_batch(oom, [self.job] * 4, tuning, lambda msg: None))
        self.assertEqual(tuning.choose({"parallel": 4}, 8), 2)

    def test_pipeline_discards_unsent_batch_after_stop(self):
        from threading import Event
        from types import SimpleNamespace
        from unittest.mock import Mock

        from session import pipeline

        stop = Event()
        jobs = [dict(self.job, id=f"{i:064x}") for i in range(2)]

        def render(batch):
            stop.set()
            return [[0.1, -0.1] * 2400] * 2

        submit = Mock()
        pipeline(
            lambda: True,
            stop,
            Mock(),
            lambda: jobs,
            submit,
            lambda: render,
            SimpleNamespace(values={"parallel": 2}),
            None,
            None,
            lambda: True,
        )
        submit.assert_not_called()

    def test_batch_pause_unloads_before_upload(self):
        from threading import Event
        from types import SimpleNamespace

        from session import pipeline

        stop = Event()
        events = []
        jobs = [dict(self.job, id=f"{i:064x}") for i in range(2)]

        def render(batch):
            events.append("render")
            return [[0.1, -0.1] * 2400] * 2

        def submit(job, pcm):
            events.append("send")
            if len(events) == 4:
                stop.set()

        pipeline(
            lambda: not events,
            stop,
            lambda label: None,
            lambda: jobs,
            submit,
            lambda: render,
            SimpleNamespace(values={"parallel": 2}),
            lambda: True,
            lambda: events.append("unload"),
            lambda: False,
        )
        self.assertEqual(events, ["render", "unload", "send", "send"])

    def test_only_secure_servers_or_local_test(self):
        self.assertEqual(
            endpoint("https://voice.example/"), "https://voice.example/api/voice-contributor"
        )
        for value in [
            "http://voice.example",
            "https://user:pass@voice.example",
            "file:///tmp/x",
            "https://x/?y",
            "https://x/other",
        ]:
            with self.assertRaises(ValueError):
                endpoint(value)

    def test_rejects_non_speech_jobs(self):
        validate_job(self.job)
        for override in [
            dict(command="echo"),
            dict(steps=80),
            dict(form="exec"),
            dict(text="(shout)"),
            dict(take=9),
            dict(lang="xx"),
            dict(text="x" * 500),
            dict(id="../bad"),
        ]:
            with self.assertRaises(ValueError):
                validate_job({**self.job, **override})

    def test_directed_prompt_overrides_ordinal_and_goal_style(self):
        direction = dict(emotion="whispered", intensity=2, tempo="slow")
        job = dict(
            self.job, form="sentence", steps=4, style="goal", text="Maali!", direction=direction
        )
        self.assertEqual(
            prompt(job),
            "(Selosta jääkiekkoa suomeksi. Sävy on kuiskaava, "
            "voimakkuus 2/5 ja puhetahti hidas.)Maali!",
        )
        self.assertEqual(prompt(job), prompt(dict(job, take=3)))
        self.assertEqual(
            prompt(dict(job, lang="en", text="Goal!")),
            "(Call ice hockey in English with whispered delivery, "
            "intensity 2/5 and a slow pace.)Goal!",
        )

    def test_invalid_direction_rejected_before_render(self):
        direction = dict(emotion="tense", intensity=4, tempo="fast")
        for value in [
            None,
            {},
            [],
            dict(direction, intensity=True),
            dict(direction, intensity=6),
            dict(direction, intensity=0),
            dict(direction, tempo="faster"),
            dict(direction, emotion="(speak)"),
            dict(direction, emotion=[]),
            dict(direction, prompt="replace"),
        ]:
            with self.assertRaises(ValueError):
                validate_job(dict(self.job, direction=value))

    def test_no_generation_without_consent(self):
        self.assertFalse(can_run(False, False, False, True))
        self.assertFalse(can_run(True, True, False, True))
        self.assertFalse(can_run(True, False, True, False))
        self.assertTrue(can_run(True, False, False, True))

    def test_prompts_and_output_constraints(self):
        self.assertNotEqual(prompt(self.job), prompt({**self.job, "take": 2}))
        self.assertEqual(len(encode_pcm([0.25, -0.25] * 6000)), 24000)
        for invalid in [[0.0] * 12000, [float("nan")] * 12000, [1.0], [1.0] * 12000]:
            with self.assertRaises(ValueError):
                encode_pcm(invalid)

    def test_stop_during_inference_discards_audio(self):
        from threading import Event

        from session import work

        stop = Event()

        def render(job):
            stop.set()
            return [0.5, -0.5] * 6000

        work(lambda: True, stop, lambda _: None, lambda: self.job, self.fail, lambda: render)

    def test_untrusted_job_rejected_before_loading_model(self):
        from threading import Event

        from session import work

        with self.assertRaises(ValueError):
            work(
                lambda: True,
                Event(),
                lambda _: None,
                lambda: {**self.job, "path": "x"},
                self.fail,
                self.fail,
            )

    def test_session_reuses_loaded_model(self):
        from threading import Event

        from session import work

        stop = Event()
        submitted, loads = [], []

        def load():
            loads.append(1)
            return lambda job: [0.5, -0.5] * 6000

        def submit(job, pcm):
            submitted.append(len(pcm))
            if len(submitted) == 2:
                stop.set()

        work(lambda: True, stop, lambda _: None, lambda: self.job, submit, load)
        self.assertEqual(submitted, [24000, 24000])
        self.assertEqual(loads, [1])

    def test_idle_only_waits_before_claiming(self):
        from session import work

        class Stop:
            done = False

            def wait(self, seconds):
                self.done = True
                return True

            def is_set(self):
                return self.done

        work(lambda: False, Stop(), lambda _: None, self.fail, self.fail, self.fail)

    def test_pause_between_claim_and_render(self):
        from threading import Event

        from session import work

        stop = Event()

        def claim():
            stop.set()
            return self.job

        work(lambda: not stop.is_set(), stop, lambda _: None, claim, self.fail, self.fail)

    def test_device_key_never_follows_redirects(self):
        from worker import NoRedirect

        self.assertIsNone(
            NoRedirect().redirect_request(None, None, 307, "", {}, "https://other.example")
        )

    def test_submit_payload_is_limited_to_audio_and_lease(self):
        from unittest.mock import Mock

        from worker import Connection

        conn = Connection(endpoint("https://voice.example"), "c" * 64)
        conn.post = Mock(return_value={"accepted": True})
        conn.submit(self.job, b"abc")
        conn.post.assert_called_once_with(action="submit", id="a" * 64, lease="b" * 64, pcm="YWJj")

    def test_created_and_sent_counts_survive_a_restart(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from totals import Totals

        with TemporaryDirectory() as folder:
            database = Path(folder) / "counts.sqlite"
            stats = Totals(database)
            self.assertEqual(stats.read(), (0, 0))
            stats.add("created")
            stats.add("created")
            stats.add("sent")
            stats.close()
            reopened = Totals(database)
            self.assertEqual(reopened.read(), (2, 1))
            reopened.close()

    def test_failed_upload_still_counts_completed_audio(self):
        from threading import Event

        from session import work

        events = []

        def fail(*args):
            raise ConnectionError

        with self.assertRaises(ConnectionError):
            work(
                lambda: True,
                Event(),
                events.append,
                lambda: self.job,
                fail,
                lambda: lambda job: [0.5, -0.5] * 6000,
            )
        self.assertIn("created", events)
        self.assertNotIn("sent", events)

    def test_idle_pause_releases_once_then_loads_on_demand(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self._check_pause(enabled)

    def _check_pause(self, enabled):
        import weakref
        from threading import Event
        from unittest.mock import patch

        from session import work

        stop = Event()
        paused = Event()
        models, sent = [], []

        def load():
            def render(job):
                if not sent:
                    paused.set()
                return [0.5, -0.5] * 6000

            models.append(weakref.ref(render))
            return render

        def upload(job, pcm):
            if not sent:
                self.assertEqual(models[0]() is None, enabled)
            sent.append(job)
            if len(sent) == 2:
                stop.set()

        def resume(seconds):
            self.assertEqual(len(models), 1)
            paused.clear()
            return False

        with patch("synthesis.release_cache") as release, patch.object(stop, "wait", resume):
            work(
                lambda: not paused.is_set(),
                stop,
                lambda _: None,
                lambda: self.job,
                upload,
                load,
                release_requested=paused.is_set if enabled else None,
            )
            self.assertEqual(release.call_count, int(enabled))
            self.assertEqual(len(models), 2 if enabled else 1)
            self.assertEqual(len(sent), 2)

    def test_gpu_target_cooldown_does_not_evict_model(self):
        from threading import Event
        from unittest.mock import Mock, patch

        from session import work

        stop = Event()
        cool = Event()
        load = Mock(return_value=lambda job: [0.5, -0.5] * 6000)

        def upload(job, pcm):
            if cool.is_set():
                self.fail("unexpected upload during cooldown")
            cool.set()

        with (
            patch("synthesis.release_cache") as release,
            patch.object(stop, "wait", side_effect=lambda _: stop.set() or True),
        ):
            work(
                lambda: not cool.is_set(),
                stop,
                lambda _: None,
                lambda: self.job,
                upload,
                load,
                release_requested=lambda: False,
            )
            release.assert_not_called()

    def test_cache_is_emptied_on_the_selected_backend(self):
        from unittest.mock import Mock, patch

        from synthesis import release_cache

        for platform, backend in (("darwin", "mps"), ("win32", "cuda"), ("linux", "cuda")):
            torch = Mock()
            with patch.dict("sys.modules", torch=torch), patch("sys.platform", platform):
                release_cache()
            getattr(torch, backend).synchronize.assert_called_once()
            getattr(torch, backend).empty_cache.assert_called_once()


class RestartTests(unittest.TestCase):
    def test_failed_process_is_replaced_before_smaller_batch_and_preserves_reason(self):
        from threading import Event
        from types import SimpleNamespace
        from unittest.mock import Mock

        from session import ModelProcessError, pipeline

        stop = Event()
        stop.wait = Mock(return_value=False)
        jobs = [
            dict(
                lease="b" * 64,
                text="Kokolle.",
                form="pass",
                lang="fi",
                steps=8,
                style="name",
                take=1,
                id=f"{i:064x}",
            )
            for i in range(8)
        ]
        failed = Mock(side_effect=ModelProcessError("Puheen tuottaminen · GPU-muisti ei riitä"))
        widths = []

        def recovered(batch):
            widths.append(len(batch))
            stop.set()
            return [[0.1, -0.1] * 2400] * len(batch)

        load = Mock(side_effect=[failed, recovered])
        unload = Mock()
        messages = []
        pipeline(
            lambda: True,
            stop,
            messages.append,
            lambda: jobs,
            Mock(),
            load,
            SimpleNamespace(values={"parallel": 8}),
            None,
            unload,
            lambda: True,
            restart_model=True,
        )
        self.assertEqual(widths, [4])
        self.assertEqual(load.call_count, 2)
        failed.assert_called_once()
        unload.assert_called_once()
        stop.wait.assert_called_once_with(5)
        self.assertIn("GPU-muisti ei riitä", str(messages))
