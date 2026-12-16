#!/usr/bin/env python3
# encoding: utf-8

"""Unit tests for tckdb_arc.config."""

import os
import tempfile
import unittest
from pathlib import Path

from tckdb_arc._logging import get_logger
from tckdb_arc.config import InputError
from tckdb_arc.config import (
    DEFAULT_API_KEY_ENV,
    DEFAULT_ARTIFACT_KINDS,
    DEFAULT_ARTIFACT_MAX_SIZE_MB,
    DEFAULT_PAYLOAD_DIR,
    DEFAULT_TIMEOUT_SECONDS,
    IMPLEMENTED_ARTIFACT_KINDS,
    TCKDBArtifactConfig,
    TCKDBConfig,
    VALID_ARTIFACT_KINDS,
    resolve_tckdb_api_key,
)
from tckdb_core.config import _read_tckdb_api_key_from_env_file


class TestTCKDBConfig(unittest.TestCase):

    def test_from_dict_returns_none_when_missing(self):
        self.assertIsNone(TCKDBConfig.from_dict(None))
        self.assertIsNone(TCKDBConfig.from_dict({}))

    def test_from_dict_returns_none_when_disabled(self):
        self.assertIsNone(
            TCKDBConfig.from_dict({"enabled": False, "base_url": "http://x"})
        )

    def test_a_boolean_key_must_be_a_real_boolean(self):
        # ``bool("false")`` is true: a quoted ``enabled`` or ``strict`` must be refused, not read as on.
        for key in ("enabled", "upload", "preflight", "strict", "validate_before_upload", "allow_partial_uploads"):
            for value in ("false", "true", "no", "", 0, 1, None):
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(InputError, rf"tckdb\.{key} must be true or false"):
                        TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x", **{key: value}})

    def test_a_quoted_enabled_false_does_not_start_an_upload(self):
        with self.assertRaises(InputError):
            TCKDBConfig.from_dict({"enabled": "false", "base_url": "http://x"})

    def test_real_booleans_are_read_as_written(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True, "base_url": "http://x", "upload": False, "preflight": False, "strict": True,
            "validate_before_upload": False, "allow_partial_uploads": False})
        self.assertEqual((cfg.upload, cfg.preflight, cfg.strict, cfg.validate_before_upload, cfg.allow_partial_uploads),
                         (False, False, True, False, False))

    def test_a_quoted_artifacts_upload_is_refused(self):
        with self.assertRaisesRegex(InputError, r"tckdb\.artifacts\.upload must be true or false"):
            TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x", "artifacts": {"upload": "false"}})

    def test_a_size_that_is_not_a_whole_number_is_refused(self):
        with self.assertRaisesRegex(InputError, r"max_size_mb must be an integer"):
            TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x", "artifacts": {"max_size_mb": 25.5}})
        self.assertEqual(TCKDBConfig.from_dict(
            {"enabled": True, "base_url": "http://x", "artifacts": {"max_size_mb": "25"}}).artifacts.max_size_mb, 25)

    def test_from_dict_requires_base_url_when_enabled(self):
        with self.assertRaises(ValueError):
            TCKDBConfig.from_dict({"enabled": True})

    def test_from_dict_uses_defaults(self):
        cfg = TCKDBConfig.from_dict(
            {"enabled": True, "base_url": "http://localhost:8000/api/v1"}
        )
        self.assertIsNotNone(cfg)
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.api_key_env, DEFAULT_API_KEY_ENV)
        self.assertEqual(cfg.payload_dir, DEFAULT_PAYLOAD_DIR)
        self.assertEqual(cfg.timeout_seconds, DEFAULT_TIMEOUT_SECONDS)
        self.assertTrue(cfg.upload)
        self.assertTrue(cfg.preflight)
        self.assertFalse(cfg.strict)
        self.assertTrue(cfg.validate_before_upload)
        self.assertEqual((cfg.retry_max_attempts, cfg.retry_backoff_seconds), (3, 1.0))

    def test_from_dict_reads_the_retry_settings(self):
        cfg = TCKDBConfig.from_dict(
            {"enabled": True, "base_url": "http://srv/api/v1",
             "retry_max_attempts": 1, "retry_backoff_seconds": 0.25}
        )
        self.assertEqual((cfg.retry_max_attempts, cfg.retry_backoff_seconds), (1, 0.25))

    def test_from_dict_rejects_bad_retry_settings(self):
        base = {"enabled": True, "base_url": "http://srv/api/v1"}
        for bad in ({"retry_max_attempts": 0}, {"retry_max_attempts": 11}, {"retry_max_attempts": 2.5},
                    {"retry_max_attempts": "3"}, {"retry_backoff_seconds": -1},
                    {"retry_backoff_seconds": float("inf")}, {"retry_backoff_seconds": "soon"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                TCKDBConfig.from_dict({**base, **bad})

    def test_from_dict_reads_validate_before_upload(self):
        cfg = TCKDBConfig.from_dict(
            {"enabled": True, "base_url": "http://srv/api/v1", "validate_before_upload": False}
        )
        self.assertFalse(cfg.validate_before_upload)

    def test_from_dict_overrides(self):
        cfg = TCKDBConfig.from_dict(
            {
                "enabled": True,
                "base_url": "http://srv/api/v1",
                "api_key_env": "MY_KEY",
                "payload_dir": "/tmp/payloads",
                "upload": False,
                "preflight": False,
                "strict": True,
                "timeout_seconds": 5,
                "project_label": "proj-A",
            }
        )
        self.assertEqual(cfg.api_key_env, "MY_KEY")
        self.assertEqual(cfg.payload_dir, "/tmp/payloads")
        self.assertFalse(cfg.upload)
        self.assertFalse(cfg.preflight)
        self.assertTrue(cfg.strict)
        self.assertEqual(cfg.timeout_seconds, 5.0)
        self.assertEqual(cfg.project_label, "proj-A")

    def test_allow_partial_uploads_defaults_to_true(self):
        # Phase-1 default-on partial sidecars: a tckdb block that omits
        # allow_partial_uploads still ends up with sidecar generation
        # for failed-TS reactions enabled. Live POST of those sidecars
        # is gated separately inside the adapter.
        cfg = TCKDBConfig.from_dict(
            {"enabled": True, "base_url": "http://localhost:8000/api/v1"}
        )
        self.assertIsNotNone(cfg)
        self.assertTrue(cfg.allow_partial_uploads)

    def test_allow_partial_uploads_can_be_disabled(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://localhost:8000/api/v1",
            "allow_partial_uploads": False,
        })
        self.assertIsNotNone(cfg)
        self.assertFalse(cfg.allow_partial_uploads)

    def test_resolve_api_key_from_env(self):
        cfg = TCKDBConfig(enabled=True, base_url="http://x", api_key_env="X_TEST_KEY")
        with unittest.mock.patch.dict(os.environ, {"X_TEST_KEY": "secret"}, clear=False):
            self.assertEqual(cfg.resolve_api_key(), "secret")

    def test_resolve_api_key_missing(self):
        cfg = TCKDBConfig(enabled=True, base_url="http://x", api_key_env="DOES_NOT_EXIST_X")
        os.environ.pop("DOES_NOT_EXIST_X", None)
        self.assertIsNone(cfg.resolve_api_key())

    def test_artifacts_defaults_when_omitted(self):
        cfg = TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x"})
        self.assertIsNotNone(cfg)
        self.assertTrue(cfg.artifacts.upload)
        self.assertEqual(cfg.artifacts.kinds, DEFAULT_ARTIFACT_KINDS)
        self.assertEqual(cfg.artifacts.max_size_mb, DEFAULT_ARTIFACT_MAX_SIZE_MB)

    def test_artifacts_empty_block_uploads(self):
        cfg = TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x", "artifacts": {}})
        self.assertTrue(cfg.artifacts.upload)

    def test_artifacts_block_that_omits_upload_uploads(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "artifacts": {"kinds": ["output_log", "input"], "max_size_mb": 25},
        })
        self.assertTrue(cfg.artifacts.upload)
        self.assertEqual(cfg.artifacts.kinds, ("output_log", "input"))

    def test_artifacts_explicit_false_turns_upload_off(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "artifacts": {"upload": False},
        })
        self.assertFalse(cfg.artifacts.upload)

    def test_artifacts_default_survives_an_offline_config(self):
        # ``upload: false`` at the top level is the offline switch; it does not touch the artifact default.
        cfg = TCKDBConfig.from_dict({"enabled": True, "base_url": "http://x", "upload": False})
        self.assertFalse(cfg.upload)
        self.assertTrue(cfg.artifacts.upload)

    def test_artifacts_full_block(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "artifacts": {
                "upload": True,
                "kinds": ["output_log", "input"],
                "max_size_mb": 25,
            },
        })
        self.assertTrue(cfg.artifacts.upload)
        self.assertEqual(cfg.artifacts.kinds, ("output_log", "input"))
        self.assertEqual(cfg.artifacts.max_size_mb, 25)

    def test_artifacts_partial_block_uses_defaults(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "artifacts": {"upload": True},
        })
        self.assertTrue(cfg.artifacts.upload)
        self.assertEqual(cfg.artifacts.kinds, DEFAULT_ARTIFACT_KINDS)
        self.assertEqual(cfg.artifacts.max_size_mb, DEFAULT_ARTIFACT_MAX_SIZE_MB)

    def test_artifacts_unknown_kind_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "artifacts": {"kinds": ["output_log", "bogus"]},
            })
        self.assertIn("bogus", str(ctx.exception))

    def test_artifacts_max_size_zero_rejected(self):
        with self.assertRaises(ValueError):
            TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "artifacts": {"max_size_mb": 0},
            })

    def test_artifacts_max_size_negative_rejected(self):
        with self.assertRaises(ValueError):
            TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "artifacts": {"max_size_mb": -5},
            })

    def test_artifacts_kinds_string_normalized_to_tuple(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "artifacts": {"kinds": "output_log"},
        })
        self.assertEqual(cfg.artifacts.kinds, ("output_log",))

    def test_valid_artifact_kinds_matches_server_enum(self):
        # The allowlist is tckdb-schemas' own ArtifactKind enum, not a copy.
        from tckdb_schemas.enums import ArtifactKind

        self.assertEqual(VALID_ARTIFACT_KINDS, frozenset(kind.value for kind in ArtifactKind))
        self.assertIn("hessian", VALID_ARTIFACT_KINDS)


