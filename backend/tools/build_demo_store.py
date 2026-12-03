# backend/tools/build_demo_store.py - build the pre-ingested Demo_Store for the hosted demo (Requirement 104)
#
# Run from backend/:
#   python -m tools.build_demo_store --repo-url https://github.com/pallets/itsdangerous.git \
#       --sha 672971d66a2ef9f85151e53283113f33d642dabd --workdir /app/demo/repos/itsdangerous \
#       --store-dir /app/demo/store --model-cache /app/home
#
# Steps: pre-download the ONNX embedding model, clone with full history, check out the pinned SHA and
# verify HEAD equals it, ingest with the existing pipeline and RepoStore, copy the licence, write the
# Manifest, then re-open the store and run validate_demo. Exit 0 only when everything passed.
#
# Uses no API key and never imports main.py or Settings. The only network traffic is the git clone and
# the one-off model download. The workdir path decides repo_id (sha256 of the resolved path), so the
# image build must always use the same path. Never writes to backend/chroma_data.
#
# --model-cache is a HOME-style directory. The model lands in
#   <model-cache>/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/
# which is exactly where chromadb looks when HOME=<model-cache> (Path.home() on POSIX). Runtime must set
# HOME to the same directory so no download happens.

from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata as md
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_REPO_URL = "https://github.com/pallets/itsdangerous.git"
DEFAULT_SHA = "672971d66a2ef9f85151e53283113f33d642dabd"
DEFAULT_LICENSE_ID = "BSD-3-Clause"
CLONE_TIMEOUT_S = 900
GIT_TIMEOUT_S = 120

_SHA = re.compile(r"^[0-9a-f]{40}$")
_LICENSE_NAMES = ("LICENSE.txt", "LICENSE", "LICENSE.md", "COPYING")


class BuildError(Exception):
    """A build step failed. The message is safe to print (no secrets, no tokens)."""


