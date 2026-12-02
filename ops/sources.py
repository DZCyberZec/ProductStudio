"""Match cited excerpts to Claude tool results and independent public HTTPS bodies."""
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import json
from pathlib import Path
import re
import signal
import socket
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import uuid

from gates import GateError, confined, sha

MAX_BODY = 1024 * 1024
TOTAL_TIMEOUT = 30
SOURCE_FIELDS = {"url", "quote", "claim", "territory", "source_type"}
# Rejection feedback for the correction attempt: (error prefix, reason, required correction).
FEEDBACK = (
    ("URL fonte", "L'URL non è HTTPS pubblico senza credenziali",
     "Cita una pagina HTTPS pubblica equivalente, riaprendola con WebFetch, oppure rimuovi la fonte"),
    ("Fonte o citazione assente dai risultati WebFetch",
     "La citazione non compare letteralmente nel risultato WebFetch di quell'URL (WebFetch può parafrasare)",
     "Riapri con WebFetch chiedendo il passaggio esatto e copia una citazione breve e letterale, oppure rimuovi la fonte"),
    ("Formato fonte non testuale", "Il controllo indipendente accetta solo HTML o testo semplice, non JSON o PDF",
     "Trova la stessa informazione in una pagina HTML o testo, oppure rimuovi la fonte"),
    ("Citazione assente dalla conferma HTTP",
     "Il testo servito al GET indipendente non contiene la citazione (contenuto diverso o generato via JavaScript)",
     "Cita testo presente nell'HTML statico di una pagina verificabile, oppure rimuovi la fonte"),
)
OTHER_FEEDBACK = ("Il controllo di sicurezza o disponibilità del GET HTTPS indipendente è fallito",
                  "Sostituisci con una fonte HTTPS pubblica disponibile, testuale ed entro 1 MiB, oppure rimuovi la fonte")


def normalized(text):
    return " ".join(text.split())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def timestamp(seconds=None):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds is not None else datetime.now(timezone.utc).isoformat()


def public_url(url):
    if not isinstance(url, str) or not url or any(c.isspace() or ord(c) < 32 for c in url):
        raise GateError("URL fonte non valido")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None or parts.port not in (None, 443) or "%" in host:
            raise ValueError("solo HTTPS pubblico senza credenziali")
        host = host.encode("idna").decode("ascii").lower()
        if host.rstrip(".") == "localhost" or host.rstrip(".").endswith(".localhost"):
            raise ValueError("localhost non autorizzato")
        netloc = "[" + host + "]" if ":" in host else host
        return urlunsplit(("https", netloc, parts.path or "/", parts.query, "")), host
    except (ValueError, UnicodeError) as error:
        raise GateError("URL fonte non autorizzato") from error


def public_address(host):
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = {ipaddress.ip_address(answer[4][0]) for answer in answers}
    except (OSError, ValueError) as error:
        raise GateError("DNS fonte non verificabile") from error
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise GateError("Indirizzo fonte non pubblico")
    return str(sorted(addresses, key=lambda ip: (ip.version, int(ip)))[0])


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, **kwargs):
        super().__init__(host, **kwargs)
        self.address = address

    def connect(self):
        # Pin the validated address; TLS still authenticates the original hostname.
        self.sock = socket.create_connection((self.address, 443), self.timeout)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


class PinnedHTTPS(HTTPSHandler):
    def __init__(self, address):
        super().__init__()
        self.address = address

    def https_open(self, request):
        def connection(host, **kwargs):
            return PinnedConnection(host, self.address, **kwargs)
        return self.do_open(connection, request, context=ssl.create_default_context())


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        if not self.hidden and tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr", "section"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag in ("p", "div", "li", "h1", "h2", "h3", "tr", "section"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def fetch_public(url):
    # shortcut: macOS/main thread; replace only when a multiplatform workflow is required.
    if threading.current_thread() is not threading.main_thread() or not hasattr(signal, "setitimer"):
        raise GateError("Deadline HTTPS non disponibile in questo contesto")
    if any(signal.getitimer(signal.ITIMER_REAL)):
        raise GateError("Timer esterno attivo: conferma HTTPS non avviata")
    handler = signal.getsignal(signal.SIGALRM)

    def expired(signum, frame):
        raise GateError("Deadline HTTPS totale superata")

    signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, TOTAL_TIMEOUT)
        return _fetch_public(url, time.monotonic() + TOTAL_TIMEOUT)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)


