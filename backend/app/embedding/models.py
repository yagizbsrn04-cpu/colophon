"""The embedding models this product knows. The database has a row with the same id for each."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True, slots=True)
class File:
    name: str
    sha256: str | None = None  # None only for models that are measured but not offered
    size: int = 0


@dataclass(frozen=True, slots=True)
class Model:
    id: int
    key: str
    repository: str
    dimensions: int
    weights: File
    tokenizer: File
    pooling: Literal["mean", "first", "last"]
    floor: float  # similarity: 5 % of the right passages in our comparison lie below
    clear: float  # 75 % of the best wrong passages lie below
    query_prefix: str = ""
    passage_prefix: str = ""
    extra: tuple[File, ...] = field(default=())
    max_tokens: int = 512


_TOKENIZER = "tokenizer.json"
MODELS = {
    m.key: m
    for m in (
        Model(1, "e5-small", "intfloat/multilingual-e5-small", 384,
              File("onnx/model.onnx", "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665", 470_268_510),
              File("onnx/tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39", 17_082_730),
              "mean", 0.733, 0.783, "query: ", "passage: "),
        Model(2, "e5-base", "intfloat/multilingual-e5-base", 768,
              File("onnx/model.onnx", "84a4d426f7e87a6bf5bf195f0bae2c4a7d15f675b23ca96f42fab8326d7a77aa", 1_110_059_084),
              File("onnx/tokenizer.json", "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626", 17_082_660),
              "mean", 0.724, 0.766, "query: ", "passage: "),
        Model(3, "bge-m3", "Xenova/bge-m3", 1024,
              File("onnx/model_quantized.onnx", "0826f8c1ab9edf1801db86c61919d4d108e8bfc0b809ec823ad366882ff0b77d", 569_694_530),
              File(_TOKENIZER, "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790", 17_082_821),
              "first", 0.361, 0.452),
        Model(4, "arctic-l", "Snowflake/snowflake-arctic-embed-l-v2.0", 1024,
              File("onnx/model_quantized.onnx", "4b164a8bd09dd9806e035bdf3c34a2d81848b3db9642ba2e342b8367c00872d8", 569_721_975),
              File(_TOKENIZER), "first", 0.219, 0.324, "query: "),
        Model(5, "qwen3-0.6b", "onnx-community/Qwen3-Embedding-0.6B-ONNX", 1024,
              File("onnx/model_quantized.onnx", "87cd124e0ef1fd1f223ebc283efccbaeac386d0b08344701c46975d0657b591f", 613_527_631),
              File(_TOKENIZER), "last", 0.0, 0.0,  # not measured: the run stopped
              "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"),
    )
}  # fmt: skip
