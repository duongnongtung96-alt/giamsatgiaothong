# TASK 11A — ROLLBACK INSTRUCTIONS

All modified production files were backed up cleanly before editing into `.codex_backups/task11a_before/`.

## Full Rollback (Restore Pre-Task 11A / Task 10A State)

Run from workspace root (`d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ`) in PowerShell:

```powershell
Copy-Item ".codex_backups\task11a_before\app.py" "app.py" -Force
Remove-Item "source\violation_record_service.py" -ErrorAction SilentlyContinue
Remove-Item "tests\test_task11a_violation_evidence_backend.py" -ErrorAction SilentlyContinue
```

## Post-Rollback Verification

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Expected after full rollback: `208/208` tests PASS (Task 10A baseline) and all `41/41` SHA-256 hashes match `reports/task11a_violation_evidence_backend/hashes_before.json`.
