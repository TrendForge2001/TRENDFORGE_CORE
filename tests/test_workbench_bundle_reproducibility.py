"""Exact shipped content parity without depending on zlib output bytes."""

from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from scripts.build_workbench_bundle import same_assets


def test_compression_changes_do_not_change_shipped_assets(tmp_path):
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    for path, method in ((first, ZIP_STORED), (second, ZIP_DEFLATED)):
        with ZipFile(path, "w", compression=method) as archive:
            archive.writestr(
                "scanner/index.html", "<p>" + "Asset parity " * 200 + "</p>"
            )
    assert first.read_bytes() != second.read_bytes()
    assert same_assets(first, second)
    with ZipFile(second, "w") as archive:
        archive.writestr("scanner/index.html", "Changed payload")
    assert not same_assets(first, second)


def test_missing_or_extra_assets_fail_parity(tmp_path):
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    with ZipFile(first, "w") as archive:
        archive.writestr("scanner/index.html", "original")
    with ZipFile(second, "w") as archive:
        archive.writestr("scanner/index.html", "original")
        archive.writestr("unexpected.js", "new")
    assert not same_assets(first, second)
