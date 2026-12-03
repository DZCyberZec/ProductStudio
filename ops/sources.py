"""Match cited excerpts to Claude tool results and independent public HTTPS bodies."""
from datetime import datetime, timezone
import hashlib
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

from acquisition import limits, parse
from gates import GateError, confined, sha

BOUNDS = limits.load()
TOTAL_TIMEOUT = BOUNDS['http_seconds']
DEFAULT_MAX_SOURCES, CEILING_SOURCES = 10, 60
# The acquisition subsystem is part of the certified engine: this file is pinned, and it pins these.
ACQUISITION_LOCK = {
    "acquisition/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "acquisition/archive.py": "71625721c96b96748319cda3709b10f22d7b708ac716c4cdc71996a642d50b50",
    "acquisition/browser.py": "f2585f3c13b2ef539a13cb55ee89585b7c7ed509aafdeccc0b05e513359d25fc",
    "acquisition/catalog.json": "d6ccb648e774273cee58f50db9a000506c20f00f8ed5642d361434c4a5748cae",
    "acquisition/collect.py": "6e6dc2b4447c3a82ba78589f88e981204e994287f91c8945d926a387826238e2",
    "acquisition/connectors.py": "2d2515d7c851c24515f9e93f2efcee2b1f39357686cdab3cb681b7776b837172",
    "acquisition/excerpts.py": "b5102e073a88439139fbedd41b2d07b55cb380630b84e93906c72f0f012381ee",
    "acquisition/limits.json": "8a235962eb4c2e81570e7f5b6aac065e491ce056674824ddf56d8ad1b56a0a25",
    "acquisition/limits.py": "bb0bfbe6da61b799d5f18e2dfba33cca48de94fa84c235f68ebcbc5e878d7924",
    "acquisition/parse.py": "3f5a922cf2b93141e0d7c50d7eebf3e31fed22f895f9fe659b9f16886158bb02",
    "acquisition/query.py": "c26cc382ee5869a849240f2bdbd9dbf31dd871e520d0783a84460f9d7ca27752",
    "acquisition/strategy.py": "aa56016ece0f4256df4d7cd4538664f6cf28a63978bc4836c614ae32bf2d14ff",
    "modules.py": "0e9d308e6785bb6923d57f01a6aadb369b494b82816d90664eba83e4ec6c5a11",
    "test_acquisition.py": "23900ae75626690d2a820a1737ec90a3d46bc72e83d6583b6b5f31977a8a566a",
    "certification.py": "fa08ae260e0535131d2f8b09b846998b3ad5d4c4ff85ed64a02eacd9232914e3",
    "test_certification.py": "2871ef52c9642d2ed2a52d8bceda5a1c52a2b2fd68d55f4bce644fd1d12626c4",
    "test_operational.py": "97b8ada6ba345278bf8f09a24e062ca6ad0a654266d43f75fa0c4bc996fda10f",
    "consult.py": "a0d812904a019185c8525c7b8ac37cf0099edb876bee6f74b87b346ffd95c3de",
    "integrity.json": "80ea3713f9c1f3bacf5b94baf1ff37cee070f7878aaf79b17f6d735000a76de6",
    "acceptance_scenarios.json": "12a46a4a565ebaa39540c64c8d74129ca0c650aeaef80d32af6f27a5feb3b59f",
    "test_docs.py": "b359ca6b0d4b9379e55b7575d68ceaf3d6bbe0b5aaad0840f7b99931edb9aa8b",
    "test_scenarios.py": "eac9a3d719c5820545b6829d2d6ebda8902792c9035bcc437113b087fde17859",
    "measure_prompts.py": "fe2e1186e25fa6ee3d2eca6034a6bacfb129893edebe185e786d042ac583c770",
    "integrity.py": "f57b9caa19f919a32cfe7ea3802038fd8ace61b318b549980f693b5cfb3b68ed",
    "test_integrity.py": "aed788044edcc5549852f9d24b87c8658cbcc73ff8b32adecfc137a1c208aeb5",
    "memory.py": "aee92b23f2a3224da52c73dcefe3a4549f9f4c3a604235c9bd0d9b6f7326493a",
    "schemas/consult-role.json": "a5c51fddd58ebeb345d3bc431c679bf5c8956548599cca47586c68acf5b7a915",
    "test_budget.py": "feaa81fdd4d0bbb6611e8dfd6212ccc5c68fc963a5d34de4adc92ec175af7f01",
    "test_autonomy.py": "ccba09daeb69006bc28c6bc2d8052f96ce4a3ff79b6941dea3589bac812046a6",
    "test_consult.py": "9602cd535b44f5411f90f9dd169105b05a0ed1c69789accd91d046e0af0a9d6c",
    "test_memory.py": "8dcabdd0ffa57ac4fe0fa466877205dc23baff044a5f22c3bc73ed91ac0de054",
}
SOURCE_FIELDS = {"url", "quote", "claim", "territory", "source_type"}
OPTIONAL_SOURCE_FIELDS = {"evidence_id"}
# Rejection feedback for the correction attempt: (error prefix, reason, required correction).
FEEDBACK = (
    ("URL fonte", "L'URL non è HTTPS pubblico senza credenziali",
     "Cita una pagina HTTPS pubblica equivalente, riaprendola con WebFetch, oppure rimuovi la fonte"),
    ("Fonte o citazione assente dai risultati WebFetch",
     "La citazione non compare letteralmente nel risultato WebFetch di quell'URL (WebFetch può parafrasare)",
     "Riapri con WebFetch chiedendo il passaggio esatto e copia una citazione breve e letterale, oppure rimuovi la fonte"),
    ("Formato fonte non supportato", "Il motore legge HTML, testo, JSON, CSV e PDF",
     "Trova la stessa informazione in uno di questi formati, oppure rimuovi la fonte"),
    ("Citazione assente dalla conferma HTTP",
     "Il testo servito al GET indipendente non contiene la citazione (contenuto diverso o generato via JavaScript)",
     "Cita testo presente nell'HTML statico di una pagina verificabile, oppure rimuovi la fonte"),
)
OTHER_FEEDBACK = ("Il controllo di sicurezza o disponibilità del GET HTTPS indipendente è fallito",
                  "Sostituisci con una fonte HTTPS pubblica disponibile ed entro i limiti di acquisizione, oppure rimuovi la fonte")


