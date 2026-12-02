"""Index paper-scoped paragraph records for an Agent, preserving supplied document identities."""
import argparse
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from build import read, write


def publish_files(stage, output, files, lock_name):
    """Treat the last file as the commit marker, with rollback before a replacement is complete."""
    lock = output/lock_name
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise ValueError("publication already locked; inspect unfinished run at " + str(lock)) from exc
    moved, published = [], []
    try:
        for name in files:
            target = output/name
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError("expected a regular output file at " + str(target))
        for name in reversed(files):
            target = output/name
            if target.exists():
                os.replace(target, lock/name)
                moved.append(name)
        for name in files:
            os.replace(stage/name, output/name)
            published.append(name)
    except BaseException:
        for name in reversed(published):
            (output/name).unlink()
        for name in reversed(moved):
            os.replace(lock/name, output/name)
        lock.rmdir()
        raise
    for name in moved:
        (lock/name).unlink()
    lock.rmdir()


def pick_file(root, name):
    hits = sorted(root.rglob(name))
    if len(hits) > 1:
        raise ValueError("ambiguous file name: " + name)
    return hits[0] if hits else None


def paper_records(value):
    if isinstance(value, list):
        return [x for x in value if isinstance(x, dict)]
    if isinstance(value, dict):
        for key in ("papers", "sources", "documents", "articles", "materials", "files"):
            if isinstance(value.get(key), list):
                return paper_records(value[key])
        if value.get("source_id") or value.get("doi"):
            return [value]
    return []


def owner(obj):
    return str(obj.get("source_id") or obj.get("paper_id") or obj.get("doi") or "").strip()


def identity_key(value):
    value = str(value).strip()
    lower = value.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if lower.startswith(prefix):
            return lower[len(prefix):].strip()
    return lower if lower.startswith("10.") and "/" in lower else value


def aliases(obj):
    return {identity_key(obj[k]) for k in ("source_id", "paper_id", "id", "doi") if obj.get(k)}


def paragraph_rows(value, inherited="", local=False, paper_group=False):
    if isinstance(value, list):
        for item in value:
            yield from paragraph_rows(item, inherited, local, paper_group)
    elif isinstance(value, dict):
        source = owner(value) or (str(value.get("id") or "") if paper_group else "") or inherited
        pid = value.get("paragraph_id") or value.get("jats_id") or (value.get("id") if local else None)
        text = value.get("text") or value.get("paragraph_text")
        if isinstance(pid, str) and isinstance(text, str) and text.strip():
            yield {"source_id": source, "paragraph_id": pid, "text": text}
        for key in ("papers", "sources", "articles", "documents", "material", "materials",
                    "sections", "body", "content", "passages", "paragraphs", "records"):
            if isinstance(value.get(key), (dict, list)):
                # Metadata at the root of a combined index belongs to paper 1 only.
                group = key in ("papers", "sources", "articles", "documents", "materials")
                yield from paragraph_rows(value[key], "" if group else source,
                                          key in ("passages", "paragraphs","records"), group)


def get_identity(meta, paper, path):
    local = paper if isinstance(paper, dict) else {}
    if "text" in local or "paragraph_text" in local or "paragraph_id" in local:
        local = {k:v for k,v in local.items() if k != "id"}
    identifiers = aliases(local)
    candidates = []
    for row in meta:
        if identifiers & aliases(row):
            candidates.append(row)
        elif any(Path(str(row.get(k, ""))).name == path.name for k in ("file", "path", "filename", "material_file")):
            candidates.append(row)
    if len(candidates) > 1:
        raise ValueError("multiple manifest records match " + path.name)
    info = dict(candidates[0]) if candidates else {}
    for k in ("source_id", "paper_id", "doi"):
        if info.get(k) and local.get(k) and identity_key(local[k]) not in aliases(info):
            raise ValueError("paper identity conflicts with manifest: " + path.name + " (" + k + ")")
    for k in ("source_id", "paper_id", "doi", "title", "authors", "license"):
        if local.get(k) and not info.get(k):
            info[k] = local[k]
    sid = ""
    if candidates:
        sid = owner(candidates[0]) or str(candidates[0].get("id") or "")
    sid = sid or owner(info) or str(local.get("id") or "")
    return sid, info