def _fetch_public(url, deadline):
    redirects = []
    for hop in range(4):
        if time.monotonic() >= deadline:
            raise GateError("Deadline HTTPS totale superata")
        url, host = public_url(url)
        address = public_address(host)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise GateError("Deadline HTTPS totale superata")
        opener = build_opener(ProxyHandler({}), NoRedirect(), PinnedHTTPS(address))
        request = Request(url, headers={"User-Agent": "ProductLab-source-check/1.0",
                                       "Accept": "text/html,text/plain", "Accept-Encoding": "identity"})
        try:
            try:
                response = opener.open(request, timeout=min(15, remaining))
            except HTTPError as error:
                response = error
            with response:
                status = response.status
                if status in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if hop == 3 or not location:
                        raise GateError("Redirect fonte eccessivo o incompleto")
                    redirects.append(url)
                    url = urljoin(url, location)
                    continue
                if status != 200:
                    raise GateError("Fonte HTTP non disponibile: " + str(status))
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise GateError("Codifica compressa fonte non autorizzata")
                content_type = response.headers.get_content_type()
                if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
                    raise GateError("Formato fonte non testuale")
                body = bytearray()
                while True:
                    if time.monotonic() >= deadline:
                        raise GateError("Deadline HTTPS totale superata")
                    chunk = response.read1(min(65536, MAX_BODY + 1 - len(body)))
                    if time.monotonic() >= deadline:
                        raise GateError("Deadline HTTPS totale superata")
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > MAX_BODY:
                        raise GateError("Fonte oltre limite 1 MiB")
                body = bytes(body)
                decoded = body.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
                if content_type == "text/plain":
                    text = normalized(decoded)
                else:
                    parser = PageText()
                    parser.feed(decoded)
                    text = normalized("".join(parser.parts))
                if not text:
                    raise GateError("Fonte HTTP vuota")
                return {"status": status, "final_url": url, "fetched_at": timestamp(),
                        "redirects": redirects, "body": body, "text": text}
        except (OSError, URLError, LookupError, http.client.HTTPException) as error:
            raise GateError("Conferma HTTPS fonte fallita") from error
    raise GateError("Limite redirect fonte")


def visited_only(url):
    """Plain http to a public host may be visited; every other unsafe URL still rejects the whole output."""
    if not isinstance(url, str) or not url.lower().startswith("http://"):
        return False
    host = public_url("https://" + url[7:])[1]
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def tool_excerpts(events):
    uses, results = {}, {}
    for event in events:
        if not isinstance(event, dict):
            raise GateError("Evento fonte non valido")
        message = event.get("message") or {}
        if not isinstance(message, dict):
            raise GateError("Messaggio fonte non valido")
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if event.get("type") == "assistant" and block.get("type") == "tool_use" and block.get("name") == "WebFetch":
                identity = block.get("id")
                if not isinstance(identity, str) or not identity or identity in uses:
                    raise GateError("Identità WebFetch ambigua")
                inputs = block.get("input") or {}
                if not isinstance(inputs, dict):
                    raise GateError("Input WebFetch non valido")
                try:
                    uses[identity] = public_url(inputs.get("url"))[0]
                except GateError:
                    if not visited_only(inputs.get("url")):
                        raise
                    uses[identity] = None  # it can never support a source
            if event.get("type") == "user" and block.get("type") == "tool_result":
                identity = block.get("tool_use_id")
                if not isinstance(identity, str) or not identity:
                    raise GateError("Identità risultato tool non valida")
                if identity in results:
                    raise GateError("Risultato tool duplicato")
                content = block.get("content", "")
                if isinstance(content, list):
                    content = "\n".join(item["text"] for item in content if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str))
                results[identity] = content if isinstance(content, str) and not block.get("is_error", False) else ""
    return [(identity, url, results[identity]) for identity, url in uses.items()
            if url and isinstance(results.get(identity), str) and normalized(results[identity])]


