import threading
import time
import unittest

from main import AgentService, http, run_agent, scripted_llm, serve, wait


class AgentTests(unittest.TestCase):
    def test_deadline_ends_the_run(self):
        slow = lambda messages: time.sleep(0.05) or {"content": None, "tool_calls": [{"name": "t", "args": {}}]}
        out = run_agent("x", slow, {"t": lambda: "ok"}, max_steps=50, deadline=time.monotonic() + 0.12)
        self.assertEqual(out["status"], "timeout")
        self.assertLess(out["steps"], 50)

    def test_max_steps_and_unknown_tool(self):
        loop = lambda m: {"content": None, "tool_calls": [{"name": "nope", "args": {}}]}
        out = run_agent("x", loop, {}, max_steps=3, deadline=time.monotonic() + 5)
        self.assertEqual((out["status"], out["error"]), ("failed", "max_steps"))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.svc = AgentService(workers=1, max_queue=1, run_timeout=2)

    def test_validation(self):
        for body, msg in [({}, "task"), ({"task": " "}, "task"), ({"task": "x" * 4001}, "4000"),
                          ({"task": "x", "max_steps": 0}, "max_steps"), ({"task": "x", "max_steps": True}, "max_steps"),
                          ({"task": "x", "model": "y"}, "unknown field")]:
            code, out, _ = self.svc.submit(body, None)
            self.assertEqual(code, 400)
            self.assertIn(msg, out["error"])

    def test_accept_poll_and_idempotency(self):
        code, out, headers = self.svc.submit({"task": "hello"}, "k1")
        self.assertEqual((code, out["status"]), (202, "queued"))
        self.assertEqual(headers["Location"], f"/v1/runs/{out['id']}")
        for _ in range(100):
            if self.svc.runs[out["id"]].status == "succeeded":
                break
            time.sleep(0.01)
        self.assertEqual(self.svc.get(out["id"])[1]["status"], "succeeded")
        code, again, _ = self.svc.submit({"task": "hello"}, "k1")
        self.assertEqual((code, again["id"], again["idempotent_replay"]), (200, out["id"], True))
        self.assertEqual(len(self.svc.runs), 1)
        self.assertEqual(self.svc.get("run_missing")[0], 404)

    def test_overload_is_rejected_with_retry_after(self):
        codes = [self.svc.submit({"task": f"slow {i}"}, None) for i in range(3)]
        self.assertEqual([c[0] for c in codes], [202, 202, 503])
        self.assertEqual(codes[2][2]["Retry-After"], "2")

    def test_a_crashing_model_fails_one_run_and_frees_the_slot(self):
        svc = AgentService(llm=lambda m: 1 / 0, workers=1, max_queue=0)
        code, out, _ = svc.submit({"task": "x"}, None)
        svc.shutdown()
        self.assertEqual(svc.runs[out["id"]].status, "failed")
        self.assertIn("ZeroDivisionError", svc.runs[out["id"]].error)
        svc2 = AgentService(llm=lambda m: 1 / 0, workers=1, max_queue=0)
        svc2.submit({"task": "x"}, None)
        time.sleep(0.1)
        self.assertEqual(svc2.submit({"task": "y"}, None)[0], 202)     # the slot came back

    def test_shutdown_drains_and_refuses(self):
        code, out, _ = self.svc.submit({"task": "slow one"}, None)
        self.svc.shutdown()
        self.assertEqual(self.svc.runs[out["id"]].status, "succeeded")
        self.assertEqual(self.svc.submit({"task": "x"}, None)[0], 503)
        self.assertEqual(self.svc.ready()[0], 503)


class HttpTests(unittest.TestCase):
    def test_over_real_http(self):
        svc = AgentService()
        server = serve(svc)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            self.assertEqual(http("GET", f"{base}/healthz")[0], 200)
            self.assertEqual(http("POST", f"{base}/v1/runs", b"[1,")[0], 400)
            self.assertEqual(http("POST", f"{base}/v1/runs", [1])[0], 400)
            code, body, headers = http("POST", f"{base}/v1/runs", {"task": "hi"}, {"X-Request-Id": "abc"})
            self.assertEqual((code, headers["X-Request-Id"]), (202, "abc"))
            self.assertEqual(wait(base, body["id"])["status"], "succeeded")
            self.assertEqual(http("GET", f"{base}/nope")[0], 404)
            self.assertTrue(any(e.get("rid") == "abc" for e in svc.logs))
        finally:
            svc.shutdown()
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
