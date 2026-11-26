"""system_info: disk, xotira, jarayonlar, GPU."""

from types import SimpleNamespace

import pytest

from elnazariy.tools import sysinfo
from elnazariy.tools.registry import ToolContext

GB = 1024**3


@pytest.fixture
def ctx(settings, tmp_path):
    async def approve(name, summary):
        return True

    return ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=approve, emit=None)


def test_disk_reports_gb_for_each_drive(ctx, monkeypatch):
    monkeypatch.setattr(sysinfo.psutil, "disk_partitions",
                        lambda all=False: [SimpleNamespace(mountpoint="C:\\"), SimpleNamespace(mountpoint="D:\\")])
    usage = {"C:\\": SimpleNamespace(total=205 * GB, free=int(5.2 * GB), percent=97.0),
             "D:\\": SimpleNamespace(total=500 * GB, free=300 * GB, percent=40.0)}
    monkeypatch.setattr(sysinfo.psutil, "disk_usage", lambda p: usage[p])
    res = sysinfo.system_info(ctx, "disk")
    assert res.ok
    assert "C: 5.2 / 205 GB boʻsh (97% band)" in res.output
    assert "D: 300.0 / 500 GB boʻsh (40% band)" in res.output


def test_memory_section(ctx, monkeypatch):
    monkeypatch.setattr(sysinfo.psutil, "virtual_memory",
                        lambda: SimpleNamespace(total=16 * GB, used=10 * GB, available=6 * GB))
    res = sysinfo.system_info(ctx, "xotira")
    assert res.ok
    assert "16.0 GB" in res.output and "10.0 GB" in res.output and "6.0 GB" in res.output


def test_gpu_falls_back_without_nvidia_smi(ctx, monkeypatch):
    monkeypatch.setattr(sysinfo, "_nvidia_smi", lambda: None)
    monkeypatch.setattr(sysinfo, "_wmi_gpu", lambda: "Intel UHD (2.0 GB)")
    res = sysinfo.system_info(ctx, "gpu")
    assert res.ok and "Intel UHD" in res.output


def test_gpu_uses_nvidia_smi(ctx, monkeypatch):
    monkeypatch.setattr(sysinfo, "_nvidia_smi", lambda: "NVIDIA RTX 2050, 100 MiB, 4096 MiB, 5 %")
    res = sysinfo.system_info(ctx, "gpu")
    assert "RTX 2050" in res.output


def test_unknown_section_lists_options(ctx):
    res = sysinfo.system_info(ctx, "boshqa")
    assert not res.ok
    for name in ("disk", "xotira", "jarayonlar", "gpu", "hammasi"):
        assert name in res.output


def test_real_call_smoke(ctx):
    res = sysinfo.system_info(ctx, "hammasi")
    assert res.ok and "GB" in res.output


def test_window_titles_keep_cyrillic(ctx, monkeypatch):
    monkeypatch.setattr(sysinfo, "_run", lambda args: "123\tБрауzер — Эдж\n456\tWord")
    assert sysinfo._window_titles() == {123: "Брауzер — Эдж", 456: "Word"}


def test_powershell_forced_utf8(monkeypatch):
    seen = []
    monkeypatch.setattr(sysinfo, "_run", lambda args: seen.append(args[-1]))
    sysinfo._window_titles()
    sysinfo._wmi_gpu()
    assert all(c.startswith(sysinfo.UTF8_PS) for c in seen) and len(seen) == 2


def test_hammasi_survives_failing_section(ctx, monkeypatch):
    def boom():
        raise RuntimeError("x")

    monkeypatch.setitem(sysinfo._PARTS, "gpu", boom)
    res = sysinfo.system_info(ctx, "hammasi")
    assert res.ok and "GB" in res.output and "gpu" in res.output
