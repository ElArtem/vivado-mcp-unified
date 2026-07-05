"""Installer: idempotent guarded block in Vivado_init.tcl."""

from __future__ import annotations

from vivado_mcp_unified.session import installer


def test_install_uninstall_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("VMCPU_HOME", str(tmp_path / "home"))
    init_tcl = tmp_path / "Vivado_init.tcl"
    init_tcl.write_text("# user stuff\nputs hello\n", encoding="utf-8")

    result = installer.install(init_tcl)
    text = init_tcl.read_text(encoding="utf-8")
    assert installer.MARK_BEGIN in text and installer.MARK_END in text
    assert "# user stuff" in text
    assert (tmp_path / "home" / "tcl" / "vivado_server.tcl").is_file()
    assert result["vivado_init_tcl"] == str(init_tcl)

    # Re-install must not duplicate the block
    installer.install(init_tcl)
    text = init_tcl.read_text(encoding="utf-8")
    assert text.count(installer.MARK_BEGIN) == 1

    # Uninstall restores the original user content
    result = installer.uninstall(init_tcl)
    assert result["removed_init_block"] and result["removed_plugin_dir"]
    text = init_tcl.read_text(encoding="utf-8")
    assert installer.MARK_BEGIN not in text
    assert "# user stuff" in text


def test_install_creates_missing_init(tmp_path, monkeypatch):
    monkeypatch.setenv("VMCPU_HOME", str(tmp_path / "home"))
    init_tcl = tmp_path / "sub" / "Vivado_init.tcl"
    installer.install(init_tcl)
    assert init_tcl.is_file()
    assert installer.MARK_BEGIN in init_tcl.read_text(encoding="utf-8")