class TestTCKDBArtifactConfig(unittest.TestCase):

    def test_dataclass_defaults(self):
        c = TCKDBArtifactConfig()
        self.assertTrue(c.upload)
        self.assertEqual(c.kinds, DEFAULT_ARTIFACT_KINDS)
        self.assertEqual(c.max_size_mb, DEFAULT_ARTIFACT_MAX_SIZE_MB)


class TestImplementedKinds(unittest.TestCase):
    """Server-accepted vs ARC-implemented kinds split."""

    def test_implemented_is_subset_of_valid(self):
        self.assertTrue(IMPLEMENTED_ARTIFACT_KINDS.issubset(VALID_ARTIFACT_KINDS))

    def test_implemented_kinds_today(self):
        # Pin the current implementation surface so adding a kind is a
        # deliberate, test-failing change.
        self.assertEqual(
            IMPLEMENTED_ARTIFACT_KINDS,
            frozenset({"output_log", "input", "ancillary"}),
        )

    def test_unimplemented_kind_warns_but_does_not_raise(self):
        with self.assertLogs("tckdb_arc", level="WARNING") as cm:
            cfg = TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "artifacts": {"kinds": ["output_log", "checkpoint"]},
            })
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg.artifacts.kinds, ("output_log", "checkpoint"))
        joined = "\n".join(cm.output)
        self.assertIn("checkpoint", joined)
        self.assertIn("doesn't yet produce", joined)

    def test_implemented_only_kinds_no_warning(self):
        # No warning when every requested kind is in IMPLEMENTED.
        # We assert by checking the warning logger was either silent or
        # only emitted unrelated lines (no "doesn't yet produce" phrase).
        logger_name = "tckdb_arc"
        with self.assertLogs(logger_name, level="WARNING") as cm:
            # Force at least one log line so assertLogs doesn't raise:
            get_logger().warning("sentinel")
            TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "artifacts": {"kinds": ["output_log", "input"]},
            })
        joined = "\n".join(cm.output)
        self.assertNotIn("doesn't yet produce", joined)


