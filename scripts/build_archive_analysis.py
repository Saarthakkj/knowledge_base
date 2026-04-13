from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer


BOOKMARK_CANDIDATES = (
    "data/bookmark.js",
    "data/bookmarks.js",
    "data/Bookmark.js",
    "data/Bookmarks.js",
)
LIKE_CANDIDATE = "data/like.js"
MANIFEST_CANDIDATE = "data/manifest.js"

TEXT_KEYS = ("fullText", "full_text", "text")
URL_KEYS = ("expandedUrl", "expandedURL", "url")
TIME_KEYS = ("bookmarkedAt", "createdAt", "created_at", "timestamp", "timeStamp")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'-]+")
CUSTOM_STOPWORDS = {
    "account",
    "amp",
    "asked",
    "best",
    "bro",
    "btw",
    "day",
    "days",
    "did",
    "does",
    "don",
    "feel",
    "feels",
    "getting",
    "good",
    "got",
    "going",
    "gt",
    "haha",
    "just",
    "know",
    "learnmore",
    "life",
    "look",
    "looks",
    "lol",
    "lt",
    "love",
    "make",
    "man",
    "need",
    "new",
    "old",
    "people",
    "person",
    "post",
    "posted",
    "posts",
    "really",
    "said",
    "stuff",
    "suspended",
    "thing",
    "things",
    "think",
    "thinking",
    "thought",
    "time",
    "times",
    "today",
    "tweet",
    "tweets",
    "told",
    "use",
    "used",
    "using",
    "view",
    "want",
    "way",
    "work",
    "yeah",
    "year",
    "years",
}


@dataclass
class SavedItem:
    item_id: str
    text: str
    url: str | None
    source_kind: str
    source_file: str
    created_at: str | None
    created_at_mode: str
    domain: str | None
    word_count: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an offline topic map from a Twitter archive.")
    parser.add_argument("--archive", required=True, help="Path to the Twitter archive zip.")
    parser.add_argument("--output", required=True, help="Path to the generated analysis JSON.")
    return parser.parse_args()


def parse_js_assignment(raw_text: str) -> Any:
    cleaned = re.sub(r"^\s*window\.[^=]+=\s*", "", raw_text, flags=re.DOTALL)
    cleaned = cleaned.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1]
    return json.loads(cleaned)


def read_js_payload(archive: zipfile.ZipFile, name: str) -> Any:
    raw = archive.read(name).decode("utf-8", "ignore")
    return parse_js_assignment(raw)


def read_manifest_info(archive: zipfile.ZipFile) -> dict[str, Any]:
    if MANIFEST_CANDIDATE not in archive.namelist():
        return {}
    manifest = read_js_payload(archive, MANIFEST_CANDIDATE)
    return {
        "user_name": manifest.get("userInfo", {}).get("userName"),
        "display_name": manifest.get("userInfo", {}).get("displayName"),
        "account_id": manifest.get("userInfo", {}).get("accountId"),
        "generation_date": manifest.get("archiveInfo", {}).get("generationDate"),
        "size_bytes": manifest.get("archiveInfo", {}).get("sizeBytes"),
    }


def choose_source_file(archive: zipfile.ZipFile) -> tuple[str, str]:
    names = set(archive.namelist())
    for candidate in BOOKMARK_CANDIDATES:
        if candidate in names:
            return candidate, "bookmark"
    if LIKE_CANDIDATE in names:
        return LIKE_CANDIDATE, "like"
    raise FileNotFoundError("No bookmark or like export found in the archive.")


def descend_payload(raw_item: Any) -> dict[str, Any]:
    if isinstance(raw_item, dict):
        if "bookmark" in raw_item and isinstance(raw_item["bookmark"], dict):
            return raw_item["bookmark"]
        if "bookmarks" in raw_item and isinstance(raw_item["bookmarks"], dict):
            return raw_item["bookmarks"]
        if "like" in raw_item and isinstance(raw_item["like"], dict):
            return raw_item["like"]
        if "tweet" in raw_item and isinstance(raw_item["tweet"], dict):
            return raw_item["tweet"]
    return raw_item if isinstance(raw_item, dict) else {}


