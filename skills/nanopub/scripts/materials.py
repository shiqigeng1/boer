"""Stage original evidence-bearing text or bounded context windows for a portable result."""
import shutil
from pathlib import Path

from replay import decoded, sha


def windows(text, refs):
    intervals = sorted((max(0, r["start"] - 240), min(len(text), r["end"] + 240)) for r in refs)
    merged = []
    for left, right in intervals:
        if merged and left <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])
    return merged


def stage_sources(bound, draft_dir, directory, mode):
    directory.mkdir()
    shutil.copyfile(Path(__file__).with_name("replay.py"), directory / "replay.py")
    delivered, records = [], []
    for source in bound["sources"]:
        refs = [{**ref, "claim_id": claim["id"], "statement": claim["statement"]}
                for claim in bound["claims"] for ref in claim["evidence"] if ref["source_id"] == source["id"]]
        if not refs:
            continue
        raw = (draft_dir / source["text_file"]).read_bytes()
        original = sha(raw)
        text = decoded(raw)
        if any(r["text_sha256"] != original or text[r["start"]:r["end"]] != r["quote"] for r in refs):
            raise ValueError(f"Source changed since binding: {source['id']}")
        full = mode == "full" or (mode == "auto" and len(raw) <= 16_384)
        intervals = [[0, len(text)]] if full else windows(text, refs)
        segments = []
        for i, (start, end) in enumerate(intervals, 1):
            filename = f"source-{len(records)+1:03d}-part-{i:03d}.txt"
            data = raw if full else text[start:end].encode("utf-8")
            (directory / filename).write_bytes(data)
            segments.append({"file": filename, "start": start, "end": end, "sha256": sha(data)})
            for ref in refs:
                if start <= ref["start"] and ref["end"] <= end:
                    ref["segment"] = filename
        metadata = {k: source[k] for k in ("id", "uri", "doi", "version", "title", "authors", "year") if k in source}
        records.append({"source_id": source["id"], "article": metadata, "raw_bytes": len(raw),
                        "raw_sha256": original, "mode": "full-text" if full else "context-windows",
                        "segments": segments, "evidence": refs})
        relocated = {k: v for k, v in source.items() if k != "text_file"}
        if full:
            relocated["text_file"] = f"{directory.name}/{segments[0]['file']}"
        else:
            relocated["source_index"] = f"{directory.name}/source-index.json"
        relocated["identity_check"] = bound.get("source_checks", {}).get(source["id"])
        delivered.append(relocated)
    return delivered, {"case_id": bound["case_id"], "sources": records,
                       "coordinates": "Zero-based Unicode character offsets, exclusive end; decode UTF-8-SIG and normalize CRLF/CR to LF. Source SHA-256 covers the original working text bytes.",
                       "scope": "Full-text entries contain the entire supplied working text. Context-window entries contain normalized excerpts and a recorded original digest; offline replay verifies only the included segments. PDF or scan identity requires checking the original publication.",
                       "replay": "python replay.py; add --rdf to execute the delivered SELECT queries with RDFLib 7.x."}
