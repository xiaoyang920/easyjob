import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.migrate import new_product_migrations


class ProductMigrationDiscoveryTests(unittest.TestCase):
    def test_repository_versions_are_unique_and_collab_dependencies_are_ordered(self):
        names = new_product_migrations(Path(__file__).resolve().parents[1] / "migrations")
        self.assertIn("072_favorite_cache_outbox.sql", names)
        self.assertLess(names.index("076_article_collaboration.sql"), names.index("077_bind_collab_draft.sql"))
        self.assertLess(names.index("077_bind_collab_draft.sql"), names.index("078_collab_link_access.sql"))
        self.assertLess(names.index("078_collab_link_access.sql"), names.index("079_collab_checkpoints.sql"))
        self.assertLess(names.index("079_collab_checkpoints.sql"), names.index("080_collab_version_retention.sql"))
        self.assertLess(names.index("080_collab_version_retention.sql"), names.index("081_collab_node_lease.sql"))
        self.assertLess(names.index("081_collab_node_lease.sql"), names.index("082_collab_inbox.sql"))
        self.assertLess(names.index("082_collab_inbox.sql"), names.index("083_collab_member_directory.sql"))
        self.assertLess(names.index("083_collab_member_directory.sql"), names.index("084_collab_comments.sql"))

    def test_preserves_legacy_dispatch_and_sorts_new_versions_numerically(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            for name in (
                "027_friends_and_messaging.sql",
                "043_avatar_pendant_slot.sql",
                "052_excel_template_versions.sql",
                "1000_later.sql",
                "053_first.sql",
                "099_middle.sql",
                "notes.sql",
            ):
                (directory / name).touch()

            self.assertEqual(
                new_product_migrations(directory),
                ["053_first.sql", "099_middle.sql", "1000_later.sql"],
            )

    def test_rejects_duplicate_versions_and_invalid_names(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "053_first.sql").touch()
            (directory / "0053_second.sql").touch()
            with self.assertRaisesRegex(RuntimeError, "编号重复"):
                new_product_migrations(directory)

            (directory / "0053_second.sql").unlink()
            (directory / "054-Bad-Name.sql").touch()
            with self.assertRaisesRegex(RuntimeError, "文件名无效"):
                new_product_migrations(directory)
