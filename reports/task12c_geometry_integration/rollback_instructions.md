# TASK 12C — ROLLBACK INSTRUCTIONS

Nếu cần hoàn tác toàn bộ thay đổi của Task 12C về trạng thái ngay sau Task 12B (giữ nguyên toàn bộ Task 12A và Task 12B):

## 1. Khôi phục `app.py` và `source/media_analysis.py` từ backup

```powershell
Copy-Item -Force ".codex_backups/task12c_before/app.py" "app.py"
Copy-Item -Force ".codex_backups/task12c_before/source/media_analysis.py" "source/media_analysis.py"
```

## 2. Gỡ bộ test mới của Task 12C (tùy chọn)

```powershell
Remove-Item -Force "tests/test_task12c_geometry_integration.py"
```

## 3. Kiểm chứng lại SHA-256 và bộ regression 238 tests (Task 12B baseline)

```powershell
& .\.venv\Scripts\python.exe -c "import hashlib, json; from pathlib import Path; h=json.load(open('reports/task12c_geometry_integration/hashes_before.json')); assert hashlib.sha256(Path('app.py').read_bytes()).hexdigest()==h['app.py']; assert hashlib.sha256(Path('source/media_analysis.py').read_bytes()).hexdigest()==h['source/media_analysis.py']; print('ROLLBACK_HASH_OK')"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kỳ vọng sau rollback: `238/238 PASS` và cả 2 file trùng khớp 100% SHA-256 sau Task 12B.
Không có thay đổi nào tới checkpoints YOLO-A/B/C/D, database production, OCR/Validator, Task 10A/11A hoặc giao diện.