normalized = parse.normalized


def verify_acquisition():
    """Every file of the subsystem is exactly the one this pinned module declares."""
    ops = Path(__file__).resolve().parent
    present = {"acquisition/" + p.name for p in (ops / "acquisition").iterdir() if p.suffix in (".py", ".json")}
    if not present <= set(ACQUISITION_LOCK) or any(
            not (ops / n).is_file() or sha(ops / n) != h for n, h in ACQUISITION_LOCK.items()):
        raise GateError("Sottosistema di acquisizione diverso da quello fissato dal motore")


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


def fetch_public(url, *, data=None, headers=None, text=True):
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
        return _fetch_public(url, time.monotonic() + TOTAL_TIMEOUT, data, headers, text)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)


def _fetch_public(url, deadline, data=None, headers=None, text_wanted=True):
    """data makes it a POST: only catalog connectors use it, and a POST never follows redirects."""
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
        request = Request(url, data=data, headers={"User-Agent": "ProductLab-source-check/1.0",
                                                   "Accept": parse.ACCEPT, "Accept-Encoding": "identity",
                                                   **(headers or {})})
        try:
            try:
                response = opener.open(request, timeout=min(15, remaining))
            except HTTPError as error:
                response = error
            with response:
                status = response.status
                if status in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if hop == 3 or not location or data is not None:
                        raise GateError("Redirect fonte eccessivo o incompleto")
                    redirects.append(url)
                    url = urljoin(url, location)
                    continue
                if status != 200:
                    raise GateError("Fonte HTTP non disponibile: " + str(status))
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise GateError("Codifica compressa fonte non autorizzata")
                content_type = response.headers.get_content_type()
                try:
                    kind = parse.kind_of(content_type)
                except parse.ParseError as error:
                    raise GateError(str(error)) from error
                limit = BOUNDS["bytes_per_response"][kind]
                body = bytearray()
                while True:
                    if time.monotonic() >= deadline:
                        raise GateError("Deadline HTTPS totale superata")
                    chunk = response.read1(min(65536, limit + 1 - len(body)))
                    if time.monotonic() >= deadline:
                        raise GateError("Deadline HTTPS totale superata")
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > limit:
                        raise GateError(f"Fonte oltre limite di {limit} byte per {kind}")
                body = bytes(body)
                if not body:
                    raise GateError("Fonte HTTP vuota")
                charset = response.headers.get_content_charset() or "utf-8"
                page = {"status": status, "final_url": url, "fetched_at": timestamp(), "redirects": redirects,
                        "body": body, "kind": kind, "content_type": content_type, "charset": charset}
                if text_wanted:
                    try:
                        page["text"] = parse.to_text(kind, body, charset, BOUNDS)
                    except parse.ParseError as error:
                        raise GateError(str(error)) from error
                return page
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


