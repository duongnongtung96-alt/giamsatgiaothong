# TASK 10A — ROLLBACK INSTRUCTIONS

All modified production files were backed up before editing into `.codex_backups/task10a_before/`.

## Full Rollback (Restore Pre-Task 10A State)

Run from workspace root (`d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ`) in PowerShell:

```powershell
Copy-Item ".codex_backups\task10a_before\app.py" "app.py" -Force
Remove-Item "source\camera_config_service.py" -ErrorAction SilentlyContinue
Remove-Item "tests\test_task10a_live_camera_backend.py" -ErrorAction SilentlyContinue
```

## Post-Rollback Verification

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Expected after full rollback: `198/198` tests PASS (Task 08B baseline) and all `39/39` SHA-256 hashes match `reports/task10a_live_camera_backend/hashes_before.json`.
