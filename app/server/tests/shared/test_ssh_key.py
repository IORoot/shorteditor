import os
import stat

import pytest

from collector_server.shared.ssh_key import KeyRefused, describe_key, key_file
from tests.helpers import make_passphrase_ssh_key_pem, make_ssh_key_pem as make_pem


def test_a_key_is_described_by_its_type_and_fingerprint_only():
    info = describe_key(make_pem())
    assert info.key_type == "ssh-ed25519"
    assert info.fingerprint.startswith("SHA256:") and "=" not in info.fingerprint


def test_text_that_is_not_a_private_key_is_refused_without_echoing_it():
    with pytest.raises(KeyRefused) as error:
        describe_key("not a key at all")
    assert "not a key" not in str(error.value)


def test_a_key_with_a_passphrase_is_refused_because_batch_mode_cannot_ask_for_it():
    with pytest.raises(KeyRefused, match="passphrase"):
        describe_key(make_passphrase_ssh_key_pem())


def test_the_temporary_key_file_is_owner_only_while_ssh_uses_it_and_removed_after():
    pem = make_pem()
    with key_file(pem) as path:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        with open(path) as file:
            assert file.read().strip() == pem.strip()
    assert not os.path.exists(path)


def test_the_temporary_key_file_is_removed_even_when_the_run_fails():
    with pytest.raises(RuntimeError):
        with key_file(make_pem()) as path:
            raise RuntimeError("ssh failed")
    assert not os.path.exists(path)
