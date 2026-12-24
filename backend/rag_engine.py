from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from backend.config import (
    BASE_DIR,
    EMBEDDING_DIM,
    EMBEDDING_MODEL_NAME,
    MODEL_MODE,
    RAG_MIN_SIMILARITY,
    RAG_TOP_K,
    STAGE1_CONFIDENCE_THRESHOLD,
)

RAG_DATA_DIR = BASE_DIR / "data" / "rag"
PRODUCT_ALIASES_FILE = RAG_DATA_DIR / "product_aliases.json"


@lru_cache(maxsize=1)
def load_product_aliases() -> tuple[dict[str, Any], ...]:
    if not PRODUCT_ALIASES_FILE.is_file():
        return ()
    try:
        payload = json.loads(
            PRODUCT_ALIASES_FILE.read_text(encoding="utf-8")
        )
    except (json.JSONDecodeError, OSError) as error:
        raise ValueError(
            f"Invalid product alias JSON: {PRODUCT_ALIASES_FILE.name}"
        ) from error
    if not isinstance(payload, dict) or not isinstance(
        payload.get("products"), list
    ):
        raise ValueError(
            "product_aliases.json must contain a 'products' array."
        )

    aliases: list[dict[str, Any]] = []
    for item in payload["products"]:
        if not isinstance(item, dict):
            raise ValueError("Each product alias entry must be an object.")
        product_id = item.get("product_id")
        canonical_name = item.get("canonical_name")
        alias_values = item.get("aliases")
        if (
            not isinstance(product_id, str)
            or not isinstance(canonical_name, str)
            or not isinstance(alias_values, list)
        ):
            raise ValueError(
                "Product alias entries require product_id, canonical_name "
                "and aliases."
            )
        cleaned_aliases = [
            str(alias).strip()
            for alias in alias_values
            if isinstance(alias, str) and alias.strip()
        ]
        aliases.append(
            {
                "product_id": product_id,
                "canonical_name": canonical_name.strip(),
                "aliases": cleaned_aliases,
            }
        )
    return tuple(aliases)


@lru_cache(maxsize=1)
def load_rag_documents() -> tuple[dict[str, Any], ...]:
    if not RAG_DATA_DIR.is_dir():
        return ()

    documents: list[dict[str, Any]] = []
    required = {
        "label",
        "doc_id",
        "doc_title",
        "category",
        "access_scope",
        "customer_id",
        "answer",
        "questions",
    }
    for path in sorted(RAG_DATA_DIR.glob("*.json"), key=lambda item: item.name):
        if path.name == PRODUCT_ALIASES_FILE.name:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ValueError(f"Invalid RAG JSON file: {path.name}") from error
        if not isinstance(payload, dict):
            raise ValueError(f"RAG JSON must contain an object: {path.name}")
        missing = required - payload.keys()
        if missing:
            raise ValueError(
                f"RAG JSON {path.name} is missing fields: "
                f"{', '.join(sorted(missing))}"
            )
        if payload["access_scope"] not in {"PUBLIC", "PRIVATE"}:
            raise ValueError(
                f"Invalid access_scope in RAG JSON {path.name}: "
                f"{payload['access_scope']}"
            )
        if not isinstance(payload["questions"], list) or not payload["questions"]:
            raise ValueError(
                f"RAG JSON {path.name} must contain at least one sample question."
            )
        if not isinstance(payload["answer"], str) or not payload["answer"].strip():
            raise ValueError(f"RAG JSON {path.name} must contain a non-empty answer.")
        payload["_source_file"] = path.name
        documents.append(payload)
    return tuple(documents)


