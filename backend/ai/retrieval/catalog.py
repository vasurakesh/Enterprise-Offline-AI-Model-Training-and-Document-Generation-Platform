"""The embedding and reranking models the platform can install, pinned to exact files.

A model folder holds model.onnx, tokenizer.json and spec.json. Any other model with the same layout can
take its place: put `embedding` and `reranker` folders in a directory and set MODEL_DIR.
Only the standard library is used here, because the image build runs `fetch` before anything is installed.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    name: str
    repository: str
    revision: str
    licence: str
    model_sha256: str
    tokenizer_sha256: str
    # What is needed to run it, and the score below which a passage has nothing to do with the question.
    # The limits were measured with tests/test_real_retrieval.py. Each model has its own scale.
    spec: dict


PRESETS = {
    # 225 MB. English documents.
    "english": {
        "embedding": Source(
            name="bge-small-en-v1.5",
            repository="BAAI/bge-small-en-v1.5",
            revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
            licence="MIT",
            model_sha256="828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
            tokenizer_sha256="d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
            spec={
                "dimensions": 384,
                "pooling": "cls",
                "min_similarity": 0.55,
                "query_prefix": "Represent this sentence for searching relevant passages: ",
            },
        ),
        "reranker": Source(
            name="ms-marco-MiniLM-L6-v2",
            repository="cross-encoder/ms-marco-MiniLM-L6-v2",
            revision="233902d25c440f23af6f7d6e94d2946bac0bee0a",
            licence="Apache-2.0",
            model_sha256="5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
            tokenizer_sha256="d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
            spec={"min_relevance": 0.02},
        ),
    },
    # 975 MB. Hindi, English and about 90 other languages, also mixed. Slower on a CPU.
    "multilingual": {
        "embedding": Source(
            name="multilingual-e5-small",
            repository="intfloat/multilingual-e5-small",
            revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
            licence="MIT",
            model_sha256="ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
            tokenizer_sha256="0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
            spec={
                "dimensions": 384,
                "pooling": "mean",
                "min_similarity": 0.80,
                "query_prefix": "query: ",
                "passage_prefix": "passage: ",
            },
        ),
        "reranker": Source(
            name="mmarco-mMiniLMv2-L12-H384-v1",
            repository="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
            revision="1427fd652930e4ba29e8149678df786c240d8825",
            licence="Apache-2.0",
            model_sha256="3e9a03ed1e966f7c5288dd4230e3d6a9bf5e3a170a06f1f4241c5bca12c6487c",
            tokenizer_sha256="62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
            spec={"min_relevance": 0.03},
        ),
    },
}
