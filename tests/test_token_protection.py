"""The client-token file stays owner-only and rotates without leaving copies."""

import os
import stat
import subprocess

import pytest

from daemon import auth, win_acl


def test_ensure_token_protects_the_file_and_its_folder():
    token = auth.ensure_token()
    path = auth.token_path()
    assert len(token) >= 43
    assert win_acl.is_protected(path.parent)
    assert win_acl.is_protected(path)
    if os.name == "nt":
        assert "BA" not in win_acl._dacl_sddl(path)
        assert "BU" not in win_acl._dacl_sddl(path)
    else:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


@pytest.mark.skipif(os.name != "nt", reason="NTFS ACL check runs only on Windows")
def test_ensure_token_tightens_a_token_file_another_principal_can_read():
    path = auth.token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = "x" * 43
    path.write_text(token + "\n", encoding="ascii")
    result = subprocess.run(
        ["icacls", str(path), "/grant", "*S-1-5-32-545:R"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not win_acl.is_protected(path)
    assert auth.ensure_token() == token
    assert win_acl.is_protected(path)
    assert "BU" not in win_acl._dacl_sddl(path)


@pytest.mark.skipif(os.name != "nt", reason="SDDL alias check runs only on Windows")
def test_user_only_acl_accepts_the_builtin_administrator_alias():
    admin_sid = "S-1-5-21-1-2-3-500"
    sddl = "D:PAI(A;OICI;FA;;;LA)(A;OICI;FA;;;SY)"
    assert win_acl._sddl_is_user_only(sddl, admin_sid)
    assert not win_acl._sddl_is_user_only(sddl, "S-1-5-21-1-2-3-1001")
    assert not win_acl._sddl_is_user_only("D:PAI(A;OICI;FA;;;SY)", admin_sid)
    other = "D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)(A;OICI;FA;;;SY)"
    assert win_acl._sddl_is_user_only(other, "S-1-5-21-1-2-3-1001")
    assert not win_acl._sddl_is_user_only(other, admin_sid)


def test_rotate_token_replaces_the_value_and_refuses_the_old_proof():
    old = auth.ensure_token()
    proof = auth.sign("request", 8765, "instance", "a" * 64, "GET", "/health")
    auth.rotate_token()
    new = auth.ensure_token()
    assert new != old and len(new) >= 43
    assert not auth.proof_matches(proof, "request", 8765, "instance", "a" * 64, "GET", "/health")
    assert win_acl.is_protected(auth.token_path())
    assert list(auth.token_path().parent.glob(".client-token-*")) == []


def test_auth_cli_rotate_changes_the_token():
    old = auth.ensure_token()
    assert auth.main(["--rotate"]) == 0
    assert auth.ensure_token() != old
    assert auth.main(["unexpected"]) == 2