def visited_pages(events):
    """Every WebFetch URL of the research. Being listed here proves nothing."""
    pages = []
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and event.get("type") == "assistant" and block.get("name") == "WebFetch" \
                    and block.get("type") == "tool_use":
                url = (block.get("input") or {}).get("url")
                try:
                    public_url(url)
                    eligible = True
                except GateError:
                    eligible = False
                pages.append({"url": url, "evidence_eligible": eligible})
    return pages


def rejection(source, error):
    reason, correction = next(((r, c) for prefix, r, c in FEEDBACK if error.startswith(prefix)), OTHER_FEEDBACK)
    return {"url": source["url"], "quote": source["quote"], "claim": source["claim"],
            "error": error, "reason": reason, "required_correction": correction}


def reuse_proof(root, proof, source):
    """A proof that already passed every check is reused only while its archive is intact."""
    try:
        stored = json.loads(confined(root, proof["metadata_path"]).read_text())
        intact = stored == {k: v for k, v in proof.items() if k != "metadata_path"}
        intact = intact and sha(confined(root, proof["events_path"])) == proof["events_sha256"]
        intact = intact and all(sha(confined(root, name)) == proof["sha256"][kind] for kind, name in proof["files"].items())
    except (OSError, ValueError, KeyError) as error:
        raise GateError("Prova già verificata non più integra") from error
    if not intact:
        raise GateError("Prova già verificata non più integra")
    return {**proof, **{k: source[k] for k in ("claim", "territory", "source_type")}, "carried_over": True}


def review_sources(root, folder, receipt, sources, carried=()):
    """Check each source on its own: (verified proofs, structured rejections)."""
    root = Path(root).resolve()
    folder = Path(folder)
    folder = folder if folder.is_absolute() else root / folder
    try:
        folder = confined(root, folder.relative_to(root).as_posix())
        consulted_at = timestamp(receipt["finished_at"])
        events_path = confined(root, receipt["events_path"])
        events_bytes = events_path.read_bytes()
        events = [json.loads(line) for line in events_bytes.decode().splitlines() if line.strip()]
    except (ValueError, KeyError, OSError, TypeError) as error:
        raise GateError("Provenienza fonti non valida") from error
    if not isinstance(sources, list) or not 1 <= len(sources) <= 10:
        raise GateError("Richieste da 1 a 10 fonti")
    for source in sources:
        if not isinstance(source, dict) or set(source) != SOURCE_FIELDS or any(not isinstance(value, str) or not value.strip() for value in source.values()):
            raise GateError("Schema semantico fonte non valido")
    excerpts = tool_excerpts(events)
    proof_folder = confined(root, (folder / "source-proofs").relative_to(root).as_posix())
    proof_folder.mkdir(parents=True, exist_ok=True)
    reusable = {(proof["url"], normalized(proof["quote"])): proof for proof in carried}
    verified, rejected, cache = [], [], {}
    for source in sources:
        try:
            url = public_url(source["url"])[0]
            quote = normalized(source["quote"])
            if (url, quote) in reusable:
                verified.append(reuse_proof(root, reusable[url, quote], source))
                continue
            matches = [(identity, content) for identity, observed, content in excerpts
                       if observed == url and quote in normalized(content)]
            if not matches:
                raise GateError("Fonte o citazione assente dai risultati WebFetch")
            identity, excerpt = matches[0]
            if url not in cache:
                cache[url] = fetch_public(url)
            page = cache[url]
            if quote not in page["text"]:
                raise GateError("Citazione assente dalla conferma HTTP indipendente")
        except GateError as error:
            if str(error) == "Prova già verificata non più integra":
                raise
            rejected.append(rejection(source, str(error)))
            continue
        proof_id = "http-" + uuid.uuid4().hex
        files = {"body": proof_folder / (proof_id + ".body"),
                 "text": proof_folder / (proof_id + ".txt"),
                 "tool_excerpt": proof_folder / (proof_id + ".tool.txt")}
        content = {"body": page["body"], "text": page["text"].encode(), "tool_excerpt": excerpt.encode()}
        metadata = {**source, "url": url, "consulted_at": consulted_at,
                    "tool_use_id": identity, "tool_proof_type": "tool excerpt",
                    "events_path": events_path.relative_to(root).as_posix(),
                    "events_sha256": digest(events_bytes),
                    "http_status": page["status"], "final_url": page["final_url"],
                    "fetched_at": page["fetched_at"], "redirects": page["redirects"],
                    "files": {key: path.relative_to(root).as_posix() for key, path in files.items()},
                    "sha256": {key: digest(value) for key, value in content.items()}}
        for key, path in files.items():
            with path.open("xb") as stream:
                stream.write(content[key])
        metadata_path = proof_folder / (proof_id + ".json")
        with metadata_path.open("x") as stream:
            json.dump(metadata, stream, ensure_ascii=False, indent=2)
        metadata["metadata_path"] = metadata_path.relative_to(root).as_posix()
        verified.append(metadata)
    return verified, rejected