INTENT_ANCHORS = {
    "ORDER_STATUS": (
        "Đơn hàng của tôi đang ở đâu, tình trạng giao hàng và mã vận đơn thế nào?",
        "Kiểm tra trạng thái đơn hàng và địa chỉ giao hàng của tôi.",
        "Đơn hàng đã được giao chưa, shipper đang vận chuyển thế nào?",
    ),
    "PRODUCT_INFO": (
        "Sản phẩm này giá bao nhiêu, còn hàng không và có quy cách gì?",
        "Tôi muốn hỏi giá bán và số lượng tồn kho của sản phẩm.",
        "Thông tin sản phẩm, giá tiền và đơn vị tính.",
    ),
    "RETURN_POLICY": (
        "Chính sách đổi trả sản phẩm trong bao nhiêu ngày?",
        "Điều kiện hoàn hàng, hoàn tiền và đổi sản phẩm là gì?",
        "Sản phẩm còn nguyên tem mác và bao bì thì đổi trả được không?",
    ),
    "COMPLAINT": (
        "Tôi muốn khiếu nại vì hàng bị lỗi, hỏng hoặc móp méo.",
        "Đơn hàng giao thiếu hàng hoặc giao trễ, tôi cần được hỗ trợ.",
        "Sản phẩm bị vỡ, rách hoặc gặp sự cố khi nhận hàng.",
    ),
}

_CONCEPTS = {
    "RETURN_POLICY": (
        "doi tra",
        "hoan hang",
        "hoan tien",
        "tra hang",
        "tra lai",
        "tra lai don",
        "tra don lai",
        "gui lai hang",
        "gui lai san pham",
        "khong muon san pham",
        "tra lai san pham",
        "gui lai san pham",
        "khong muon san pham",
        "khong muon hang",
        "tra lai san pham",
        "hoan san pham",
        "quy trinh tra hang",
        "huy mua",
        "khong muon hang",
        "hoan tra",
        "hoan lai",
        "7 ngay",
        "bao nhieu ngay",
        "nguyen tem",
        "bao bi",
        "doi duoc khong",
        "thoi han doi",
        "doi moi",
    ),
    "COMPLAINT_DAMAGE": (
        "thieu hang",
        "khieu nai",
        "su co",
        "doi cai moi",
        "thu hoi",
        "giao tre",
    ),
    "SHIPPING_POLICY": (
        "chinh sach giao",
        "thoi gian giao",
        "mat bao lau",
        "noi thanh",
        "lien tinh",
        "don vi van chuyen",
        "van chuyen",
    ),
    "PAYMENT_POLICY": (
        "phuong thuc thanh toan",
        "tra tien mat",
        "cod",
        "chuyen khoan",
        "vi dien tu",
        "momo",
        "zalopay",
    ),
    "GOLD_PRIVILEGE": (
        "thanh vien",
        "hang gold",
        "uu dai",
        "mien phi van chuyen hai chieu",
        "thu hoi",
    ),
}

_OUT_OF_SCOPE_TERMS = (
    "tra gop",
    "24 thang",
    "vay von",
    "vay tien",
    "the tin dung",
    "tin dung",
    "chung khoan",
    "thoi tiet",
    "ve may bay",
)

_COMPLAINT_TERMS = (
    "mop",
    "vo",
    "hong",
    "loi",
    "rach",
    "thieu hang",
    "khieu nai",
    "su co",
    "giao tre",
    "doi cai moi",
)
_RETURN_TERMS = ("doi tra", "hoan hang", "hoan tien", "doi moi", "doi duoc")
_ORDER_TERMS = (
    "don toi dau",
    "don toi dau r",
    "don toi dau roi",
    "don toi toi dau",
    "don toi toi dau r",
    "don toi toi dau roi",
    "don hang cua toi dau",
    "don cua toi",
    "don hang cua toi",
    "don cua minh",
    "don hang cua minh",
    "dang giao",
    "giao o dau",
    "giao toi dau",
    "giao den dau",
    "tinh trang don",
    "kiem tra don",
    "kiem tra don hang",
    "don hang",
    "ma don",
    "van don",
    "giao hang",
    "shipper",
    "trang thai don",
    "dia chi giao",
)
_PRODUCT_TERMS = (
    "san pham",
    "gia bao nhieu",
    "bao nhieu tien",
    "con hang",
    "ton kho",
    "gia ban",
    "thanh phan",
    "chat lieu",
    "cong dung",
    "cach dung",
    "su dung",
    "bao quan",
    "danh gia",
    "binh luan",
    "mo ta",
    "chi tiet",
    "thong tin chi tiet",
    "dac diem",
    "huong dan",
)


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    without_marks = "".join(
        character
        for character in decomposed
        if unicodedata.category(character) != "Mn"
    )
    return re.sub(r"\s+", " ", without_marks)


