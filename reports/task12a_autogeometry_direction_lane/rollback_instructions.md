# TASK 12A — ROLLBACK INSTRUCTIONS

Nếu cần hoàn tác toàn bộ thay đổi của Task 12A về trạng thái ngay sau Task 11A:

## 1. Khôi phục `source/media_analysis.py` từ backup

```powershell
Copy-Item -Force ".codex_backups/task12a_before/source/media_analysis.py" "source/media_analysis.py"
```

## 2. Gỡ bộ test mới của Task 12A (tùy chọn)

```powershell
Remove-Item -Force "tests/test_task12a_lane_corridor.py"
```

## 3. Kiểm chứng lại SHA-256 và bộ regression 215 tests

```powershell
& .\.venv\Scripts\python.exe -c "import hashlib, json; from pathlib import Path; h=json.load(open('reports/task12a_autogeometry_direction_lane/hashes_before.json')); assert hashlib.sha256(Path('source/media_analysis.py').read_bytes()).hexdigest()==h['source/media_analysis.py']; print('ROLLBACK_HASH_OK')"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kỳ vọng sau rollback: `215/215 PASS` và `source/media_analysis.py` trùng khớp 100% SHA-256 trước Task 12A.
Không có thay đổi nào tới `app.py`, database production, checkpoint YOLO, OCR, Validator, Task 10A/11A hoặc giao diện nên không cần hoàn tác các thành phần đó.