def _git(args: list[str], cwd: Path | None = None, timeout: int = GIT_TIMEOUT_S) -> str:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        done = subprocess.run(["git", *args], cwd=str(cwd) if cwd else None, env=env, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise BuildError(f"git {args[0]} timed out after {timeout}s")
    except OSError:
        raise BuildError("git is not available")
    if done.returncode != 0:
        raise BuildError(f"git {args[0]} failed (exit {done.returncode})")
    return done.stdout.strip()


def model_dir_for(model_cache: Path) -> Path:
    """Where chromadb reads the model when HOME is *model_cache*."""
    from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2 as Onnx
    return model_cache / ".cache" / "chroma" / "onnx_models" / Onnx.MODEL_NAME


def predownload_model(model_cache: Path | None) -> Path:
    """Force the ONNX model download into *model_cache* (or the default home cache) and return its folder."""
    from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2 as Onnx
    if model_cache is not None:
        # DOWNLOAD_PATH is a class attribute fixed at import from Path.home(); every instance reads it.
        Onnx.DOWNLOAD_PATH = model_dir_for(model_cache)
    Onnx()._download_model_if_not_exists()
    folder = Path(Onnx.DOWNLOAD_PATH) / Onnx.EXTRACTED_FOLDER_NAME
    if not (folder / "model.onnx").is_file() or not (folder / "tokenizer.json").is_file():
        raise BuildError("embedding model files are missing after the download")
    return folder


def clone_and_pin(repo_url: str, sha: str, workdir: Path) -> int:
    """Clone with full history, detach at *sha* and verify HEAD. Returns the commit count reachable from HEAD."""
    if not _SHA.match(sha):
        raise BuildError("--sha must be a full 40-character lowercase SHA")
    if repo_url.startswith("-") or not repo_url.strip():
        raise BuildError("--repo-url is invalid")
    if workdir.exists() and any(workdir.iterdir()):
        raise BuildError("--workdir exists and is not empty")
    workdir.parent.mkdir(parents=True, exist_ok=True)
    _git(["clone", "--quiet", "--", repo_url, str(workdir)], timeout=CLONE_TIMEOUT_S)
    if _git(["rev-parse", "--is-shallow-repository"], cwd=workdir) == "true":
        raise BuildError("the clone is shallow; full history is required")
    _git(["checkout", "--quiet", "--detach", sha], cwd=workdir)
    head = _git(["rev-parse", "HEAD"], cwd=workdir)
    if head != sha:
        raise BuildError("HEAD does not equal the pinned SHA")
    return int(_git(["rev-list", "--count", "HEAD"], cwd=workdir))


def copy_license(workdir: Path, store_dir: Path, name: str, license_id: str) -> str:
    """Copy the repository licence into the store as LICENSE-<name>.txt and return that file name."""
    source = next((workdir / n for n in _LICENSE_NAMES if (workdir / n).is_file()), None)
    if source is None:
        raise BuildError("no licence file found in the repository")
    text = source.read_text(encoding="utf-8", errors="replace")
    if license_id == "BSD-3-Clause" and not ("Redistribution and use in source and binary forms" in text
                                              and "Neither the name" in text):
        raise BuildError("the licence file does not look like BSD-3-Clause")
    target = f"LICENSE-{name}.txt"
    (store_dir / target).write_text(text, encoding="utf-8")
    return target


def build(repo_url: str, sha: str, workdir: Path, store_dir: Path, model_cache: Path | None,
          license_id: str = DEFAULT_LICENSE_ID) -> dict:
    import chromadb
    from demo.config import _forbidden_store, validate_demo, write_manifest
    from ingestion.pipeline import get_embedding_function, ingest_repository
    from ingestion.repos import RepoStore
    from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2 as Onnx

    store_dir = store_dir.resolve()
    workdir = workdir.resolve()
    if _forbidden_store(store_dir, dict(os.environ)):
        raise BuildError("--store-dir must not be the local chroma_data store")
    if store_dir.exists() and any(store_dir.iterdir()):
        raise BuildError("--store-dir exists and is not empty")

    print("step 1/5: embedding model", flush=True)
    predownload_model(model_cache)

    print("step 2/5: clone and pin", flush=True)
    expected_commits = clone_and_pin(repo_url, sha, workdir)

    print("step 3/5: ingest", flush=True)
    store_dir.mkdir(parents=True, exist_ok=True)
    store = RepoStore(chromadb.PersistentClient(path=str(store_dir)), get_embedding_function())
    info, collection = store.register(workdir)
    chunks = store.chunks(info.repo_id)
    result = ingest_repository(str(workdir), collection, chunks)
    if result.errors:
        raise BuildError(f"ingestion reported {len(result.errors)} error(s); the store would be incomplete")
    commit_count, chunk_count = collection.count(), chunks.count()
    if commit_count != expected_commits:
        raise BuildError(f"stored {commit_count} commits but the repository has {expected_commits}")

    print("step 4/5: licence and manifest", flush=True)
    license_file = copy_license(workdir, store_dir, info.name, license_id)
    manifest_path = store_dir / "manifest.json"
    manifest = write_manifest(
        manifest_path, repo_url=repo_url, sha=sha, license=license_id, commit_count=commit_count,
        chunk_count=chunk_count, repo_id=info.repo_id, embedding_model=Onnx.MODEL_NAME,
        extra={"name": info.name, "license_file": license_file,
               "embedding_model_sha256": Onnx._MODEL_SHA256,
               "chromadb_version": md.version("chromadb"), "onnxruntime_version": md.version("onnxruntime"),
               "built_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})

    print("step 5/5: validate", flush=True)
    del store, collection, chunks
    reopened = RepoStore(chromadb.PersistentClient(path=str(store_dir)), get_embedding_function())
    status = validate_demo(reopened, dict(os.environ, DEMO_STORE_DIR=str(store_dir)))
    if not status.ready:
        raise BuildError(f"validation failed: {status.reason}")
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build the GitKin hosted-demo store (no API key, no inference).")
    p.add_argument("--repo-url", default=DEFAULT_REPO_URL)
    p.add_argument("--sha", default=DEFAULT_SHA)
    p.add_argument("--workdir", required=True, type=Path, help="clone path; decides repo_id, keep it fixed")
    p.add_argument("--store-dir", required=True, type=Path)
    p.add_argument("--model-cache", type=Path, default=None,
                   help="HOME-style dir that receives the ONNX model (runtime sets HOME to it)")
    p.add_argument("--license-id", default=DEFAULT_LICENSE_ID, help="SPDX id recorded in the manifest")
    args = p.parse_args(argv)
    started = time.monotonic()
    try:
        manifest = build(args.repo_url, args.sha, args.workdir, args.store_dir, args.model_cache, args.license_id)
    except BuildError as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"OK repo_id={manifest['repo_id']} commits={manifest['commit_count']} "
          f"chunks={manifest['chunk_count']} seconds={time.monotonic() - started:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