def _contains_phrase(normalized_text: str, phrase: str) -> bool:
    return re.search(
        rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", normalized_text
    ) is not None


def is_out_of_scope(query: str) -> bool:
    normalized = _normalize_text(query)
    return any(_contains_phrase(normalized, term) for term in _OUT_OF_SCOPE_TERMS)


def _normalise_vector(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float64).reshape(-1)
    if vector.size == 0 or not np.all(np.isfinite(vector)):
        raise ValueError("An embedding must be a non-empty finite vector.")
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        raise ValueError("An embedding must have a non-zero norm.")
    return vector / norm


def _model_cache_directory() -> Path | None:
    model_path = Path(EMBEDDING_MODEL_NAME).expanduser()
    if not model_path.is_absolute():
        model_path = BASE_DIR / model_path
    if model_path.is_dir():
        return model_path

    cache_root = Path(
        os.getenv("HF_HOME", str(Path.home() / ".cache" / "huggingface"))
    )
    model_cache = cache_root / "hub" / (
        "models--" + EMBEDDING_MODEL_NAME.replace("/", "--")
    )
    snapshots = model_cache / "snapshots"
    if snapshots.is_dir():
        available = sorted(
            (path for path in snapshots.iterdir() if path.is_dir()),
            key=lambda path: path.name,
        )
        for snapshot in reversed(available):
            if (snapshot / "config.json").is_file():
                return snapshot
    return None


@lru_cache(maxsize=1)
def _load_available_sentence_model() -> Any | None:
    if MODEL_MODE == "hybrid_fallback":
        return None
    model_directory = _model_cache_directory()
    if model_directory is None:
        return None
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(str(model_directory), local_files_only=True)
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


def _fallback_embedding(text: str) -> list[float]:
    if EMBEDDING_DIM <= len(_CONCEPTS):
        raise ValueError(
            f"EMBEDDING_DIM must be greater than {len(_CONCEPTS)} for fallback embeddings."
        )

    normalized = _normalize_text(text)
    vector = np.zeros(EMBEDDING_DIM, dtype=np.float64)
    for axis, phrases in enumerate(_CONCEPTS.values()):
        vector[axis] = 7.0 * sum(normalized.count(phrase) for phrase in phrases)

    tokens = re.findall(r"[a-z0-9]+", normalized)
    features = list(tokens)
    features.extend(
        f"{left}_{right}" for left, right in zip(tokens, tokens[1:])
    )
    hash_dimensions = EMBEDDING_DIM - len(_CONCEPTS)
    for feature in features:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, byteorder="big", signed=False)
        index = len(_CONCEPTS) + number % hash_dimensions
        sign = 1.0 if number & (1 << 63) else -1.0
        vector[index] += sign

    return _normalise_vector(vector).tolist()


def embed_text(text: str) -> list[float]:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    model = _load_available_sentence_model()
    if model is not None:
        encoded = model.encode(text, convert_to_numpy=True, normalize_embeddings=False)
        return _normalise_vector(np.asarray(encoded)).tolist()
    return _fallback_embedding(text)


