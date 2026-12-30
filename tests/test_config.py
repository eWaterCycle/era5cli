import os
import stat
import sys
from unittest.mock import patch

import pytest
import requests.exceptions as rex

from era5cli import key_management

CFG_FILE = "url: https://www.github.com/\nkey: abc-def\n"


@pytest.fixture(scope="function")
def empty_path_era5(tmp_path_factory):
    return tmp_path_factory.mktemp("usrhome") / ".config" / "era5cli" / "cds_keys.txt"


@pytest.fixture(scope="function")
def valid_path_era5(tmp_path_factory):
    fn = tmp_path_factory.mktemp(".config") / "era5cli" / "cds_keys.txt"
    fn.parent.mkdir(parents=True)
    with open(fn, mode="w", encoding="utf-8") as f:
        f.write(CFG_FILE)
    return fn


@pytest.fixture(scope="function")
def empty_path_cds(tmp_path_factory):
    return tmp_path_factory.mktemp(".config") / "cdsapirc.txt"


@pytest.fixture(scope="function")
def valid_path_cds(tmp_path_factory):
    fn = tmp_path_factory.mktemp(".config") / "cdsapirc.txt"
    with open(fn, mode="w", encoding="utf-8") as f:
        f.write(CFG_FILE)
    return fn


@pytest.fixture(scope="function")
def uid_key_path_cds(tmp_path_factory):
    fn = tmp_path_factory.mktemp(".config") / "cdsapirc.txt"
    with open(fn, mode="w", encoding="utf-8") as f:
        f.write("url: https://www.github.com/\nkey: uid:abc-def\n")
    return fn


@pytest.fixture(scope="function")
def old_url_path_cds(tmp_path_factory):
    fn = tmp_path_factory.mktemp(".config") / "cdsapirc.txt"
    with open(fn, mode="w", encoding="utf-8") as f:
        f.write("url: https://www.github.com/api/v2\nkey: abc-def\n")
    return fn


class TestEra5CliConfig:
    """Test the functionality for writing and loading the config file."""

    def test_set_config(self, empty_path_era5):
        with patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5):
            key_management.write_era5cli_config(url="b", key="abc-def")
            assert key_management.load_era5cli_config() == ("b", "abc-def")

    def test_load_era5cli_config(self, valid_path_era5):
        with patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", valid_path_era5):
            assert key_management.load_era5cli_config() == (
                "https://www.github.com/",
                "abc-def",
            )

    def test_check_era5cli_config(self, valid_path_era5):
        mp1 = patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", valid_path_era5)
        mp2 = patch("era5cli.key_management.attempt_cds_login", return_value=True)
        with mp1, mp2:
            key_management.check_era5cli_config()

    def test_old_config(self, empty_path_era5):
        with patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5):
            key_management.write_era5cli_config(url="b", key="uid:abc-def")
            with pytest.raises(key_management.InvalidLoginError, match="Old config"):
                key_management.load_era5cli_config()

    def test_write_era5cli_config_opens_with_restricted_mode(self, empty_path_era5):
        seen_modes = []
        real_open = os.open

        def tracking_open(path, flags, mode=0o777, *args, **kwargs):
            seen_modes.append(mode)
            return real_open(path, flags, mode, *args, **kwargs)

        with (
            patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5),
            patch("era5cli.key_management.os.open", side_effect=tracking_open),
        ):
            key_management.write_era5cli_config(url="https://example.com", key="secret-key")
            assert seen_modes == [0o600]
            assert key_management.load_era5cli_config() == ("https://example.com", "secret-key")

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits are not enforced on Windows")
    def test_write_era5cli_config_permissions_new_file(self, empty_path_era5):
        with patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5):
            key_management.write_era5cli_config(url="https://example.com", key="secret-key")
            assert stat.S_IMODE(empty_path_era5.stat().st_mode) == 0o600

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits are not enforced on Windows")
    def test_write_era5cli_config_tightens_existing_permissions(self, valid_path_era5):
        os.chmod(valid_path_era5, 0o644)
        assert stat.S_IMODE(valid_path_era5.stat().st_mode) == 0o644
        with patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", valid_path_era5):
            key_management.write_era5cli_config(url="https://example.com", key="new-secret")
            assert stat.S_IMODE(valid_path_era5.stat().st_mode) == 0o600
            assert key_management.load_era5cli_config() == ("https://example.com", "new-secret")

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits are not enforced on Windows")
    def test_set_config_writes_restricted_permissions(self, empty_path_era5):
        with (
            patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5),
            patch("era5cli.key_management.attempt_cds_login", return_value=True),
        ):
            assert key_management.set_config(url="https://example.com", key="secret-key") is True
            assert stat.S_IMODE(empty_path_era5.stat().st_mode) == 0o600
            assert key_management.load_era5cli_config() == ("https://example.com", "secret-key")


