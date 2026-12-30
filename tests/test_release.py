import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packaging.version import Version

import scripts.prepare_release as release
from backend.app import builds
from backend.app.native_camera import supports_autonomous_capture
from backend.app.updates import supports_dimming


class ReleasePreparationTests(unittest.TestCase):
    def test_prepares_reviewable_metadata_from_explicit_repository(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "candidate"
            release.prepare("ExampleOwner/meter-addon", output)
            config = (output / "ai_on_the_ha" / "config.yaml").read_text()
            version = (release.ROOT / "VERSION").read_text().strip()
            self.assertIn(f'version: "{version}"', config)
            self.assertIn("ghcr.io/exampleowner/ai-on-the-ha-{arch}", config)
            self.assertIn("amd64", config)
            self.assertIn("aarch64", config)
            self.assertIn("ingress: true", config)
            self.assertIn("ingress_port: 8099", config)
            self.assertNotIn("api_token", config)
            self.assertIn("camera_networks: str?", config)
            # Needed to read which network Home Assistant is connected to.
            self.assertIn("hassio_api: true", config)
            self.assertNotIn("hassio_role", config)
            self.assertNotIn("\nmap:", config)
            self.assertIn(
                "https://github.com/ExampleOwner/meter-addon",
                (output / "repository.yaml").read_text(),
            )
            self.assertIn(
                "not been published or made available", (output / "README.md").read_text()
            )
            changelog = (output / "ai_on_the_ha" / "CHANGELOG.md").read_text()
            self.assertIn(f"## {version}", changelog)
            for name in ("README.md", "logo.png"):
                self.assertGreater((output / "ai_on_the_ha" / name).stat().st_size, 0)
            self.assertTrue((output / "ai_on_the_ha" / "DOCS.md").is_file())
            icon = output / "ai_on_the_ha" / "icon.png"
            self.assertTrue(icon.is_file())
            self.assertEqual(icon.read_bytes(), (release.ROOT / "addon" / "icon.png").read_bytes())
            readme = output / "README.md"
            readme.write_text("project README remains intact\n")
            release.prepare("ExampleOwner/meter-addon", output)
            self.assertEqual(readme.read_text(), "project README remains intact\n")

    def test_version_bump_keeps_prior_changelog_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            (root / "addon").mkdir(parents=True)
            for name in (
                "config.yaml.template",
                "CHANGELOG.md.template",
                "DOCS.md",
                "README.md",
                "icon.png",
            ):
                (root / "addon" / name).write_bytes((release.ROOT / "addon" / name).read_bytes())
            (root / "VERSION").write_text("1.2.0\n")
            output = Path(temporary) / "candidate"
            with patch.object(release, "ROOT", root):
                release.prepare("owner/name", output)
                changelog_path = output / "ai_on_the_ha" / "CHANGELOG.md"
                changelog_path.write_text(
                    "# Changelog\n\n## 1.1.0\n\n- Earlier user-facing change.\n"
                )
                (root / "VERSION").write_text("1.2.1\n")
                release.prepare("owner/name", output)
            changelog = changelog_path.read_text()
            self.assertIn("## 1.2.1", changelog)
            self.assertIn("## 1.1.0", changelog)
            self.assertIn("Earlier user-facing change.", changelog)

    def test_explicit_default_branch_changelog_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            (root / "addon").mkdir(parents=True)
            for name in (
                "config.yaml.template",
                "CHANGELOG.md.template",
                "DOCS.md",
                "README.md",
                "icon.png",
            ):
                (root / "addon" / name).write_bytes((release.ROOT / "addon" / name).read_bytes())
            (root / "VERSION").write_text("1.2.1\n")
            prior = Path(temporary) / "default-branch-changelog.md"
            prior.write_text("# Changelog\n\n## 1.2.0\n\n- Already released change.\n")
            output = Path(temporary) / "candidate"
            with patch.object(release, "ROOT", root):
                release.prepare("owner/name", output, previous_changelog=prior)
            changelog = (output / "ai_on_the_ha" / "CHANGELOG.md").read_text()
            self.assertIn("## 1.2.1", changelog)
            self.assertIn("## 1.2.0", changelog)
            self.assertIn("Already released change.", changelog)

    def test_only_the_entry_of_the_same_version_is_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            prior = Path(temporary) / "changelog.md"
            version = (release.ROOT / "VERSION").read_text().strip()
            older = (
                f"## {version}-alpha.2\n\n- Second alpha.\n\n"
                f"## {version}-alpha.1\n\n- First alpha.\n"
            )
            prior.write_text(f"# Changelog\n\n## {version}\n\n- Outdated draft.\n\n{older}")
            output = Path(temporary) / "candidate"
            release.prepare("owner/name", output, previous_changelog=prior)
            changelog = (output / "ai_on_the_ha" / "CHANGELOG.md").read_text()
            self.assertEqual(changelog.count(f"## {version}\n"), 1)
            self.assertNotIn("Outdated draft.", changelog)
            self.assertTrue(changelog.endswith(older))

    def test_plain_versions_follow_the_alpha_versions(self):
        ordered = ["0.1.0-alpha.9", "0.1.0-alpha.12", "0.1.0", "0.1.1", "0.1.10", "0.2.0"]
        self.assertEqual(sorted(reversed(ordered), key=Version), ordered)
        for version in ordered:
            self.assertRegex(version, release.VERSION_RE)
        with patch.object(builds, "FIRMWARE_VERSION", "0.1.0"):
            self.assertTrue(builds.newer_than("0.1.0-alpha.7"))
            self.assertFalse(builds.newer_than("0.1.0"))
        self.assertTrue(supports_autonomous_capture("0.1.0"))
        self.assertTrue(supports_dimming("0.1.0"))

    def test_rejects_bad_repository_and_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "candidate"
            for repository in ("", "owner", "owner/name/path", "../name", "https://evil.test/x"):
                with self.subTest(repository=repository), self.assertRaises(ValueError):
                    release.prepare(repository, output)
            with self.assertRaises(ValueError):
                release.prepare("owner/name", output, "not-a-version")


if __name__ == "__main__":
    unittest.main()
