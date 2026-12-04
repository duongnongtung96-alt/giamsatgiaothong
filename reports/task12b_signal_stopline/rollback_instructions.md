# TASK 12B — ROLLBACK INSTRUCTIONS

Nếu cần hoàn tác toàn bộ thay đổi của Task 12B về trạng thái ngay sau Task 12A (không làm mất kết quả Task 12A):

## 1. Khôi phục `source/media_analysis.py` và `source/stop_line_geometry.py` từ backup

```powershell
Copy-Item -Force ".codex_backups/task12b_before/source/media_analysis.py" "source/media_analysis.py"
Copy-Item -Force ".codex_backups/task12b_before/source/stop_line_geometry.py" "source/stop_line_geometry.py"
```

## 2. Gỡ bộ test mới của Task 12B (tùy chọn)

```powershell
Remove-Item -Force "tests/test_task12b_signal_stopline.py"
```

## 3. Kiểm chứng lại SHA-256 và bộ regression 224 tests (Task 12A baseline)

```powershell
& .\.venv\Scripts\python.exe -c "import hashlib, json; from pathlib import Path; h=json.load(open('reports/task12b_signal_stopline/hashes_before.json')); assert hashlib.sha256(Path('source/media_analysis.py').read_bytes()).hexdigest()==h['source/media_analysis.py']; assert hashlib.sha256(Path('source/stop_line_geometry.py').read_bytes()).hexdigest()==h['source/stop_line_geometry.py']; print('ROLLBACK_HASH_OK')"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kỳ vọng sau rollback: `224/224 PASS` và cả 2 file trùng khớp 100% SHA-256 sau Task 12A.
Không có thay đổi nào tới `app.py`, database production, checkpoint YOLO-A/B/C/D, OCR, Validator, Task 10A/11A hoặc giao diện.
