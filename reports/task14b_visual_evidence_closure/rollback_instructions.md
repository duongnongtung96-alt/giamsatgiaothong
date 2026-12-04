# TASK 14B — ROLLBACK INSTRUCTIONS

Toàn bộ 6 file trọng yếu trước khi chỉnh sửa Task 14B đã được sao lưu tại `.codex_backups/task14b_before/` và xác minh khớp `6/6` SHA-256 trong `reports/task14b_visual_evidence_closure/sha256_verification.txt`.

## Khôi phục bằng PowerShell

```powershell
$ws = "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"
$bk = Join-Path $ws ".codex_backups\task14b_before"

Copy-Item (Join-Path $bk "app.py") (Join-Path $ws "app.py") -Force
Copy-Item (Join-Path $bk "templates\index.html") (Join-Path $ws "templates\index.html") -Force
Copy-Item (Join-Path $bk "source\violation_record_service.py") (Join-Path $ws "source\violation_record_service.py") -Force

# Tùy chọn: gỡ file test mới của Task 14B
Remove-Item (Join-Path $ws "tests\test_task14b_visual_evidence_ui.py") -ErrorAction SilentlyContinue
```

## Kiểm tra sau rollback

```powershell
$ws = "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"
$py = Join-Path $ws ".venv\Scripts\python.exe"
Set-Location $ws
$env:PYTHONPATH = "$ws;$ws\tests"
& $py -m unittest discover -s tests -v
```

Lưu ý: Task 14B không thay đổi DB production (`data/traffic_evidence.db`), không thay đổi schema SQLite và không thay đổi bất kỳ checkpoint YOLO nào.
