import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.migrate import new_product_migrations


class ProductMigrationDiscoveryTests(unittest.TestCase):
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
