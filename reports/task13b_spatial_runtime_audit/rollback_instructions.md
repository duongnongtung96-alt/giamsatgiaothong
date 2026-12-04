# TASK 13B — ROLLBACK INSTRUCTIONS

Nếu cần hoàn tác toàn bộ thay đổi của Task 13B về trạng thái ngay sau Task 13A:

## 1. Khôi phục `app.py` và `source/spatial_intelligence.py` từ backup

```powershell
Copy-Item -Force ".codex_backups/task13b_before/app.py" "app.py"
Copy-Item -Force ".codex_backups/task13b_before/source/spatial_intelligence.py" "source/spatial_intelligence.py"
```

## 2. Gỡ bộ test mới của Task 13B (tùy chọn)

```powershell
Remove-Item -Force "tests/test_task13b_spatial_runtime_audit.py"
```

## 3. Kiểm chứng lại SHA-256 và bộ regression 263 tests (Task 13A baseline)

```powershell
& .\.venv\Scripts\python.exe -c "import hashlib, json; from pathlib import Path; h=json.load(open('reports/task13b_spatial_runtime_audit/hashes_before.json')); assert hashlib.sha256(Path('app.py').read_bytes()).hexdigest()==h['app.py']; assert hashlib.sha256(Path('source/spatial_intelligence.py').read_bytes()).hexdigest()==h['source/spatial_intelligence.py']; print('ROLLBACK_HASH_OK')"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kỳ vọng sau rollback: `263/263 PASS` và 2 tệp trùng khớp 100% SHA-256 sau Task 13A.
Không có thay đổi nào tới checkpoints YOLO-A/B/C/D, DB production, OCR/Validator, Task 10A/11A/12A/B/C hoặc UI.