def evidence_match(archive, items, url, quote, evidence_id=None):
    """The item the engine itself acquired whose archived text holds the quote.

    Several records may share one address, so a citation is bound to an item id: it is required whenever
    more than one item has that URL, and the quote must then be in that very item."""
    same = [item for item in items if public_url(item["url"])[0] == url]
    if evidence_id is not None:
        chosen = next((item for item in items if item["id"] == evidence_id), None)
        if chosen is None or chosen not in same:
            raise GateError("evidence_id sconosciuto o di un altro URL: " + str(evidence_id))
        same = [chosen]
    elif len(same) > 1:
        raise GateError("Più prove condividono questo URL: indica evidence_id")
    for item in same:
        try:
            if quote in normalized(archive.text(item)):
                return item
        except (OSError, ValueError) as error:
            raise GateError("Prova già verificata non più integra") from error
    if evidence_id is not None:
        raise GateError("Citazione assente dal record indicato da evidence_id")
    return None


def review_sources(root, folder, receipt, sources, carried=(), evidence=None, max_sources=DEFAULT_MAX_SOURCES):
    """Check each source on its own: (verified proofs, structured rejections).

    evidence is (archive, items) acquired by the engine before the model ran."""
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
    # Verified sources already in the pool never compete with new ones for room.
    allowed = min(max_sources + len(carried), CEILING_SOURCES)
    if not isinstance(sources, list) or not 1 <= len(sources) <= allowed:
        raise GateError(f"Richieste da 1 a {allowed} fonti")
    for source in sources:
        if not isinstance(source, dict) or not SOURCE_FIELDS <= set(source) <= SOURCE_FIELDS | OPTIONAL_SOURCE_FIELDS or any(not isinstance(value, str) or not value.strip() for value in source.values()):
            raise GateError("Schema semantico fonte non valido")
    excerpts = tool_excerpts(events)
    proof_folder = confined(root, (folder / "source-proofs").relative_to(root).as_posix())
    proof_folder.mkdir(parents=True, exist_ok=True)
    reusable = {(proof["url"], normalized(proof["quote"]), proof.get("evidence_id")): proof for proof in carried}
    verified, rejected, cache = [], [], {}
    for source in sources:
        try:
            url = public_url(source["url"])[0]
            quote = normalized(source["quote"])
            if (url, quote, source.get("evidence_id")) in reusable:
                verified.append(reuse_proof(root, reusable[url, quote, source.get("evidence_id")], source))
                continue
            item = evidence_match(*evidence, url, quote, source.get("evidence_id")) if evidence else None
            if source.get("evidence_id") and not item:
                raise GateError("evidence_id senza prove acquisite dal motore")
            if item:
                verified.append(engine_proof(root, proof_folder, evidence[0], item, source, url, consulted_at,
                                             events_path, events_bytes))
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


def engine_proof(root, proof_folder, archive, item, source, url, consulted_at, events_path, events_bytes):
    """Proof pointing at the immutable archive: no copy, same integrity checks as every other proof."""
    paths = archive.paths(item)
    files = {"body": paths["body"], "text": paths["text"], "tool_excerpt": paths["text"]}
    provenance = item["provenance"]
    metadata = {**source, "url": url, "consulted_at": consulted_at, "tool_use_id": None,
                "tool_proof_type": "engine evidence: " + provenance["method"], "evidence_id": item["id"],
                "events_path": events_path.relative_to(root).as_posix(), "events_sha256": digest(events_bytes),
                "http_status": provenance.get("status"), "final_url": provenance.get("final_url", url),
                "fetched_at": provenance.get("fetched_at"), "redirects": provenance.get("redirects", []),
                "files": {key: path.relative_to(root).as_posix() for key, path in files.items()},
                "sha256": {key: digest(path.read_bytes()) for key, path in files.items()}}
    metadata_path = proof_folder / ("evidence-" + uuid.uuid4().hex + ".json")
    with metadata_path.open("x") as stream:
        json.dump(metadata, stream, ensure_ascii=False, indent=2)
    metadata["metadata_path"] = metadata_path.relative_to(root).as_posix()
    return metadata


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


def evidence_review(root, folder, receipt, data, previous=None, evidence=None, max_sources=DEFAULT_MAX_SOURCES):
    """One research output: reusable proofs, rejections and URLs written without an accepted source."""
    previous = previous or {}
    verified, rejected = review_sources(root, folder, receipt, data["sources"], previous.get("pool", []),
                                        evidence, max_sources)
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
    cited = {s["url"].rstrip("/") for s in data["sources"]}
    dropped = sorted({p["url"] for p in previous.get("pool", []) if p["url"].rstrip("/") not in cited})
    return {"verified": verified, "rejected": rejected, "dropped_verified_sources": dropped,
            "unsupported_references": unsupported_urls(data, accepted),
            "pool": list(pool.values()), "excluded": list(excluded.values()), "visited_pages": visited_pages(events)}