class TestTCKDBConfigKeyFileFields(unittest.TestCase):
    """from_dict + integration with resolve_api_key()."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_from_dict_parses_file_paths(self):
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "api_key_file": "/etc/tckdb/key",
            "api_key_env_file": "/etc/tckdb/auth.env",
        })
        self.assertEqual(cfg.api_key_file, "/etc/tckdb/key")
        self.assertEqual(cfg.api_key_env_file, "/etc/tckdb/auth.env")

    def test_from_dict_rejects_non_string_paths(self):
        with self.assertRaises(ValueError):
            TCKDBConfig.from_dict({
                "enabled": True,
                "base_url": "http://x",
                "api_key_file": ["/a", "/b"],
            })

    def test_resolve_api_key_uses_api_key_file(self):
        kf = self.tmp / "key.txt"
        kf.write_text("tck_via_cfg\n", encoding="utf-8")
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "api_key_env": "DOES_NOT_EXIST_X_X",
            "api_key_file": str(kf),
        })
        os.environ.pop("DOES_NOT_EXIST_X_X", None)
        self.assertEqual(cfg.resolve_api_key(), "tck_via_cfg")

    def test_resolve_api_key_env_var_overrides_config_file(self):
        kf = self.tmp / "key.txt"
        kf.write_text("from_file\n", encoding="utf-8")
        cfg = TCKDBConfig.from_dict({
            "enabled": True,
            "base_url": "http://x",
            "api_key_env": "X_OVERRIDE_KEY",
            "api_key_file": str(kf),
        })
        with unittest.mock.patch.dict(os.environ, {"X_OVERRIDE_KEY": "from_env"}, clear=False):
            self.assertEqual(cfg.resolve_api_key(), "from_env")

    def test_describe_api_key_sources_terse_default(self):
        cfg = TCKDBConfig(enabled=True, base_url="http://x", api_key_env="X_KEY")
        self.assertEqual(cfg.describe_api_key_sources(), "env var 'X_KEY'")

    def test_describe_api_key_sources_with_files(self):
        cfg = TCKDBConfig(
            enabled=True,
            base_url="http://x",
            api_key_env="X_KEY",
            api_key_file="/etc/tckdb/key",
            api_key_env_file="/etc/tckdb/auth.env",
        )
        desc = cfg.describe_api_key_sources()
        self.assertIn("env var 'X_KEY'", desc)
        self.assertIn("api_key_file=/etc/tckdb/key", desc)
        self.assertIn("api_key_env_file=/etc/tckdb/auth.env", desc)


if __name__ == "__main__":
    unittest.main()
