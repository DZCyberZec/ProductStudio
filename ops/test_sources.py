"""Synthetic source provenance and HTTP checks; all DNS/HTTP calls are mocked."""
from email.message import Message
import hashlib
import io
import json
from pathlib import Path
import socket
import signal
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import sources
from gates import GateError


class SourcesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "ops/fixture"
        self.folder.mkdir(parents=True)
        self.events_path = self.root / "ops/events.jsonl"
        self.source = {"url": "https://example.com/", "quote": "Example Domain",
                       "claim": "SYNTHETIC title", "territory": "TECHNICAL",
                       "source_type": "synthetic public documentation"}
        self.receipt = {"events_path": "ops/events.jsonl", "finished_at": 1796119000}
        self.events = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "WebFetch", "id": "fetch-1",
                 "input": {"url": self.source["url"]}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "fetch-1", "content": "SYNTHETIC excerpt: Example\n Domain"}]}}]
        self.write_events()
        dns = patch("sources.socket.getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
        self.dns = dns.start()
        self.addCleanup(dns.stop)
        http = patch("sources.build_opener")
        self.opener_factory = http.start()
        self.addCleanup(http.stop)
        self.opener = self.opener_factory.return_value
        self.opener.open.return_value = self.response()

    def write_events(self):
        self.events_path.write_text("\n".join(json.dumps(event) for event in self.events))

    def response(self, status=200, body=b"<html><h1>Example Domain</h1></html>", location=None, content_type="text/html"):
        headers = Message()
        headers["Content-Type"] = content_type
        if location:
            headers["Location"] = location
        response = MagicMock(status=status, headers=headers)
        response.__enter__.return_value = response
        response.read1.side_effect = [body, b""]
        return response

    def verify(self, source=None):
        return sources.verify_sources(self.root, self.folder, self.receipt, [source or self.source])

    def test_matched_tool_and_independent_http_are_archived_with_hashes(self):
        result = self.verify()[0]
        self.assertEqual(result["tool_proof_type"], "tool excerpt")
        self.assertEqual(result["tool_use_id"], "fetch-1")
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["final_url"], self.source["url"])
        self.assertEqual(result["consulted_at"], sources.timestamp(self.receipt["finished_at"]))
        self.assertEqual(result["events_sha256"], hashlib.sha256(self.events_path.read_bytes()).hexdigest())
        for kind, name in result["files"].items():
            data = (self.root / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), result["sha256"][kind])
        metadata = json.loads((self.root / result["metadata_path"]).read_text())
        self.assertEqual(metadata["sha256"], result["sha256"])
        self.assertEqual(self.opener.open.call_args.kwargs["timeout"], 15)
        request = self.opener.open.call_args.args[0]
        self.assertNotIn("Cookie", request.headers)
        self.assertNotIn("Authorization", request.headers)
        proxy = self.opener_factory.call_args.args[0]
        self.assertEqual(proxy.proxies, {})

    def test_failed_empty_missing_or_wrong_id_tool_proof_rejects_before_http(self):
        for content, is_error, identity in (("", False, "fetch-1"), ("Example Domain", True, "fetch-1"),
                                             ("Example Domain", False, "wrong")):
            with self.subTest(content=content, error=is_error, identity=identity):
                block = self.events[1]["message"]["content"][0]
                block.update(content=content, is_error=is_error, tool_use_id=identity)
                self.write_events()
                with self.assertRaises(GateError):
                    self.verify()
        self.opener.open.assert_not_called()

    def test_url_unseen_or_quote_not_in_tool_rejects_before_http(self):
        for fields in ({"url": "https://example.org/"}, {"quote": "invented quote"}):
            with self.subTest(fields=fields), self.assertRaises(GateError):
                self.verify(dict(self.source, **fields))
        self.opener.open.assert_not_called()

    def test_list_text_tool_result_and_whitespace_quote(self):
        self.events[1]["message"]["content"][0]["content"] = [{"type": "text", "text": "Example \t Domain"}]
        self.write_events()
        result = self.verify(dict(self.source, quote="Example\n Domain"))[0]
        self.assertEqual(result["http_status"], 200)

    def test_http_quote_must_be_present_in_visible_html_text(self):
        for body in (b"<p>unrelated</p>", b"<script>Example Domain</script><p>unrelated</p>"):
            self.opener.open.return_value = self.response(body=body)
            with self.subTest(body=body), self.assertRaises(GateError):
                self.verify()

    def test_http_status_body_limit_and_compression_reject(self):
        oversized = self.response(body=b"x" * (sources.BOUNDS["bytes_per_response"]["html"] + 1))
        compressed = self.response()
        compressed.headers["Content-Encoding"] = "gzip"
        for response in (self.response(status=403), self.response(body=b""), oversized, compressed,
                         self.response(content_type="application/zip")):
            self.opener.open.return_value = response
            with self.subTest(response=response), self.assertRaises(GateError):
                self.verify()
        oversized.read1.assert_called_once_with(65536)

    def test_url_guard_rejects_http_credentials_private_and_mixed_dns(self):
        for url in ("http://example.com/", "https://user:pass@example.com/", "https://example.com:8443/",
                    "https://example.com/\nsecret", "https://[fe80::1%25en0]/", "https://localhost/",
                    "https://sub.localhost./"):
            with self.subTest(url=url), self.assertRaises(GateError):
                sources.fetch_public(url)
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "224.0.0.1"):
            self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]
            with self.subTest(ip=ip), self.assertRaises(GateError):
                sources.fetch_public("https://example.com/")
        self.dns.return_value.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)))
        with self.assertRaises(GateError):
            sources.fetch_public("https://example.com/")
        self.opener.open.assert_not_called()

    def test_redirect_is_manually_revalidated_and_limited(self):
        first = self.response(status=302, location="/next")
        error = HTTPError(self.source["url"], 302, "redirect", first.headers, io.BytesIO())
        self.opener.open.side_effect = [error, self.response()]
        result = self.verify()[0]
        self.assertEqual(result["final_url"], "https://example.com/next")
        self.assertEqual(self.dns.call_count, 2)
        self.opener.open.reset_mock()
        self.opener.open.side_effect = [self.response(status=302, location="http://localhost/")]
        with self.assertRaises(GateError):
            self.verify()
        self.assertEqual(self.opener.open.call_count, 1)
        self.opener.open.reset_mock()
        self.opener.open.side_effect = [self.response(status=302, location="/next")] * 4
        with self.assertRaises(GateError):
            self.verify()
        self.assertEqual(self.opener.open.call_count, 4)

    def test_connection_pins_public_ip_and_keeps_hostname_for_tls(self):
        context = MagicMock()
        connection = sources.PinnedConnection("example.com", "93.184.216.34", context=context, timeout=15)
        with patch("sources.socket.create_connection") as create:
            connection.connect()
        create.assert_called_once_with(("93.184.216.34", 443), 15)
        context.wrap_socket.assert_called_once_with(create.return_value, server_hostname="example.com")

    def test_https_redirect_to_private_dns_is_rejected_before_connection(self):
        public = self.dns.return_value
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        self.dns.side_effect = [public, private]
        self.opener.open.return_value = self.response(status=302, location="https://internal.example/")
        with self.assertRaises(GateError):
            self.verify()
        self.assertEqual(self.opener.open.call_count, 1)

    def test_duplicate_tool_identity_and_symlink_archive_reject(self):
        self.events.append(self.events[0])
        self.write_events()
        with self.assertRaises(GateError):
            self.verify()
        self.events.pop()
        self.write_events()
        (self.folder / "source-proofs").symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(GateError):
            self.verify()
        self.opener.open.assert_not_called()

    def test_total_deadline_includes_dns_and_slow_stream(self):
        clock = [0.0]
        answers = self.dns.return_value

        def delayed_dns(*args, **kwargs):
            clock[0] = sources.TOTAL_TIMEOUT + 1.0
            return answers

        with patch("sources.time.monotonic", side_effect=lambda: clock[0]):
            self.dns.side_effect = delayed_dns
            with self.assertRaisesRegex(GateError, "Deadline"):
                self.verify()
            self.opener.open.assert_not_called()
            self.dns.side_effect = None
            clock[0] = 0.0

            def slow_chunk(size):
                clock[0] = sources.TOTAL_TIMEOUT + 1.0
                return b"x"

            self.opener.open.return_value.read1.side_effect = slow_chunk
            with self.assertRaisesRegex(GateError, "Deadline"):
                self.verify()
            self.assertEqual(self.opener.open.return_value.read1.call_count, 1)

    def test_deadline_alarm_interrupts_and_restores_handler(self):
        original = signal.getsignal(signal.SIGALRM)

        def blocked_open(*args, **kwargs):
            self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 0)
            signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)

        self.opener.open.side_effect = blocked_open
        with self.assertRaisesRegex(GateError, "Deadline"):
            self.verify()
        self.assertEqual(signal.getsignal(signal.SIGALRM), original)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))

    def test_external_timer_and_non_main_thread_are_never_modified(self):
        with patch("sources.signal.getitimer", return_value=(4.0, 0.0)), \
                patch("sources.signal.signal") as handler, patch("sources.signal.setitimer") as timer:
            with self.assertRaisesRegex(GateError, "Timer esterno"):
                self.verify()
            handler.assert_not_called()
            timer.assert_not_called()
        with patch("sources.threading.current_thread", return_value=object()), \
                patch("sources.signal.signal") as handler, patch("sources.signal.setitimer") as timer:
            with self.assertRaisesRegex(GateError, "Deadline"):
                self.verify()
            handler.assert_not_called()
            timer.assert_not_called()
        self.opener.open.assert_not_called()

    def test_missing_message_and_text_content_do_not_crash_tool_parser(self):
        self.assertEqual(sources.tool_excerpts([{"type": "system", "message": None},
                                              {"type": "user", "message": {"content": "plain text"}}]), [])
        for event in ("invalid event", {"message": ["not a message"]}):
            with self.subTest(event=event), self.assertRaises(GateError):
                sources.tool_excerpts([event])

    def test_sources_count_metadata_injection_and_unconfined_paths_reject(self):
        for values in ([], [self.source] * 11, [dict(self.source, timestamp="invented")]):
            with self.subTest(values=values), self.assertRaises(GateError):
                sources.verify_sources(self.root, self.folder, self.receipt, values)
        with self.assertRaises(GateError):
            sources.verify_sources(self.root, self.root.parent, self.receipt, [self.source])
        with self.assertRaises(GateError):
            sources.verify_sources(self.root, self.folder, dict(self.receipt, events_path="../outside"), [self.source])
        self.opener.open.assert_not_called()

    def visit(self, url):
        self.events.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "WebFetch", "id": "visit-" + str(len(self.events)), "input": {"url": url}}]}})
        self.write_events()

    def test_uncited_insecure_visit_is_listed_but_never_evidence(self):
        self.visit("http://example.com/visited")
        self.assertEqual(self.verify()[0]["url"], self.source["url"])
        self.assertEqual(sources.visited_pages(self.events),
                         [{"url": self.source["url"], "evidence_eligible": True},
                          {"url": "http://example.com/visited", "evidence_eligible": False}])
        self.assertEqual(self.opener.open.call_count, 1)
        self.opener.open.reset_mock()
        with self.assertRaisesRegex(GateError, "URL fonte non autorizzato"):
            self.verify(dict(self.source, url="http://example.com/"))
        self.opener.open.assert_not_called()
        for url in ("http://localhost/", "http://127.0.0.1/", "http://10.0.0.1/a", "http://u:p@example.com/",
                    "http://example.com:8080/", "https://localhost/", "https://u:p@example.com/",
                    "https://example.com:8443/", "file:///etc/hosts", "data:text/plain,x", None):
            self.visit(url)
            with self.subTest(url=url), self.assertRaises(GateError):
                self.verify()
            self.events.pop()
            self.write_events()
        self.opener.open.assert_not_called()

    def test_each_source_is_judged_alone_with_structured_feedback(self):
        bad = dict(self.source, quote="invented quote")
        verified, rejected = sources.review_sources(self.root, self.folder, self.receipt, [bad, self.source])
        self.assertEqual([p["quote"] for p in verified], [self.source["quote"]])
        self.assertEqual(rejected[0]["error"], "Fonte o citazione assente dai risultati WebFetch")
        self.assertEqual(set(rejected[0]), {"url", "quote", "claim", "error", "reason", "required_correction"})
        self.assertEqual(rejected[0]["url"], bad["url"])
        self.opener.open.return_value = self.response(content_type="application/zip")
        verified, rejected = sources.review_sources(self.root, self.folder, self.receipt, [self.source])
        self.assertEqual(verified, [])
        self.assertIn("formati", rejected[0]["required_correction"])

    def test_verified_proof_is_reused_without_http_only_while_intact(self):
        proof = self.verify()[0]
        self.opener.open.reset_mock()
        self.receipt["events_path"] = "ops/correction-events.jsonl"
        (self.root / "ops/correction-events.jsonl").write_text("")
        again, rejected = sources.review_sources(self.root, self.folder, self.receipt,
                                                 [dict(self.source, claim="revised")], [proof])
        self.assertEqual((rejected, again[0]["claim"], again[0]["carried_over"]), ([], "revised", True))
        self.assertEqual(again[0]["events_path"], "ops/events.jsonl")
        self.opener.open.assert_not_called()
        for name in (proof["files"]["text"], proof["metadata_path"], proof["events_path"]):
            original = (self.root / name).read_bytes()
            (self.root / name).write_bytes(original + b" altered")
            with self.subTest(name=name), self.assertRaisesRegex(GateError, "integra"):
                sources.review_sources(self.root, self.folder, self.receipt, [self.source], [proof])
            (self.root / name).write_bytes(original)

    def test_every_url_in_the_text_needs_an_accepted_source(self):
        other = "https://example.com/excluded"
        unseen = "http://example.com/visited"
        data = {"sources": [self.source, dict(self.source, url=other)],
                "research": "Claim (" + self.source["url"] + "), see " + other + ".",
                "decision": {"rationale": "<" + unseen + ">"},
                "next_work": {"steps": [self.source["url"] + "?page=2"]}}
        report = sources.evidence_review(self.root, self.folder, self.receipt, data)
        self.assertEqual(report["unsupported_references"],
                         sorted([other, unseen, self.source["url"] + "?page=2"]))
        self.assertEqual(len(report["pool"]), 1)
        clean = dict(data, sources=[self.source], research="Claim [" + self.source["url"].rstrip("/") + "].",
                     decision={}, next_work={})
        again = sources.evidence_review(self.root, self.folder, self.receipt, clean, report)
        self.assertEqual((again["rejected"], again["unsupported_references"]), ([], []))
        self.assertEqual([r["url"] for r in again["excluded"]], [other])

    def test_exclusion_is_dropped_once_the_same_page_is_accepted(self):
        data = {"sources": [dict(self.source, quote="invented")], "research": "x", "decision": {}, "next_work": {}}
        report = sources.evidence_review(self.root, self.folder, self.receipt, data)
        self.assertEqual(len(report["excluded"]), 1)
        again = sources.evidence_review(self.root, self.folder, self.receipt, dict(data, sources=[self.source]), report)
        self.assertEqual(again["excluded"], [])


if __name__ == "__main__":
    unittest.main()