def collect(root):
    manifest = pick_file(root, "corpus-manifest.json")
    metadata = paper_records(read(manifest)) if manifest else []
    rows = []
    inventory = {}
    warnings = []
    seen = set()
    def add(row):
        key = (row["source_id"], row["paragraph_id"], row["text"])
        if key not in seen:
            seen.add(key)
            rows.append(dict(row, ref="p" + str(len(rows) + 1)))
    for name in ("primary-material.json", "secondary-material.json"):
        path = pick_file(root, name)
        if not path:
            continue
        paper = read(path)
        sid, record = get_identity(metadata, paper, path)
        parsed = list(paragraph_rows(paper, sid, local=True))
        scoped = {p["source_id"] for p in parsed if p["source_id"]}
        if not sid and len(scoped) == 1:
            sid = scoped.pop()
        duplicate_doi = record.get("doi") and any(
            identity_key(v.get("doi", "")) == identity_key(record["doi"]) for v in inventory.values())
        if not sid or sid in inventory or duplicate_doi:
            raise ValueError("missing or repeated paper identity for " + name + "; inspect manifest and normalize original fields")
        inventory[sid] = dict(record, source_id=sid, input_file=str(path.relative_to(root)),
                              local_file_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        for row in parsed:
            if row["source_id"] and identity_key(row["source_id"]) not in (aliases(record) | {identity_key(sid)}):
                raise ValueError("mixed source IDs in " + name)
            add(dict(row, source_id=sid))
    combined = pick_file(root, "material.json")
    if combined:
        individual_sources = set(inventory)
        original_owners = {}
        for row in rows:
            original_owners.setdefault((row["paragraph_id"], row["text"]), set()).add(row["source_id"])
        payload = read(combined)
        if isinstance(payload, dict):
            # A root DOI/title/author in the aggregate must never leak into unowned rows.
            payload = {k:v for k,v in payload.items() if k not in ("source_id","paper_id","doi")}
        unscoped = 0
        for row in paragraph_rows(payload, local=True):
            sid = row["source_id"]
            if not sid:
                unscoped += 1
                continue
            alias = identity_key(sid)
            mapped = [k for k, v in inventory.items() if alias in aliases(v)]
            if len(mapped) > 1:
                raise ValueError("ambiguous combined paragraph owner: " + sid)
            if len(mapped) == 1:
                sid = mapped[0]
            if sid not in inventory:
                manifest_matches = [v for v in metadata if alias in aliases(v)]
                if len(manifest_matches) > 1:
                    raise ValueError("ambiguous manifest owner: " + sid)
                if (individual_sources or metadata) and not manifest_matches:
                    warnings.append("unmatched source in combined index: " + sid)
                    continue
                info = manifest_matches[0] if len(manifest_matches) == 1 else {}
                sid = owner(info) or str(info.get("id") or sid)
                inventory[sid] = dict(info, source_id=sid, input_file=str(combined.relative_to(root)))
            owners = original_owners.get((row["paragraph_id"], row["text"]), set())
            if owners and sid not in owners:
                warnings.append("combined row conflicts with original paper ownership: " +
                                sid + "/" + row["paragraph_id"] + "; skipped")
                continue
            add(dict(row, source_id=sid))
        if unscoped:
            warnings.append("%d combined rows without an independent paper ID skipped; check coverage against the individual papers" % unscoped)
    for sid in inventory:
        if not any(r["source_id"] == sid for r in rows):
            warnings.append("no paragraphs indexed: " + sid)
    if len({r["source_id"] for r in rows}) < 2:
        warnings.append("fewer than two independently identified papers indexed")
    if not rows:
        raise ValueError("no original paragraph records recognized; inspect raw fields and provide normalized paragraphs.json")
    return rows, {"sources":list(inventory.values()), "warnings":list(dict.fromkeys(warnings))}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input_dir", type=Path)
    p.add_argument("work_dir", type=Path)
    args = p.parse_args()
    try:
        rows, sources = collect(args.input_dir)
        args.work_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.work_dir, prefix=".kg-index-") as temp:
            stage = Path(temp)
            write(stage/"sources.json", sources)
            write(stage/"paragraphs.json", rows)
            publish_files(stage, args.work_dir, ("sources.json", "paragraphs.json"), ".kg-index-lock")
    except (ValueError, TypeError, OSError) as exc:
        p.exit(2, "index error: %s. Inspect the manifest and paper files; manually create "
               "paragraphs.json with source_id, paragraph_id, original text and optional unique ref.\n" % exc)
    print(len(rows), "excerpts;", len(sources["sources"]), "sources;", sources["warnings"])
