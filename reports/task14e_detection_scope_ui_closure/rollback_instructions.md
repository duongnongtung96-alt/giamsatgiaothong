# TASK 14E — ROLLBACK INSTRUCTIONS

To completely revert all TASK 14E changes back to the exact post-TASK-14D state using the pre-change backup at `.codex_backups/task14e_before/`:

## 1. Restore modified production files (PowerShell)

```powershell
Set-Location "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"

Copy-Item ".codex_backups\task14e_before\app.py" "app.py" -Force
Copy-Item ".codex_backups\task14e_before\media_analysis.py" "source\media_analysis.py" -Force
Copy-Item ".codex_backups\task14e_before\spatial_intelligence.py" "source\spatial_intelligence.py" -Force
Copy-Item ".codex_backups\task14e_before\index.html" "templates\index.html" -Force
```

## 2. Remove the Task 14E focused test file

```powershell
Remove-Item "tests\test_task14e_scope_stopline_ui.py" -Force -ErrorAction SilentlyContinue
```

## 3. Verify rollback integrity

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Note: Protected assets (`models/**/*.pt`, `data/traffic_evidence.db`, `source/plate_validator.py`, `source/violation_engine.py`, `source/traffic_signal.py`, `source/detection_filter.py`) were never modified during TASK 14E and require no rollback.
