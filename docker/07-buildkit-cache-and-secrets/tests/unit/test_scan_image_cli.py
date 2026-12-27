"""scan_image.py as a program, on a saved-image tar built here: config blobs, plain and gzip layers, and other files.

Author: Animesh Kumar Dubey
"""

import gzip
import io
import runpy
import sys
import tarfile
from pathlib import Path

import pytest

LESSON = Path(__file__).resolve().parents[2]
SCRIPT = LESSON / "scan_image.py"
TOKEN = "tok-3f9a"


def tar_bytes(files: dict[str, bytes], with_dir: bool = False) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        if with_dir:
            info = tarfile.TarInfo("etc")
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def saved_image(tmp_path, blobs: dict[str, bytes]) -> Path:
    path = tmp_path / "image.tar"
    path.write_bytes(tar_bytes(blobs, with_dir=True))
    return path


def run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *map(str, argv)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    return done.value.code


def test_finds_the_token_in_config_and_in_a_deleted_file(tmp_path, monkeypatch, capsys):
    image = saved_image(tmp_path, {
        "blobs/sha256/config": f'{{"history":[{{"created_by":"RUN echo {TOKEN}"}}]}}'.encode(),
        "blobs/sha256/layer1": tar_bytes({"etc/token": TOKEN.encode(), "etc/other": b"x"}, with_dir=True),
        "blobs/sha256/layer2": gzip.compress(tar_bytes({"etc/.wh.token": b""})),
        "blobs/sha256/layer3": gzip.compress(tar_bytes({"app/secret.txt": f"key={TOKEN}".encode()})),
    })
    assert run(monkeypatch, image, TOKEN) == 1
    assert capsys.readouterr().out.splitlines() == [
        "blob blobs/sha256/config",
        "layer blobs/sha256/layer1:etc/token",
        "layer blobs/sha256/layer3:app/secret.txt",
        "3 place(s)"]


def test_a_clean_image_exits_zero(tmp_path, monkeypatch, capsys):
    image = saved_image(tmp_path, {"index.json": b'{"manifests":[]}',
                                   "blobs/sha256/layer": tar_bytes({"app/main": b"binary"})})
    assert run(monkeypatch, image, TOKEN) == 0
    assert capsys.readouterr().out == "0 place(s)\n"


def test_gzip_data_that_is_not_a_tar_is_scanned_as_a_blob(tmp_path, monkeypatch, capsys):
    image = saved_image(tmp_path, {"blobs/sha256/odd": gzip.compress(b"not a tar at all " * 40)})
    assert run(monkeypatch, image, TOKEN) == 0
    image = saved_image(tmp_path, {"blobs/sha256/odd": gzip.compress(f"not a tar, but {TOKEN}".encode() * 40)})
    assert run(monkeypatch, image, TOKEN) == 1, "the unpacked bytes are searched, not the compressed ones"


def test_a_token_that_json_escapes_is_found_in_the_config(tmp_path, monkeypatch, capsys):
    # Docker writes JSON with & < > as \u0026 \u003c \u003e, so the raw token is not in the bytes.
    config = b'{"config":{"Env":["INDEX_TOKEN=a\\u0026b\\u003cc\\"d"]},"history":[]}'
    image = saved_image(tmp_path, {"blobs/sha256/config": config})
    assert run(monkeypatch, image, 'a&b<c"d') == 1
    assert capsys.readouterr().out.splitlines() == ["blob blobs/sha256/config", "1 place(s)"]


def test_a_layer_it_cannot_unpack_is_an_error_not_a_clean_result(tmp_path, monkeypatch, capsys):
    zstd = b"\x28\xb5\x2f\xfd" + b"\x00" * 40  # the zstd magic number: BuildKit can write such layers
    image = saved_image(tmp_path, {"blobs/sha256/layer": zstd})
    assert run(monkeypatch, image, TOKEN) == 2
    out = capsys.readouterr()
    assert out.out == "" and "blobs/sha256/layer: zstd layer" in out.err