def chunk_product_text(
    text: str, chunk_size: int = 600, overlap: int = 100
) -> list[str]:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap smaller than it.")
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    chunks = []
    start = 0
    while start < len(cleaned):
        end = min(start + chunk_size, len(cleaned))
        if end < len(cleaned):
            boundary = cleaned.rfind(" ", start + chunk_size // 2, end)
            if boundary > start:
                end = boundary
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        start = max(start + 1, end - overlap)
        while start < len(cleaned) and cleaned[start].isspace():
            start += 1
    return chunks


def cosine_similarity(vector_a: list[float], vector_b: list[float]) -> float:
    left = np.asarray(vector_a, dtype=np.float64).reshape(-1)
    right = np.asarray(vector_b, dtype=np.float64).reshape(-1)
    if left.size != right.size:
        raise ValueError(
            f"Vector dimensions differ: {left.size} and {right.size}."
        )
    if left.size == 0:
        raise ValueError("Cosine similarity requires non-empty vectors.")
    left_norm = float(np.linalg.norm(left))
    right_norm = float(np.linalg.norm(right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return float(np.dot(left, right) / (left_norm * right_norm))


def match_rag_documents(
    query: str,
    customer_id: str | None = None,
) -> list[dict[str, Any]]:
    query_vector = embed_text(query)
    matches: list[dict[str, Any]] = []
    for document in load_rag_documents():
        if document["access_scope"] == "PRIVATE":
            if customer_id is not None and document["customer_id"] != customer_id:
                continue
        scores = [
            cosine_similarity(query_vector, embed_text(str(question)))
            for question in document["questions"]
            if isinstance(question, str) and question.strip()
        ]
        score = max(scores, default=0.0)
        if score >= 0.25:
            matches.append({**document, "score": score})
    matches.sort(
        key=lambda item: (-item["score"], item["doc_id"])
    )
    return matches


def retrieve_relevant_chunks(
    query: str,
    customer_id: str,
    top_k: int = RAG_TOP_K,
    min_sim: float = RAG_MIN_SIMILARITY,
) -> list[dict[str, Any]]:
    if top_k <= 0 or is_out_of_scope(query):
        return []

    from backend.database import get_accessible_chunks

    query_vector = embed_text(query)
    rag_documents = load_rag_documents()
    example_scores: dict[str, float] = {}
    for document in rag_documents:
        scores = [
            cosine_similarity(query_vector, embed_text(str(question)))
            for question in document["questions"]
            if isinstance(question, str) and question.strip()
        ]
        example_scores[document["doc_id"]] = max(scores, default=0.0)

    scored_chunks = []
    for chunk in get_accessible_chunks(customer_id):
        try:
            chunk_vector = json.loads(chunk["embedding_json"])
        except (json.JSONDecodeError, TypeError) as error:
            raise ValueError(
                f"Invalid embedding_json for knowledge chunk {chunk['chunk_id']}."
            ) from error
        if not isinstance(chunk_vector, list) or not chunk_vector:
            raise ValueError(
                f"Empty embedding_json for knowledge chunk {chunk['chunk_id']}."
            )
        try:
            score = cosine_similarity(query_vector, chunk_vector)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"Invalid embedding vector for knowledge chunk {chunk['chunk_id']}."
            ) from error
        example_score = example_scores.get(chunk["doc_id"], 0.0)
        if example_score >= 0.25:
            score = max(score, 0.55 + 0.20 * example_score)
        if score < min_sim:
            continue
        scored_chunks.append(
            {
                "chunk_id": chunk["chunk_id"],
                "doc_id": chunk["doc_id"],
                "doc_title": chunk["doc_title"],
                "category": chunk["category"],
                "access_scope": chunk["access_scope"],
                "customer_id": chunk["customer_id"],
                "content": chunk["content"],
                "score": score,
            }
        )
    scored_chunks.sort(key=lambda chunk: (-chunk["score"], chunk["chunk_id"]))
    return scored_chunks[:top_k]


def retrieve_product_chunks(
    query: str,
    product_ids: list[str],
    top_k: int = 8,
    min_sim: float = 0.02,
) -> list[dict[str, Any]]:
    if top_k <= 0 or not product_ids or is_out_of_scope(query):
        return []

    from backend.database import get_product_chunks

    query_vector = embed_text(query)
    scored_chunks = []
    for chunk in get_product_chunks(product_ids):
        try:
            chunk_vector = json.loads(chunk["embedding_json"])
            score = cosine_similarity(query_vector, chunk_vector)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError(
                f"Invalid embedding vector for product chunk "
                f"{chunk['product_chunk_id']}."
            ) from error
        if not isinstance(chunk_vector, list) or not chunk_vector:
            raise ValueError(
                f"Empty embedding_json for product chunk "
                f"{chunk['product_chunk_id']}."
            )
        if score < min_sim:
            continue
        scored_chunks.append(
            {
                "product_chunk_id": chunk["product_chunk_id"],
                "product_id": chunk["product_id"],
                "product_name": chunk["product_name"],
                "source_type": chunk["source_type"],
                "chunk_index": chunk["chunk_index"],
                "content": chunk["content"],
                "score": score,
            }
        )
    scored_chunks.sort(
        key=lambda chunk: (
            -chunk["score"],
            chunk["product_id"],
            chunk["source_type"],
            chunk["chunk_index"],
        )
    )
    return scored_chunks[:top_k]


def classify_intent(query: str) -> dict[str, Any]:
    normalized = _normalize_text(query)
    if is_out_of_scope(query):
        return {
            "intent": "OUT_OF_SCOPE",
            "confidence": 1.0,
            "scores": {},
        }

    json_scores: dict[str, float] = {}
    query_vector = embed_text(query)
    for document in load_rag_documents():
        label = str(document["label"]).upper()
        scores = [
            cosine_similarity(query_vector, embed_text(str(question)))
            for question in document["questions"]
            if isinstance(question, str) and question.strip()
        ]
        document_score = max(scores, default=0.0)
        if label in {"COMPLAINT_DAMAGE", "COMPLAINT_PROCESS"}:
            intent = "COMPLAINT"
        elif label == "PRODUCT_REVIEW":
            intent = "PRODUCT_INFO"
        else:
            intent = "RETURN_POLICY"
        json_scores[intent] = max(json_scores.get(intent, 0.0), document_score)

    if json_scores:
        json_intent = max(json_scores, key=json_scores.get)
        json_confidence = json_scores[json_intent]
        if json_confidence >= 0.25:
            return {
                "intent": json_intent,
                "confidence": json_confidence,
                "scores": json_scores,
            }

    complaint = any(_contains_phrase(normalized, term) for term in _COMPLAINT_TERMS)
    returning = any(_contains_phrase(normalized, term) for term in _RETURN_TERMS)
    if any(
        _contains_phrase(normalized, term)
        for term in (
            "chinh sach doi tra",
            "doi tra hang",
            "dieu kien doi tra",
            "quy dinh doi tra",
        )
    ):
        return {
            "intent": "RETURN_POLICY",
            "confidence": 0.94,
            "scores": {"RETURN_POLICY": 0.94},
        }
    if complaint:
        return {
            "intent": "COMPLAINT",
            "confidence": 0.95,
            "scores": {"COMPLAINT": 0.95},
        }
    if re.search(r"\bdh\d{4}\b", normalized) or re.search(
        r"\btk\d{3}\b", normalized
    ) or any(_contains_phrase(normalized, term) for term in _ORDER_TERMS):
        return {
            "intent": "ORDER_STATUS",
            "confidence": 0.95,
            "scores": {"ORDER_STATUS": 0.95},
        }
    if any(_contains_phrase(normalized, term) for term in _PRODUCT_TERMS):
        return {
            "intent": "PRODUCT_INFO",
            "confidence": 0.92,
            "scores": {"PRODUCT_INFO": 0.92},
        }
    if returning:
        return {
            "intent": "RETURN_POLICY",
            "confidence": 0.94,
            "scores": {"RETURN_POLICY": 0.94},
        }

    query_vector = embed_text(query)
    scores = {
        intent: max(
            cosine_similarity(query_vector, embed_text(anchor))
            for anchor in anchors
        )
        for intent, anchors in INTENT_ANCHORS.items()
    }
    best_intent = max(scores, key=scores.get)
    confidence = scores[best_intent]
    if confidence < STAGE1_CONFIDENCE_THRESHOLD:
        best_intent = "OUT_OF_SCOPE"
    return {
        "intent": best_intent,
        "confidence": confidence,
        "scores": scores,
    }
