# Phase 17 task 103: build_demo_store helpers (clone, SHA pin, licence copy). Offline: clones a local repo.

from __future__ import annotations

import subprocess

import pytest

from tools import build_demo_store as b

BSD = ("Copyright 2011 Pallets\n\nRedistribution and use in source and binary forms, with or without\n"
       "modification, are permitted.\n\n3. Neither the name of the copyright holder nor the names of its\n")


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**__import__("os").environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.x",
                                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.x"}).stdout.strip()


@pytest.fixture()
def origin(tmp_path):
    repo = tmp_path / "origin"
    repo.mkdir()
    _git(repo, "init", "-q")
    shas = []
    for i in range(3):
        (repo / "f.txt").write_text(str(i), encoding="utf-8")
        _git(repo, "add", "f.txt")
        _git(repo, "commit", "-q", "-m", f"c{i}")
        shas.append(_git(repo, "rev-parse", "HEAD"))
    return repo, shas


def test_clone_and_pin_checks_out_the_sha_with_full_history(origin, tmp_path):
    repo, shas = origin
    work = tmp_path / "work" / "clone"
    assert b.clone_and_pin(str(repo), shas[1], work) == 2          # history up to the pinned commit only
    assert _git(work, "rev-parse", "HEAD") == shas[1]


def test_clone_and_pin_rejects_bad_input(origin, tmp_path):
    repo, shas = origin
    with pytest.raises(b.BuildError):
        b.clone_and_pin(str(repo), "abc123", tmp_path / "w1")      # not a full SHA
    with pytest.raises(b.BuildError):
        b.clone_and_pin(str(repo), "0" * 40, tmp_path / "w2")      # SHA absent from the repository
    with pytest.raises(b.BuildError):
        b.clone_and_pin("--upload-pack=x", shas[0], tmp_path / "w3")
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "x").write_text("x", encoding="utf-8")
    with pytest.raises(b.BuildError):
        b.clone_and_pin(str(repo), shas[0], busy)                  # never clobber an existing directory


def test_copy_license_writes_named_copy_and_checks_the_text(tmp_path):
    work, store = tmp_path / "w", tmp_path / "s"
    work.mkdir()
    store.mkdir()
    (work / "LICENSE.txt").write_text(BSD, encoding="utf-8")
    assert b.copy_license(work, store, "itsdangerous", "BSD-3-Clause") == "LICENSE-itsdangerous.txt"
    assert (store / "LICENSE-itsdangerous.txt").read_text(encoding="utf-8") == BSD
    (work / "LICENSE.txt").write_text("proprietary", encoding="utf-8")
    with pytest.raises(b.BuildError):
        b.copy_license(work, store, "itsdangerous", "BSD-3-Clause")
    (work / "LICENSE.txt").unlink()
    with pytest.raises(b.BuildError):
        b.copy_license(work, store, "itsdangerous", "BSD-3-Clause")


def test_model_dir_follows_the_home_style_cache(tmp_path):
    assert b.model_dir_for(tmp_path) == tmp_path / ".cache" / "chroma" / "onnx_models" / "all-MiniLM-L6-v2"