def verify_sources(root, folder, receipt, sources):
    verified, rejected = review_sources(root, folder, receipt, sources)
    if rejected:
        raise GateError("; ".join(item["error"] for item in rejected))
    return verified


def texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for child in (value.values() if isinstance(value, dict) else value):
            yield from texts(child)


def unsupported_urls(data, accepted):
    """URLs written in the research, decision or next work that no accepted source covers."""
    accepted = {url.rstrip("/") for url in accepted}
    found = set()
    for text in texts([data[k] for k in ("research", "decision", "next_work")]):
        for url in re.findall(r"https?://[^\s<>\"|`]+", text, re.I):
            # Strip sentence punctuation one character at a time: a URL may legitimately end with ")".
            while url.rstrip("/") not in accepted and url[-1] in ".,;:)]}*'»”":
                url = url[:-1]
            if url.rstrip("/") not in accepted:
                found.add(url)
    return sorted(found)


def evidence_review(root, folder, receipt, data, previous=None):
    """One research output: reusable proofs, rejections and URLs written without an accepted source."""
    previous = previous or {}
    verified, rejected = review_sources(root, folder, receipt, data["sources"], previous.get("pool", []))
    pool = {(p["url"], normalized(p["quote"])): p for p in previous.get("pool", [])}
    for proof in verified:
        pool.setdefault((proof["url"], normalized(proof["quote"])), {k: v for k, v in proof.items() if k != "carried_over"})
    accepted = {p["url"] for p in verified} | {s["url"] for s in data["sources"]
                                               if (s["url"], s["quote"]) not in {(r["url"], r["quote"]) for r in rejected}}
    covered = {url.rstrip("/") for url in accepted}
    excluded = {(r["url"], r["quote"]): r for r in previous.get("excluded", []) + rejected
                if r in rejected or r["url"].rstrip("/") not in covered}
    events = [json.loads(line) for line in confined(Path(root).resolve(), receipt["events_path"]).read_text().splitlines()
              if line.strip()]
    return {"verified": verified, "rejected": rejected, "unsupported_references": unsupported_urls(data, accepted),
            "pool": list(pool.values()), "excluded": list(excluded.values()), "visited_pages": visited_pages(events)}
