"""The model service with a small real ONNX model: download, checksum, vectors, waiting state."""

import hashlib
import http.server
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np
import onnx
import pytest
from fastapi.testclient import TestClient
from onnx import TensorProto, helper, numpy_helper
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from app.embedding import engine, models, server
from app.embedding.client import EmbeddingUnavailable, RemoteEmbedder
from app.embedding.models import File, Model

WORDS = ["[UNK]", "query", ":", "passage", "contract", "price", "cat"]


def tiny(folder: Path, pooling: str = "mean", inputs: tuple[str, ...] = ("input_ids", "attention_mask")) -> Model:
    """A one-layer model: every word has a fixed vector."""
    table = np.eye(len(WORDS), 8, dtype=np.float32)
    shapes = {"past_key_values.0.key": ["b", 2, "p", 4]}
    declared = [
        helper.make_tensor_value_info(
            n, TensorProto.FLOAT if n in shapes else TensorProto.INT64, shapes.get(n, ["b", "s"])
        )
        for n in inputs
    ]
    nodes = [helper.make_node("Gather", ["table", "input_ids"], ["last_hidden_state"])]
    graph = helper.make_graph(
        nodes,
        "g",
        declared,
        [helper.make_tensor_value_info("last_hidden_state", TensorProto.FLOAT, ["b", "s", 8])],
        [numpy_helper.from_array(table, "table")],
    )
    (folder / "org/tiny/resolve/main/onnx").mkdir(parents=True, exist_ok=True)
    root = folder / "org/tiny/resolve/main"
    made = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    made.ir_version = 9
    onnx.save(made, str(root / "onnx/model.onnx"))
    t = Tokenizer(WordLevel({w: i for i, w in enumerate(WORDS)}, unk_token="[UNK]"))
    t.pre_tokenizer = Whitespace()
    t.save(str(root / "tokenizer.json"))
    data = (root / "onnx/model.onnx").read_bytes()
    weights = File("onnx/model.onnx", hashlib.sha256(data).hexdigest(), len(data))
    return Model(9, "tiny", "org/tiny", 8, weights, File("tokenizer.json"), pooling, 0, 0, "query: ", "passage: ")


