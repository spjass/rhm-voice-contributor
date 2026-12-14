import unittest
from client import endpoint, validate_job, encode_pcm, prompt, can_run


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.job = dict(id="a"*64, lease="b"*64, text="Kokolle.", form="pass", lang="fi", steps=8, take=1, style="name")

    def test_only_secure_servers_or_local_test(self):
        self.assertEqual(endpoint("https://voice.example/"), "https://voice.example/api/voice-contributor")
        for value in ["http://voice.example", "https://user:pass@voice.example", "file:///tmp/x", "https://x/?y", "https://x/other"]:
            with self.assertRaises(ValueError):
                endpoint(value)

    def test_rejects_non_speech_jobs(self):
        validate_job(self.job)
        for override in [dict(command="echo"), dict(steps=80), dict(form="exec"), dict(text="(shout)"),
                         dict(take=9), dict(lang="xx"), dict(text="x"*500), dict(id="../bad")]:
            with self.assertRaises(ValueError):
                validate_job({**self.job, **override})

    def test_no_generation_without_consent(self):
        self.assertFalse(can_run(False, False, False, True))
        self.assertFalse(can_run(True, True, False, True))
        self.assertFalse(can_run(True, False, True, False))
        self.assertTrue(can_run(True, False, False, True))

    def test_prompts_and_output_constraints(self):
        self.assertNotEqual(prompt(self.job), prompt({**self.job,"take":2}))
        self.assertEqual(len(encode_pcm([.25,-.25]*6000)),24000)
        for invalid in [[0.0]*12000,[float("nan")]*12000,[1.0], [1.0]*12000]:
            with self.assertRaises(ValueError):
                encode_pcm(invalid)

    def test_stop_during_inference_discards_audio(self):
        from session import work
        from threading import Event
        stop = Event()
        def render(job):
            stop.set()
            return [.5,-.5]*6000
        work(lambda:True,stop,lambda _:None,lambda:self.job,self.fail,lambda:render)

    def test_untrusted_job_rejected_before_loading_model(self):
        from session import work
        from threading import Event
        with self.assertRaises(ValueError):
            work(lambda:True,Event(),lambda _:None,lambda:{**self.job,"path":"x"},self.fail,self.fail)

    def test_session_reuses_loaded_model(self):
        from session import work
        from threading import Event
        stop = Event()
        submitted, loads = [], []
        def load():
            loads.append(1)
            return lambda job:[.5,-.5]*6000
        def submit(job, pcm):
            submitted.append(len(pcm))
            if len(submitted)==2:
                stop.set()
        work(lambda:True,stop,lambda _:None,lambda:self.job,submit,load)
        self.assertEqual(submitted,[24000,24000])
        self.assertEqual(loads,[1])

    def test_idle_only_waits_before_claiming(self):
        from session import work
        class Stop:
            done = False
            def wait(self,seconds):
                self.done = True
                return True
            def is_set(self):
                return self.done
        work(lambda:False,Stop(),lambda _:None,self.fail,self.fail,self.fail)

    def test_pause_between_claim_and_render(self):
        from session import work
        from threading import Event
        stop=Event()
        def claim():
            stop.set()
            return self.job
        work(lambda:not stop.is_set(),stop,lambda _:None,claim,self.fail,self.fail)

    def test_device_key_never_follows_redirects(self):
        from worker import NoRedirect
        self.assertIsNone(NoRedirect().redirect_request(None,None,307,"",{},"https://other.example"))

    def test_submit_payload_is_limited_to_audio_and_lease(self):
        from worker import Connection
        from unittest.mock import Mock
        conn = Connection(endpoint("https://voice.example"),"c"*64)
        conn.post = Mock(return_value={"accepted":True})
        conn.submit(self.job,b"abc")
        conn.post.assert_called_once_with(action="submit",id="a"*64,lease="b"*64,pcm="YWJj")

    def test_created_and_sent_counts_survive_a_restart(self):
        from totals import Totals
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as folder:
            database=Path(folder)/"counts.sqlite"
            stats=Totals(database)
            self.assertEqual(stats.read(),(0,0))
            stats.add("created")
            stats.add("created")
            stats.add("sent")
            stats.close()
            reopened=Totals(database)
            self.assertEqual(reopened.read(),(2,1))
            reopened.close()

    def test_failed_upload_still_counts_completed_audio(self):
        from session import work
        from threading import Event
        events=[]
        def fail(*args):
            raise ConnectionError
        with self.assertRaises(ConnectionError):
            work(lambda:True,Event(),events.append,lambda:self.job,fail,lambda:lambda job:[.5,-.5]*6000)
        self.assertIn("created",events)
        self.assertNotIn("sent",events)
