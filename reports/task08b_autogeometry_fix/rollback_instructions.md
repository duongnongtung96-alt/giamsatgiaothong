# TASK 08B — ROLLBACK INSTRUCTIONS

All modified production files were backed up cleanly before editing into `.codex_backups/task08b_before/`.

## Full Rollback (Restore Pre-Task 08B State)

Run from workspace root (`d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ`) in PowerShell:

```powershell
Copy-Item ".codex_backups\task08b_before\source\media_analysis.py" "source\media_analysis.py" -Force
Copy-Item ".codex_backups\task08b_before\app.py" "app.py" -Force
Remove-Item "tests\test_task08b_autogeometry_fixes.py" -ErrorAction SilentlyContinue
```

## Partial / Per-File Rollback

- **Rollback only `app.py` (reverts P0-4 & P1 runtime gating while keeping `source/media_analysis.py`):**
  ```powershell
  Copy-Item ".codex_backups\task08b_before\app.py" "app.py" -Force
  ```
- **Rollback only `source/media_analysis.py` (reverts P0-1, P0-2, P0-3, Section H while keeping `app.py` P0-4/P1 safety gates):**
  ```powershell
  Copy-Item ".codex_backups\task08b_before\source\media_analysis.py" "source\media_analysis.py" -Force
  ```

## Post-Rollback Verification

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Expected after full rollback: `190/190` tests PASS and all `38/38` SHA-256 hashes match `reports/task08b_autogeometry_fix/hashes_before.json`.
