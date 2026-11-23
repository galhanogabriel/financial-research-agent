"""S3 WS2: the sealing backend (ADR-0010). Offline; keys are generated in tmp_path."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "evals" / "pilot" / "s3"))

import seal  # noqa: E402

PAYLOAD = b'{"synthetic": "payload", "value": 123456789}'


@pytest.fixture
def backend(tmp_path):
    return seal.load_backend(seal.write_new_key(tmp_path / "test.key"))


def test_round_trip(backend):
    token = backend.seal(PAYLOAD)
    assert PAYLOAD not in token
    assert backend.unseal(token) == PAYLOAD


def test_each_seal_is_different_but_unseals_the_same(backend):
    first, second = backend.seal(PAYLOAD), backend.seal(PAYLOAD)
    assert first != second  # random IV per token
    assert backend.unseal(first) == backend.unseal(second) == PAYLOAD


def test_wrong_key_fails_authentication(backend, tmp_path):
    other = seal.load_backend(seal.write_new_key(tmp_path / "other.key"))
    with pytest.raises(seal.SealError, match="failed authentication"):
        other.unseal(backend.seal(PAYLOAD))


@pytest.mark.parametrize("position", [10, 40, -5])
def test_a_flipped_byte_fails_authentication(backend, position):
    token = bytearray(backend.seal(PAYLOAD))
    token[position] ^= 0x01
    with pytest.raises(seal.SealError, match="failed authentication"):
        backend.unseal(bytes(token))


def test_the_error_carries_no_library_context(backend, tmp_path):
    other = seal.load_backend(seal.write_new_key(tmp_path / "other.key"))
    with pytest.raises(seal.SealError) as info:
        other.unseal(backend.seal(PAYLOAD))
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_backend_id_and_protocol(backend):
    assert backend.backend_id == "fernet-v1"
    assert isinstance(backend, seal.SealBackend)
    assert "key" not in repr(backend).lower().replace("backend_id", "")


def test_invalid_key_material_is_refused(tmp_path):
    bad = tmp_path / "bad.key"
    bad.write_bytes(b"not-a-fernet-key\n")
    with pytest.raises(seal.SealError, match="valid Fernet key"):
        seal.load_backend(bad)


def test_a_key_path_inside_the_repository_is_refused_and_nothing_is_written():
    inside = seal.PROJECT_ROOT / "evals" / "pilot" / "s3" / "never-created.key"
    with pytest.raises(seal.SealError, match="inside the repository"):
        seal.write_new_key(inside)
    with pytest.raises(seal.SealError, match="inside the repository"):
        seal.load_backend(inside)
    assert not inside.exists()


def test_a_dotdot_path_into_the_repository_is_refused():
    root = seal.PROJECT_ROOT
    sneaky = root.parent / "outside" / ".." / root.name / "evals" / ".." / "x.key"
    with pytest.raises(seal.SealError, match="inside the repository"):
        seal.check_key_path(sneaky)


def test_an_existing_key_file_is_not_overwritten(tmp_path):
    path = seal.write_new_key(tmp_path / "k.key")
    original = path.read_bytes()
    with pytest.raises(seal.SealError, match="overwrite"):
        seal.write_new_key(path)
    assert path.read_bytes() == original


def test_missing_key_file_is_refused(tmp_path):
    with pytest.raises(seal.SealError, match="not found"):
        seal.load_backend(tmp_path / "absent.key")


def test_missing_cryptography_refuses_with_no_fallback(monkeypatch, tmp_path):
    key = seal.generate_key()
    monkeypatch.setattr(seal, "_Fernet", None)
    with pytest.raises(seal.SealError, match="no fallback"):
        seal.FernetBackend(key)
    with pytest.raises(seal.SealError, match="no fallback"):
        seal.generate_key()


def test_sha256_hex():
    assert seal.sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
