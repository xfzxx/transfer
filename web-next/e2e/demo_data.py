# -*- coding: utf-8 -*-
"""生成隔离的演示数据目录（默认 D:\\AI\\99-temp\\shot-data），供 Playwright 冒烟与截图。"""
import json
import os
import random
import shutil
import sys


def build(root=r"D:\AI\99-temp\shot-data", reset=True):
    if os.path.isdir(root) and reset:
        shutil.rmtree(root)
    os.makedirs(root, exist_ok=True)
    left = os.path.join(root, "demo", "pacs-export")
    right = os.path.join(root, "demo", "backup-nas")
    left2 = os.path.join(root, "demo", "ct-raw")
    right2 = os.path.join(root, "demo", "ct-archive")

    def w(path, size, mtime):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            rnd = random.Random(path)
            block = bytes(rnd.randrange(256) for _ in range(4096))
            f.write(block * max(1, size // 4096))
        os.utime(path, (mtime, mtime))

    import time
    now = time.time()
    day = 86400
    w(os.path.join(left, "study-001", "series-1", "image-001.dcm"), 180_000, now - 5 * day)
    w(os.path.join(left, "study-001", "series-1", "image-002.dcm"), 220_000, now - 2 * day)
    w(os.path.join(left, "study-001", "series-2", "image-003.dcm"), 260_000, now - 1 * day)
    w(os.path.join(left, "study-002", "image-010.dcm"), 140_000, now - 4 * day)
    w(os.path.join(left, "study-003", "report.txt"), 2_400, now - 1 * day)
    w(os.path.join(left, "study-003", "image-020.dcm"), 200_000, now - 3 * day)
    w(os.path.join(left, "README.txt"), 520, now - 10 * day)
    w(os.path.join(right, "study-001", "series-1", "image-001.dcm"), 180_000, now - 5 * day)
    w(os.path.join(right, "study-001", "series-1", "image-002.dcm"), 100_000, now - 6 * day)
    w(os.path.join(right, "study-001", "series-2", "image-003.dcm"), 260_000, now - 1 * day)
    w(os.path.join(right, "study-002", "image-010.dcm"), 150_000, now - 1 * day)
    w(os.path.join(right, "study-003", "report.txt"), 2_400, now - 1 * day)
    w(os.path.join(right, "study-004", "image-099.dcm"), 90_000, now - 2 * day)
    w(os.path.join(right, "README.txt"), 520, now - 10 * day)
    w(os.path.join(left2, "2026-12-26", "CT-0001", "IMG0001.dcm"), 210_000, now - 1 * day)
    w(os.path.join(left2, "2026-12-26", "CT-0002", "IMG0001.dcm"), 190_000, now - 1 * day)
    w(os.path.join(left2, "2026-12-27", "CT-0003", "IMG0001.dcm"), 230_000, now - 3 * 3600)
    # 缩略图验证用图片（左端新增）
    try:
        from PIL import Image
        os.makedirs(os.path.join(left, "study-003"), exist_ok=True)
        os.makedirs(os.path.join(right, "study-003"), exist_ok=True)
        img = Image.new("RGB", (320, 240), (0, 122, 255))
        for x in range(320):
            for y in range(240):
                img.putpixel((x, y), (x % 256, y % 256, 180))
        img_path = os.path.join(left, "study-003", "preview.png")
        img.save(img_path, "PNG")
        os.utime(img_path, (now - 2 * day, now - 2 * day))
        img2 = Image.new("RGB", (320, 240), (52, 199, 89))
        for x in range(0, 320, 4):
            for y in range(0, 240, 4):
                img2.putpixel((x, y), (255, 149, 0))
        jpg_path = os.path.join(left, "study-002", "photo.jpg")
        os.makedirs(os.path.dirname(jpg_path), exist_ok=True)
        img2.save(jpg_path, "JPEG")
        os.utime(jpg_path, (now - 2 * day, now - 2 * day))
    except Exception as e:  # Pillow 不可用时跳过（缩略图用例随之跳过）
        print("skip demo images:", e)

    # 双向冲突验证用：左右同名、同 mtime、不同大小
    conflict_rel = os.path.join(left2, "2026-12-27", "conflict-case.dcm")
    w(conflict_rel, 200_000, now - 3600)
    conflict_r = os.path.join(right2, "2026-12-27", "conflict-case.dcm")
    w(conflict_r, 260_000, now - 3600)

    w(os.path.join(right2, "2026-12-26", "CT-0001", "IMG0001.dcm"), 210_000, now - 1 * day)
    w(os.path.join(right2, "2026-12-27", "CT-0003", "IMG0001.dcm"), 230_000, now - 3 * 3600)

    def dump(name, obj):
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    dump(".ftp_transfer_config.json", {"version": 2, "active": "院内PACS（FTPS）", "profiles": [
        {"name": "院内PACS（FTPS）", "host": "192.168.10.20", "port": 21, "user": "dicom",
         "password": "demo-password", "remote_dir": "/pacs/export", "tls_mode": "explicit",
         "allow_selfsigned": True, "compress": False},
        {"name": "备份服务器（SFTP）", "host": "192.168.10.31", "port": 22, "user": "backup",
         "password": "demo-password", "remote_dir": "/data/incoming", "tls_mode": "none",
         "allow_selfsigned": False, "compress": False},
        {"name": "测试FTP", "host": "127.0.0.1", "port": 2121, "user": "test",
         "password": "demo-password", "remote_dir": "/", "tls_mode": "none",
         "allow_selfsigned": False, "compress": False}]})

    def sched(name, t, src, dst, filt):
        return {"name": name, "enabled": True, "trigger": {"type": "daily", "time": t},
                "params": {"source_path": src, "source_type": "local", "source_list": [src],
                           "dest_path": dst, "dest_type": "local", "multi_dest": False,
                           "dest_path2": "", "transfer_mode": "copy", "file_filter": filt,
                           "thread_count": 4, "flatten": False, "ftp_timeout": 30,
                           "retry_count": 3, "reconnect_count": 3, "db_keep_days": 30,
                           "log_level": "INFO", "log_export_dir": "", "date_template": ""}}

    dump(".ftp_transfer_schedules.json", {"version": 1, "schedules": [
        sched("每日凌晨影像归档", "02:00", left, right, ".dcm"),
        sched("工作日增量补充传输", "12:30", left2, right2, ".dcm")]})

    dump(".ftp_transfer_sync_jobs.json", {"version": 1, "active": "j-demo00000001", "jobs": [
        {"id": "j-demo00000001", "name": "影像归档同步（备份）", "variant": "backup",
         "compare": "time_size", "allow_delete": False, "threads": 4,
         "version_dir": ".transfer_versions", "version_keep_days": 30,
         "pairs": [
             {"id": "p-demo00000001", "left": {"kind": "local", "path": left},
              "right": {"kind": "local", "path": right},
              "include_patterns": "", "exclude_patterns": ""},
             {"id": "p-demo00000002", "left": {"kind": "local", "path": left2},
              "right": {"kind": "local", "path": right2},
              "include_patterns": "*.dcm", "exclude_patterns": "*.tmp"}]},
        {"id": "j-demo00000002", "name": "放射科目录双向同步", "variant": "two-way",
         "compare": "content", "allow_delete": True, "delete_mode": "version", "threads": 2,
         "pairs": [{"id": "p-demo00000003", "left": {"kind": "local", "path": left2},
                    "right": {"kind": "local", "path": right2},
                    "include_patterns": "", "exclude_patterns": ""}]}]})

    dump(".ftp_transfer_ux.json", {
        "source_path": left, "source_list": [left, left2], "dest_path": right,
        "multi_dest": False, "dest_path2": "", "transfer_mode": "copy",
        "file_filter": ".dcm", "thread_count": 4, "flatten": False, "ftp_timeout": 30,
        "retry_count": 3, "reconnect_count": 3, "log_level": "INFO", "db_keep_days": 30,
        "log_export_dir": "", "date_template": ""})
    return root


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else r"D:\AI\99-temp\shot-data"))
