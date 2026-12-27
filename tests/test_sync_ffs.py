# -*- coding: utf-8 -*-
"""FFS .ffs_batch XML 导入：Differences 方向、版本、过滤、Batch 错误策略、CLI 执行。"""
import os
import time
import json

import config
import sync_cli
import sync_ffs
import sync_tab


def _xml(left, right):
    return """<?xml version="1.0" encoding="utf-8"?>
<FreeFileSync XmlType="BATCH" XmlFormat="23">
  <Compare Variant="TimeAndSize" Symlinks="Follow"/>
  <Synchronize>
    <Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/>
    <DeletionPolicy>Versioning</DeletionPolicy>
    <VersioningFolder Style="TimeStamp-File" MaxAge="7" MaxCount="9" MinCount="3">versions</VersioningFolder>
  </Synchronize>
  <Filter>
    <Include>*.dcm</Include>
    <Exclude>\\cache\\</Exclude>
    <SizeMin Unit="KB">1</SizeMin>
    <SizeMax Unit="MB">2</SizeMax>
    <TimeSpan Type="Days">3</TimeSpan>
  </Filter>
  <FolderPairs>
    <Pair>
      <Left>%s</Left>
      <Right>%s</Right>
    </Pair>
  </FolderPairs>
  <Batch>
    <ErrorDialog>Cancel</ErrorDialog>
    <PostSyncAction>None</PostSyncAction>
  </Batch>
</FreeFileSync>
""" % (left, right)


