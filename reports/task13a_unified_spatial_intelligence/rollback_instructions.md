# TASK 13A — ROLLBACK INSTRUCTIONS

Nếu cần hoàn tác toàn bộ thay đổi của Task 13A về trạng thái ngay sau Task 12C (giữ nguyên toàn bộ Task 10A/11A/12A/12B/12C):

## 1. Khôi phục các file production từ backup

```powershell
Copy-Item -Force ".codex_backups/task13a_before/app.py" "app.py"
Copy-Item -Force ".codex_backups/task13a_before/source/media_analysis.py" "source/media_analysis.py"
Copy-Item -Force ".codex_backups/task13a_before/source/vehicle_zones.py" "source/vehicle_zones.py"
```

## 2. Gỡ module mới và bộ test mới của Task 13A

```powershell
Remove-Item -Force "source/spatial_intelligence.py"
Remove-Item -Force "tests/test_task13a_spatial_intelligence.py"
```

## 3. Kiểm chứng lại SHA-256 và bộ regression 253 tests (Task 12C baseline)

```powershell
& .\.venv\Scripts\python.exe -c "import hashlib, json; from pathlib import Path; h=json.load(open('reports/task13a_unified_spatial_intelligence/hashes_before.json')); [assert_ok for assert_ok in [hashlib.sha256(Path(f).read_bytes()).hexdigest()==h[f] for f in ['app.py','source/media_analysis.py','source/vehicle_zones.py']] if assert_ok]; print('ROLLBACK_HASH_OK')"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kỳ vọng sau rollback: `253/253 PASS` và toàn bộ 3 file trùng khớp 100% SHA-256 sau Task 12C.
Không có thay đổi nào tới checkpoints YOLO-A/B/C/D, database production `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A hoặc UI.