class TestConfigCdsrc:
    """Test the cases where a .cdsapirc file exists.

    This leads to three options:
        - File exists, the keys are valid, and user does not want to copy the keys.
        - File exists, the keys are valid, and the users wants to copy the keys.
        - File exists, and the keys are not valid.
    """

    def test_cdsrcfile_user_says_no(self, empty_path_era5, valid_path_cds):
        """.cdsapirc exists. User says no. Should raise InvalidLoginError"""
        mp1 = patch("builtins.input", return_value="N")
        mp2 = patch("era5cli.key_management.attempt_cds_login", return_value=True)
        mp3 = patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5)
        mp4 = patch("era5cli.key_management.CDSAPI_CONFIG_PATH", valid_path_cds)
        mp5 = patch("sys.stdin.isatty", return_value=True)
        with mp1, mp2, mp3, mp4, mp5:
            with pytest.raises(key_management.InvalidLoginError, match="No valid CDS login found"):
                key_management.check_era5cli_config()

    def test_cdsrcfile_user_says_yes(self, empty_path_era5, valid_path_cds):
        """.cdsapirc exists. User says yes. url+key is copied to the era5cli config."""
        mp1 = patch("builtins.input", return_value="Y")
        mp2 = patch("era5cli.key_management.attempt_cds_login", return_value=True)
        mp3 = patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5)
        mp4 = patch("era5cli.key_management.CDSAPI_CONFIG_PATH", valid_path_cds)
        mp5 = patch("sys.stdin.isatty", return_value=True)
        with mp1, mp2, mp3, mp4, mp5:
            key_management.check_era5cli_config()
            with open(empty_path_era5, "r", encoding="utf-8") as f:
                assert f.readlines() == [
                    "url: https://www.github.com/\n",
                    "key: abc-def\n",
                ]

    def test_cdsrcfile_invalid_keys(self, empty_path_era5, valid_path_cds):
        """.cdsapirc exists. url+key is validated, and is bad."""
        mp1 = patch(
            "era5cli.key_management.attempt_cds_login",
            side_effect=key_management.InvalidLoginError,
        )
        mp2 = patch("era5cli.key_management.ERA5CLI_CONFIG_PATH", empty_path_era5)
        mp3 = patch("era5cli.key_management.CDSAPI_CONFIG_PATH", valid_path_cds)
        mp4 = patch("sys.stdin.isatty", return_value=True)
        with mp1, mp2, mp3, mp4:
            with pytest.raises(key_management.InvalidLoginError, match="No valid CDS login found"):
                key_management.check_era5cli_config()


class TestAttemptCdsLogin:
    """Test the keymanagement.attempt_cds_login function.

    attempt_cds_login is monkeypatched elsewhere, these tests ensure it works as
    expected.
    """

    def test_status_fail(self):
        with patch("cdsapi.Client.status", side_effect=rex.ConnectionError):
            with pytest.raises(rex.ConnectionError, match="Failed to connect to CDS"):
                key_management.attempt_cds_login(url="test", key="abc:def")

    def test_connection_fail(self):
        mp1 = patch("cdsapi.Client.status")
        mp2 = patch(
            "cdsapi.Client.retrieve",
            side_effect=Exception("401"),
        )
        with mp1, mp2:
            with pytest.raises(
                key_management.InvalidLoginError,
                match="Authorization with the CDS served failed",
            ):
                key_management.attempt_cds_login(url="https://www.github.com/", key="abc:def")

    def test_retrieve_fail(self):
        mp1 = patch("cdsapi.Client.status")
        mp2 = patch(
            "cdsapi.Client.retrieve",
            side_effect=Exception("There is no data matching your request"),
        )
        with mp1, mp2:
            with pytest.raises(
                key_management.InvalidRequestError,
                match="Something changed in the CDS API",
            ):
                key_management.attempt_cds_login(url="test", key="abc:def")

    def test_all_pass(self):
        mp1 = patch("cdsapi.Client.status")
        mp2 = patch("cdsapi.Client.retrieve")
        with mp1, mp2:
            assert key_management.attempt_cds_login(url="test", key="abc:def") is True


class TestLoadCdsapiConfig:
    """Test key_management.load_cdsapi_config directly."""

    def test_uid_style_key_rejected(self, uid_key_path_cds):
        with patch("era5cli.key_management.CDSAPI_CONFIG_PATH", uid_key_path_cds):
            with pytest.raises(key_management.InvalidLoginError):
                key_management.load_cdsapi_config()

    def test_old_api_url_rejected(self, old_url_path_cds):
        with patch("era5cli.key_management.CDSAPI_CONFIG_PATH", old_url_path_cds):
            with pytest.raises(key_management.InvalidLoginError):
                key_management.load_cdsapi_config()
