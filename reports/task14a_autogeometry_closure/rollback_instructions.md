# TASK 14A — ROLLBACK INSTRUCTIONS

Toàn bộ file mã nguồn trước khi thực hiện Task 14A đã được sao lưu nguyên vẹn tại `.codex_backups/task14a_before/` và đã đối chiếu khớp `6/6` SHA-256 trong `reports/task14a_autogeometry_closure/sha256_verification.txt`.

## Khôi phục nhanh bằng PowerShell

```powershell
$ws = "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"
$bk = Join-Path $ws ".codex_backups\task14a_before"

Copy-Item (Join-Path $bk "app.py") (Join-Path $ws "app.py") -Force
foreach ($f in @("media_analysis.py", "spatial_intelligence.py", "violation_engine.py", "vehicle_zones.py", "stop_line_geometry.py")) {
    Copy-Item (Join-Path $bk "source\$f") (Join-Path $ws "source\$f") -Force
}

# Tùy chọn: gỡ file test mới của Task 14A
Remove-Item (Join-Path $ws "tests\test_task14a_autogeometry_closure.py") -ErrorAction SilentlyContinue
```

## Xác minh sau khi rollback

```powershell
$ws = "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"
$py = Join-Path $ws ".venv\Scripts\python.exe"
Set-Location $ws
$env:PYTHONPATH = "$ws;$ws\tests"
& $py -m unittest discover -s tests -v
```

Lưu ý: Task 14A không chỉnh sửa database production (`data/traffic_evidence.db`), không chỉnh sửa checkpoint YOLO-A/B/C/D, không chỉnh sửa giao diện `templates/index.html` và không sửa các service Task 10A/11A/OCR/Validator, nên không cần khôi phục DB hay model.
