import base64
import unittest
from unittest.mock import patch
from xml.dom import minidom

from app.hafen.dlc_package import read_package_records
from app.hafen.providers import PyLoadImporter
from app.hafen.pyload_worker import describe_packages


def encoded(value):
    return base64.b64encode(value.encode()).decode("ascii")


class ContainerPackagesTest(unittest.TestCase):
    def test_large_container_preserves_order_metadata_and_repeated_membership(self):
        packages, parsed = [], []
        for index in range(2):
            urls, files = [], []
            for number in range(300):
                url = f"https://example.org/{number}"
                urls.append(url)
                name = encoded(f"Überblick {index + 1} – Teil {number}.pdf")
                size = encoded(str(8192 + number))
                files.append(f"<file><filename>{name}</filename><size>{size}</size></file>")
            # Two independent packages can share both the same name and URLs.
            packages.append("<package>" + "".join(files) + "</package>")
            parsed.append(("Dokumente", urls))
        content = minidom.parseString("<content>" + "".join(packages) + "</content>").documentElement
        records = describe_packages(content, parsed)
        groups = read_package_records({"packages": records}, "Sammlung")
        self.assertEqual([len(group.files) for group in groups], [300, 300])
        self.assertEqual([group.name for group in groups], ["Dokumente", "Dokumente"])
        self.assertEqual(groups[0].files[-1].url, "https://example.org/299")
        self.assertEqual(groups[1].files[-1].name, "Überblick 2 – Teil 299.pdf")
        self.assertEqual(groups[0].files[-1].size, 8491)
        importer = PyLoadImporter("python.exe")
        with patch.object(importer, "packages", return_value=groups) as load:
            self.assertEqual(importer.links("Sammlung.dlc"), parsed[0][1])
            load.assert_called_once_with("Sammlung.dlc")

    def test_missing_fields_and_legacy_results(self):
        origin = "https://example.org/Anleitung%20Teil%201.pdf?token=test"
        groups = read_package_records({"links": [origin, "ftp://example.org/alt"]}, "Alt")
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].name, "Alt")
        self.assertEqual(groups[0].files[0].name, "Anleitung Teil 1.pdf")
        self.assertIsNone(groups[0].files[0].size)
        xml = minidom.parseString("<content><package><file><filename>?</filename><size>MA==</size></file></package></content>")
        records = describe_packages(xml.documentElement, [("", [origin])])
        self.assertEqual(read_package_records({"packages": records}, "Alt"), groups)