class Site(http.server.BaseHTTPRequestHandler):
    root: Path
    seen: list[tuple[str, str | None]]

    def do_GET(self) -> None:
        wanted = self.headers.get("range")
        self.seen.append((self.path, wanted))
        file = self.root / self.path.lstrip("/")
        if not file.is_file():
            self.send_error(404)
            return
        data = file.read_bytes()
        start = int(wanted.removeprefix("bytes=").rstrip("-")) if wanted else 0
        self.send_response(206 if wanted else 200)
        self.send_header("content-length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[str, type[Site]]]:
    handler = type("H", (Site,), {"root": tmp_path / "site", "seen": []})
    (tmp_path / "site").mkdir()
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", handler
    s.shutdown()


def test_vectors_are_normal_and_do_not_depend_on_the_batch(tmp_path: Path, site: tuple[str, type[Site]]) -> None:
    made = engine.load(tiny(tmp_path / "site"), tmp_path / "models", site[0])
    texts = ["contract", "price price price cat", "cat", "contract price"]
    together = made.embed(texts, "passage", batch=4)
    alone = np.concatenate([made.embed([t], "passage") for t in texts])
    assert np.allclose(together, alone, atol=1e-6)
    assert np.allclose(np.linalg.norm(together, axis=1), 1)
    assert not np.allclose(made.embed(["cat"], "query"), made.embed(["cat"], "passage"))  # different prefixes


@pytest.mark.parametrize(("pooling", "word"), [("first", "query"), ("last", "cat")])
def test_pooling_ignores_padding(tmp_path: Path, site: tuple[str, type[Site]], pooling: str, word: str) -> None:
    made = engine.load(tiny(tmp_path / "site", pooling), tmp_path / "models", site[0])
    vectors = made.embed(["cat", "price price cat"], "query")
    assert vectors.argmax(1).tolist() == [WORDS.index(word)] * 2


def test_decoder_inputs_are_filled(tmp_path: Path, site: tuple[str, type[Site]]) -> None:
    names = ("input_ids", "attention_mask", "position_ids", "token_type_ids", "past_key_values.0.key")
    made = engine.load(tiny(tmp_path / "site", "last", names), tmp_path / "models", site[0])
    assert made.embed(["price cat", "cat"], "passage").shape == (2, 8)


def test_a_broken_download_continues(tmp_path: Path, site: tuple[str, type[Site]]) -> None:
    model = tiny(tmp_path / "site")
    whole = (tmp_path / "site/org/tiny/resolve/main/onnx/model.onnx").read_bytes()
    (tmp_path / "models/tiny").mkdir(parents=True)
    (tmp_path / "models/tiny/onnx_model.onnx.part").write_bytes(whole[:100])
    engine.load(model, tmp_path / "models", site[0])
    assert ("/org/tiny/resolve/main/onnx/model.onnx", "bytes=100-") in site[1].seen
    assert (tmp_path / "models/tiny/onnx_model.onnx").read_bytes() == whole
    count = len(site[1].seen)
    engine.load(model, tmp_path / "models", site[0])
    assert len(site[1].seen) == count, "a stored model needs no network"


def test_a_changed_file_is_refused(tmp_path: Path, site: tuple[str, type[Site]]) -> None:
    model = tiny(tmp_path / "site")
    bad = replace(model, weights=replace(model.weights, sha256="0" * 64))
    with pytest.raises(engine.ModelFileInvalid):
        engine.load(bad, tmp_path / "models", site[0])
    assert not (tmp_path / "models/tiny/onnx_model.onnx").exists()


async def test_service_and_client(
    tmp_path: Path, site: tuple[str, type[Site]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(models.MODELS, "tiny", tiny(tmp_path / "site"))
    app = server.create_app(
        server.ModelSettings(embedding_model="tiny", models_dir=tmp_path / "m", models_origin=site[0])
    )
    client = RemoteEmbedder("http://model", "tiny")
    client._client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://model")
    for _ in range(100):
        client._asked = 0
        if await client.ready():
            break
        threading.Event().wait(0.05)
    assert await client.ready()
    assert (await client.embed(["cat", "price"], "passage", 5))[0].startswith("[")
    with TestClient(app) as c:
        assert c.post("/embed", json={"texts": [], "kind": "query"}).status_code == 422
        app.state.holder.engine = None
        assert c.post("/embed", json={"texts": ["a"], "kind": "query"}).status_code == 503
    with pytest.raises(EmbeddingUnavailable):
        await client.embed(["cat"], "query", 5)
    assert not await client.ready()


def test_the_answer_model_is_stored_and_its_progress_known(
    tmp_path: Path, site: tuple[str, type[Site]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm.models import CHAT_MODELS, ChatModel

    data = b"gguf" * 1000
    folder = tmp_path / "site/org/chat/resolve/main"
    folder.mkdir(parents=True)
    (folder / "m.gguf").write_bytes(data)
    weights = File("m.gguf", hashlib.sha256(data).hexdigest(), len(data))
    monkeypatch.setitem(CHAT_MODELS, "c", ChatModel("c", "C", "org/chat", weights))
    settings = server.ModelSettings(chat_model="c", models_dir=tmp_path / "m", models_origin=site[0])
    download = server.ChatDownload(settings)
    assert download.percent == 0
    download.run()
    assert (download.percent, (tmp_path / "m/c/m.gguf").read_bytes()) == (100, data)


async def test_a_missing_service_is_only_unavailable() -> None:
    client = RemoteEmbedder("http://127.0.0.1:9", "e5-small")
    assert not await client.ready()
    with pytest.raises(EmbeddingUnavailable):
        await client.embed(["x"], "query", 1)


def test_offered_models_have_checksums() -> None:
    assert all(len(m.weights.sha256 or "") == 64 for m in models.MODELS.values())
    assert len(models.MODELS["bge-m3"].tokenizer.sha256 or "") == 64


def test_benchmark_from_download_to_report(
    tmp_path: Path, site: tuple[str, type[Site]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.embedding import benchmark

    monkeypatch.setitem(models.MODELS, "tiny", tiny(tmp_path / "site"))
    broken = replace(tiny(tmp_path / "site"), key="broken", repository="org/none")
    monkeypatch.setitem(models.MODELS, "broken", broken)
    data = tmp_path / "site/datasets/facebook/belebele/resolve/main/data"
    data.mkdir(parents=True)
    rows = [("contract", "contract contract"), ("price", "price price"), ("cat", "cat cat"), ("cat", "cat cat")]
    for name in benchmark.LANGUAGES.values():
        items = [
            {"link": f"l{i}", "question_number": 1, "flores_passage": p, "question": q} for i, (q, p) in enumerate(rows)
        ]
        (data / f"{name}.jsonl").write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
    out = tmp_path / "out"
    arguments = ["x", "--models", "tiny", "broken", "--out", str(out), "--models-dir", str(tmp_path / "m")]
    monkeypatch.setattr("sys.argv", [*arguments, "--origin", site[0]])
    benchmark.main()
    result = json.loads((out / "sonuc.json").read_text())
    assert result["size"] == 3, "a passage with two questions counts once"
    assert result["words"]["same_language"]["first"] == 1
    assert result["models"]["tiny"]["same_language"]["first"] == 1
    assert "error" in result["models"]["broken"]
    assert "tiny" in (out / "sonuc.txt").read_text()


def test_ranks_count_ties_against_the_method() -> None:
    from app.embedding.benchmark import ranks

    assert ranks(np.array([[0.0, 0.0], [0.5, 0.9]])).tolist() == [2, 1]


@pytest.mark.parametrize("silenced", [False, True])
def test_the_model_library_reports_nothing(tmp_path: Path, silenced: bool) -> None:
    """Its uploader leaves files behind. The run without our setting proves that this check would notice it."""
    (tmp_path / "site").mkdir()
    model = tiny(tmp_path / "site")
    weights = tmp_path / "site/org/tiny/resolve/main" / model.weights.name
    first = "import app.embedding; " if silenced else ""
    code = f"{first}import onnxruntime as o, time; o.InferenceSession({str(weights)!r}); time.sleep(3)"
    home = tmp_path / "home"
    home.mkdir()
    subprocess.run(
        [sys.executable, "-c", code], env={"HOME": str(home), "PYTHONPATH": "."}, check=True, capture_output=True
    )
    assert any(f.is_file() for f in home.rglob("*")) is not silenced