def extract_first(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def snowflake_to_iso(snowflake_id: str) -> str | None:
    if not snowflake_id.isdigit():
        return None
    twitter_epoch_ms = 1288834974657
    millis = (int(snowflake_id) >> 22) + twitter_epoch_ms
    try:
        dt = datetime.fromtimestamp(millis / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return dt.isoformat()


def normalize_text(text: str) -> str:
    text = re.sub(r"https://t\.co/\S+", " ", text)
    text = re.sub(r"@\w+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def item_domain(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def normalize_item(raw_item: Any, source_file: str, source_kind: str) -> SavedItem | None:
    payload = descend_payload(raw_item)
    item_id = (
        payload.get("tweetId")
        or payload.get("id_str")
        or payload.get("id")
        or payload.get("tweet_id")
    )
    if item_id is None:
        return None
    item_id = str(item_id)

    text = extract_first(payload, TEXT_KEYS)
    if not text:
        return None
    text = normalize_text(text)
    if not text:
        return None

    url = extract_first(payload, URL_KEYS)
    created_at = extract_first(payload, TIME_KEYS)
    created_at_mode = "exact"
    if not created_at:
        created_at = snowflake_to_iso(item_id)
        created_at_mode = "estimated_from_tweet_id" if created_at else "missing"

    return SavedItem(
        item_id=item_id,
        text=text,
        url=url,
        source_kind=source_kind,
        source_file=source_file,
        created_at=created_at,
        created_at_mode=created_at_mode,
        domain=item_domain(url),
        word_count=len(WORD_RE.findall(text)),
    )


def build_items(archive_path: Path) -> tuple[list[SavedItem], dict[str, Any], str, str]:
    with zipfile.ZipFile(archive_path) as archive:
        manifest_info = read_manifest_info(archive)
        source_file, source_kind = choose_source_file(archive)
        payload = read_js_payload(archive, source_file)

    items: list[SavedItem] = []
    seen_ids: set[str] = set()
    for raw_item in payload:
        normalized = normalize_item(raw_item, source_file, source_kind)
        if normalized is None or normalized.item_id in seen_ids:
            continue
        items.append(normalized)
        seen_ids.add(normalized.item_id)
    return items, manifest_info, source_file, source_kind


def infer_cluster_count(item_count: int) -> int:
    if item_count <= 1:
        return 1
    if item_count <= 12:
        return max(2, min(4, item_count))
    return max(6, min(14, round(math.log2(item_count)) - 1))


def top_terms_for_mask(matrix, feature_names: np.ndarray, mask: np.ndarray, limit: int = 6) -> list[str]:
    weights = np.asarray(matrix[mask].mean(axis=0)).ravel()
    if not np.any(weights):
        return []
    order = np.argsort(weights)[::-1]
    terms: list[str] = []
    for index in order:
        term = feature_names[index]
        if len(term) < 3:
            continue
        terms.append(term)
        if len(terms) == limit:
            break
    return terms


def build_timeline(items: list[SavedItem]) -> list[dict[str, Any]]:
    counts: defaultdict[str, int] = defaultdict(int)
    for item in items:
        if not item.created_at:
            continue
        try:
            dt = datetime.fromisoformat(item.created_at.replace("Z", "+00:00"))
        except ValueError:
            continue
        counts[dt.strftime("%Y-%m")] += 1
    return [
        {"bucket": month, "count": counts[month]}
        for month in sorted(counts.keys())
    ]


def build_analysis(items: list[SavedItem], manifest_info: dict[str, Any], source_file: str, archive_path: Path) -> dict[str, Any]:
    if not items:
        raise ValueError("No usable saved items were extracted from the archive.")

    expressive_mask = np.array([item.word_count >= 8 for item in items], dtype=bool)
    if expressive_mask.sum() < 50:
        expressive_mask[:] = True
    expressive_indices = np.where(expressive_mask)[0]
    expressive_items = [items[index] for index in expressive_indices]
    texts = [item.text for item in expressive_items]
    vectorizer = TfidfVectorizer(
        stop_words=sorted(ENGLISH_STOP_WORDS.union(CUSTOM_STOPWORDS)),
        strip_accents="unicode",
        lowercase=True,
        ngram_range=(1, 2),
        min_df=5 if len(expressive_items) >= 5000 else (2 if len(expressive_items) >= 50 else 1),
        max_df=0.22,
        sublinear_tf=True,
    )
    tfidf = vectorizer.fit_transform(texts)
    feature_names = vectorizer.get_feature_names_out()
    nonzero_mask = np.asarray(tfidf.getnnz(axis=1) > 0).ravel()
    clusterable_indices = expressive_indices[nonzero_mask]
    zero_signal_indices = expressive_indices[~nonzero_mask]
    tfidf_clusterable = tfidf[nonzero_mask]
    cluster_count = infer_cluster_count(len(clusterable_indices))
    if cluster_count == 1:
        expressive_labels = np.zeros(len(clusterable_indices), dtype=int)
    else:
        model = KMeans(n_clusters=cluster_count, random_state=42, n_init="auto")
        expressive_labels = model.fit_predict(tfidf_clusterable)

    svd_dims = min(8, max(2, tfidf_clusterable.shape[1] - 1), max(2, len(clusterable_indices) - 1))
    if svd_dims < 2:
        expressive_coords = np.zeros((len(clusterable_indices), 2))
    else:
        reducer = TruncatedSVD(n_components=svd_dims, random_state=42)
        reduced = reducer.fit_transform(tfidf_clusterable)
        expressive_coords = reduced[:, :2]

    labels = np.empty(len(items), dtype=int)
    coords = np.zeros((len(items), 2))
    sparse_indices = np.where(~expressive_mask)[0]
    labels[clusterable_indices] = expressive_labels
    coords[clusterable_indices] = expressive_coords

    sparse_cluster_id: int | None = None
    combined_sparse_indices = np.concatenate([sparse_indices, zero_signal_indices])
    if len(combined_sparse_indices) > 0:
        sparse_cluster_id = cluster_count
        labels[combined_sparse_indices] = sparse_cluster_id

    x_values = coords[:, 0]
    y_values = coords[:, 1]
    expressive_x = expressive_coords[:, 0] if len(expressive_coords) else np.array([0.0])
    expressive_y = expressive_coords[:, 1] if len(expressive_coords) else np.array([0.0])
    x_min, x_max = float(np.min(expressive_x)), float(np.max(expressive_x))
    y_min, y_max = float(np.min(expressive_y)), float(np.max(expressive_y))
    x_span = x_max - x_min or 1.0
    y_span = y_max - y_min or 1.0

    for index in combined_sparse_indices:
        numeric_id = int(items[index].item_id) if items[index].item_id.isdigit() else index
        x_jitter = ((numeric_id % 997) / 997) * 0.45
        y_jitter = (((numeric_id // 997) % 991) / 991) * 0.4
        coords[index, 0] = x_max + (0.15 + x_jitter) * x_span
        coords[index, 1] = y_min - (0.15 + y_jitter) * y_span

    x_values = coords[:, 0]
    y_values = coords[:, 1]
    x_min, x_max = float(np.min(x_values)), float(np.max(x_values))
    y_min, y_max = float(np.min(y_values)), float(np.max(y_values))

    def scale(value: float, low: float, high: float) -> float:
        if math.isclose(low, high):
            return 0.5
        return (value - low) / (high - low)

    cluster_sizes = Counter(labels.tolist())
    clusters: list[dict[str, Any]] = []
    for cluster_id in sorted(cluster_sizes.keys(), key=lambda cid: cluster_sizes[cid], reverse=True):
        mask = labels == cluster_id
        if sparse_cluster_id is not None and cluster_id == sparse_cluster_id:
            terms = ["short reactions", "sparse text", "minimal context"]
            label = "short reactions / sparse text"
        else:
            terms = top_terms_for_mask(tfidf_clusterable, feature_names, expressive_labels == cluster_id)
            label = " / ".join(terms[:3]) if terms else f"cluster {cluster_id + 1}"
        cluster_items = [items[index] for index, label in enumerate(labels) if label == cluster_id]
        representative = sorted(cluster_items, key=lambda item: (-item.word_count, item.item_id))[:3]
        cluster_coords = coords[mask]
        clusters.append(
            {
                "id": int(cluster_id),
                "label": label,
                "top_terms": terms,
                "size": int(cluster_sizes[cluster_id]),
                "center": {
                    "x": round(float(np.mean(cluster_coords[:, 0])), 6),
                    "y": round(float(np.mean(cluster_coords[:, 1])), 6),
                },
                "examples": [
                    {
                        "id": item.item_id,
                        "text": item.text[:280],
                        "url": item.url,
                    }
                    for item in representative
                ],
            }
        )

    domain_counts = Counter(item.domain for item in items if item.domain)
    date_modes = Counter(item.created_at_mode for item in items)
    items_payload: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        items_payload.append(
            {
                "id": item.item_id,
                "text": item.text,
                "url": item.url,
                "domain": item.domain,
                "source_kind": item.source_kind,
                "source_file": item.source_file,
                "created_at": item.created_at,
                "created_at_mode": item.created_at_mode,
                "word_count": item.word_count,
                "cluster_id": int(labels[index]),
                "x": round(scale(float(x_values[index]), x_min, x_max), 6),
                "y": round(scale(float(y_values[index]), y_min, y_max), 6),
            }
        )

    return {
        "metadata": {
            "archive_path": str(archive_path),
            "archive_file": archive_path.name,
            "source_file": source_file,
            "source_kind": items[0].source_kind,
            "source_label": "Bookmarks" if items[0].source_kind == "bookmark" else "Likes fallback",
            "fallback_reason": None if items[0].source_kind == "bookmark" else "This archive did not include a bookmark export file, so the analysis used like.js instead.",
            "user_name": manifest_info.get("user_name"),
            "display_name": manifest_info.get("display_name"),
            "account_id": manifest_info.get("account_id"),
            "generation_date": manifest_info.get("generation_date"),
            "archive_size_bytes": manifest_info.get("size_bytes"),
        },
        "stats": {
            "item_count": len(items),
            "cluster_count": len(clusters),
            "avg_word_count": round(statistics.mean(item.word_count for item in items), 1),
            "question_ratio": round(sum("?" in item.text for item in items) / len(items), 3),
            "link_ratio": round(sum("http" in item.text for item in items) / len(items), 3),
            "date_modes": dict(date_modes),
            "top_domains": [
                {"domain": domain, "count": count}
                for domain, count in domain_counts.most_common(12)
            ],
        },
        "timeline": build_timeline(items),
        "clusters": clusters,
        "items": items_payload,
    }


def main() -> None:
    args = parse_args()
    archive_path = Path(args.archive).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    items, manifest_info, source_file, _ = build_items(archive_path)
    analysis = build_analysis(items, manifest_info, source_file, archive_path)
    output_path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")

    print(f"Wrote analysis for {analysis['stats']['item_count']} items to {output_path}")
    print(f"Source: {analysis['metadata']['source_label']} ({analysis['metadata']['source_file']})")


if __name__ == "__main__":
    main()