def test_import_ffs_batch_maps_core_fields(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    path = tmp_path / "job.ffs_batch"
    path.write_text(_xml(left, right), encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    assert job["variant"] == "custom" and job["compare"] == "time_size"
    assert job["symlink_mode"] == "follow"
    assert job["allow_delete"] is True
    assert job["custom_rules"]["left_only"] == "copy_l2r"
    assert job["custom_rules"]["right_only"] == "delete_r"
    assert job["delete_mode"] == "version"
    assert job["version_naming"] == "time_file"
    assert job["version_keep_days"] == 7
    assert job["version_keep_max"] == 9
    assert job["version_keep_min"] == 3
    assert job["cancel_on_error"] is True
    assert job["include_patterns"] == "*.dcm"
    assert job["exclude_patterns"] == "\\cache\\"
    assert job["min_size_kb"] == 1 and job["max_size_kb"] == 2048
    assert job["max_age_days"] == 3


def test_run_sync_file_ffs_batch(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "STATE_DB_FILE", str(tmp_path / "state.db"))
    monkeypatch.setattr(config, "SCHEDULE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(tmp_path / "logs"))
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.dcm").write_bytes(b"A" * 2048)
    (right / "b.dcm").write_bytes(b"B" * 2048)
    old = time.time() - 86400
    os.utime(left / "a.dcm", (old, old))
    os.utime(right / "b.dcm", (old, old))
    path = tmp_path / "job.ffs_batch"
    path.write_text(_xml(left, right), encoding="utf-8")
    rc = sync_cli.run_sync_file(str(path))
    assert rc == config.SCHEDULE_EXIT_OK
    assert (right / "a.dcm").read_bytes() == b"A" * 2048
    assert not (right / "b.dcm").exists()
    assert list((right / "versions").rglob("b*.dcm"))
    payload = json.loads([x for x in capsys.readouterr().out.splitlines()
                          if x.startswith("{")][-1])
    assert payload["copied"] == 1 and payload["deleted"] == 1


def test_import_ffs_changes_directions(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="Content" Symlinks="Exclude"/>
<Synchronize>
  <Changes>
    <Left Create="right" Update="right" Delete="left"/>
    <Right Create="left" Update="left" Delete="right"/>
  </Changes>
  <DeletionPolicy>Versioning</DeletionPolicy>
</Synchronize>
<Filter/>
<FolderPairs><Pair><Left>%s</Left><Right>%s</Right></Pair></FolderPairs>
</FreeFileSync>""" % (left, right)
    path = tmp_path / "two.ffs_gui"
    path.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    assert job["compare"] == "content" and job["custom_use_changes"] is True
    assert job["custom_rules"]["left_only"] == "copy_l2r"
    assert job["custom_rules"]["right_only"] == "copy_r2l"
    assert job["custom_rules"]["left_newer"] == "copy_l2r"
    assert job["custom_rules"]["right_newer"] == "copy_r2l"
    assert job["allow_delete"] is False


def test_export_ffs_batch_round_trip(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    src = tmp_path / "src.ffs_batch"
    src.write_text(_xml(left, right), encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(src))
    out = tmp_path / "out.ffs_batch"
    sync_ffs.export_ffs_batch(job, str(out))
    job2 = sync_ffs.import_ffs_batch(str(out))
    assert job2["custom_rules"] == job["custom_rules"]
    assert job2["allow_delete"] == job["allow_delete"]
    assert job2["compare"] == job["compare"]
    assert job2["version_naming"] == job["version_naming"]
    assert job2["version_keep_days"] == job["version_keep_days"]
    assert job2["version_keep_max"] == job["version_keep_max"]
    assert job2["version_keep_min"] == job["version_keep_min"]
    assert job2["cancel_on_error"] == job["cancel_on_error"]
    assert job2["include_patterns"] == job["include_patterns"]
    assert job2["min_size_kb"] == job["min_size_kb"]


def test_import_export_ffs_remote_paths(tmp_path):
    left = tmp_path / "left"
    left.mkdir()
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="TimeAndSize" Symlinks="Exclude"/>
<Synchronize><Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/></Synchronize>
<FolderPairs><Pair>
  <Left>%s</Left>
  <Right>ftp://u:p%%40ss@127.0.0.1:2121/backup|ssl</Right>
</Pair></FolderPairs>
</FreeFileSync>""" % left
    src = tmp_path / "remote.ffs_batch"
    src.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(src))
    ep = job["pairs"][0]["right"]
    assert ep["kind"] == "ftp" and ep["path"] == "/backup"
    prof = job["profiles"][0]
    assert prof["host"] == "127.0.0.1" and prof["port"] == 2121
    assert prof["user"] == "u" and prof["password"] == "p@ss"  # noqa: S105
    assert prof["tls_mode"] == "explicit"
    assert prof["allow_selfsigned"] is True
    out = tmp_path / "remote-out.ffs_batch"
    sync_ffs.export_ffs_batch(job, str(out), profiles=job["profiles"])
    text = out.read_text(encoding="utf-8")
    assert "ftp://u:p%40ss@127.0.0.1:2121/backup|ssl" in text
    job2 = sync_ffs.import_ffs_batch(str(out))
    assert job2["pairs"][0]["right"]["kind"] == "ftp"
    assert job2["profiles"][0]["tls_mode"] == "explicit"


def test_import_ffs_sftp_keyfile_agent(tmp_path):
    left = tmp_path / "left"
    left.mkdir()
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="TimeAndSize" Symlinks="Exclude"/>
<Synchronize><Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/></Synchronize>
<FolderPairs><Pair><Left>%s</Left>
<Right>sftp://u@127.0.0.1:2222/backup|keyfile=C:\\keys\\id_rsa|agent|zlib|timeout=30</Right>
</Pair></FolderPairs></FreeFileSync>""" % left
    path = tmp_path / "sftp.ffs_batch"
    path.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    ep = job["pairs"][0]["right"]
    assert ep["kind"] == "sftp" and ep["path"] == "/backup"
    prof = job["profiles"][0]
    assert prof["keyfile"] == r"C:\keys\id_rsa"
    assert prof["use_agent"] is True and prof["compress"] is True
    assert prof["timeout"] == 30
    out = tmp_path / "sftp-out.ffs_batch"
    sync_ffs.export_ffs_batch(job, str(out), profiles=job["profiles"])
    text = out.read_text(encoding="utf-8")
    assert "keyfile=C:\\keys\\id_rsa" in text
    assert "|agent" in text and "|zlib" in text
    assert "timeout=30" in text


def test_import_export_pair_compare_override(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="TimeAndSize" Symlinks="Exclude"/>
<Synchronize><Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/></Synchronize>
<FolderPairs><Pair>
  <Left>%s</Left><Right>%s</Right>
  <Compare Variant="Content" Symlinks="Exclude"/>
</Pair></FolderPairs></FreeFileSync>""" % (left, right)
    path = tmp_path / "pair.ffs_batch"
    path.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    assert job["compare"] == "time_size"
    assert job["pairs"][0]["compare"] == "content"
    out = tmp_path / "pair-out.ffs_batch"
    sync_ffs.export_ffs_batch(job, str(out))
    text = out.read_text(encoding="utf-8")
    assert '<Compare Variant="Content"' in text


def test_import_export_pair_synchronize_override(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="TimeAndSize" Symlinks="Exclude"/>
<Synchronize><Differences LeftOnly="right" RightOnly="none" LeftNewer="right" RightNewer="none"/></Synchronize>
<FolderPairs><Pair>
  <Left>%s</Left><Right>%s</Right>
  <Synchronize>
    <Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/>
    <DeletionPolicy>Versioning</DeletionPolicy>
    <VersioningFolder Style="TimeStamp-File" MaxAge="5">pv</VersioningFolder>
  </Synchronize>
</Pair></FolderPairs></FreeFileSync>""" % (left, right)
    path = tmp_path / "pair-sync.ffs_batch"
    path.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    pair = job["pairs"][0]
    assert pair["variant"] == "custom"
    assert pair["custom_rules"]["right_only"] == "delete_r"
    assert pair["allow_delete"] is True
    assert pair["delete_mode"] == "version"
    assert pair["version_naming"] == "time_file"
    assert pair["version_keep_days"] == 5
    out = tmp_path / "pair-sync-out.ffs_batch"
    sync_ffs.export_ffs_batch(job, str(out))
    text = out.read_text(encoding="utf-8")
    assert text.count("<Synchronize>") == 2
    assert "RightOnly=\"right\"" in text


def test_synctab_import_export_ffs_methods(tmp_path, monkeypatch):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    src = tmp_path / "src.ffs_batch"
    src.write_text(_xml(left, right), encoding="utf-8")
    obj = sync_tab.SyncTab.__new__(sync_tab.SyncTab)
    obj._doc = {"active": "", "jobs": []}
    obj._is_busy = lambda: False
    obj._load_job_vars = lambda job: None
    obj._refresh_job_combo = lambda: None
    obj._reset_plan_state = lambda msg: None
    monkeypatch.setattr(config, "save_sync_jobs", lambda doc: True)
    ok, name = obj.import_ffs_job_file(str(src))
    assert ok and obj._doc["active"]
    assert obj._doc["jobs"][0]["name"] == name
    out = tmp_path / "out.ffs_batch"
    ok, msg = obj.export_ffs_job_file(str(out), obj._doc["active"])
    assert ok and msg == str(out) and out.exists()
    assert sync_ffs.import_ffs_batch(str(out))["pairs"][0]["left"]["path"] == str(left)
