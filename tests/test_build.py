"""The package script: the header Orca reads is complete and the build is the plugin file itself."""
import os, sys, zipfile
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build  # noqa: E402
import aviator as A  # noqa: E402


def test_header_is_complete_and_matches_the_code():
    m = build.check()
    assert m["name"] == "Aviator" and m["version"] == A.PLUGIN_VERSION
    assert m["dependencies"] == [] and m["author"] and m["description"]


def test_build_writes_the_plugin_file_and_a_zip(tmp_path):
    py, zp = build.build(str(tmp_path))
    assert os.path.basename(py) == "aviator.py"                 # the name is the plugin's key: never versioned
    with open(py, "rb") as f, open(os.path.join(ROOT, "aviator.py"), "rb") as g:
        assert f.read() == g.read()
    with zipfile.ZipFile(zp) as z:
        assert sorted(z.namelist()) == ["LICENSE", "README.md", "aviator.py"]
    assert os.path.basename(zp) == f"aviator-{A.PLUGIN_VERSION}.zip"


def test_check_refuses_a_broken_header(tmp_path):
    bad = tmp_path / "aviator.py"
    bad.write_text('# /// script\n# dependencies = ["numpy"]\n#\n# [tool.orcaslicer.plugin]\n# name = "Aviator"\n'
                   '# description = "x"\n# author = "y"\n# version = "9.9.9"\n# ///\nPLUGIN_VERSION = "9.9.9"\n')
    with pytest.raises(ValueError, match="dependencies"):
        build.check(str(bad))
    bad.write_text("import os\n")
    with pytest.raises(ValueError, match="script"):
        build.check(str(bad))
